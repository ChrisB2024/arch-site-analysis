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
