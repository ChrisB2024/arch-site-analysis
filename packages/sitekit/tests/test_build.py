"""M4 tests (spec §7 chains, §8 step 5, §12 Build): heights, widths, contours, mesh."""

import json
from pathlib import Path

import numpy as np
import pytest
import shapely
from rasterio.transform import Affine
from shapely.geometry import LineString, box

from sitekit import build, layers
from sitekit.build import FALLBACK_HEIGHT_M, FLOOR_HEIGHT_M
from sitekit.crs import Frame
from sitekit.geometry import validate
from sitekit.layers import Building, LayerSet, Parcel, Road, Terrain
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
BOUNDARY = box(-100, -100, 100, 100)


@pytest.fixture(scope="module")
def golden() -> build.SiteModel:
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    site = validate(feature["geometry"], coverage=snap.coverage())
    return build.build(layers.read(snap, site), unit="ft")


def building(i: int, x: float, *, height=None, floors=None, roof_z=None) -> Building:
    footprint = box(x, 0, x + 4, 4)
    return Building(f"b{i:03}", footprint, height, floors, None, False, None, None, (), roof_z)


def parcel(i: int, x: float, cls: str, stories=None) -> Parcel:
    outline = box(x - 1, -1, x + 5, 5)
    return Parcel(
        f"p{i:03}", outline, None, None, cls, None, None, None, None, None, stories, None, None
    )


def slope(rise_per_m: float = 0.1) -> Terrain:
    """A 240 m square plane around 0,0: z = 20 + rise * x at 1 m pixels."""
    x = -120 + np.arange(240) + 0.5
    z = np.tile(20 + rise_per_m * x, (240, 1)).astype(np.float32)
    return Terrain(z, Affine(1, 0, -120, 0, -1, 120))


def layer_set(buildings=(), parcels=(), roads=(), terrain=None) -> LayerSet:
    return LayerSet(
        frame=Frame("EPSG:32618", (569800, 4510651)),
        boundary=BOUNDARY,
        site=None,
        read_area=BOUNDARY.buffer(50),
        buildings=tuple(buildings),
        roads=tuple(roads),
        parcels=tuple(parcels),
        terrain=terrain,
        sources=(),
        missing=() if terrain else ("dem",),
    )


# --- height chain -------------------------------------------------------------------------


def test_height_chain_in_order() -> None:
    # Five measured commercial buildings (median 12), then one building per later step.
    measured = [building(i, i * 10, height=h) for i, h in enumerate([8, 10, 12, 14, 40])]
    cases = [
        building(5, 50, floors=4),  # Overture floors
        building(6, 60),  # parcel stories
        building(7, 70),  # same class as the measured ones
        building(8, 80),  # a class with too few measured buildings
        building(9, 90),  # on no parcel at all
    ]
    parcels = [parcel(i, i * 10, "4A") for i in range(6)]
    parcels += [parcel(6, 60, "2", stories=2.5), parcel(7, 70, "4A"), parcel(8, 80, "15D")]
    model = build.build(layer_set(measured + cases, parcels), unit="m")
    got = {m.id: (m.height_m, m.height_source) for m in model.buildings}
    assert got["b000"] == (8, "measured")
    assert got["b005"] == (pytest.approx(4 * FLOOR_HEIGHT_M), "floors")
    assert got["b006"] == (pytest.approx(2.5 * FLOOR_HEIGHT_M), "floors")
    assert got["b007"] == (12, "class_median")
    assert got["b008"] == (12, "area_median")
    assert got["b009"] == (12, "area_median")
    assert model.stats["heights_estimated"] == 3


def test_lidar_comes_first_measured_from_the_base() -> None:
    # On the slope, a footprint from x = 10 to 14 has its lowest ground at 20 + 0.1 * 10.5.
    base = 20 + 0.1 * 10.5
    b = building(0, 10, height=40, floors=9, roof_z=base + 15)
    model = build.build(layer_set([b], terrain=slope()), unit="m")
    mass = model.buildings[0]
    assert (mass.base_z, mass.height_m, mass.height_source) == (
        pytest.approx(base),
        pytest.approx(15),
        "lidar",
    )
    assert not mass.estimated
    assert model.stats["height_sources"] == {"lidar": 1}


def test_a_lidar_roof_too_low_to_be_a_roof_falls_through() -> None:
    base = 20 + 0.1 * 10.5
    low = building(0, 10, height=12, roof_z=base + 1.5)  # e.g. ground points under trees
    model = build.build(layer_set([low], terrain=slope()), unit="m")
    assert (model.buildings[0].height_m, model.buildings[0].height_source) == (12, "measured")


def test_without_terrain_a_roof_elevation_is_not_a_height() -> None:
    b = building(0, 10, height=12, roof_z=35.0)
    model = build.build(layer_set([b]), unit="m")
    assert (model.buildings[0].height_m, model.buildings[0].height_source) == (12, "measured")


def test_lidar_heights_count_as_measured_for_the_medians() -> None:
    # Five LiDAR roofs 10 m above their bases; the sixth building has nothing.
    def base(i):
        return 20 + 0.1 * (i * 10 + 0.5)

    roofs = [building(i, i * 10, roof_z=base(i) + 10) for i in range(5)]
    model = build.build(layer_set([*roofs, building(5, 50)], terrain=slope()), unit="m")
    got = {m.id: (m.height_m, m.height_source) for m in model.buildings}
    assert got["b005"] == (pytest.approx(10), "area_median")


def test_medians_need_enough_measured_buildings() -> None:
    few = [building(i, i * 10, height=30) for i in range(4)] + [building(4, 40)]
    model = build.build(layer_set(few), unit="m")
    assert (model.buildings[4].height_m, model.buildings[4].height_source) == (
        FALLBACK_HEIGHT_M,
        "fallback",
    )
    assert model.buildings[4].estimated


def test_every_golden_building_has_a_height_and_a_source(golden: build.SiteModel) -> None:
    sources = {"measured", "floors", "class_median", "area_median", "fallback"}
    assert all(m.height_m > 0 and m.height_source in sources for m in golden.buildings)
    assert sum(golden.stats["height_sources"].values()) == len(golden.buildings) == 247
    assert golden.stats["height_sources"]["measured"] == 71


# --- buildings sit on terrain -------------------------------------------------------------


def test_base_is_the_lowest_ground_under_the_footprint() -> None:
    model = build.build(layer_set([building(0, 10, height=9)], terrain=slope()), unit="m")
    # Footprint spans x = 10..14; the lowest pixel center under it is x = 10.5.
    assert model.buildings[0].base_z == pytest.approx(20 + 0.1 * 10.5, abs=1e-3)


def test_without_terrain_buildings_sit_at_zero_and_nothing_is_invented() -> None:
    model = build.build(layer_set([building(0, 10, height=9)]), unit="m")
    assert model.buildings[0].base_z == 0
    assert model.contours == () and model.mesh is None and model.missing == ("dem",)


def test_golden_bases_are_real_ground_levels(golden: build.SiteModel) -> None:
    assert all(4 < m.base_z < 31 for m in golden.buildings)


# --- roads --------------------------------------------------------------------------------


def road(i: int, y: float, cls: str, *, subtype="road", width=None, level=0) -> Road:
    line = LineString([(-150, y), (150, y)])
    return Road(f"r{i}", 0, line, subtype, cls, None, width, level)


def test_width_chain_and_what_gets_a_surface() -> None:
    roads = [
        road(0, -60, "residential"),  # class default: 9 m
        road(1, -20, "primary", width=20.0),  # the data's own width wins
        road(2, 20, "footway"),  # no surface
        road(3, 50, "light_rail", subtype="rail"),  # no surface
        road(4, 80, "primary", level=-1),  # tunnel: no surface
    ]
    model = build.build(layer_set(roads=roads), unit="m")
    assert model.road_surface.area == pytest.approx(200 * 9 + 200 * 20, rel=1e-6)
    assert model.stats["road_width_sources"] == {"class_default": 1, "measured": 1}
    assert len(model.centerlines) == 5  # every line is still drawn
    assert BOUNDARY.covers(model.road_surface)


def test_a_road_just_outside_the_boundary_still_leaves_its_curb_inside() -> None:
    model = build.build(layer_set(roads=[road(0, 102, "primary")]), unit="m")
    assert model.centerlines == ()
    assert model.road_surface.bounds == pytest.approx((-100, 94.5, 100, 100))


# --- contours -----------------------------------------------------------------------------


@pytest.mark.parametrize(("unit", "interval"), [("m", 1.0), ("ft", 0.6096)])
def test_contour_interval_follows_the_unit(unit: str, interval: float) -> None:
    model = build.build(layer_set(terrain=slope()), unit=unit)
    levels = [c.elevation_m for c in model.contours]
    assert np.diff(levels) == pytest.approx(interval)
    assert all((round(c.elevation_m / interval) % 5 == 0) == c.major for c in model.contours)
    assert any(c.major for c in model.contours)


def test_contours_sit_where_the_ground_is_at_that_elevation() -> None:
    model = build.build(layer_set(terrain=slope()), unit="m")
    for c in model.contours:
        x = shapely.get_coordinates(c.lines)[:, 0]
        assert x == pytest.approx((c.elevation_m - 20) / 0.1, abs=0.01)  # z = 20 + 0.1 x
        assert c.lines.length == pytest.approx(200, abs=0.01)  # clipped to the boundary


def test_closed_contours_close() -> None:
    yy, xx = np.mgrid[0:60, 0:60]
    hill = 10 - 0.01 * ((xx - 30) ** 2 + (yy - 30) ** 2)
    ring = shapely.line_merge(shapely.multilinestrings(shapely.linestrings(build.trace(hill, 8.0))))
    assert ring.geom_type == "LineString" and ring.is_ring
    assert ring.length == pytest.approx(2 * np.pi * np.sqrt(200), rel=0.01)


# --- terrain mesh -------------------------------------------------------------------------


def mesh_areas(mesh: build.TerrainMesh) -> np.ndarray:
    a, b, c = (mesh.vertices[mesh.triangles[:, i], :2] for i in range(3))
    return 0.5 * (
        (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    )


def test_mesh_fills_the_boundary_exactly_on_the_ground() -> None:
    boundary = shapely.Polygon([(-71, -53), (88.5, -60), (64, 77.3), (-30, 40)])  # off-grid
    ls = layer_set(terrain=slope())
    ls = LayerSet(**{**ls.__dict__, "boundary": boundary})
    mesh = build.build(ls, unit="m").mesh
    areas = mesh_areas(mesh)
    assert (areas > 0).all()  # counter-clockwise, no flipped or empty triangles
    assert areas.sum() == pytest.approx(boundary.area, rel=1e-4)
    x, z = mesh.vertices[:, 0], mesh.vertices[:, 2]
    assert z == pytest.approx(20 + 0.1 * x, abs=2e-3)
    assert boundary.buffer(0.001).covers(shapely.MultiPoint(mesh.vertices[:, :2]))


# --- the mesh's surface, for draping (spec §5.5) ------------------------------------------


def test_ground_is_the_mesh_surface(golden: build.SiteModel) -> None:
    """At every whole-cell triangle's centroid, the ground is the mean of its corners: the
    same planes as the mesh, split along the same diagonals."""
    mesh, ground = golden.mesh, golden.ground
    corners = mesh.vertices[mesh.triangles]  # (m, 3 corners, xyz)
    on_grid = np.all(np.isclose(corners[..., :2] / build.MESH_GRID_M % 1, 0), axis=(1, 2))
    assert on_grid.sum() > 1000
    whole = corners[on_grid]
    centroids = whole[..., :2].mean(axis=1)
    assert ground.at(centroids) == pytest.approx(whole[..., 2].mean(axis=1), abs=1e-9)
    nodes = whole.reshape(-1, 3)
    assert ground.at(nodes[:, :2]) == pytest.approx(nodes[:, 2], abs=1e-9)


def test_a_draped_line_is_straight_wherever_the_mesh_is(golden: build.SiteModel) -> None:
    x0, y0, x1, y1 = golden.boundary.bounds
    line = np.array([[x0 + 3.3, y0 + 5.1], [x1 - 7.7, y1 - 2.9], [x0 + 40.2, y1 - 30.0]])
    draped = golden.ground.drape(line)
    assert len(draped) > 100  # a vertex at every grid line and diagonal it crosses
    assert draped[0, :2] == pytest.approx(line[0]) and draped[-1, :2] == pytest.approx(line[-1])
    assert LineString(line).buffer(1e-6).covers(shapely.MultiPoint(draped[:, :2]))
    lift = draped[:, 2] - golden.ground.at(draped[:, :2])
    assert lift == pytest.approx(np.full(len(draped), build.DRAPE_LIFT_M), abs=1e-9)
    # Between two vertices the mesh is one plane, so the midpoint is on it too.
    mid = (draped[:-1] + draped[1:]) / 2
    assert golden.ground.at(mid[:, :2]) + build.DRAPE_LIFT_M == pytest.approx(mid[:, 2], abs=1e-9)


@pytest.mark.parametrize(
    ("subtype", "road_class", "kind"),
    [
        ("rail", "standard_gauge", "rail"),
        ("rail", None, "rail"),
        ("road", "footway", "path"),
        ("road", "steps", "path"),
        ("road", "primary", "road"),
        ("road", None, "road"),
        ("water", None, "road"),
    ],
)
def test_each_centerline_knows_its_layer(subtype: str, road_class: str | None, kind: str) -> None:
    line = build.Centerline("r", 0, LineString([(0, 0), (1, 0)]), subtype, road_class, None, 0)
    assert line.kind == kind


def test_golden_model_is_inside_the_boundary_and_repeatable(golden: build.SiteModel) -> None:
    inside = golden.boundary.buffer(0.001)
    assert inside.covers(golden.road_surface)
    assert all(inside.covers(c.lines) for c in golden.contours)
    assert all(inside.covers(c.line) for c in golden.centerlines)
    assert mesh_areas(golden.mesh).sum() == pytest.approx(golden.boundary.area, rel=1e-3)
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    site = validate(feature["geometry"], coverage=snap.coverage())
    assert build.build(layers.read(snap, site), unit="ft") == golden
