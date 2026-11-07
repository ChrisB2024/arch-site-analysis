# Site analysis informant catalog

Source: Edward T. White, *Site Analysis: Diagramming Information for Architectural Design* (1983), as presented in Prof. Welty's slides (`~/Downloads/Site Analysis.pdf`, 49 slides). The book is copyrighted. We use its taxonomy (ideas); we never reproduce its figures or text.

Data rows marked **(verify)** are from memory. Confirm each one, then pin a version before use.

## White's method, summarized

- Treat the site as an active network of forces, not an inert plot.
- **Consequence triangle:** users, building and context all affect each other.
- **Workflow:**
  1. Document conditions for each influence.
  2. Refine the diagrams.
  3. Sketch design-response vignettes for each condition.
  4. Lay out site-use alternatives.
- **Diagram craft:** an initial, messy diagram becomes a refined one: simpler shapes, consistent arrowheads, a line-weight hierarchy, few tones, and every diagram aligned to the same base drawing and border.

## Tiers

- **A, Auto:** computed from open data with no student input.
- **B, Assisted:** computed, but needs student judgment (rate, pick, annotate).
- **C, Field:** only knowable from a site visit or interviews. The tool gives an empty, labeled layer for the student's observations and never fills it.

## Catalog: White diagram → tier → Newark-area data

| Influence | Diagram | Tier | Data |
|---|---|---|---|
| Location | City in region (distance rings, highways) | A | Overture/OSM, admin boundaries |
| | Neighborhood in city | A | Newark wards / neighborhoods (verify) |
| | Distances and travel times to related places | A | OSM network + NJ Transit GTFS → isochrones (verify) |
| | Site in neighborhood | A | basemap |
| Neighborhood context | Existing zoning | A | Newark zoning map / NJGIN municipal zoning (verify coverage) |
| | Existing uses | A | NJ tax records (MOD-IV) property class + Overture building use / places |
| | Projected future uses | B | Newark redevelopment plan areas (verify); student confirms |
| | Use of exterior space (parking, lawns, plazas) | B | OSM land use + student annotation |
| | Solid–void (figure-ground) | A | buildings + tree canopy |
| | Significant architectural patterns | B/C | Mapillary street imagery (CC BY-SA), year built; student sketches |
| | Nearby significant buildings | A | National Register, NJ Historic Preservation Office, Newark landmarks (verify) |
| Size and zoning | Lot dimensions and area | A | MOD-IV parcels |
| | Setbacks, height limit, buildable area, FAR | B | zoning rules per district, hand-encoded for Newark (hard) |
| Legal | Jurisdiction, future plans | B | redevelopment areas, university expansion |
| | Easements, covenants | C | deeds; not open data |
| Natural features | Contours | A | USGS 3DEP 1 m / NJ LiDAR |
| | Land features (high/low points, ridges, valleys, drainage) | A | terrain-derived: slope, flow direction, flow accumulation |
| | Vegetation | A/B | OSM trees, NJ land cover, canopy; species need a site visit |
| | Soil | A | USDA SSURGO (much of Newark is mapped as "urban land") |
| | Water, flood | A | FEMA flood maps (NFHL), NJDEP |
| Man-made features | Walls, curb cuts, hydrants, poles | B/C | sparse in OSM; site visit |
| Circulation | Vehicular patterns | A/B | road class, one-way, signals (OSM), NJDOT traffic counts (verify). Peak times need a site visit |
| | Pedestrian patterns | A/B | sidewalks, crosswalks, transit stops, walkshed. Observed behavior needs a site visit |
| Utilities | Location, capacity, depth | C | not public in NJ; OSM power lines only |
| Sensory | Views into / from / through the site | B | viewshed from the 3D model; student rates +/− |
| | View quality by position | B | same |
| | Points of interest | B | student picks |
| | Noise | A/B | modeled from road class + traffic volume, rail, EWR flight paths (FAA noise contours, verify). Measured dB needs a site visit |
| | Smell, touch | C | site visit |
| Human and cultural | Neighborhood population | A | Census ACS 5-year, block groups |
| | Negative activity | A/B | Newark / NJ crime open data (verify). Show only aggregated, never point-level |
| | Attitudes about the project and neighborhood | C | interviews |
| | Events, informal activities | B/C | event listings; site visit |
| Climate | Temperature, rainfall, snow, humidity by month | A | NOAA climate normals, Newark airport station (verify) |
| | Wind by season, peaks | A | EWR weather station / ERA5 → wind rose |
| | Sun path, solstice angles, shadows | A | computed |
| | Hazards | A | FEMA, NOAA |

## Diagram grammar (from White's craft section → our style system)

- **Symbol library:**
  - arrows: vehicular (weighted by traffic volume), pedestrian (dotted), wind (sweeping), view cones
  - zigzag noise bands
  - tree circles, dashed contours
  - +/− view markers, zone bubbles
- **Refinement rules:**
  - simplified geometry
  - one arrowhead family
  - line-weight hierarchy (site boundary heaviest)
  - capped tone count
  - every diagram on the same base and border
- **Editable output:** each symbol type goes on its own named layer (SVG group / DXF layer), so the student can redraw over it. In White's terms, the tool makes the refined diagram; the student refines it further and draws the responses.

## The gap this exposes

MassLabs draws data layers as **maps**. White's diagrams turn data into **arrows, zones and judgments**: traffic volume → arrow weight, noise model → zigzag band, viewshed → view cones. Generating that abstraction from data is the part nobody automates.

**Product rule:** the tool stops at refined condition diagrams. Design-response vignettes and site-use alternatives stay the student's work.
