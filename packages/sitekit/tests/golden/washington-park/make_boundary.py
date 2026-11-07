"""Rebuild boundary.geojson from the committed source geometries.

    uv run python packages/sitekit/tests/golden/washington-park/make_boundary.py

Steps: union the James Street Commons district (+ addendum) with Harriet Tubman Square, in
UTM 18N meters; grow by 15 m so the edge streets fall inside; simplify by 2 m; drop holes;
round to 7 decimals; orient CCW. The result is a polygon a student could plausibly draw.
"""

import json
from pathlib import Path

import shapely
from pyproj import Geod, Transformer
from shapely.geometry import Polygon, mapping, shape
from shapely.geometry.polygon import orient

HERE = Path(__file__).parent
GROW_M = 15
SIMPLIFY_M = 2.0


def _reproject(geom, transformer: Transformer):
    return shapely.transform(geom, lambda xy: list(zip(*transformer.transform(*xy.T), strict=True)))


def main() -> None:
    to_m = Transformer.from_crs(4326, 32618, always_xy=True)
    to_ll = Transformer.from_crs(32618, 4326, always_xy=True)
    parts = [
        shape(f["geometry"])
        for name in ("njdep-historic-districts.geojson", "osm-harriet-tubman-square.geojson")
        for f in json.loads((HERE / "sources" / name).read_text())["features"]
    ]
    merged = shapely.union_all([_reproject(p, to_m) for p in parts])
    grown = merged.buffer(GROW_M, join_style="mitre").simplify(SIMPLIFY_M, preserve_topology=True)
    if grown.geom_type != "Polygon":
        raise SystemExit(f"expected one polygon, got {grown.geom_type}")
    boundary = Polygon(grown.exterior)  # v1 boundaries have no holes
    boundary = orient(shapely.set_precision(_reproject(boundary, to_ll), 1e-7), sign=1.0)

    area, _ = Geod(ellps="WGS84").geometry_area_perimeter(boundary)
    out = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "name": "Golden site: Washington Park (Harriet Tubman Square) + "
                    "James Street Commons",
                    "area_m2_geodesic": round(abs(area), 1),
                    "vertices": len(boundary.exterior.coords) - 1,
                },
                "geometry": mapping(boundary),
            }
        ],
    }
    (HERE / "boundary.geojson").write_text(json.dumps(out, indent=1) + "\n")
    print(f"vertices={len(boundary.exterior.coords) - 1} area={abs(area) / 1e6:.3f} km²")


if __name__ == "__main__":
    main()
