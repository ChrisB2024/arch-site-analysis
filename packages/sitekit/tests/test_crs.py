"""CRS and origin tests (spec T2, §12): zone choice, rounding, local ↔ lon/lat round trip."""

import pytest
from pyproj import Transformer
from shapely.geometry import LineString, Point

from sitekit.crs import WGS84, Frame, utm_epsg

NEWARK = (-74.1733, 40.7439)


@pytest.mark.parametrize(
    ("lon", "lat", "epsg"),
    [
        (*NEWARK, "EPSG:32618"),
        (-74.03, 40.72, "EPSG:32618"),  # Jersey City
        (-78.0001, 40.0, "EPSG:32617"),  # just west of zone 18
        (-72.0, 40.0, "EPSG:32619"),  # a zone edge belongs to the zone east of it
        (151.21, -33.87, "EPSG:32756"),  # Sydney: southern hemisphere
        (180.0, 10.0, "EPSG:32660"),  # the antimeridian stays in zone 60
    ],
)
def test_utm_zone(lon: float, lat: float, epsg: str) -> None:
    assert utm_epsg(lon, lat) == epsg


def test_origin_is_the_centroid_rounded_to_a_whole_meter() -> None:
    frame = Frame.at(*NEWARK)
    e, n = Transformer.from_crs(WGS84, frame.crs, always_xy=True).transform(*NEWARK)
    assert all(isinstance(v, int) for v in frame.origin)
    assert abs(frame.origin[0] - e) <= 0.5
    assert abs(frame.origin[1] - n) <= 0.5


def test_origin_lonlat_is_local_zero() -> None:
    frame = Frame.at(*NEWARK)
    p = frame.from_lonlat(Point(frame.origin_lonlat))
    assert abs(p.x) < 1e-3 and abs(p.y) < 1e-3


def test_round_trip_within_a_millimeter() -> None:
    frame = Frame.at(*NEWARK)
    local = LineString([(-500.123, -400.456), (0, 0), (612.789, 333.001)])
    back = frame.from_lonlat(frame.to_lonlat(local))
    assert local.hausdorff_distance(back) < 1e-3


def test_local_axes_are_meters() -> None:
    frame = Frame.at(*NEWARK)
    a, b = frame.from_lonlat(LineString([NEWARK, (NEWARK[0], NEWARK[1] + 0.001)])).coords
    assert b[1] - a[1] == pytest.approx(111.0, rel=0.01)  # 0.001° of latitude ≈ 111 m
