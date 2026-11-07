"""M1 contract tests (spec §5.2, T7). They define "done" for sitekit.geometry.

Delete the `pytestmark` line below when you start; every test must then pass.
"""

import json
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from pyproj import Transformer
from shapely.geometry import Polygon, box

from sitekit.geometry import (
    ErrorCode,
    Limits,
    ValidationError,
    geodesic_area_m2,
    parse_polygon,
    validate,
)

pytestmark = pytest.mark.chris_todo

GOLDEN = Path(__file__).parent / "golden" / "washington-park" / "boundary.geojson"
COVERAGE = box(-74.40, 40.60, -73.98, 40.90)  # test stand-in for Essex + Hudson
NEWARK = (-74.1733, 40.7439)  # inside the golden site

_to_ll = Transformer.from_crs(32618, 4326, always_xy=True)
_to_m = Transformer.from_crs(4326, 32618, always_xy=True)


def gj(ring: list[list[float]], *holes: list[list[float]]) -> dict:
    return {"type": "Polygon", "coordinates": [ring, *holes]}


def square_ring(center=NEWARK, size_m: float = 100.0, clockwise: bool = False) -> list[list[float]]:
    """A square measured in UTM meters, returned as a closed lon/lat ring."""
    cx, cy = _to_m.transform(*center)
    h = size_m / 2
    corners = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    if clockwise:
        corners.reverse()
    ring = [list(_to_ll.transform(x, y)) for x, y in corners]
    return [*ring, ring[0]]


def circle_ring(n: int, radius_m: float = 200.0, center=NEWARK) -> list[list[float]]:
    cx, cy = _to_m.transform(*center)
    pts = [
        list(_to_ll.transform(cx + radius_m * math.cos(t), cy + radius_m * math.sin(t)))
        for t in (2 * math.pi * i / n for i in range(n))
    ]
    return [*pts, pts[0]]


@contextmanager
def rejects(code: ErrorCode, field: str = "boundary") -> Iterator[None]:
    """Expect a ValidationError with this code and field. Any other exception passes through."""
    with pytest.raises(ValidationError) as info:
        yield
    assert info.value.code is code, f"got {info.value.code}, want {code}"
    assert info.value.field == field


# --- happy path -------------------------------------------------------------------------


def test_golden_boundary_is_valid() -> None:
    feature = json.loads(GOLDEN.read_text())["features"][0]
    site = validate(feature["geometry"], coverage=COVERAGE)
    assert site.area_m2 == pytest.approx(feature["properties"]["area_m2_geodesic"], rel=1e-4)
    assert site.centroid == pytest.approx((-74.1733, 40.7439), abs=1e-3)
    assert site.site is None


def test_area_matches_an_independent_measurement() -> None:
    # A 100 m x 100 m square drawn in UTM. UTM's scale factor near Newark is within 0.1%.
    assert geodesic_area_m2(Polygon(square_ring())) == pytest.approx(10_000, rel=1e-3)


def test_area_is_positive_whatever_the_winding() -> None:
    cw, ccw = Polygon(square_ring(clockwise=True)), Polygon(square_ring())
    assert geodesic_area_m2(ccw) > 0
    assert geodesic_area_m2(cw) == pytest.approx(geodesic_area_m2(ccw))


def test_site_area_comes_from_the_one_area_function() -> None:
    site = validate(gj(square_ring(size_m=300)), coverage=COVERAGE)
    assert site.area_m2 == geodesic_area_m2(site.boundary)


def test_output_is_counter_clockwise_without_changing_the_shape() -> None:
    site = validate(gj(square_ring(size_m=300, clockwise=True)), coverage=COVERAGE)
    assert site.boundary.exterior.is_ccw
    # Same shape up to the 7-decimal rounding (≤ 5e-8° per coordinate).
    assert site.boundary.hausdorff_distance(Polygon(square_ring(size_m=300))) < 1e-7


def test_coordinates_are_rounded_to_7_decimals() -> None:
    ring = [[x + 4.4e-9, y - 4.4e-9] for x, y in square_ring(size_m=300)]
    site = validate(gj(ring), coverage=COVERAGE)
    for x, y in site.boundary.exterior.coords:
        assert (round(x, 7), round(y, 7)) == (x, y)


def test_same_input_same_output() -> None:
    a = validate(gj(circle_ring(64)), coverage=COVERAGE)
    b = validate(gj(circle_ring(64)), coverage=COVERAGE)
    assert a == b


def test_exactly_at_the_vertex_cap_is_allowed() -> None:
    validate(gj(circle_ring(500)), coverage=COVERAGE)


def test_custom_limits_are_respected() -> None:
    big = gj(square_ring(size_m=1500))  # 2.25 km²
    validate(big, limits=Limits(max_area_m2=4_000_000), coverage=COVERAGE)


# --- not_polygon ------------------------------------------------------------------------

_ring = square_ring(size_m=300)


@pytest.mark.parametrize(
    "geojson",
    [
        None,
        [],
        "Polygon",
        {"type": "Point", "coordinates": [-74.17, 40.74]},
        {"type": "MultiPolygon", "coordinates": [[_ring]]},
        {"type": "polygon", "coordinates": [_ring]},  # GeoJSON type names are case-sensitive
        {"type": "Polygon"},
        {"type": "Polygon", "coordinates": "nope"},
        {"type": "Polygon", "coordinates": []},
        {"type": "Polygon", "coordinates": [[["-74.17", "40.74"], *_ring[1:]]]},
        {"type": "Polygon", "coordinates": [[[float("nan"), 40.74], *_ring[1:]]]},
        {"type": "Polygon", "coordinates": [[[True, 40.74], *_ring[1:]]]},  # bool is not a number
        {"type": "Polygon", "coordinates": [[[-74.17], *_ring[1:]]]},
        {"type": "Polygon", "coordinates": [_ring[:-1]]},  # ring not closed
        {
            "type": "Polygon",
            "coordinates": [[[200.0, 40.0], [201.0, 40.0], [201.0, 41.0], [200.0, 40.0]]],
        },
        {
            "type": "Polygon",
            "coordinates": [[[-74.0, 91.0], [-74.1, 91.0], [-74.1, 92.0], [-74.0, 91.0]]],
        },
        {"type": "Polygon", "coordinates": [[_ring[0], _ring[1], _ring[0]]]},  # 2 distinct vertices
    ],
)
def test_not_a_polygon(geojson: object) -> None:
    with rejects(ErrorCode.NOT_POLYGON):
        validate(geojson, coverage=COVERAGE)


# --- shape rules ------------------------------------------------------------------------


def test_holes_are_rejected() -> None:
    outer, hole = square_ring(size_m=300), square_ring(size_m=50)
    with rejects(ErrorCode.HAS_HOLES):
        validate(gj(outer, list(reversed(hole))), coverage=COVERAGE)


def test_one_vertex_over_the_cap_is_rejected() -> None:
    with rejects(ErrorCode.TOO_MANY_VERTICES):
        validate(gj(circle_ring(501)), coverage=COVERAGE)


def test_vertex_bomb_is_rejected_before_any_geometry_is_built() -> None:
    # A million vertices: cheap to send, expensive to build or even to loop over in Python.
    # The count check must come first, before rounding, repeats or shapely.
    bomb = gj([_ring[0]] * 1_000_001)
    start = time.perf_counter()
    with rejects(ErrorCode.TOO_MANY_VERTICES):
        parse_polygon(bomb, field="boundary", limits=Limits())
    assert time.perf_counter() - start < 0.1  # spec §12: rejected in under 100 ms


def test_consecutive_duplicate_vertex_is_rejected() -> None:
    r = square_ring(size_m=300)
    with rejects(ErrorCode.REPEATED_VERTEX):
        validate(gj([r[0], r[1], r[1], r[2], r[3], r[0]]), coverage=COVERAGE)


def test_vertices_that_collide_after_rounding_are_rejected() -> None:
    r = square_ring(size_m=300)
    twin = [r[1][0] + 1e-9, r[1][1]]  # distinct before rounding, identical after
    with rejects(ErrorCode.REPEATED_VERTEX):
        validate(gj([r[0], r[1], twin, r[2], r[3], r[0]]), coverage=COVERAGE)


def test_bowtie_is_rejected_not_repaired() -> None:
    a, b, c, d, _ = square_ring(size_m=300)
    with rejects(ErrorCode.SELF_INTERSECTION):
        validate(gj([a, c, b, d, a]), coverage=COVERAGE)


# --- area and coverage ------------------------------------------------------------------


def test_too_small() -> None:
    with rejects(ErrorCode.TOO_SMALL):
        validate(gj(square_ring(size_m=10)), coverage=COVERAGE)  # 100 m²


def test_too_large() -> None:
    with rejects(ErrorCode.TOO_LARGE):
        validate(gj(square_ring(size_m=1500)), coverage=COVERAGE)  # 2.25 km² > 1 km²


def test_outside_coverage() -> None:
    philadelphia = (-75.1652, 39.9526)
    with rejects(ErrorCode.OUT_OF_COVERAGE):
        validate(gj(square_ring(center=philadelphia, size_m=300)), coverage=COVERAGE)


def test_partly_outside_coverage() -> None:
    on_the_edge = (-73.98, 40.75)  # straddles the coverage box's east edge
    with rejects(ErrorCode.OUT_OF_COVERAGE):
        validate(gj(square_ring(center=on_the_edge, size_m=300)), coverage=COVERAGE)


# --- site lot ---------------------------------------------------------------------------


def test_site_inside_boundary_is_kept_and_drives_the_centroid() -> None:
    offset = (NEWARK[0] + 0.001, NEWARK[1])
    s = validate(
        gj(square_ring(size_m=600)),
        site=gj(square_ring(center=offset, size_m=50)),
        coverage=COVERAGE,
    )
    assert s.site is not None
    assert s.centroid == pytest.approx(offset, abs=1e-5)


def test_site_sharing_an_edge_with_the_boundary_is_allowed() -> None:
    boundary = square_ring(size_m=300)  # built around NEWARK, so NEWARK is its center
    a, b, _, _, _ = boundary
    lot = [a, b, list(NEWARK), a]  # triangle on the boundary's whole south edge
    validate(gj(boundary), site=gj(lot), coverage=COVERAGE)


def test_site_outside_boundary() -> None:
    far = (NEWARK[0] + 0.01, NEWARK[1])
    with rejects(ErrorCode.SITE_OUTSIDE_BOUNDARY, field="site"):
        validate(
            gj(square_ring(size_m=300)),
            site=gj(square_ring(center=far, size_m=50)),
            coverage=COVERAGE,
        )


def test_site_errors_name_the_site_field() -> None:
    a, b, c, d, _ = square_ring(size_m=50)
    with rejects(ErrorCode.SELF_INTERSECTION, field="site"):
        validate(gj(square_ring(size_m=300)), site=gj([a, c, b, d, a]), coverage=COVERAGE)
