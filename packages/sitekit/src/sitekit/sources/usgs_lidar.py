"""USGS 3DEP lidar point cloud → one roof elevation per building (spec §7, M2).

Runs when a snapshot is built, never in a run: the point cloud is gigabytes, and runs stay
offline and repeatable (T1). Output is `lidar.parquet`, one row per Overture building with
enough roof points: `id`, `roof_z` (NAVD88 m), `points`.

The tiles come from a local folder, not the network: USGS serves this project's LAZ files
only from a host that refuses scripted requests (§16-59), so they are downloaded in a
browser. The TNM API (allowlisted) says which tiles the region needs and how big each is;
every one must be in the folder at that size, and each file's sha256 goes in the manifest.
"""

import re
from collections import defaultdict
from pathlib import Path

import duckdb
import laspy
import numpy as np
import shapely
from pyproj import CRS
from shapely.geometry import Polygon

from sitekit.crs import NEWARK_UTM, WGS84, reproject, transformer
from sitekit.sources import http
from sitekit.sources.overture import Bbox
from sitekit.sources.registry import USGS_3DEP_PROJECT, USGS_TNM_API

# --- the roof rule (spec §7; numbers are defaults, §16-60) ----------------------------------

SHRINK_M = 1.0  # walls, eaves and street trees fall outside the shrunk footprint
MIN_POINTS = 20  # fewer roof points than this and the building gets no LiDAR roof
PERCENTILE = 90  # near the top of the roof, not a chimney or an antenna
# ASPRS classes that are never a roof: ground, low noise, water, bridge deck, high noise.
NOT_ROOF = (2, 7, 9, 17, 18)

CHUNK_POINTS = 2_000_000  # points decoded at a time, so a 300 MB tile never sits in memory
TILE_NAME = re.compile(rf"^USGS_LPC_{USGS_3DEP_PROJECT}_[A-Z0-9]+\.laz$")


class LidarError(RuntimeError):
    pass


def inner(footprint: Polygon) -> Polygon | None:
    """The footprint shrunk SHRINK_M inward, or None if nothing is left (a small shed)."""
    shrunk = footprint.buffer(-SHRINK_M, join_style="mitre")
    return shrunk if not shrunk.is_empty else None


def keep(classification: np.ndarray, withheld: np.ndarray) -> np.ndarray:
    """Which points may be roof points: not withheld, and in no class in NOT_ROOF."""
    return ~np.isin(classification, NOT_ROOF) & ~withheld.astype(bool)


def roof_z(z: np.ndarray) -> float | None:
    """A building's roof elevation from its roof points' elevations, or None if too few.

    The percentile sorts, so the order points arrive in never changes the result (T1).
    """
    if len(z) < MIN_POINTS:
        return None
    return round(float(np.percentile(z.astype(np.float64), PERCENTILE)), 2)


# --- tiles ----------------------------------------------------------------------------------


def tiles_for_bbox(bbox: Bbox) -> list[dict]:
    """The pinned project's tiles that intersect `bbox`: name and size, sorted by name."""
    found = http.get_json(
        USGS_TNM_API,
        {
            "datasets": "Lidar Point Cloud (LPC)",
            "bbox": ",".join(str(v) for v in bbox),
            "prodFormats": "LAZ",
            "max": "1000",
        },
    )
    items = found.get("items", [])
    if found.get("total", 0) > len(items):
        raise http.FetchError(f"TNM listed {found['total']} tiles but returned {len(items)}")
    tiles = []
    for item in items:
        url = item.get("downloadLazURL") or item["downloadURL"]
        if f"/Projects/{USGS_3DEP_PROJECT}/" not in url:
            continue  # an older survey of the same place
        name = url.rsplit("/", 1)[1]
        if not TILE_NAME.match(name):
            raise LidarError(f"unexpected tile name from TNM: {name!r}")
        tiles.append({"name": name, "bytes": int(item["sizeInBytes"])})
    if not tiles:
        raise http.FetchError(f"no {USGS_3DEP_PROJECT} point cloud tiles intersect {bbox}")
    return sorted(tiles, key=lambda t: t["name"])


def local_tiles(folder: Path, tiles: list[dict]) -> list[Path]:
    """Each listed tile's file in `folder`. Raises if any is missing or not its full size."""
    problems = []
    for t in tiles:
        path = folder / t["name"]
        if not path.is_file():
            problems.append(f"{t['name']} is missing")
        elif path.stat().st_size != t["bytes"]:
            problems.append(f"{t['name']} is {path.stat().st_size} bytes, TNM says {t['bytes']}")
    if problems:
        raise LidarError(f"{len(problems)} of {len(tiles)} tiles: " + "; ".join(problems))
    return [folder / t["name"] for t in tiles]


def check_crs(crs: CRS | None) -> None:
    """The DEM's frame (§7): NAD83 / UTM 18N, NAVD88 heights in meters. Raises otherwise."""
    if crs is None:
        raise LidarError("tile has no CRS")
    parts = crs.sub_crs_list or [crs]
    horizontal, vertical = parts[0], parts[1] if len(parts) > 1 else None
    if not ("NAD83" in horizontal.name and "UTM zone 18N" in horizontal.name):
        raise LidarError(f"tile is in {horizontal.name}, not NAD83 / UTM zone 18N")
    if horizontal.axis_info[0].unit_name not in ("metre", "meter"):
        raise LidarError(f"tile's x and y are in {horizontal.axis_info[0].unit_name}")
    if vertical is None or "NAVD88" not in vertical.name:
        raise LidarError(f"tile's heights are {vertical.name if vertical else 'unstated'}")
    if vertical.axis_info[0].unit_name not in ("metre", "meter"):
        raise LidarError(f"tile's heights are in {vertical.axis_info[0].unit_name}")


# --- buildings ------------------------------------------------------------------------------


def _footprints(buildings: Path) -> tuple[list[str], list[Polygon]]:
    """Overture footprints in UTM meters, shrunk; buildings with nothing left are skipped."""
    con = duckdb.connect()
    try:
        con.execute("SET enable_progress_bar = false")
        rows = con.execute(
            "SELECT id, geometry FROM read_parquet(?) WHERE geometry IS NOT NULL ORDER BY id",
            [str(buildings)],
        ).fetchall()
    finally:
        con.close()
    to_utm = transformer(WGS84, NEWARK_UTM)
    ids, shapes = [], []
    for building_id, wkb in rows:
        geom = shapely.from_wkb(wkb, on_invalid="ignore")
        if geom is None or geom.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        if not geom.is_valid:
            continue  # never repaired (M3 drops it too)
        shrunk = inner(reproject(geom, to_utm))
        if shrunk is not None:
            ids.append(building_id)
            shapes.append(shrunk)
    return ids, shapes


def roof_elevations(ids: list[str], shapes: list[Polygon], tiles: list[Path]) -> dict:
    """{id: (roof_z, points)} for the buildings with enough roof points in `tiles`."""
    tree = shapely.STRtree(shapes)
    found: dict[int, list[np.ndarray]] = defaultdict(list)
    for path in tiles:
        with laspy.open(path) as reader:
            check_crs(reader.header.parse_crs())
            for chunk in reader.chunk_iterator(CHUNK_POINTS):
                ok = keep(np.asarray(chunk.classification), np.asarray(chunk.withheld))
                x, y = np.asarray(chunk.x)[ok], np.asarray(chunk.y)[ok]
                z = np.asarray(chunk.z, dtype=np.float32)[ok]
                point, building = tree.query(shapely.points(x, y), predicate="within")
                if not len(building):
                    continue
                order = np.argsort(building, kind="stable")
                building, point = building[order], point[order]
                starts = np.flatnonzero(np.diff(building, prepend=-1))
                for i, part in zip(building[starts], np.split(point, starts[1:]), strict=True):
                    found[int(i)].append(z[part])
    out = {}
    for i, parts in found.items():
        z = np.concatenate(parts)
        if (roof := roof_z(z)) is not None:
            out[ids[i]] = (roof, len(z))
    return out


def extract(bbox: Bbox, buildings: Path, folder: Path, out: Path) -> dict:
    """Write `lidar.parquet` for the buildings in `buildings` from the tiles in `folder`."""
    from sitekit.sources.snapshot import sha256  # snapshot imports this module

    tiles = tiles_for_bbox(bbox)
    paths = local_tiles(folder, tiles)
    ids, shapes = _footprints(buildings)
    roofs = roof_elevations(ids, shapes, paths)

    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE roofs (id VARCHAR, roof_z DOUBLE, points INTEGER)")
        if roofs:
            con.executemany(
                "INSERT INTO roofs VALUES (?, ?, ?)",
                [(i, z, n) for i, (z, n) in sorted(roofs.items())],
            )
        con.execute(
            f"COPY (SELECT * FROM roofs ORDER BY id) TO '{out}' (FORMAT parquet, COMPRESSION zstd)"  # noqa: S608  our own path
        )
    finally:
        con.close()
    return {
        "rows": len(roofs),
        "buildings_tried": len(ids),
        "tiles": {p.name: sha256(p) for p in paths},
        "project": USGS_3DEP_PROJECT,
    }
