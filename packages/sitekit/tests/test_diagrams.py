"""M5 tests (spec §5.7, §12 Diagrams): the diagram types, then solid-void's rules."""

import json
from pathlib import Path

import numpy as np
import pytest
import shapely
from shapely.geometry import MultiPolygon, Point, Polygon, box

from sitekit import build, diagrams, layers
from sitekit.build import Mass, SiteModel
from sitekit.crs import Frame
from sitekit.diagrams import Diagram, DiagramSet, Group
from sitekit.geometry import validate
from sitekit.layers import GRID_M, clip_polygonal
from sitekit.sources.snapshot import Snapshot

GOLDEN = Path(__file__).parent / "golden" / "washington-park"
BOUNDARY = box(0, 0, 100, 100)


def mass(i: int, footprint) -> Mass:
    return Mass(f"b{i:03}", footprint, 0.0, 10.0, "measured", None, None)


def model(*footprints, site: Polygon | None = None, boundary: Polygon = BOUNDARY) -> SiteModel:
    return SiteModel(
        frame=Frame("EPSG:32618", (569800, 4510651)),
        unit="ft",
        boundary=boundary,
        site=site,
        buildings=tuple(mass(i, f) for i, f in enumerate(footprints)),
        road_surface=None,
        centerlines=(),
        parcels=(),
        contours=(),
        mesh=None,
        ground=None,
        sources=(),
        missing=(),
    )


def group(diagram: Diagram, group_id: str) -> Group:
    return next(g for g in diagram.groups if g.id == group_id)


def solids(*footprints, **kwargs) -> tuple:
    return group(diagrams.solid_void(model(*footprints, **kwargs)), "FIG-SOLID").shapes


@pytest.fixture(scope="module")
def golden() -> SiteModel:
    snap = Snapshot.open(GOLDEN / "snapshot")
    feature = json.loads((GOLDEN / "boundary.geojson").read_text())["features"][0]
    site = validate(feature["geometry"], coverage=snap.coverage())
    return build.build(layers.read(snap, site), unit="ft")


# --- the types: what no diagram can be -----------------------------------------------------


@pytest.mark.parametrize("bad", ["fig-solid", "FIG SOLID", "FIG_SOLID", "-FIG", "FIG-", ""])
def test_a_group_id_is_a_layer_name(bad: str) -> None:
    with pytest.raises(ValueError, match="group id"):
        Group(bad, "solid", ())


def test_a_group_role_is_one_a_preset_styles() -> None:
    with pytest.raises(ValueError, match="role"):
        Group("FIG-SOLID", "proposal", ())


def test_a_diagram_refuses_a_shape_outside_the_boundary() -> None:
    with pytest.raises(ValueError, match="leaves the boundary"):
        Diagram("d", "D", BOUNDARY, (Group("FIG-SOLID", "solid", (box(90, 90, 110, 110),)),))


def test_a_diagram_refuses_an_empty_shape() -> None:
    with pytest.raises(ValueError, match="empty"):
        Diagram("d", "D", BOUNDARY, (Group("FIG-SOLID", "solid", (Polygon(),)),))


def test_a_diagram_refuses_two_groups_with_one_id() -> None:
    twice = (Group("FIG-SOLID", "solid", ()), Group("FIG-SOLID", "void", ()))
    with pytest.raises(ValueError, match="share an id"):
        Diagram("d", "D", BOUNDARY, twice)


def test_a_set_refuses_two_diagrams_with_one_id() -> None:
    d = Diagram("d", "D", BOUNDARY, ())
    with pytest.raises(ValueError, match="share an id"):
        DiagramSet((d, d))


def test_build_refuses_a_diagram_it_doesnt_know() -> None:
    with pytest.raises(ValueError, match="unknown"):
        diagrams.build(model(), ["proposed_massing"])


def test_build_refuses_a_diagram_named_twice() -> None:
    with pytest.raises(ValueError, match="twice"):
        diagrams.build(model(), ["solid_void", "solid_void"])


def test_build_with_nothing_asked_returns_nothing() -> None:
    assert diagrams.build(model(), []) == DiagramSet(())


# --- solid-void: groups (spec §5.7 table; P4: nothing but these) ---------------------------


def test_groups_back_to_front() -> None:
    lot = box(40, 40, 60, 60)
    d = diagrams.solid_void(model(box(10, 10, 20, 20), site=lot))
    assert (d.id, d.title, d.boundary) == ("solid_void", "Solid–void", BOUNDARY)  # noqa: RUF001
    assert [(g.id, g.role) for g in d.groups] == [
        ("FIG-VOID", "void"),
        ("FIG-SOLID", "solid"),
        ("SITE-LOT", "lot"),
        ("SITE-BOUNDARY", "boundary"),
    ]
    (drawn_lot,) = group(d, "SITE-LOT").shapes
    (drawn_boundary,) = group(d, "SITE-BOUNDARY").shapes
    assert drawn_lot.equals(lot) and drawn_boundary.equals(BOUNDARY)


def test_no_lot_no_lot_group() -> None:
    d = diagrams.solid_void(model(box(10, 10, 20, 20)))
    assert [g.id for g in d.groups] == ["FIG-VOID", "FIG-SOLID", "SITE-BOUNDARY"]


def test_nothing_is_an_estimate() -> None:
    d = diagrams.solid_void(model(box(10, 10, 20, 20)))
    assert not any(g.estimated for g in d.groups)


def test_build_returns_the_diagram() -> None:
    m = model(box(10, 10, 20, 20))
    assert diagrams.build(m, ["solid_void"]) == DiagramSet((diagrams.solid_void(m),))


# --- rule 1: solids and void tile the boundary ---------------------------------------------


def assert_tiles(d: Diagram) -> None:
    solid = shapely.union_all(group(d, "FIG-SOLID").shapes)
    void = shapely.union_all(group(d, "FIG-VOID").shapes)
    slack = d.boundary.length * GRID_M  # a 1 mm ribbon along the outline, at most
    assert shapely.intersection(solid, void).area <= slack, "solid and void overlap"
    together = shapely.union(solid, void)
    assert shapely.symmetric_difference(together, d.boundary).area <= slack, "not covered"


def test_solids_and_void_tile_the_boundary() -> None:
    d = diagrams.solid_void(
        model(box(10, 10, 30, 30), box(25, 25, 50, 40), box(70, 0, 100, 20), box(0, 90, 5, 100))
    )
    assert_tiles(d)
    built = shapely.union_all(group(d, "FIG-SOLID").shapes).area
    assert built == pytest.approx(400 + 375 - 25 + 600 + 50)


def test_golden_site_tiles(golden: SiteModel) -> None:
    d = diagrams.solid_void(golden)
    assert_tiles(d)
    built = shapely.union_all([b.footprint for b in golden.buildings]).area
    drawn = sum(s.area for s in group(d, "FIG-SOLID").shapes)
    assert drawn == pytest.approx(built, rel=1e-4)
    assert 0 < len(group(d, "FIG-SOLID").shapes) <= len(golden.buildings)


def test_a_building_cut_by_a_slanted_boundary_edge_tiles() -> None:
    # M3 clips the footprint and snaps the cut to the grid, so its new corners sit a hair
    # off the slanted edge. Clipping it a second time here leaves a stray line there.
    slanted = Polygon([(0, 0), (100, 0), (100, 71), (37, 100), (0, 100)])
    footprint = clip_polygonal(Polygon([(120, 77), (55, 82), (104, 94)]), slanted)
    d = diagrams.solid_void(model(footprint, boundary=slanted))
    assert_tiles(d)
    (solid,) = group(d, "FIG-SOLID").shapes
    assert solid.area == pytest.approx(footprint.area, rel=1e-6)


def test_a_building_outside_the_boundary_is_refused_not_clipped() -> None:
    # T3 has one implementation (M3's clip). A footprint that arrives outside is a bug
    # upstream: say so, don't trim it quietly.
    with pytest.raises(ValueError, match="leaves the boundary"):
        diagrams.solid_void(model(box(90, 90, 110, 110)))


# --- rule 2: what merges -------------------------------------------------------------------


def test_buildings_sharing_a_wall_are_one_solid() -> None:
    got = solids(box(10, 10, 20, 20), box(20, 10, 30, 20), box(30, 12, 40, 18))
    assert len(got) == 1
    assert got[0].area == pytest.approx(100 + 100 + 60)


def test_overlapping_buildings_are_one_solid() -> None:
    got = solids(box(10, 10, 30, 30), box(20, 20, 40, 40))
    assert len(got) == 1
    assert got[0].area == pytest.approx(700)


def test_buildings_meeting_at_a_corner_stay_two() -> None:
    assert len(solids(box(10, 10, 20, 20), box(20, 20, 30, 30))) == 2


def test_a_gap_stays_a_gap() -> None:
    # 2 cm apart: drawn as two solids with a hairline of void. Nothing is repaired (§16-48).
    assert len(solids(box(10, 10, 20, 20), box(20.02, 10, 30, 20))) == 2


# --- rule 3: courtyards --------------------------------------------------------------------


def test_a_courtyard_is_void() -> None:
    ring = Polygon(box(10, 10, 50, 50).exterior, [box(20, 20, 40, 40).exterior])
    d = diagrams.solid_void(model(ring))
    yard = Point(30, 30)
    assert not any(s.contains(yard) for s in group(d, "FIG-SOLID").shapes)
    assert any(s.contains(yard) for s in group(d, "FIG-VOID").shapes)
    assert len(group(d, "FIG-VOID").shapes) == 2  # the courtyard, and everything outside
    assert_tiles(d)


def test_a_building_inside_a_courtyard_is_its_own_solid() -> None:
    ring = Polygon(box(10, 10, 50, 50).exterior, [box(20, 20, 40, 40).exterior])
    assert len(solids(ring, box(28, 28, 32, 32))) == 2


# --- rule 4: single polygons ---------------------------------------------------------------


def test_every_shape_is_one_polygon() -> None:
    two_pieces = MultiPolygon([box(10, 10, 20, 20), box(60, 60, 70, 70)])
    wall = box(0, 45, 100, 55)  # cuts the void in two
    d = diagrams.solid_void(model(two_pieces, wall))
    for g in d.groups:
        assert all(s.geom_type == "Polygon" for s in g.shapes), g.id
    assert len(group(d, "FIG-SOLID").shapes) == 3
    assert len(group(d, "FIG-VOID").shapes) == 2


# --- rule 5: the 1 mm grid -----------------------------------------------------------------


def test_new_corners_land_on_the_grid() -> None:
    # Two triangles whose edges cross near (15.882, 12.059): not on the grid until snapped.
    a = Polygon([(10, 10), (30, 17), (10, 30)])
    b = Polygon([(10, 15), (20, 10), (20, 30)])
    d = diagrams.solid_void(model(a, b))
    for g in d.groups:
        for shape in g.shapes:
            mm = shapely.get_coordinates(shape) / GRID_M
            assert np.abs(mm - np.round(mm)).max() < 1e-6, g.id
    assert_tiles(d)


# --- rule 6: T1 ----------------------------------------------------------------------------


def as_bytes(d: Diagram) -> list[tuple[str, list[bytes]]]:
    return [(g.id, [s.wkb for s in g.shapes]) for g in d.groups]


def test_building_order_doesnt_change_the_diagram() -> None:
    footprints = [
        box(60, 60, 70, 70),
        box(10, 10, 30, 30),
        box(20, 20, 40, 40),
        Polygon([(80, 10), (90, 10), (90, 30), (80, 30)]),
        Polygon([(90, 30), (80, 30), (80, 50), (90, 50)]),  # shares a wall with the one above
    ]
    forward = diagrams.solid_void(model(*footprints))
    backward = diagrams.solid_void(model(*reversed(footprints)))
    assert as_bytes(forward) == as_bytes(backward)


def test_shapes_are_normalized_and_sorted_by_bounds() -> None:
    d = diagrams.solid_void(model(box(60, 5, 70, 15), box(10, 40, 20, 50), box(10, 10, 20, 20)))
    for g in (group(d, "FIG-VOID"), group(d, "FIG-SOLID")):
        assert [s.bounds for s in g.shapes] == sorted(s.bounds for s in g.shapes), g.id
        assert all(s.wkb == shapely.normalize(s).wkb for s in g.shapes), g.id
    assert [s.bounds[:2] for s in group(d, "FIG-SOLID").shapes] == [(10, 10), (10, 40), (60, 5)]


# --- rule 7: the edges of the range --------------------------------------------------------


def test_no_buildings_is_all_void() -> None:
    d = diagrams.solid_void(model())
    assert group(d, "FIG-SOLID").shapes == ()
    (void,) = group(d, "FIG-VOID").shapes
    assert void.equals(BOUNDARY)


def test_a_building_filling_the_area_leaves_no_void() -> None:
    d = diagrams.solid_void(model(BOUNDARY))
    assert group(d, "FIG-VOID").shapes == ()
    (solid,) = group(d, "FIG-SOLID").shapes
    assert solid.equals(BOUNDARY)
