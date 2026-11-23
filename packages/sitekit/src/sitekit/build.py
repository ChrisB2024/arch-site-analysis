"""M4: turn a site's layers into the model the writers export (spec §7 chains, §8 step 5).

In: a `LayerSet` (M3) and the run's unit. Out: a `SiteModel`:
- every building with a height, where that height came from, and the ground level under it
- the road surface (centerlines widened by road class) and the centerlines themselves,
  each knowing whether it is a road, rail or a path
- contours at true elevation, a terrain mesh, and that mesh's surface (`Ground`) so the
  3DM can drape flat linework on it
- parcels, boundary and site lot, passed through

Everything is clipped to the boundary with M3's clip functions (T3). Pure and
deterministic (T1): no clock, no randomness, input order preserved.
"""

import itertools
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import Polygon

from sitekit.crs import Frame
from sitekit.layers import (
    GRID_M,
    MAX_HEIGHT_M,
    Building,
    LayerSet,
    Lineal,
    Parcel,
    Polygonal,
    Terrain,
    _parts,
    clip_lines,
    clip_polygonal,
)
from sitekit.sources.snapshot import SourceRef

# --- the fallback chains' numbers (spec §7) -----------------------------------------------

FLOOR_HEIGHT_M = 3.2
FALLBACK_HEIGHT_M = 6.0
MIN_MEDIAN_SAMPLES = 5  # a median of fewer measured buildings isn't trusted
MIN_LIDAR_HEIGHT_M = 2.0  # a LiDAR roof lower than this above the base isn't a roof (§16-60)
ESTIMATED = frozenset({"class_median", "area_median", "fallback"})

ROAD_WIDTH_M = {  # curb to curb, by Overture road class. Classes not listed get no surface.
    "motorway": 22.0,
    "trunk": 18.0,
    "primary": 15.0,
    "secondary": 12.0,
    "tertiary": 10.0,
    "residential": 9.0,
    "unclassified": 9.0,
    "living_street": 9.0,
    "service": 5.0,
}

# Overture road classes drawn on the Paths layer, not Roads (spec §5.5). "footway" is
# mostly sidewalks and crossings.
PATH_CLASSES = frozenset({"footway", "pedestrian", "steps", "path", "cycleway", "bridleway"})

CONTOUR_INTERVAL_M = {"m": 1.0, "ft": 2 * 0.3048}  # 1 m, or 2 ft
MAJOR_EVERY = 5
CONTOUR_SIGMA_M = 2.0  # smoothing before tracing, so contours don't follow lidar noise
CONTOUR_SIMPLIFY_M = 0.05
MESH_GRID_M = 2.0
DRAPE_LIFT_M = 0.1  # draped lines sit this far above the mesh, so a shaded view shows them


@dataclass(frozen=True)
class Mass:
    id: str
    footprint: Polygonal
    base_z: float  # lowest ground under the footprint, NAVD88 m (0 without terrain)
    height_m: float
    height_source: str  # lidar | measured | floors | class_median | area_median | fallback
    name: str | None
    subtype: str | None

    @property
    def estimated(self) -> bool:
        return self.height_source in ESTIMATED


@dataclass(frozen=True)
class Centerline:
    id: str
    part: int
    line: Lineal
    subtype: str | None
    road_class: str | None
    name: str | None
    level: int

    @property
    def kind(self) -> str:
        """The layer it is drawn on (spec §5.5): "rail", "path" or "road" (anything else,
        including the odd ferry route)."""
        if self.subtype == "rail":
            return "rail"
        if self.subtype == "road" and self.road_class in PATH_CLASSES:
            return "path"
        return "road"


@dataclass(frozen=True)
class Contour:
    elevation_m: float  # true elevation, NAVD88
    major: bool
    lines: Lineal


@dataclass(frozen=True, eq=False)
class TerrainMesh:
    vertices: np.ndarray  # (n, 3) float64: local x, y and true elevation
    triangles: np.ndarray  # (m, 3) int: vertex indices, counter-clockwise from above

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, TerrainMesh)
            and np.array_equal(self.vertices, other.vertices)
            and np.array_equal(self.triangles, other.triangles)
        )

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True, eq=False)
class Ground:
    """The terrain mesh's surface, for draping flat linework on it (spec §5.5).

    `z` holds the mesh's grid nodes: node (i, j) is at (i, j) * MESH_GRID_M, and
    `z[j - j0, i - i0]` is its elevation, sampled exactly as `_mesh` samples it. Each grid
    cell is the mesh's two triangles, split along the diagonal from (i, j) to (i+1, j+1).
    Cells cut by the boundary are triangulated differently in the mesh; lines there stay
    within the DEM's relief across one cell of it.
    """

    z: np.ndarray  # (rows, cols) float64, NAVD88 m
    i0: int
    j0: int

    def at(self, xy: np.ndarray) -> np.ndarray:
        """Elevation of the mesh's surface at local (x, y) points."""
        g = MESH_GRID_M
        rows, cols = self.z.shape
        fx, fy = xy[:, 0] / g - self.i0, xy[:, 1] / g - self.j0
        i = np.clip(np.floor(fx).astype(int), 0, cols - 2)
        j = np.clip(np.floor(fy).astype(int), 0, rows - 2)
        u, v = np.clip(fx - i, 0, 1), np.clip(fy - j, 0, 1)
        za, zb = self.z[j, i], self.z[j, i + 1]
        zc, zd = self.z[j + 1, i + 1], self.z[j + 1, i]
        lower = za + u * (zb - za) + v * (zc - zb)  # triangle (i,j) (i+1,j) (i+1,j+1)
        upper = za + u * (zc - zd) + v * (zd - za)  # triangle (i,j) (i+1,j+1) (i,j+1)
        return np.where(u >= v, lower, upper)

    def drape(self, points: np.ndarray) -> np.ndarray:
        """A polyline's (n, 2) points as (m, 3), DRAPE_LIFT_M above the mesh. A vertex is
        added wherever the line crosses a triangle's edge, so between vertices the line is
        straight in 3D exactly as the mesh is."""
        g = MESH_GRID_M
        pieces = [points[:1]]
        for p, q in itertools.pairwise(points):
            d = q - p
            ts = [np.ones(1)]
            # Grid columns (x), grid rows (y) and the cells' diagonals (x - y).
            for a, b in ((p[0], d[0]), (p[1], d[1]), (p[0] - p[1], d[0] - d[1])):
                if b:
                    lo, hi = sorted((a / g, (a + b) / g))
                    k = np.arange(math.floor(lo) + 1, math.ceil(hi))
                    ts.append((k * g - a) / b)
            t = np.unique(np.concatenate(ts))
            pieces.append(p + t[(t > 0) & (t <= 1), None] * d)
        xy = np.concatenate(pieces)
        return np.column_stack([xy, self.at(xy) + DRAPE_LIFT_M])

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Ground)
            and (self.i0, self.j0) == (other.i0, other.j0)
            and np.array_equal(self.z, other.z)
        )

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class SiteModel:
    frame: Frame
    unit: str
    boundary: Polygon
    site: Polygon | None
    buildings: tuple[Mass, ...]
    road_surface: Polygonal | None
    centerlines: tuple[Centerline, ...]
    parcels: tuple[Parcel, ...]
    contours: tuple[Contour, ...]
    mesh: TerrainMesh | None
    ground: Ground | None  # the mesh's surface; None without terrain
    sources: tuple[SourceRef, ...]
    missing: tuple[str, ...]
    stats: dict = field(default_factory=dict)


# --- terrain helpers ----------------------------------------------------------------------


def sample(terrain: Terrain, xy: np.ndarray) -> np.ndarray:
    """Bilinear elevation at local (x, y) points. Points off the grid take the edge value."""
    t = terrain.transform
    rows, cols = terrain.z.shape
    c = np.clip((xy[:, 0] - t.c) / t.a - 0.5, 0, cols - 1)
    r = np.clip((xy[:, 1] - t.f) / t.e - 0.5, 0, rows - 1)
    c0 = np.minimum(np.floor(c).astype(int), cols - 2)
    r0 = np.minimum(np.floor(r).astype(int), rows - 2)
    fc, fr = c - c0, r - r0
    z = terrain.z.astype(np.float64)
    top = z[r0, c0] * (1 - fc) + z[r0, c0 + 1] * fc
    bottom = z[r0 + 1, c0] * (1 - fc) + z[r0 + 1, c0 + 1] * fc
    return top * (1 - fr) + bottom * fr


def _base_z(terrain: Terrain, footprint: Polygonal) -> float:
    """Lowest ground under a footprint, so the mass never floats on a slope."""
    t = terrain.transform
    rows, cols = terrain.z.shape
    xmin, ymin, xmax, ymax = footprint.bounds
    c0 = max(math.floor((xmin - t.c) / t.a), 0)
    c1 = min(math.ceil((xmax - t.c) / t.a), cols)
    r0 = max(math.floor((ymax - t.f) / t.e), 0)
    r1 = min(math.ceil((ymin - t.f) / t.e), rows)
    if c1 > c0 and r1 > r0:
        x = t.c + (np.arange(c0, c1) + 0.5) * t.a
        y = t.f + (np.arange(r0, r1) + 0.5) * t.e
        xx, yy = np.meshgrid(x, y)
        inside = shapely.contains_xy(footprint, xx, yy)
        if inside.any():
            return round(float(terrain.z[r0:r1, c0:c1][inside].min()), 3)
    p = footprint.representative_point()  # smaller than a pixel
    return round(float(sample(terrain, np.array([[p.x, p.y]]))[0]), 3)


def _smooth(z: np.ndarray, sigma_px: float) -> np.ndarray:
    """Gaussian blur, edges reflected. Two 1-D passes."""
    radius = max(1, math.ceil(3 * sigma_px))
    k = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma_px) ** 2)
    k /= k.sum()
    out = z.astype(np.float64)
    for axis in (0, 1):
        pad = [(radius, radius) if a == axis else (0, 0) for a in (0, 1)]
        padded = np.pad(out, pad, mode="reflect")
        n = out.shape[axis]
        out = sum(w * np.take(padded, np.arange(i, i + n), axis=axis) for i, w in enumerate(k))
    return out


def trace(z: np.ndarray, level: float) -> np.ndarray:
    """Marching squares: the `level` contour of a grid as (n, 2, 2) segments in (col, row).

    Grid nodes are array cells. A crossing is placed on each grid edge whose ends are on
    opposite sides of `level`, by linear interpolation. Each crossing is computed once per
    edge, so neighboring cells share endpoints exactly and segments join into lines.
    """
    high = z >= level
    rows, cols = z.shape
    rr, cc = np.mgrid[0:rows, 0:cols].astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        th = (level - z[:, :-1]) / (z[:, 1:] - z[:, :-1])  # along horizontal edges
        tv = (level - z[:-1, :]) / (z[1:, :] - z[:-1, :])  # along vertical edges
    hx, hy = cc[:, :-1] + th, rr[:, :-1]
    vx, vy = cc[:-1, :], rr[:-1, :] + tv

    tl, tr, br, bl = high[:-1, :-1], high[:-1, 1:], high[1:, 1:], high[1:, :-1]
    case = tl * 8 + tr * 4 + br * 2 + bl * 1
    center = (z[:-1, :-1] + z[:-1, 1:] + z[1:, 1:] + z[1:, :-1]) / 4 >= level
    s5, s10 = case == 5, case == 10  # saddles: the cell's center decides which pair joins

    edge = {  # each cell's four edge crossings, as (x, y)
        "T": (hx[:-1, :], hy[:-1, :]),
        "B": (hx[1:, :], hy[1:, :]),
        "L": (vx[:, :-1], vy[:, :-1]),
        "R": (vx[:, 1:], vy[:, 1:]),
    }
    pairs = {
        "LB": (case == 1) | (case == 14) | (s5 & ~center) | (s10 & center),
        "BR": (case == 2) | (case == 13) | (s5 & center) | (s10 & ~center),
        "LR": (case == 3) | (case == 12),
        "TR": (case == 4) | (case == 11) | (s5 & ~center) | (s10 & center),
        "TB": (case == 6) | (case == 9),
        "TL": (case == 7) | (case == 8) | (s5 & center) | (s10 & ~center),
    }
    segments = []
    for (a, b), mask in pairs.items():
        (ax, ay), (bx, by) = edge[a], edge[b]
        start = np.stack([ax[mask], ay[mask]], axis=-1)
        end = np.stack([bx[mask], by[mask]], axis=-1)
        segments.append(np.stack([start, end], axis=1))
    return np.concatenate(segments)


# --- build steps --------------------------------------------------------------------------


def _lidar_height(b: Building, base: float | None) -> float | None:
    """The LiDAR roof's height above the base, or None when it isn't a usable roof.

    Needs terrain: without a base, a roof elevation can't become a height.
    """
    if b.roof_z is None or base is None:
        return None
    height = round(b.roof_z - base, 3)
    return height if MIN_LIDAR_HEIGHT_M <= height <= MAX_HEIGHT_M else None


def _heights(layers: LayerSet, bases: list[float | None]) -> list[tuple[float, str]]:
    """The height chain (spec §7), one (height, source) per building, in order.

    1. lidar: the snapshot's LiDAR roof elevation minus the building's base
    2. measured: Overture `height`
    3. floors: Overture floors, else the parcel's MOD-IV stories, times FLOOR_HEIGHT_M
    4. class_median: median measured (lidar or Overture) height of the site's buildings in
       the same MOD-IV property class, if at least MIN_MEDIAN_SAMPLES have one
    5. area_median: median of all the site's measured buildings, same minimum
    6. fallback: FALLBACK_HEIGHT_M
    """
    tree = shapely.STRtree([p.outline for p in layers.parcels]) if layers.parcels else None
    parcel_of: list[Parcel | None] = []
    for b in layers.buildings:
        hits = tree.query(b.footprint.representative_point(), predicate="within") if tree else []
        parcel_of.append(layers.parcels[min(hits)] if len(hits) else None)

    first: list[tuple[float, str] | None] = []  # a measured height, if the building has one
    for b, base in zip(layers.buildings, bases, strict=True):
        if (lidar := _lidar_height(b, base)) is not None:
            first.append((lidar, "lidar"))
        elif b.height_m is not None:
            first.append((b.height_m, "measured"))
        else:
            first.append(None)

    by_class: dict[str | None, list[float]] = defaultdict(list)
    for got, parcel in zip(first, parcel_of, strict=True):
        if got is not None:
            by_class[parcel.prop_class if parcel else None].append(got[0])
    measured = [h for hs in by_class.values() for h in hs]

    out = []
    for b, got, parcel in zip(layers.buildings, first, parcel_of, strict=True):
        cls = parcel.prop_class if parcel else None
        floors = b.num_floors or (parcel.stories if parcel else None)
        if got is not None:
            out.append(got)
        elif floors:
            out.append((round(floors * FLOOR_HEIGHT_M, 3), "floors"))
        elif cls is not None and len(by_class[cls]) >= MIN_MEDIAN_SAMPLES:
            out.append((round(statistics.median(by_class[cls]), 3), "class_median"))
        elif len(measured) >= MIN_MEDIAN_SAMPLES:
            out.append((round(statistics.median(measured), 3), "area_median"))
        else:
            out.append((FALLBACK_HEIGHT_M, "fallback"))
    return out


def _massing(layers: LayerSet) -> tuple[list[Mass], int]:
    # The base comes from the clipped footprint, so a building the boundary cuts keeps its
    # true roof elevation: its LiDAR height is measured from the ground it stands on here.
    bases = [
        _base_z(layers.terrain, b.footprint) if layers.terrain else None for b in layers.buildings
    ]
    masses, underground = [], 0
    for b, base, (height, source) in zip(
        layers.buildings, bases, _heights(layers, bases), strict=True
    ):
        if b.is_underground:
            underground += 1
            continue
        masses.append(
            Mass(
                b.id, b.footprint, 0.0 if base is None else base, height, source, b.name, b.subtype
            )
        )
    return masses, underground


def _roads(layers: LayerSet) -> tuple[Polygonal | None, list[Centerline], Counter]:
    """Road surface = at-grade and bridge roads widened to their width (spec §7 chain).

    Width: the data's own (`measured`), else the class default (`class_default`). Footways,
    rail, water and tunnels get a centerline only.
    """
    strips, sources, lines = [], Counter(), []
    for r in layers.roads:
        line = clip_lines(r.centerline, layers.boundary)
        if line is not None:
            lines.append(Centerline(r.id, r.part, line, r.subtype, r.road_class, r.name, r.level))
        if r.subtype != "road" or r.level < 0:
            continue
        width = r.width_m or ROAD_WIDTH_M.get(r.road_class or "")
        if width is None:
            continue
        sources["measured" if r.width_m else "class_default"] += 1
        strips.append(r.centerline.buffer(width / 2, quad_segs=4))
    surface = clip_polygonal(shapely.union_all(strips), layers.boundary) if strips else None
    return surface, lines, sources


def _contours(terrain: Terrain, boundary: Polygon, interval: float) -> list[Contour]:
    t = terrain.transform
    z = _smooth(terrain.z, CONTOUR_SIGMA_M / t.a)
    out = []
    for k in range(math.ceil(z.min() / interval), math.floor(z.max() / interval) + 1):
        seg = trace(z, k * interval)
        if not len(seg):
            continue
        xy = np.empty_like(seg)  # grid nodes are pixel centers
        xy[..., 0] = t.c + (seg[..., 0] + 0.5) * t.a
        xy[..., 1] = t.f + (seg[..., 1] + 0.5) * t.e
        merged = shapely.line_merge(shapely.multilinestrings(shapely.linestrings(xy)))
        lines = clip_lines(shapely.simplify(merged, CONTOUR_SIMPLIFY_M), boundary)
        if lines is not None:
            out.append(Contour(round(k * interval, 4), k % MAJOR_EVERY == 0, lines))
    return out


def _mesh(terrain: Terrain, boundary: Polygon) -> TerrainMesh | None:
    """A MESH_GRID_M grid of triangles, cut exactly at the boundary."""
    g = MESH_GRID_M
    xmin, ymin, xmax, ymax = boundary.bounds
    ii, jj = np.meshgrid(
        np.arange(math.floor(xmin / g), math.ceil(xmax / g)),
        np.arange(math.floor(ymin / g), math.ceil(ymax / g)),
    )
    ii, jj = ii.ravel(), jj.ravel()
    cells = shapely.box(ii * g, jj * g, (ii + 1) * g, (jj + 1) * g)
    shapely.prepare(boundary)
    inside = shapely.covers(boundary, cells)
    edge = shapely.intersects(boundary, cells) & ~inside

    index: dict[tuple[int, int], int] = {}  # vertex key in mm → index

    def vertex(x: float, y: float) -> int:
        return index.setdefault((round(x * 1000), round(y * 1000)), len(index))

    triangles = []
    for i, j in zip(ii[inside].tolist(), jj[inside].tolist(), strict=True):
        a, b = vertex(i * g, j * g), vertex((i + 1) * g, j * g)
        c, d = vertex((i + 1) * g, (j + 1) * g), vertex(i * g, (j + 1) * g)
        triangles += [(a, b, c), (a, c, d)]
    for cell in cells[edge]:
        # No sliver rule here: dropping a cut cell would notch the mesh's edge.
        piece = shapely.intersection(cell, boundary, grid_size=GRID_M)
        for tri in _parts(shapely.constrained_delaunay_triangles(piece), Polygon):
            if tri.area == 0:
                continue
            ring = shapely.geometry.polygon.orient(tri, 1.0).exterior.coords[:3]
            triangles.append(tuple(vertex(x, y) for x, y in ring))
    if not triangles:
        return None
    xy = np.array(list(index), dtype=np.float64) / 1000
    z = np.round(sample(terrain, xy), 3)
    return TerrainMesh(np.column_stack([xy, z]), np.array(triangles, dtype=np.int64))


def _ground(terrain: Terrain, boundary: Polygon) -> Ground:
    """Every mesh grid node over the boundary's bounds, sampled as `_mesh` samples them."""
    g = MESH_GRID_M
    xmin, ymin, xmax, ymax = boundary.bounds
    i0, j0 = math.floor(xmin / g), math.floor(ymin / g)
    ii, jj = np.meshgrid(
        np.arange(i0, max(math.ceil(xmax / g), i0 + 1) + 1),
        np.arange(j0, max(math.ceil(ymax / g), j0 + 1) + 1),
    )
    xy = np.column_stack([ii.ravel() * g, jj.ravel() * g]).astype(np.float64)
    return Ground(np.round(sample(terrain, xy), 3).reshape(ii.shape), i0, j0)


def build(layers: LayerSet, *, unit: str) -> SiteModel:
    """LayerSet → SiteModel. `unit` ('ft' or 'm') only picks the contour interval:
    all geometry stays in meters until the writers convert it."""
    interval = CONTOUR_INTERVAL_M[unit]
    masses, underground = _massing(layers)
    surface, centerlines, width_sources = _roads(layers)
    terrain = layers.terrain
    contours = _contours(terrain, layers.boundary, interval) if terrain else []
    heights = Counter(m.height_source for m in masses)
    return SiteModel(
        frame=layers.frame,
        unit=unit,
        boundary=layers.boundary,
        site=layers.site,
        buildings=tuple(masses),
        road_surface=surface,
        centerlines=tuple(centerlines),
        parcels=layers.parcels,
        contours=tuple(contours),
        mesh=_mesh(terrain, layers.boundary) if terrain else None,
        ground=_ground(terrain, layers.boundary) if terrain else None,
        sources=layers.sources,
        missing=layers.missing,
        stats={
            "height_sources": dict(sorted(heights.items())),
            "heights_estimated": sum(n for s, n in heights.items() if s in ESTIMATED),
            "buildings_underground_skipped": underground,
            "road_width_sources": dict(sorted(width_sources.items())),
            "contour_interval_m": interval,
            "dropped": dict(layers.dropped),
        },
    )
