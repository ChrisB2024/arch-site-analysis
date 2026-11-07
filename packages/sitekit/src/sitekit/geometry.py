"""M1: polygon validation and geodesic area (spec §5.2, T7).

The first code to touch untrusted input, so the rules are strict:
- Pure: same input → same output. No I/O, no clock, no randomness.
- Reject, never repair: a shape the student drew is never silently changed. Normalizing the
  winding direction is not a shape change; fixing a self-intersection would be.
- Cheap checks first: count vertices before building any geometry, so a 100k-vertex polygon
  is rejected in microseconds (spec §12 security tests).
- The only area function in the system (T7). The CLI, API and worker all call this module.

Chris implements this module (spec §15). `tests/test_geometry.py` defines "done".
"""

from dataclasses import dataclass
from enum import StrEnum

from shapely.geometry import Polygon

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

    TODO(chris):
    - pyproj.Geod(ellps="WGS84") has a method that takes a shapely geometry directly.
    - It returns a *signed* area; the sign depends on winding. What should a clockwise ring give?
    """
    raise NotImplementedError


def parse_polygon(geojson: object, *, field: str, limits: Limits) -> Polygon:
    """Untrusted GeoJSON → rounded shapely Polygon, or ValidationError(code, field).

    Covers the shape rules in spec §5.2 (`not_polygon` … `self_intersection`). Area and
    coverage are `validate`'s job.

    TODO(chris), in roughly this order, because order is part of the contract:
    1. Structure: a dict with type "Polygon" and a list of rings, each a list of [lon, lat]
       numbers. Anything else is `not_polygon`. Don't trust types: "1.0" is not a number,
       and neither is NaN.
    2. Count before you build: more than one ring → `has_holes`; too many vertices →
       `too_many_vertices`. Both checks are on plain lists, before shapely sees anything.
    3. Round every coordinate to COORD_DECIMALS, then check range (lon ±180, lat ±90),
       closure, and that at least 3 distinct vertices remain.
    4. Repeated consecutive vertices (after rounding) → `repeated_vertex`.
    5. Build the Polygon. Is it valid? `shapely.is_valid_reason` explains why not; a bowtie
       is `self_intersection`. Never call make_valid or buffer(0): those repair.
    6. Return it oriented counter-clockwise (shapely.geometry.polygon.orient).
    """
    raise NotImplementedError


def validate(
    boundary: object,
    *,
    site: object | None = None,
    limits: Limits = Limits(),  # noqa: B008  frozen dataclass: a shared default is safe
    coverage: Polygon,
) -> Site:
    """The one entry point callers use: parse both inputs, then check area and coverage.

    TODO(chris):
    - Parse `boundary` (field="boundary") and, if given, `site` (field="site").
    - Area limits use geodesic_area_m2 on the boundary: `too_small` / `too_large`.
    - The boundary must lie entirely inside `coverage`: `out_of_coverage`.
    - The site must lie inside the boundary: `site_outside_boundary` (field="site").
      Think about a lot that shares an edge with the boundary: is "inside" the right test?
    - centroid: of the site if given, else of the boundary (spec T2 uses it for the origin).
    """
    raise NotImplementedError
