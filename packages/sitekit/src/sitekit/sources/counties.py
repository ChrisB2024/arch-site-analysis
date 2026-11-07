"""Coverage region (Essex + Hudson counties) → GeoJSON polygon used by M1's `out_of_coverage`.

Simplified by 5 m, then grown by 50 m, so simplification can never cut off a real part of
either county. Coverage only gates which sites we accept, so being slightly generous is
safe; being stingy would reject valid sites near the county line.
"""

import datetime
import json
from pathlib import Path

import shapely
from shapely.geometry import mapping, shape

from sitekit.crs import NEWARK_UTM, WGS84, reproject, transformer
from sitekit.sources import http
from sitekit.sources.registry import COVERAGE_COUNTY_GEOIDS, TIGER_COUNTIES_LAYER

SIMPLIFY_M = 5
GROW_M = 50


def extract(out: Path) -> dict:
    geoids = ", ".join(f"'{g}'" for g in COVERAGE_COUNTY_GEOIDS)
    found = http.get_json(
        f"{TIGER_COUNTIES_LAYER}/query",
        {
            "where": f"GEOID IN ({geoids})",
            "outFields": "GEOID,NAME",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson",
        },
    )
    features = sorted(found["features"], key=lambda f: f["properties"]["GEOID"])
    names = [f["properties"]["NAME"] for f in features]
    if len(features) != len(COVERAGE_COUNTY_GEOIDS):
        raise http.FetchError(f"expected {len(COVERAGE_COUNTY_GEOIDS)} counties, got {names}")

    to_m, to_ll = transformer(WGS84, NEWARK_UTM), transformer(NEWARK_UTM, WGS84)
    merged = shapely.union_all([reproject(shape(f["geometry"]), to_m) for f in features])
    region = merged.simplify(SIMPLIFY_M, preserve_topology=True).buffer(GROW_M)
    region = shapely.set_precision(reproject(region, to_ll), 1e-7)
    out.write_text(
        json.dumps(
            {
                "type": "Feature",
                "properties": {
                    "counties": names,
                    "geoids": list(COVERAGE_COUNTY_GEOIDS),
                    "simplify_m": SIMPLIFY_M,
                    "grow_m": GROW_M,
                },
                "geometry": mapping(region),
            }
        )
        + "\n"
    )
    return {
        "counties": names,
        "version": f"TIGERweb current, retrieved {datetime.date.today().isoformat()}",
    }
