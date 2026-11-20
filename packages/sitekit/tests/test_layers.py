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
    kept, dropped = layers._buildings(path, golden.frame, golden.boundary, bbox)
    assert [b.id for b in kept] == ["a-good"]
    assert dropped == 2  # bowtie and point; unreadable bytes never get near the site
    assert kept[0].height_m is None and kept[0].num_floors is None  # implausible → unknown
    assert kept[0].subtype is None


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
