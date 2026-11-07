"""M1: polygon validation and geodesic area (spec §5.2, T7).

The first code to touch untrusted input, so the rules are strict:
- Pure: same input → same output. No I/O, no clock, no randomness.
- Reject, never repair: a shape the student drew is never silently changed. Normalizing the
  winding direction is not a shape change; fixing a self-intersection would be.
- Cheap checks first: count vertices before building any geometry, so a 100k-vertex polygon
  is rejected in microseconds (spec §12 security tests).
- The only area function in the system (T7). The CLI, API and worker all call this module.

Implemented by Chris (spec §15). `tests/test_geometry.py` is the contract.
"""

import itertools
import math
from dataclasses import dataclass
from enum import StrEnum

import shapely
from pyproj import Geod
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

_GEOD = Geod(ellps="WGS84")

COORD_DECIMALS = 7  # ≈ 1 cm. Rounded before any other check (spec §5.2).


class ErrorCode(StrEnum):
    NOT_POLYGON = "not_polygon"
    HAS_HOLES = "has_holes"
    TOO_MANY_VERTICES = "too_many_vertices"
    REPEATED_VERTEX = "repeated_vertex"
    SELF_INTERSECTION = "self_intersection"
    TOO_SMALL = "too_small"
    TOO_LARGE = "too_large"
    OUT_OF_COVERAGE = "out_of_coverage"
    SITE_OUTSIDE_BOUNDARY = "site_outside_boundary"


class ValidationError(ValueError):
    """Raised for any rejected input. The API maps it to 422 {code, message}."""

    def __init__(self, code: ErrorCode, field: str = "boundary") -> None:
        super().__init__(f"{field}: {code.value}")
        self.code = code
        self.field = field  # "boundary" or "site": which input failed


@dataclass(frozen=True)
class Limits:
    max_vertices: int = 500  # distinct vertices: the closing point doesn't count
    min_area_m2: float = 500.0
    max_area_m2: float = 1_000_000.0  # plan max; the v1 stub plan is 1 km² (spec §16-5)


@dataclass(frozen=True)
class Site:
    boundary: Polygon  # lon/lat, rounded to COORD_DECIMALS, exterior counter-clockwise
    site: Polygon | None  # the lot inside the boundary, if the student marked one
    area_m2: float  # geodesic area of `boundary`
    centroid: tuple[float, float]  # (lon, lat) of `site` if given, else of `boundary`


def geodesic_area_m2(polygon: Polygon) -> float:
    """Area of a lon/lat polygon on the WGS84 ellipsoid, in m². Always positive.

    pyproj returns a signed area (negative for clockwise rings), so the sign is dropped.
    """
    area, _ = _GEOD.geometry_area_perimeter(polygon)
    return abs(area)


def _is_number(x: object) -> bool:
    # bool is a subclass of int, so True/False must be excluded explicitly.
    if isinstance(x, bool):
        return False
    if isinstance(x, int):
        return True  # ints are always finite; math.isfinite(10**400) would raise OverflowError
    return isinstance(x, float) and math.isfinite(x)  # rejects NaN, inf, -inf


def parse_polygon(geojson: object, *, field: str, limits: Limits) -> Polygon:
    """Untrusted GeoJSON → rounded shapely Polygon, or ValidationError(code, field).

    Covers the shape rules in spec §5.2 (`not_polygon` … `self_intersection`). Area and
    coverage are `validate`'s job.

    Checks run cheapest first, and the order is part of the contract:
    1. Structure: a dict of type "Polygon" with a non-empty list of rings.
    2. Counts on plain lists: one ring only (`has_holes`), at most `max_vertices`
       (`too_many_vertices`). Every later step is bounded by this limit.
    3. Each position is a [lon, lat] pair of finite numbers; bool doesn't count.
    4. Round to COORD_DECIMALS, then check range, closure and ≥ 3 distinct vertices.
    5. No consecutive repeats after rounding (`repeated_vertex`).
    6. Build the Polygon. If invalid: `self_intersection` when the ring crosses or touches
       itself, else `not_polygon`. Never repaired.

    Returns the polygon with its exterior oriented counter-clockwise.
    """

    def fail(code: ErrorCode) -> ValidationError:
        return ValidationError(code, field)

    # 1. Structure. Only lists and plain numbers are accepted; nothing is coerced.
    if not isinstance(geojson, dict) or geojson.get("type") != "Polygon":
        raise fail(ErrorCode.NOT_POLYGON)
    rings = geojson.get("coordinates")
    if not isinstance(rings, list) or not rings:
        raise fail(ErrorCode.NOT_POLYGON)

    # 2. Count before building anything. Only len() on plain lists.
    if len(rings) > 1:
        raise fail(ErrorCode.HAS_HOLES)
    ring = rings[0]
    if not isinstance(ring, list):
        raise fail(ErrorCode.NOT_POLYGON)
    if len(ring) - 1 > limits.max_vertices:
        raise fail(ErrorCode.TOO_MANY_VERTICES)

    # 1b. Now validate each position: at most max_vertices + 1 iterations.
    for pos in ring:
        if not (isinstance(pos, list) and len(pos) == 2 and all(map(_is_number, pos))):
            raise fail(ErrorCode.NOT_POLYGON)

    # 3. Round first, then check range, closure and distinct vertices on the rounded values
    pts = [(round(lon, COORD_DECIMALS), round(lat, COORD_DECIMALS)) for lon, lat in ring]
    if not all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in pts):
        raise fail(ErrorCode.NOT_POLYGON)
    if len(pts) < 4 or pts[0] != pts[-1]:
        raise fail(ErrorCode.NOT_POLYGON)
    if len(set(pts[:-1])) < 3:
        raise fail(ErrorCode.NOT_POLYGON)

    # 4. Consecutive repeats, including last vertex -> closing point.
    if any(a == b for a, b in itertools.pairwise(pts)):
        raise fail(ErrorCode.REPEATED_VERTEX)

    # 5. Build and validate. Never repair.
    poly = Polygon(pts)
    if not shapely.is_valid(poly):
        reason = shapely.is_valid_reason(poly)
        if "Self-intersection" in reason:
            raise fail(ErrorCode.SELF_INTERSECTION)
        raise fail(ErrorCode.NOT_POLYGON)

    # 6. Normalize the winding. This changes orientation, not shape
    return orient(poly, sign=1.0)


def validate(
    boundary: object,
    *,
    site: object | None = None,
    limits: Limits = Limits(),  # noqa: B008  frozen dataclass: a shared default is safe
    coverage: Polygon,
) -> Site:
    """The one entry point callers use: parse both inputs, then check area and coverage.

    Shape errors come first, then the boundary's geodesic area limits (`too_small` /
    `too_large`), then containment: the boundary within `coverage` (`out_of_coverage`), the
    site within the boundary (`site_outside_boundary`, field="site"). Containment uses
    `covers`, so shapes may share an edge.

    The centroid is the site's if given, else the boundary's (spec T2 uses it for the origin).
    """

    # Parse both inputs first, so a malformed input is always reported as a shape error.
    boundary_poly = parse_polygon(boundary, field="boundary", limits=limits)
    site_poly = parse_polygon(site, field="site", limits=limits) if site is not None else None

    # Area limits, measured on the boundary only.
    area = geodesic_area_m2(boundary_poly)
    if area < limits.min_area_m2:
        raise ValidationError(ErrorCode.TOO_SMALL, "boundary")
    if area > limits.max_area_m2:
        raise ValidationError(ErrorCode.TOO_LARGE, "boundary")

    # Containment uses covers(), not contains(): sharing an edge is allowed.
    if not coverage.covers(boundary_poly):
        raise ValidationError(ErrorCode.OUT_OF_COVERAGE, "boundary")
    if site_poly is not None and not boundary_poly.covers(site_poly):
        raise ValidationError(ErrorCode.SITE_OUTSIDE_BOUNDARY, "site")

    c = (site_poly if site_poly is not None else boundary_poly).centroid
    return Site(
        boundary=boundary_poly,
        site=site_poly,
        area_m2=area,
        centroid=(c.x, c.y),
    )
