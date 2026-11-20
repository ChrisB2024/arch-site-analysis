"""NJ Parcels + MOD-IV composite for a bbox → GeoParquet.

Spec S10: no personal data from tax records enters a snapshot. Only PARCEL_FIELDS are
requested, and the response is filtered again before writing, so a server that ignores
`outFields` can't leak owner names or mailing addresses into the files.
"""

import datetime
import json
import tempfile
from pathlib import Path

from sitekit.sources import http
from sitekit.sources.overture import Bbox, connect
from sitekit.sources.registry import NJ_PARCELS_LAYER, PARCEL_FIELDS, PARCEL_PERSONAL_FIELDS

PAGE = 1000

if set(PARCEL_FIELDS) & PARCEL_PERSONAL_FIELDS:
    raise RuntimeError("S10: a personal field is in the parcel allowlist")


def layer_version() -> str:
    """The data's last edit date, e.g. '2026-08-18'."""
    info = http.get_json(NJ_PARCELS_LAYER, {"f": "json"})
    ms = (info.get("editingInfo") or {}).get("dataLastEditDate")
    if not ms:
        return "unknown"
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.UTC).date().isoformat()


def only_allowed(properties: dict) -> dict:
    """S10 filter: keep allowlisted fields, in allowlist order, and nothing else."""
    return {name: properties.get(name) for name in PARCEL_FIELDS}


def fetch(bbox: Bbox) -> list[dict]:
    features: list[dict] = []
    while True:
        page = http.get_json(
            f"{NJ_PARCELS_LAYER}/query",
            {
                "geometry": ",".join(str(v) for v in bbox),
                "geometryType": "esriGeometryEnvelope",
                "inSR": "4326",
                "spatialRel": "esriSpatialRelIntersects",
                "outFields": ",".join(PARCEL_FIELDS),
                "returnGeometry": "true",
                "outSR": "4326",
                "orderByFields": "OBJECTID",
                "resultOffset": str(len(features)),
                "resultRecordCount": str(PAGE),
                "f": "geojson",
            },
        )
        if "error" in page:
            raise http.FetchError(f"parcel query failed: {page['error']}")
        batch = page.get("features", [])
        features += [
            {
                "type": "Feature",
                "properties": only_allowed(f["properties"]),
                "geometry": f["geometry"],
            }
            for f in batch
            if f.get("geometry")
        ]
        more = page.get("exceededTransferLimit") or page.get("properties", {}).get(
            "exceededTransferLimit"
        )
        if not batch or not more:
            return features


def extract(bbox: Bbox, out: Path) -> dict:
    features = fetch(bbox)
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "parcels.geojson"
        staged.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
        con = connect()
        columns = ", ".join(PARCEL_FIELDS)
        con.execute(
            f"""
            COPY (
                SELECT {columns}, geom AS geometry FROM ST_Read('{staged}')
                ORDER BY PAMS_PIN, ST_XMin(geom), ST_YMin(geom)
            ) TO '{out}' (FORMAT parquet, COMPRESSION zstd)
            """  # noqa: S608  columns are our own constants; paths are our temp files
        )
        written = set(con.read_parquet(str(out)).columns)
    leaked = written & PARCEL_PERSONAL_FIELDS
    if leaked:
        out.unlink()
        raise RuntimeError(f"S10 violation, file deleted: {sorted(leaked)}")
    return {"rows": len(features), "fields": list(PARCEL_FIELDS)}
