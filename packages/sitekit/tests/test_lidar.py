"""LiDAR roof elevations (spec §7, §12 Build, §16-60), on synthetic point tiles. No network."""

from pathlib import Path

import duckdb
import laspy
import numpy as np
import pytest
import shapely
from pyproj import CRS
from shapely.geometry import box

from sitekit.crs import NEWARK_UTM, WGS84, reproject, transformer
from sitekit.sources import http, usgs_lidar
from sitekit.sources.usgs_lidar import MIN_POINTS, LidarError

E, N = 570_000.0, 4_510_000.0  # a UTM 18N corner near Newark
NAD83_NAVD88 = CRS("EPSG:26918+5703")
TILE = "USGS_LPC_NJ_NE6County_B23_J6D11.laz"


def write_tile(path: Path, x, y, z, classes, withheld=None, crs=NAD83_NAVD88) -> Path:
    header = laspy.LasHeader(point_format=6, version="1.4")
    header.scales = np.array([0.01, 0.01, 0.01])
    header.offsets = np.array([E, N, 0.0])
    if crs is not None:
        header.add_crs(crs)
    las = laspy.LasData(header)
    las.x, las.y, las.z = np.asarray(x), np.asarray(y), np.asarray(z)
    las.classification = np.asarray(classes, dtype=np.uint8)
    if withheld is not None:
        las.withheld = np.asarray(withheld, dtype=np.uint8)
    las.write(path)
    return path


def grid(x0, y0, x1, y1, step=0.5):
    xs, ys = np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step))
    return xs.ravel(), ys.ravel()


# --- the rule ---------------------------------------------------------------------------


def test_too_few_points_is_no_roof() -> None:
    assert usgs_lidar.roof_z(np.full(MIN_POINTS - 1, 30.0)) is None
    assert usgs_lidar.roof_z(np.full(MIN_POINTS, 30.0)) == 30.0


def test_a_chimney_doesnt_raise_the_roof() -> None:
    roof = np.r_[np.full(95, 30.0), np.full(5, 36.0)]  # 5% of points on a chimney
    assert usgs_lidar.roof_z(roof) == 30.0


def test_point_order_never_changes_the_roof() -> None:
    z = np.random.default_rng(7).uniform(20, 40, 500)
    assert usgs_lidar.roof_z(z) == usgs_lidar.roof_z(z[::-1]) == usgs_lidar.roof_z(np.sort(z))


def test_ground_noise_water_bridges_and_withheld_points_are_never_roof() -> None:
    classes = np.array([1, 2, 6, 7, 9, 17, 18, 5, 1])
    withheld = np.array([0, 0, 0, 0, 0, 0, 0, 0, 1])
    assert usgs_lidar.keep(classes, withheld).tolist() == [
        True, False, True, False, False, False, False, True, False,
    ]  # fmt: skip


def test_the_footprint_shrinks_and_a_small_shed_vanishes() -> None:
    assert usgs_lidar.inner(box(0, 0, 10, 10)).equals(box(1, 1, 9, 9))
    assert usgs_lidar.inner(box(0, 0, 1.5, 6)) is None


@pytest.mark.parametrize("crs", ["EPSG:26918+5703", "EPSG:6347+5703"])
def test_the_dems_frame_is_accepted(crs: str) -> None:
    usgs_lidar.check_crs(CRS(crs))


@pytest.mark.parametrize(
    ("crs", "says"),
    [
        (None, "no CRS"),
        ("EPSG:26918", "unstated"),  # no vertical datum
        ("EPSG:32618+5703", "not NAD83"),
        ("EPSG:26918+6360", "ftUS|foot"),  # NAVD88 in US survey feet
        ("EPSG:3424+5703", "not NAD83 / UTM"),  # NJ State Plane, feet
    ],
)
def test_any_other_frame_stops_the_build(crs, says: str) -> None:
    with pytest.raises(LidarError, match=says):
        usgs_lidar.check_crs(CRS(crs) if crs else None)


# --- tiles ------------------------------------------------------------------------------


def tnm(*items) -> dict:
    return {"total": len(items), "items": list(items)}


def item(project: str, name: str, size: int = 10) -> dict:
    url = f"https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/{project}/x/LAZ/{name}"
    return {"downloadURL": url, "downloadLazURL": url, "sizeInBytes": size}


def test_only_the_pinned_projects_tiles_are_listed(monkeypatch) -> None:
    listed = tnm(
        item("NJ_NE6County_B23", "USGS_LPC_NJ_NE6County_B23_K6C1.laz", 5),
        item("NJ_New_Jersey_SANDY_LiDAR_15", "USGS_LPC_NJ_New_Jersey_SANDY_LiDAR_15_18TWL.laz"),
        item("NJ_NE6County_B23", TILE, 7),
    )
    monkeypatch.setattr(http, "get_json", lambda url, params=None: listed)
    assert usgs_lidar.tiles_for_bbox((0, 0, 1, 1)) == [
        {"name": TILE, "bytes": 7},
        {"name": "USGS_LPC_NJ_NE6County_B23_K6C1.laz", "bytes": 5},
    ]


def test_a_tile_name_that_isnt_a_plain_name_is_refused(monkeypatch) -> None:
    listed = tnm(item("NJ_NE6County_B23", "..%2FUSGS_LPC_NJ_NE6County_B23_J6D11.laz"))
    monkeypatch.setattr(http, "get_json", lambda url, params=None: listed)
    with pytest.raises(LidarError, match="unexpected tile name"):
        usgs_lidar.tiles_for_bbox((0, 0, 1, 1))


def test_a_truncated_listing_is_refused(monkeypatch) -> None:
    listed = {"total": 2, "items": [item("NJ_NE6County_B23", TILE)]}
    monkeypatch.setattr(http, "get_json", lambda url, params=None: listed)
    with pytest.raises(http.FetchError, match="listed 2"):
        usgs_lidar.tiles_for_bbox((0, 0, 1, 1))


def test_every_tile_must_be_there_at_its_full_size(tmp_path: Path) -> None:
    (tmp_path / TILE).write_bytes(b"x" * 9)  # a download that stopped early
    tiles = [
        {"name": TILE, "bytes": 10},
        {"name": "USGS_LPC_NJ_NE6County_B23_K6C1.laz", "bytes": 3},
    ]
    with pytest.raises(LidarError, match="2 of 2 tiles") as error:
        usgs_lidar.local_tiles(tmp_path, tiles)
    assert "is 9 bytes, TNM says 10" in str(error.value)
    assert "K6C1.laz is missing" in str(error.value)
    (tmp_path / TILE).write_bytes(b"x" * 10)
    assert usgs_lidar.local_tiles(tmp_path, tiles[:1]) == [tmp_path / TILE]


# --- buildings from a tile --------------------------------------------------------------


def scene(path: Path) -> Path:
    """One 20 x 10 m building with a flat roof at 30 m and a tree over its edge, on ground
    at 10 m; a 1.5 m shed; a footprint with no points at all (built after the flight)."""
    rx, ry = grid(E + 0.25, N + 0.25, E + 20, N + 10)  # the roof, edge to edge
    tx, ty = grid(E - 2, N + 4, E + 0.75, N + 6)  # a tree over the west wall
    gx, gy = grid(E - 5, N - 5, E + 25, N + 15, step=2.0)  # ground, everywhere
    nx, ny = np.array([E + 10.0]), np.array([N + 5.0])  # one bird, classed as noise
    x = np.r_[rx, tx, gx, nx]
    y = np.r_[ry, ty, gy, ny]
    z = np.r_[np.full(rx.size, 30.0), np.full(tx.size, 38.0), np.full(gx.size, 10.0), [90.0]]
    classes = np.r_[np.full(rx.size, 1), np.full(tx.size, 5), np.full(gx.size, 2), [7]]
    return write_tile(path, x, y, z, classes)


def utm(x0, y0, x1, y1):
    return box(E + x0, N + y0, E + x1, N + y1)


def test_a_roof_from_its_points_without_walls_trees_ground_or_noise(tmp_path: Path) -> None:
    tile = scene(tmp_path / TILE)
    ids = ["building", "shed", "new"]
    shapes = [usgs_lidar.inner(utm(0, 0, 20, 10)), utm(30, 0, 31.5, 2), utm(40, 40, 50, 50)]
    roofs = usgs_lidar.roof_elevations(ids, shapes, [tile])
    assert roofs.keys() == {"building"}  # the shed and the new building have no roof points
    z, points = roofs["building"]
    assert z == 30.0
    assert points == 18 * 8 * 4  # the shrunk 18 x 8 m roof at 0.5 m spacing


def test_a_tile_in_another_frame_stops_the_build(tmp_path: Path) -> None:
    tile = write_tile(tmp_path / TILE, [E], [N], [1.0], [1], crs=CRS("EPSG:26918"))
    with pytest.raises(LidarError, match="heights"):
        usgs_lidar.roof_elevations(["b"], [utm(0, 0, 5, 5)], [tile])


def test_extract_writes_one_row_per_roof_sorted_by_id(tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / "tiles"
    folder.mkdir()
    tile = scene(folder / TILE)
    to_lonlat = transformer(NEWARK_UTM, WGS84)
    footprints = {
        "b2": utm(0, 0, 20, 10),  # the building
        "b1": utm(40, 40, 50, 50),  # no points
        "b0": utm(30, 0, 31.5, 2),  # too small once shrunk
    }
    con = duckdb.connect()
    con.execute("CREATE TABLE b (id VARCHAR, geometry BLOB)")
    con.executemany(
        "INSERT INTO b VALUES (?, ?)",
        [(i, shapely.to_wkb(reproject(g, to_lonlat))) for i, g in footprints.items()],
    )
    con.execute(f"COPY b TO '{tmp_path / 'buildings.parquet'}' (FORMAT parquet)")
    monkeypatch.setattr(
        usgs_lidar,
        "tiles_for_bbox",
        lambda bbox: [{"name": TILE, "bytes": tile.stat().st_size}],
    )
    info = usgs_lidar.extract(
        (0, 0, 1, 1), tmp_path / "buildings.parquet", folder, tmp_path / "lidar.parquet"
    )
    rows = con.execute(
        "SELECT * FROM read_parquet(?)", [str(tmp_path / "lidar.parquet")]
    ).fetchall()
    assert [(i, z) for i, z, _ in rows] == [("b2", pytest.approx(30.0, abs=0.01))]
    assert info["rows"] == 1 and info["buildings_tried"] == 2
    assert set(info["tiles"]) == {TILE} and len(info["tiles"][TILE]) == 64
