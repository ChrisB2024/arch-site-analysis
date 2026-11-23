"""M3: a site's snapshot layers in its local frame (spec §8 steps 2-4, §9 M3).

In: a verified `Snapshot` and a validated `Site`. Out: a `LayerSet`.

Every vector layer goes through the same steps:
1. Read only rows near the site: the boundary + READ_MARGIN_M (step 3).
2. Validate each feature like user input (spec §9): a wrong type, invalid shape, non-finite
   coordinate or too many vertices drops the feature and counts it. Never repaired.
3. Reproject to the local frame (T2).
4. Clip, snap to the 1 mm grid, drop slivers (T3).
5. Sort by stable id (T1).

Buildings and parcels are clipped to the boundary: they're final. Road centerlines and the
terrain cover the whole read area, because M4 needs context past the edge: a street drawn
along the boundary still has a curb inside it, and contours need terrain beyond the line.
M4 clips what it builds with `clip_polygonal` / `clip_lines` below, so T3 has one
implementation.
"""

import itertools
import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import duckdb
import numpy as np
import rasterio
import shapely
from rasterio.transform import Affine
from rasterio.windows import Window
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon
from shapely.ops import substring

from sitekit.crs import SAME_GRID, Frame
from sitekit.extent import READ_MARGIN_M  # spec §8 step 3
from sitekit.geometry import Site
from sitekit.sources.snapshot import Snapshot, SourceRef

GRID_M = 0.001  # T3: every coordinate on a 1 mm grid
MIN_PIECE_AREA_M2 = 0.5  # T3 slivers
MIN_PIECE_WIDTH_M = 0.1
MIN_LINE_LENGTH_M = 0.1  # T3 for lines: shorter pieces are clipping debris
MAX_FEATURE_VERTICES = 20_000  # a data feature this big is an error, not a building

MAX_HEIGHT_M = 1_000.0  # taller than any building on Earth: a data error
MAX_FLOORS = 200

Polygonal = Polygon | MultiPolygon
Lineal = LineString | MultiLineString


class LayerError(RuntimeError):
    """The snapshot can't serve this site. The pipeline fails the run (`data_unavailable`)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True)
class Building:
    id: str  # Overture GERS id
    footprint: Polygonal  # local m, clipped to the boundary
    height_m: float | None  # Overture `height`: ground to top of roof
    num_floors: int | None
    min_height_m: float | None  # > 0 for parts that float, e.g. skybridges
    is_underground: bool
    subtype: str | None  # residential, commercial, civic, religious, …
    name: str | None
    source_datasets: tuple[str, ...]  # e.g. ("OpenStreetMap",)
    roof_z: float | None = None  # LiDAR roof elevation, NAVD88 m (spec §7), if the snapshot has one


@dataclass(frozen=True)
class Road:
    id: str  # Overture GERS id
    part: int  # which level piece of the segment, counted along it from 0
    centerline: Lineal  # local m, clipped to the read area (not the boundary)
    subtype: str | None  # road, rail, water
    road_class: str | None  # primary, residential, footway, light_rail, …
    name: str | None
    width_m: float | None  # only when one width covers the whole segment
    level: int  # 0 at grade, 1 bridge, -1 tunnel


@dataclass(frozen=True)
class Parcel:
    id: str  # PAMS_PIN
    outline: Polygonal  # local m, clipped to the boundary
    block: str | None
    lot: str | None
    prop_class: str | None  # MOD-IV property class: 2 residential, 4A commercial, 15D church …
    prop_use: str | None
    address: str | None  # the parcel's own street address (PROP_LOC)
    facility: str | None  # FAC_NAME
    bldg_class: str | None
    bldg_desc: str | None  # raw, e.g. "3SB"
    stories: float | None  # parsed from bldg_desc; None if it has none
    year_built: int | None  # YR_CONSTR, where 0 means unknown
    dwellings: int | None


@dataclass(frozen=True, eq=False)
class Terrain:
    """Elevation grid covering the read area. Never partial: any gap means no terrain."""

    z: np.ndarray  # float32, NAVD88 m; row 0 is the north edge
    transform: Affine  # (col, row) → local x, y of the pixel's top-left corner

    @property
    def resolution_m(self) -> float:
        return self.transform.a

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Terrain)
            and self.transform == other.transform
            and np.array_equal(self.z, other.z)
        )

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class LayerSet:
    frame: Frame
    boundary: Polygon  # local m, on the 1 mm grid
    site: Polygon | None
    read_area: Polygon  # boundary + READ_MARGIN_M
    buildings: tuple[Building, ...]
    roads: tuple[Road, ...]
    parcels: tuple[Parcel, ...]
    terrain: Terrain | None
    sources: tuple[SourceRef, ...]  # one per layer that has data, for attribution
    missing: tuple[str, ...]  # layers the snapshot can't provide for this site
    dropped: dict[str, int] = field(default_factory=dict)  # invalid features, per layer


# --- T3: the one clip / snap / sliver implementation ------------------------------------


def _parts(geom: shapely.Geometry, cls: type) -> list:
    """Every `cls` piece of a geometry, flattening multi-parts and collections."""
    out = []
    for part in shapely.get_parts(geom):
        if isinstance(part, cls):
            out.append(part)
        elif part.geom_type.startswith("Multi") or part.geom_type == "GeometryCollection":
            out += _parts(part, cls)
    return out


def is_sliver(piece: Polygon) -> bool:
    if piece.area < MIN_PIECE_AREA_M2:
        return True
    return piece.buffer(-MIN_PIECE_WIDTH_M / 2).is_empty


def clip_polygonal(geom: shapely.Geometry, mask: Polygon) -> Polygonal | None:
    """Clip to `mask` on the 1 mm grid and drop slivers (T3). None if nothing is left."""
    clipped = shapely.intersection(geom, mask, grid_size=GRID_M)
    pieces = [p for p in _parts(clipped, Polygon) if not is_sliver(p)]
    if not pieces:
        return None
    return pieces[0] if len(pieces) == 1 else MultiPolygon(pieces)


def clip_lines(geom: shapely.Geometry, mask: Polygon) -> Lineal | None:
    """Clip lines to `mask` on the 1 mm grid and drop debris (T3). None if nothing is left."""
    clipped = shapely.intersection(geom, mask, grid_size=GRID_M)
    pieces = [p for p in _parts(clipped, LineString) if p.length >= MIN_LINE_LENGTH_M]
    if not pieces:
        return None
    return pieces[0] if len(pieces) == 1 else MultiLineString(pieces)


# --- reading ------------------------------------------------------------------------------


def _read_near(path: Path, columns: str, bbox: tuple[float, ...]) -> list[tuple]:
    """Rows whose geometry's bbox meets `bbox` (lon/lat), sorted by (id, geometry).

    Each row is (*columns, shapely geometry). Rows with no geometry are skipped. Filtering
    happens here, not in DuckDB: core DuckDB has no geometry functions, and runs must not
    need extensions (the worker has no internet).
    """
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        rows = con.execute(
            f"SELECT {columns}, geometry FROM read_parquet(?)",  # noqa: S608  our constants
            [str(path)],
        ).fetchall()
    finally:
        con.close()
    rows = [r for r in rows if r[-1] is not None]
    rows.sort(key=lambda r: (r[0] or "", r[-1]))  # T1: a total order, even for duplicate ids
    geoms = shapely.from_wkb([r[-1] for r in rows], on_invalid="ignore")
    xmin, ymin, xmax, ymax = bbox
    b = shapely.bounds(geoms)  # NaN for unreadable WKB, which then fails every comparison
    near = (b[:, 0] <= xmax) & (b[:, 2] >= xmin) & (b[:, 1] <= ymax) & (b[:, 3] >= ymin)
    return [(*r[:-1], g) for r, g, keep in zip(rows, geoms, near, strict=True) if keep]


def _valid(geom: shapely.Geometry, kinds: tuple[str, ...]) -> bool:
    """Data geometry gets M1's treatment: cheap checks first, never repaired."""
    if geom is None or geom.geom_type not in kinds:
        return False
    if shapely.get_num_coordinates(geom) > MAX_FEATURE_VERTICES:
        return False
    if not np.isfinite(shapely.get_coordinates(geom)).all():
        return False
    return bool(shapely.is_valid(geom))


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _positive(value: object, limit: float) -> float | None:
    """A finite number in (0, limit], else None: an implausible value is unknown, not data."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and 0 < value <= limit else None


_STORIES = re.compile(r"^(\d+(?:\.\d+)?)S")


def parse_stories(bldg_desc: str | None) -> float | None:
    """MOD-IV BLDG_DESC → stories: '3SB' → 3, '2.5SF' → 2.5, '3SF1UG' → 3 (above ground).

    Descriptions without a leading story count ('PARKING LOT', 'COMMON ELEMENT') and '0S…'
    give None.
    """
    if not bldg_desc:
        return None
    m = _STORIES.match(bldg_desc.strip().upper())
    return _positive(float(m.group(1)), MAX_FLOORS) if m else None


def _whole_segment(rules: list[dict] | None) -> float | None:
    """The value of a rule with no `between`, i.e. one that covers the whole segment."""
    for rule in rules or ():
        if rule.get("between") is None and rule.get("value") is not None:
            return rule["value"]
    return None


def split_by_level(line: LineString, rules: list[dict] | None) -> list[tuple[LineString, int]]:
    """Cut a segment where Overture's `level_rules` change it (bridge 1, tunnel -1).

    `between` is a [start, end] fraction of the segment's length. Spans no rule covers are
    at grade (0). Consecutive spans at the same level stay one piece.
    """
    rules = [r for r in rules or () if r.get("value") is not None]
    if not rules:
        return [(line, 0)]
    cuts = {0.0, 1.0}
    for r in rules:
        cuts.update(min(max(float(v), 0.0), 1.0) for v in r.get("between") or ())
    spans: list[list] = []
    for a, b in itertools.pairwise(sorted(cuts)):
        mid = (a + b) / 2
        level = 0
        for r in rules:
            lo, hi = r.get("between") or (0.0, 1.0)
            if lo <= mid <= hi:
                level = int(r["value"])
        if spans and spans[-1][2] == level:
            spans[-1][1] = b
        else:
            spans.append([a, b, level])
    return [(substring(line, a, b, normalized=True), level) for a, b, level in spans]


# --- layers -------------------------------------------------------------------------------

POLYGONAL = ("Polygon", "MultiPolygon")


ROOF_Z_RANGE_M = (-100.0, 1_000.0)  # NAVD88: below sea level by a little, never by more


def _roofs(path: Path | None) -> dict[str, float]:
    """LiDAR roof elevations by Overture id (spec §7). A snapshot without them gives none."""
    if path is None:
        return {}
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        rows = con.execute("SELECT id, roof_z FROM read_parquet(?)", [str(path)]).fetchall()
    finally:
        con.close()
    lo, hi = ROOF_Z_RANGE_M
    return {
        i: float(z)
        for i, z in rows
        if isinstance(i, str) and isinstance(z, float) and math.isfinite(z) and lo < z < hi
    }


def _buildings(
    path: Path, frame: Frame, boundary: Polygon, bbox, roofs: dict[str, float]
) -> tuple[list, int]:
    rows = _read_near(
        path,
        "id, height, num_floors, min_height, is_underground, subtype, name, source_datasets",
        bbox,
    )
    ok = [r for r in rows if _valid(r[-1], POLYGONAL)]
    local = frame.from_lonlat(np.array([r[-1] for r in ok], dtype=object))
    out = []
    for r, geom in zip(ok, local, strict=True):
        footprint = clip_polygonal(geom, boundary)
        if footprint is None:
            continue
        floors = _positive(r[2], MAX_FLOORS)
        out.append(
            Building(
                id=r[0],
                footprint=footprint,
                height_m=_positive(r[1], MAX_HEIGHT_M),
                num_floors=int(floors) if floors else None,
                min_height_m=_positive(r[3], MAX_HEIGHT_M),
                is_underground=bool(r[4]),
                subtype=_text(r[5]),
                name=_text(r[6]),
                source_datasets=tuple(r[7] or ()),
                roof_z=roofs.get(r[0]),
            )
        )
    return out, len(rows) - len(ok)


def _roads(path: Path, frame: Frame, area: Polygon, bbox) -> tuple[list, int]:
    rows = _read_near(path, "id, subtype, class, name, width_rules, level_rules", bbox)
    ok = [r for r in rows if _valid(r[-1], ("LineString",))]
    local = frame.from_lonlat(np.array([r[-1] for r in ok], dtype=object))
    out = []
    for r, geom in zip(ok, local, strict=True):
        width = _positive(_whole_segment(r[4]), 200.0)
        for part, (piece, level) in enumerate(split_by_level(geom, r[5])):
            centerline = clip_lines(piece, area)
            if centerline is None:
                continue
            out.append(
                Road(
                    id=r[0],
                    part=part,
                    centerline=centerline,
                    subtype=_text(r[1]),
                    road_class=_text(r[2]),
                    name=_text(r[3]),
                    width_m=width,
                    level=level,
                )
            )
    return out, len(rows) - len(ok)


def _parcels(path: Path, frame: Frame, boundary: Polygon, bbox) -> tuple[list, int]:
    rows = _read_near(
        path,
        "PAMS_PIN, PCLBLOCK, PCLLOT, PROP_CLASS, PROP_USE, PROP_LOC, FAC_NAME, BLDG_CLASS, "
        "BLDG_DESC, YR_CONSTR, DWELL, PCL_MUN, PCLQCODE",
        bbox,
    )
    ok = [r for r in rows if _valid(r[-1], POLYGONAL)]
    local = frame.from_lonlat(np.array([r[-1] for r in ok], dtype=object))
    lots: dict[tuple, list[tuple[bool, Parcel]]] = {}
    for r, geom in zip(ok, local, strict=True):
        outline = clip_polygonal(geom, boundary)
        if outline is None:
            continue
        year = r[9] if isinstance(r[9], int) and r[9] > 0 else None
        dwell = r[10] if isinstance(r[10], int) and r[10] >= 0 else None
        town, block, lot, unit = _text(r[11]), _text(r[1]), _text(r[2]), _text(r[12])
        # One tax lot is one parcel: a condominium's units are rows of their lot (spec §7).
        key = (town, block, lot) if town and block and lot else (_text(r[0]) or "",)
        lots.setdefault(key, []).append(
            (
                unit is not None,
                Parcel(
                    id=_text(r[0]) or "",
                    outline=outline,
                    block=block,
                    lot=lot,
                    prop_class=_text(r[3]),
                    prop_use=_text(r[4]),
                    address=_text(r[5]),
                    facility=_text(r[6]),
                    bldg_class=_text(r[7]),
                    bldg_desc=_text(r[8]),
                    stories=parse_stories(_text(r[8])),
                    year_built=year,
                    dwellings=dwell,
                ),
            )
        )
    return [_one_lot(group) for group in lots.values()], len(rows) - len(ok)


_FROM_FIRST = (
    "prop_class",
    "prop_use",
    "address",
    "facility",
    "bldg_class",
    "bldg_desc",
    "stories",
    "year_built",
)


def _one_lot(group: list[tuple[bool, Parcel]]) -> Parcel:
    """A tax lot's rows, (is a unit, parcel), as one parcel (spec §7): outlines unioned,
    each field from the lot's own row first, then its units in PAMS_PIN order; dwellings
    summed."""
    if len(group) == 1:
        return group[0][1]
    ordered = [p for _, p in sorted(group, key=lambda row: (row[0], row[1].id))]
    picked = {
        name: next((v for p in ordered if (v := getattr(p, name)) is not None), None)
        for name in _FROM_FIRST
    }
    dwellings = [p.dwellings for p in ordered if p.dwellings is not None]
    return replace(
        ordered[0],
        outline=shapely.union_all([p.outline for p in ordered], grid_size=GRID_M),
        dwellings=sum(dwellings) if dwellings else None,
        **picked,
    )


def _terrain(path: Path, frame: Frame, area: Polygon) -> Terrain | None:
    """The DEM window covering `area`, snapped outward to whole pixels. No resampling."""
    with rasterio.open(path) as ds:
        crs = ds.crs.to_string()
        if SAME_GRID.get(crs, crs) != frame.crs:
            raise LayerError("dem_crs", f"DEM is {crs}, the site's frame is {frame.crs}")
        t = ds.transform
        if t.b or t.d or t.e >= 0:
            raise LayerError("dem_crs", "DEM is not a north-up grid")
        e, n = frame.origin
        xmin, ymin, xmax, ymax = area.bounds
        c0, r0 = ~t @ (xmin + e, ymax + n)
        c1, r1 = ~t @ (xmax + e, ymin + n)
        c0, r0, c1, r1 = math.floor(c0), math.floor(r0), math.ceil(c1), math.ceil(r1)
        if c0 < 0 or r0 < 0 or c1 > ds.width or r1 > ds.height:
            return None
        window = Window(c0, r0, c1 - c0, r1 - r0)
        z = ds.read(1, window=window, masked=True).filled(np.nan).astype(np.float32)
        if np.isnan(z).any():
            return None
        return Terrain(z=z, transform=Affine.translation(-e, -n) @ ds.window_transform(window))


def read(snapshot: Snapshot, site: Site) -> LayerSet:
    """Every layer M4 needs for `site`, in the site's local frame (spec §8 steps 2-4)."""
    frame = Frame.at(*site.centroid)
    boundary = shapely.set_precision(frame.from_lonlat(site.boundary), GRID_M)
    lot = shapely.set_precision(frame.from_lonlat(site.site), GRID_M) if site.site else None
    if not isinstance(boundary, Polygon) or (lot is not None and not isinstance(lot, Polygon)):
        raise LayerError("boundary_collapsed", "the outline collapsed on the 1 mm grid")
    area = boundary.buffer(READ_MARGIN_M)

    bbox = frame.to_lonlat(area).bounds
    sx0, sy0, sx1, sy1 = snapshot.bbox
    if not (sx0 <= bbox[0] and sy0 <= bbox[1] and bbox[2] <= sx1 and bbox[3] <= sy1):
        raise LayerError("out_of_snapshot", f"{snapshot.label} doesn't cover this site")

    layers: dict[str, list] = {}
    dropped: dict[str, int] = {}
    roofs = _roofs(snapshot.file("lidar"))  # optional: without it, heights use the rest of §7
    readers = {
        "buildings": lambda p: _buildings(p, frame, boundary, bbox, roofs),
        "roads": lambda p: _roads(p, frame, area, bbox),
        "parcels": lambda p: _parcels(p, frame, boundary, bbox),
    }
    missing = []
    for name, reader in readers.items():
        path = snapshot.file(name)
        if path is None:
            missing.append(name)
            layers[name] = []
            continue
        layers[name], dropped[name] = reader(path)

    dem = snapshot.file("dem")
    terrain = _terrain(dem, frame, area) if dem else None
    if terrain is None:
        missing.append("dem")

    present = [n for n in ("buildings", "roads", "parcels", "dem") if n not in missing]
    if any(b.roof_z is not None for b in layers["buildings"]):
        present.append("lidar")  # credited only when a building here uses it (P1)
    return LayerSet(
        frame=frame,
        boundary=boundary,
        site=lot,
        read_area=area,
        buildings=tuple(layers["buildings"]),
        roads=tuple(layers["roads"]),
        parcels=tuple(layers["parcels"]),
        terrain=terrain,
        sources=tuple(s for n in present if (s := snapshot.source(n)) is not None),
        missing=tuple(sorted(missing)),
        dropped=dropped,
    )
