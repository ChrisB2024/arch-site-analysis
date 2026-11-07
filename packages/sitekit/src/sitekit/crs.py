"""Coordinate helpers shared by snapshot builds and the pipeline (spec T2)."""

import shapely
from pyproj import Transformer

WGS84 = "EPSG:4326"
NEWARK_UTM = "EPSG:32618"  # WGS 84 / UTM zone 18N


def transformer(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def reproject(geom: shapely.Geometry, t: Transformer) -> shapely.Geometry:
    """Reproject any shapely geometry with a pyproj transformer (vectorized)."""
    return shapely.transform(geom, lambda xy: list(zip(*t.transform(*xy.T), strict=True)))
