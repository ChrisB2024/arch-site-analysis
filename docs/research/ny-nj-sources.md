# NY / NJ deep-dive data sources

Draft, 2026-10-23. Status column:
- **seen**: confirmed in a search result this session
- **verify**: from memory; check the portal, then pin a version before use

Nothing here is pinned yet. The sources table needs name, version, license, attribution and coverage for each row.

## Geometry (feeds the CAD core)

| Need | NYC | NJ | Status |
|---|---|---|---|
| Building footprints + height | NYC Planimetrics Building Footprints: roof height, ground elevation, BIN, BBL, construction year. DCP NYC 3D building massing model | Overture buildings (OSM + ML). No statewide height source; check NJ LiDAR-derived heights | seen (NYC) / verify (NJ) |
| True-width roads | NYC Planimetrics **Roadbed + Sidewalk polygons** (actual surveyed widths, no buffering needed). LION centerlines carry street width | OSM/Overture centerlines → buffer by `width`/`lanes`/class | seen (NYC, 2014 imagery; check for newer) / verify |
| Parcels | MapPLUTO (tax lots) | **Parcels and MOD-IV Composite of New Jersey** (NJOGIS, statewide boundaries joined to tax records) | seen |
| Terrain | USGS 3DEP 1 m DEM, NYC 2017 topobathy LiDAR | USGS 3DEP 1 m DEM, NJ LiDAR | verify |
| Zoning | NYC DCP zoning districts (GIS) | NJGIN "Municipal Zoning [New Jersey]" statewide layer (modified 2025-04-29). Compiled from municipalities, completeness unknown, county versions say "not an official zoning map" | verify (NYC) / seen (NJ) |

3DEP 1 m is a big upgrade over the brief's Copernicus GLO-30 (30 m), which is too coarse for contours on a 1 km² site. Keep GLO-30 as the fallback outside NY/NJ.

## Facts for the narrative

| Section | NYC | NJ | Status |
|---|---|---|---|
| History: designations | LPC individual landmarks + historic districts (GIS); LPC designation reports (PDF) | NJ Historic Preservation Office historic properties (NJDEP GIS) | verify |
| History: both states | National Register of Historic Places (NPS), USGS historical topo maps, Library of Congress Sanborn fire-insurance maps, Wikidata (CC0) | same | verify |
| History: maps and aerials | NYPL Map Warper georectified historic maps; NYC historic aerials (1924 onward) | NJ historic aerials (NJGIN) | verify |
| History: build-out | Year built from footprints / MapPLUTO | MOD-IV year built (field name not confirmed) | verify |
| People | Census ACS 5-year (block group), decennial census | same | verify |
| Economy | MapPLUTO assessed values, built FAR vs max FAR; DOF rolling sales; Overture places; LEHD LODES jobs | MOD-IV assessed values and sales (fields not confirmed); Overture places; LODES | verify |
| Mobility | MTA GTFS (subway, bus), PATH, Citi Bike | NJ Transit GTFS (developer license), PATH | verify |
| Climate | NOAA climate normals (Central Park, LGA, JFK, EWR stations), ERA5 | same (EWR, etc.) | verify |
| Environment / risk | FEMA NFHL flood zones, NYC stormwater flood maps, Street Tree Census, NYC 311 noise complaints | FEMA NFHL, NJDEP land use/land cover | verify |

## License flags

- **Wikipedia text** is CC BY-SA. Any paraphrase that reaches an export is share-alike. Prefer Wikidata (CC0) for facts.
- **NJ Transit GTFS** needs a developer registration; read its terms before redistributing.
- **NYPL / LoC items** carry rights per item. Use only items marked public domain.
- **US federal data** (Census, USGS, FEMA, NPS, NOAA) is public domain; attribute anyway.

## Sources found this session

- [Parcels and MOD-IV Composite of New Jersey (NJDEP metadata)](https://www.nj.gov/dep/gis/digidownload/metadata/html/Cad_parcel_mod4.html)
- [NJ Statewide Maps and GIS Data](https://www.nj.gov/state/bac/planning/mapping/statewide-maps/index.shtml)
- [NYC 3D model metadata (DCP)](https://www.nyc.gov/assets/planning/download/pdf/data-maps/open-data/nyc-3d-model-metadata.pdf)
- [NYC Planimetric Database: Elevation Points](https://catalog.data.gov/dataset/nyc-planimetric-database-elevation-points)
