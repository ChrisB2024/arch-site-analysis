"""M3 tests (spec §8 steps 2-4, §9 M3): T2 frame, T3 clipping, T1 order, missing layers."""

import json
import shutil
from pathlib import Path

import duckdb
import numpy as np
import pytest
import rasterio
import shapely
from shapely.geometry import LineString, Polygon, box

from sitekit import layers
from sitekit.geometry import validate
from sitekit.layers import LayerError, clip_lines, clip_polygonal, parse_stories, split_by_level
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden" / "washington-park"


def golden_site():
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    return snap, validate(feature["geometry"], coverage=snap.coverage())


@pytest.fixture(scope="module")
def golden() -> layers.LayerSet:
    return layers.read(*golden_site())


def on_grid(geom) -> bool:
    mm = shapely.get_coordinates(geom) * 1000
    return bool(np.allclose(mm, np.round(mm), atol=1e-6))


# --- T2: the local frame ------------------------------------------------------------------


def test_frame_is_utm_18n_centered_on_the_site(golden: layers.LayerSet) -> None:
    assert golden.frame.crs == "EPSG:32618"
    c = golden.boundary.centroid
    assert abs(c.x) < 1 and abs(c.y) < 1  # origin = centroid rounded to a whole meter


# --- T3: clipped, on the grid, no slivers -------------------------------------------------


def test_buildings_and_parcels_are_clipped_to_the_boundary(golden: layers.LayerSet) -> None:
    inside = golden.boundary.buffer(0.001)  # tolerance: snapping moves points ≤ 0.7 mm
    for geom in [b.footprint for b in golden.buildings] + [p.outline for p in golden.parcels]:
        assert geom.is_valid
        assert inside.covers(geom)
        assert on_grid(geom)


def test_no_slivers_survive(golden: layers.LayerSet) -> None:
    for b in golden.buildings:
        for piece in getattr(b.footprint, "geoms", [b.footprint]):
            assert not layers.is_sliver(piece)


def test_roads_cover_the_read_area_not_just_the_boundary(golden: layers.LayerSet) -> None:
    area = golden.read_area.buffer(0.001)
    assert all(area.covers(r.centerline) and on_grid(r.centerline) for r in golden.roads)
    # Context past the edge is kept on purpose: M4 needs it to build road edges.
    assert any(not golden.boundary.covers(r.centerline) for r in golden.roads)


def test_sliver_from_clipping_is_dropped() -> None:
    mask = box(0, 0, 100, 100)
    assert clip_polygonal(box(99.95, 10, 120, 50), mask) is None  # 5 cm wide inside
    assert clip_polygonal(box(99.4, 99.4, 120, 120), mask) is None  # 0.36 m² inside
    kept = clip_polygonal(box(90.0001234, 10, 120, 50), mask)
    assert kept is not None and on_grid(kept)


def test_only_the_slivers_of_a_split_feature_are_dropped() -> None:
    # A U-shaped mask. A bar across the gap splits into a 4 cm strip and a 30 m block.
    mask = Polygon(
        [(0, 0), (100, 0), (100, 100), (60, 100), (60, 40), (40, 40), (40, 100), (0, 100)]
    )
    clipped = clip_polygonal(box(39.96, 50, 90, 60), mask)
    assert isinstance(clipped, Polygon)
    assert clipped.bounds[0] == pytest.approx(60)


def test_short_line_debris_is_dropped() -> None:
    mask = box(0, 0, 100, 100)
    assert clip_lines(LineString([(99.95, 50), (120, 50)]), mask) is None  # 5 cm inside
    assert clip_lines(LineString([(50, 50), (120, 50)]), mask).length == pytest.approx(50)


# --- T1: stable order, same output ---------------------------------------------------------


def test_layers_are_sorted_by_stable_id(golden: layers.LayerSet) -> None:
    assert [b.id for b in golden.buildings] == sorted(b.id for b in golden.buildings)
    assert [(r.id, r.part) for r in golden.roads] == sorted((r.id, r.part) for r in golden.roads)
    assert [p.id for p in golden.parcels] == sorted(p.id for p in golden.parcels)


def test_same_input_same_layers(golden: layers.LayerSet) -> None:
    assert layers.read(*golden_site()) == golden


# --- terrain ------------------------------------------------------------------------------


def test_terrain_covers_the_read_area_at_true_elevation(golden: layers.LayerSet) -> None:
    t = golden.terrain
    assert t is not None and t.resolution_m == 1.0
    rows, cols = t.z.shape
    x0, y1 = t.transform @ (0, 0)
    x1, y0 = t.transform @ (cols, rows)
    xmin, ymin, xmax, ymax = golden.read_area.bounds
    assert x0 <= xmin and y0 <= ymin and x1 >= xmax and y1 >= ymax
    assert 0 < np.nanmin(t.z) and np.nanmax(t.z) < 60  # Newark: NAVD88 meters, not shifted


def test_terrain_is_the_dem_unresampled(golden: layers.LayerSet) -> None:
    t, (e, n) = golden.terrain, golden.frame.origin
    row, col = 321, 456
    x, y = t.transform @ (col + 0.5, row + 0.5)  # pixel center, local
    with rasterio.open(GOLDEN / "snapshot" / "dem.tif") as dem:
        (value,) = next(dem.sample([(x + e, y + n)]))
    assert t.z[row, col] == value


def test_terrain_that_does_not_cover_the_area_is_missing(golden: layers.LayerSet) -> None:
    too_big = golden.read_area.buffer(2000)
    assert layers._terrain(GOLDEN / "snapshot" / "dem.tif", golden.frame, too_big) is None


# --- missing layers and coverage ----------------------------------------------------------


def without(tmp_path: Path, layer: str) -> Path:
    """A copy of the golden snapshot whose manifest no longer lists `layer`."""
    copy = tmp_path / "snapshot"
    shutil.copytree(GOLDEN / "snapshot", copy)
    manifest = json.loads((copy / "manifest.json").read_text())
    del manifest["layers"][layer]
    (copy / "manifest.json").write_text(json.dumps(manifest))
    return copy


@pytest.mark.parametrize("layer", ["parcels", "dem"])
def test_a_layer_the_snapshot_lacks_is_reported_missing(tmp_path: Path, layer: str) -> None:
    _, site = golden_site()
    ls = layers.read(Snapshot.open(without(tmp_path, layer)), site)
    assert ls.missing == (layer,)
    assert all(
        s.id != {"parcels": "nj-modiv-parcels", "dem": "usgs-3dep-1m"}[layer] for s in ls.sources
    )


def test_every_layer_with_data_is_credited(golden: layers.LayerSet) -> None:
    assert golden.missing == ()
    assert [s.id for s in golden.sources] == [
        "overture-buildings",
        "overture-transportation",
        "nj-modiv-parcels",
        "usgs-3dep-1m",
    ]
    assert all(s.attribution and s.license and s.version for s in golden.sources)


def with_lidar(tmp_path: Path, roofs: list[tuple[str, float]]) -> Path:
    """A copy of the golden snapshot with a `lidar` layer holding `roofs` (spec §7)."""
    from dataclasses import asdict

    from sitekit.sources.registry import SOURCES
    from sitekit.sources.snapshot import sha256

    copy = tmp_path / "snapshot"
    shutil.copytree(GOLDEN / "snapshot", copy)
    con = duckdb.connect()
    con.execute("CREATE TABLE roofs (id VARCHAR, roof_z DOUBLE, points INTEGER)")
    con.executemany("INSERT INTO roofs VALUES (?, ?, 100)", roofs)
    con.execute(f"COPY roofs TO '{copy / 'lidar.parquet'}' (FORMAT parquet)")
    manifest = json.loads((copy / "manifest.json").read_text())
    manifest["layers"]["lidar"] = {
        "file": "lidar.parquet",
        "sha256": sha256(copy / "lidar.parquet"),
        "bytes": (copy / "lidar.parquet").stat().st_size,
        "source": "usgs-3dep-lpc",
    }
    manifest["sources"]["usgs-3dep-lpc"] = asdict(SOURCES["usgs-3dep-lpc"])
    (copy / "manifest.json").write_text(json.dumps(manifest))
    return copy


def test_lidar_roofs_reach_their_buildings_and_are_credited(
    tmp_path: Path, golden: layers.LayerSet
) -> None:
    a, b, c = (x.id for x in golden.buildings[:3])
    _, site = golden_site()
    snap = Snapshot.open(with_lidar(tmp_path, [(a, 31.5), (b, float("nan")), (c, 5_000.0)]))
    ls = layers.read(snap, site)
    roofs = {x.id: x.roof_z for x in ls.buildings}
    assert roofs[a] == 31.5
    assert roofs[b] is None and roofs[c] is None  # unreadable or implausible: unknown
    assert sum(z is not None for z in roofs.values()) == 1
    assert ls.sources[-1].id == "usgs-3dep-lpc"
    assert ls.missing == ()


def test_a_snapshot_without_lidar_has_no_roofs_and_misses_nothing(
    golden: layers.LayerSet,
) -> None:
    assert all(x.roof_z is None for x in golden.buildings)
    assert "lidar" not in golden.missing


def test_site_outside_the_snapshot_is_refused() -> None:
    snap, _ = golden_site()
    jersey_city = box(-74.045, 40.715, -74.040, 40.719)  # in Hudson County, not in this snapshot
    site = validate(
        {"type": "Polygon", "coordinates": [[list(c) for c in jersey_city.exterior.coords]]},
        coverage=snap.coverage(),
    )
    with pytest.raises(LayerError) as info:
        layers.read(snap, site)
    assert info.value.code == "out_of_snapshot"


# --- data validated like user input -------------------------------------------------------


def test_bad_features_are_dropped_and_counted(tmp_path: Path, golden: layers.LayerSet) -> None:
    lon, lat = golden.frame.origin_lonlat
    d = 0.0005
    square = Polygon(
        [(lon - d, lat - d), (lon + d, lat - d), (lon + d, lat + d), (lon - d, lat + d)]
    )
    bowtie = Polygon(
        [(lon - d, lat - d), (lon + d, lat + d), (lon + d, lat - d), (lon - d, lat + d)]
    )
    rows = [
        ("a-good", square.wkb),
        ("b-bowtie", bowtie.wkb),
        ("c-point", square.centroid.wkb),
        ("d-garbage", b"\x01\x02\x03"),
    ]
    path = tmp_path / "buildings.parquet"
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE b (id VARCHAR, height DOUBLE, num_floors INTEGER, min_height DOUBLE, "
        "is_underground BOOLEAN, subtype VARCHAR, name VARCHAR, source_datasets VARCHAR[], "
        "geometry BLOB)"
    )
    con.executemany("INSERT INTO b VALUES (?, 1e9, -3, NULL, false, ' ', NULL, NULL, ?)", rows)
    con.execute(f"COPY b TO '{path}' (FORMAT parquet)")
    bbox = golden.frame.to_lonlat(golden.read_area).bounds
    kept, dropped = layers._buildings(path, golden.frame, golden.boundary, bbox, {})
    assert [b.id for b in kept] == ["a-good"]
    assert dropped == 2  # bowtie and point; unreadable bytes never get near the site
    assert kept[0].height_m is None and kept[0].num_floors is None  # implausible → unknown
    assert kept[0].subtype is None


def test_condo_units_merge_into_their_lot(tmp_path: Path, golden: layers.LayerSet) -> None:
    """Spec §7: a condominium's units are rows of their lot; the export draws one lot."""
    lon, lat = golden.frame.origin_lonlat
    d = 0.0001  # about 8 m east-west, 11 m north-south

    def square(x: float, y: float, size: float = 1.0) -> bytes:
        return box(lon + x * d, lat + y * d, lon + (x + size) * d, lat + (y + size) * d).wkb

    # PAMS_PIN, town, block, lot, unit qualifier, class, BLDG_DESC, year, dwellings, outline
    rows = [
        ("0714_10_1", "0714", "10", "1", " ", "4A", None, None, 0, square(0, 0, 3)),
        ("0714_10_1_C0001", "0714", "10", "1", "C0001", "2", "5SF", 2009, 1, square(1, 1)),
        ("0714_10_1_C0002", "0714", "10", "1", "C0002", "2", None, 2010, 1, square(2.5, 0)),
        ("0714_10_2", "0714", "10", "2", " ", "2", None, 1925, 1, square(5, 0)),
        ("0714_11_5_C0001", "0714", "11", "5", "C0001", "2", None, None, 1, square(0, 5)),
        ("0714_11_5_C0002", "0714", "11", "5", "C0002", "2", None, None, 1, square(1, 5)),
        ("0904_10_1", "0904", "10", "1", " ", "1", None, None, None, square(-4, 0)),  # Harrison
    ]
    path = tmp_path / "parcels.parquet"
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE p (PAMS_PIN VARCHAR, PCL_MUN VARCHAR, PCLBLOCK VARCHAR, PCLLOT VARCHAR, "
        "PCLQCODE VARCHAR, PROP_CLASS VARCHAR, BLDG_DESC VARCHAR, YR_CONSTR INTEGER, "
        "DWELL INTEGER, geometry BLOB, PROP_USE VARCHAR, PROP_LOC VARCHAR, FAC_NAME VARCHAR, "
        "BLDG_CLASS VARCHAR)"
    )
    con.executemany(
        "INSERT INTO p VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL)", rows
    )
    con.execute(f"COPY p TO '{path}' (FORMAT parquet)")
    bbox = golden.frame.to_lonlat(golden.read_area).bounds
    parcels, dropped = layers._parcels(path, golden.frame, golden.boundary, bbox)

    assert dropped == 0
    assert [p.id for p in parcels] == ["0714_10_1", "0714_10_2", "0714_11_5_C0001", "0904_10_1"]
    lot, _, units_only, other_town = parcels
    local = {pin: golden.frame.from_lonlat(shapely.from_wkb(r[-1])) for pin, *r in rows}
    expected = shapely.union_all([local[k] for k in local if k.startswith("0714_10_1")])
    assert lot.outline.area == pytest.approx(expected.area, rel=1e-4)  # the unit past its edge too
    assert (lot.block, lot.lot, lot.prop_class) == ("10", "1", "4A")  # the lot's own row first
    assert (lot.year_built, lot.stories, lot.dwellings) == (2009, 5, 2)  # then its units; summed
    assert units_only.outline.area == pytest.approx(
        (local["0714_11_5_C0001"].union(local["0714_11_5_C0002"])).area, rel=1e-4
    )
    assert units_only.dwellings == 2
    assert other_town.outline.area == pytest.approx(local["0904_10_1"].area, rel=1e-4)
    assert all(on_grid(p.outline) for p in parcels)


# --- attribute parsing --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("desc", "stories"),
    [
        ("3SB", 3),
        ("2.5SF", 2.5),
        ("3SF1UG", 3),
        ("22SRC", 22),
        ("6SB/10SGP", 6),
        (" 2sb ", 2),
        ("0SB", None),
        ("PARKING LOT", None),
        ("CLASS  3 RR", None),
        (None, None),
    ],
)
def test_stories_from_bldg_desc(desc: str | None, stories: float | None) -> None:
    assert parse_stories(desc) == stories


def test_year_zero_means_unknown(golden: layers.LayerSet) -> None:
    years = [p.year_built for p in golden.parcels]
    assert None in years
    assert all(y is None or 1700 < y < 2100 for y in years)


def test_tunnel_and_bridge_pieces_are_split_out() -> None:
    line = LineString([(0, 0), (100, 0)])
    pieces = split_by_level(line, [{"value": 1, "between": [0.4, 0.6]}])
    assert [(round(p.length), level) for p, level in pieces] == [(40, 0), (20, 1), (40, 0)]
    assert split_by_level(line, [{"value": -1, "between": None}]) == [(line, -1)]
    assert split_by_level(line, None) == [(line, 0)]


def test_adjacent_spans_at_one_level_stay_one_piece() -> None:
    line = LineString([(0, 0), (100, 0)])
    rules = [{"value": -1, "between": [0.0, 0.5]}, {"value": -1, "between": [0.5, 0.8]}]
    assert [(round(p.length), lv) for p, lv in split_by_level(line, rules)] == [(80, -1), (20, 0)]
