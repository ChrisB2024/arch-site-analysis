# Golden site: Washington Park + James Street Commons, Newark

The Phase 1 reference site (spec §14). Every pipeline output is compared against files generated for this boundary, and Chris checks them in Rhino and AutoCAD.

| | |
|---|---|
| Boundary | `boundary.geojson`, 19 vertices, ≈ 0.383 km² |
| Contains | James Street Commons Historic District (NRHP 78001758, 1978, plus addendum NRHP 83001601) and Harriet Tubman Square, formerly Washington Park, renamed 2022 |
| Streets inside | Broad St, MLK Jr Blvd, University Ave, Washington St, Halsey St, James St, Central Ave (CR 508), Bleeker St, Orange St |
| Why this site | real NJIT studio territory (a 2021 studio worked on this district); towers next to rowhouses and churches; dense, irregular parcels; light rail; one block from Audible's HQ |

Rebuild the boundary from `sources/` with `make_boundary.py` (steps in its docstring).

## Sources and attribution

- `sources/njdep-historic-districts.geojson`: NJDEP Bureau of GIS, *Historic Districts* (`Features/Land/MapServer/57`), retrieved 2026-11-07. NJDEP asks that products using it credit **NJDEP GIS** as the source.
- `sources/osm-harriet-tubman-square.geojson`: OpenStreetMap way 259617397, retrieved via Nominatim 2026-11-07. **© OpenStreetMap contributors, ODbL 1.0.**

## Snapshot (`snapshot/`)

A frozen data extract for the boundary + 100 m, built once with:

```sh
uv run sitekit snapshot build --region packages/sitekit/tests/golden/washington-park/boundary.geojson \
  --name golden-washington-park --version 2026.11 --out <new dir>
```

| File | Content | Source (pinned) |
|---|---|---|
| `buildings.parquet` | 454 footprints, height/floors where known | Overture `2026-10-21.0` (OSM, Microsoft ML Buildings) |
| `roads.parquet` | 954 segments | Overture `2026-10-21.0` (OSM, TomTom) |
| `parcels.parquet` | 910 parcels, non-personal fields only (spec S10) | NJOGIS MOD-IV composite, data of 2026-08-18 |
| `dem.tif` | 1 m elevation, 1062 × 1250 px, NAD83 / UTM 18N, NAVD88 m | USGS 3DEP `NJ_NE6County_B23` (4 tiles) |
| `coverage.geojson` | Essex + Hudson, the validation coverage region | US Census TIGERweb |

`manifest.json` holds each file's sha256, plus each source's version, license and attribution. `sitekit snapshot verify` refuses any file that doesn't match. Never edit these files by hand: rebuild into a new directory instead.

## Expected output (`expected.json`)

What `sitekit run` produces for this site: layers, entity and vertex counts, bounding boxes, sample coordinates, units, origin and attribution, for both the DXF and the 3DM. `tests/test_golden.py` compares every run against it, to 1 mm.

When an output change is intended, re-record it and review the diff like code:

```sh
make golden-update
```
