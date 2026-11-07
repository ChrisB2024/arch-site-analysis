"""USGS 3DEP 1 m DEM window for a bbox → GeoTIFF, in the source grid (no resampling).

Tiles are cloud-optimized GeoTIFFs on S3, so rasterio reads just the window we need over
HTTP range requests instead of downloading ~400 MB tiles. The output keeps the source CRS
(NAD83 / UTM 18N, EPSG:26918) and vertical datum (NAVD88, meters). Reprojecting is M3's job.
"""

import math
from pathlib import Path

import rasterio
from rasterio.merge import merge
from rasterio.warp import transform_bounds

from sitekit.sources import http
from sitekit.sources.overture import Bbox
from sitekit.sources.registry import USGS_3DEP_PROJECT, USGS_TNM_API

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_USERAGENT": http.USER_AGENT,
    "GDAL_HTTP_MAX_RETRY": "3",
}


def tiles_for_bbox(bbox: Bbox) -> list[dict]:
    """Tiles of the pinned lidar project that intersect `bbox`, sorted by URL."""
    found = http.get_json(
        USGS_TNM_API,
        {
            "datasets": "Digital Elevation Model (DEM) 1 meter",
            "bbox": ",".join(str(v) for v in bbox),
            "prodFormats": "GeoTIFF",
            "max": "50",
        },
    )
    tiles = [
        {"url": http.check_url(item["downloadURL"]), "published": item["publicationDate"]}
        for item in found.get("items", [])
        if f"/Projects/{USGS_3DEP_PROJECT}/" in item["downloadURL"]
    ]
    if not tiles:
        raise http.FetchError(f"no {USGS_3DEP_PROJECT} tiles intersect {bbox}")
    return sorted(tiles, key=lambda t: t["url"])


def _snap(bounds: tuple[float, ...], transform) -> tuple[float, float, float, float]:
    """Expand bounds outward to whole source pixels, so merge copies pixels, never resamples."""
    x0, y0, res = transform.c, transform.f, transform.a
    left = x0 + math.floor((bounds[0] - x0) / res) * res
    right = x0 + math.ceil((bounds[2] - x0) / res) * res
    top = y0 - math.floor((y0 - bounds[3]) / res) * res
    bottom = y0 - math.ceil((y0 - bounds[1]) / res) * res
    return left, bottom, right, top


def extract(bbox: Bbox, out: Path) -> dict:
    tiles = tiles_for_bbox(bbox)
    with rasterio.Env(**GDAL_ENV):
        datasets = [rasterio.open(f"/vsicurl/{t['url']}") for t in tiles]
        try:
            first = datasets[0]
            if any(ds.crs != first.crs or ds.res != first.res for ds in datasets):
                raise http.FetchError("3DEP tiles disagree on CRS or resolution")
            bounds = _snap(transform_bounds("EPSG:4326", first.crs, *bbox), first.transform)
            mosaic, transform = merge(datasets, bounds=bounds, nodata=first.nodata)
            profile = {
                "driver": "GTiff",
                "width": mosaic.shape[2],
                "height": mosaic.shape[1],
                "count": 1,
                "dtype": "float32",
                "crs": first.crs,
                "transform": transform,
                "nodata": first.nodata,
                "tiled": True,
                "blockxsize": 256,
                "blockysize": 256,
                "compress": "deflate",
                "predictor": 3,  # floating-point predictor: much smaller elevation files
            }
            with rasterio.open(out, "w", **profile) as dst:
                dst.write(mosaic)
                dst.update_tags(VERTICAL_DATUM="NAVD88 (meters)", SOURCE_PROJECT=USGS_3DEP_PROJECT)
            crs = first.crs.to_string()
        finally:
            for ds in datasets:
                ds.close()
    return {
        "tiles": [t["url"].rsplit("/", 1)[1] for t in tiles],
        "published": sorted({t["published"] for t in tiles}),
        "crs": crs,
        "vertical_datum": "NAVD88 (meters)",
        "shape": [int(mosaic.shape[1]), int(mosaic.shape[2])],
    }
