"""Coordinate helpers shared by snapshot builds and the pipeline (spec T2).

A run computes in one local frame: meters in the site's UTM zone, shifted so the site
centroid (rounded to a whole meter) sits at 0,0. CAD programs lose precision far from 0,0,
and UTM eastings near Newark are ~570 000 m. Z is never shifted: contours keep true
elevation.
"""

from dataclasses import dataclass

import shapely
from pyproj import Transformer

WGS84 = "EPSG:4326"
NEWARK_UTM = "EPSG:32618"  # WGS 84 / UTM zone 18N

# NAD83 / UTM 18N (the 3DEP DEM's CRS) is treated as WGS 84 / UTM 18N. PROJ's default
# NAD83 → WGS 84 transformation (EPSG:1188) is a null shift too. The two datums differ by
# about 1 m here, which is below the accuracy of the building and road data.
SAME_GRID = {"EPSG:26918": "EPSG:32618"}


def transformer(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def reproject(geom: shapely.Geometry, t: Transformer) -> shapely.Geometry:
    """Reproject any shapely geometry with a pyproj transformer (vectorized)."""
    return shapely.transform(geom, lambda xy: list(zip(*t.transform(*xy.T), strict=True)))


def utm_epsg(lon: float, lat: float) -> str:
    """The WGS 84 / UTM zone containing a point, e.g. 'EPSG:32618' for Newark.

    Standard 6° zones. Norway's and Svalbard's exceptions are ignored: v1 covers NJ only.
    """
    zone = min(int((lon + 180) // 6) + 1, 60)
    return f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


@dataclass(frozen=True)
class Frame:
    """A run's local coordinate frame (spec T2)."""

    crs: str  # the UTM zone, e.g. "EPSG:32618"
    origin: tuple[int, int]  # UTM easting, northing (m) of local 0,0

    @classmethod
    def at(cls, lon: float, lat: float) -> "Frame":
        """The frame for a site centroid: its UTM zone, origin rounded to the nearest meter."""
        crs = utm_epsg(lon, lat)
        e, n = transformer(WGS84, crs).transform(lon, lat)
        return cls(crs, (round(e), round(n)))

    @property
    def origin_lonlat(self) -> tuple[float, float]:
        lon, lat = transformer(self.crs, WGS84).transform(*self.origin)
        return (lon, lat)

    def from_lonlat(self, geom: shapely.Geometry) -> shapely.Geometry:
        e, n = self.origin
        t = transformer(WGS84, self.crs)

        def to_local(xy):
            x, y = t.transform(*xy.T)
            return list(zip(x - e, y - n, strict=True))

        return shapely.transform(geom, to_local)

    def to_lonlat(self, geom: shapely.Geometry) -> shapely.Geometry:
        e, n = self.origin
        t = transformer(self.crs, WGS84)
        return shapely.transform(
            geom, lambda xy: list(zip(*t.transform(xy[:, 0] + e, xy[:, 1] + n), strict=True))
        )
