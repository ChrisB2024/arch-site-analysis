# MassLabs teardown

Observed 2026-10-23 on public, logged-out pages: masslabs-archi.com, /price, and the archimap, globee, colorgram and laserfish subdomains, including the archiMap app at /map. I did not log in, create an account or call their API.

Rule for using this: copy ideas and features, never their code, text, UI design or branding.

Two kinds of entry:
- **Observed**: what the pages show.
- **Inferred / suggested**: my reading or proposal. Check these before relying on them.

## 1. Company and offer (observed)

- Seoul company (Seongbuk-gu). One subscription covers all four tools: archiMap, Globee, Colorgram, LaserFish.
- UI in 12 languages, metric or imperial units.

| Plan | Price/mo | archiMap max area | Runs/mo | Site report |
|---|---|---|---|---|
| TRIAL (14 days, once at sign-up) | free | 1 km² | 10 | – |
| PLUS | $4.99 (also shown as $6.99) | 1 km² | 10 | – |
| PRO | $9.90 (also shown as $12.90) | 4 km² | 20 | yes |
| MAX | $14.90 (also shown as $17.90) | 9 km² | 30 | yes |

- Every plan exports 2D as PNG, SVG, DXF and PDF, and 3D as 3DM, SKP, RVT and STL.
- Prices exclude tax.

## 2. archiMap (the product that matters)

Marketing claims:
- "Site analysis in one minute"
- 195 countries, 100+ layers, 350+ datasets
- 2.5B buildings
- 8+ building data sources, 5+ parcel data sources
- "true-width roads", 3D terrain
- "credits the source of every piece of original building data"

### Observed stack

Map attribution reads: MapLibre, OpenFreeMap (positron style) / © OpenMapTiles, © OpenStreetMap, Overture Maps Foundation.

The SOURCE panel has three tabs (Buildings / Geography / Environment). It says building info "comes from a different source in each country — click a country on the map." The per-country list sits behind login, so I didn't see it.

There is a City of Chicago data disclaimer on the landing page.

### Core loop (observed)

1. Search for a place, then draw an area as a Circle (diameter), Rectangle (width × height) or Polygon (click to add points; double-click or Enter to finish).
2. **Load info**. This spends one monthly run and needs a login. If a national provider blocks the request, an ERROR message appears.
3. Set the date and time: period (annual / monthly / daily), season (winter solstice / summer solstice / equinoxes), date, and a time slider. These drive sun path, shadow and sunlight hours.
4. Style ~150 layers: toggle, reorder by drag, edit color, line and pattern, rename. Colorgram palettes can be applied as a style. Users can save and load styles.
5. View in 2D or 3D, light or dark theme. Cameras: perspective, axonometric, 2-point and 1-point perspective.
6. Use the diagram tools: **Diagram, Explode, Ratios, Analysis, Laser cutting (beta), Section, Site report**. I saw names only. My guesses at behavior: Explode is an exploded axonometric of the layers, Ratios shows land-use or FAR/BCR breakdowns, Section cuts a site section.
7. Export with **EXPORT 2D** and **3D Modeling**. Projects can be saved and uploaded.

### Full layer tree (observed, group → layers)

- **Base**: Grid, Area, Site, Screen
- **Text**: Road, Place, Country, Water, Peak height, Airport
- **Boundary**: Admin boundary (Country, State, County, District), Maritime boundary
- **Environment (17)**: Wind, Sun path, View, Shadow, Sunlight hours, Solar radiation, Thermal comfort, Sky view factor, Slope, Traffic noise, Traffic congestion, Walkshed, Flood, Surface temperature, Vegetation (NDVI), Population density, Trees
- **Building info (8)**: Building use, Floors, Households, Year built, FAR, BCR, Building height, Footprint area
- **Businesses**: Restaurants, Cafés & bars, Retail, Personal services, Health, Education, Finance & real estate, Offices & professional, Hotels, Culture & leisure, Automotive
- **Facilities**: Stops & stations, Education, Health, Culture, Worship, Civic, Leisure, Vehicles, Sites
- **Infrastructure**: Power plants, Generators, Substations, Transmission towers, Utility poles, Communication towers, Power lines
- **Building**: Building
- **Traffic**: HD road map, Tunnel, Ferry, Elevated road, Railway bridge, Tram, Subway, Bridge line, Bridge, Footbridge, Ramp, Cycleway, Steps, Cable car / Lift, Railway, Motorway (line), Motorway, Road (line), Road, Footpath (line), Railway, Runway, Pier
- **Cadastre**: Parcel, Zoning, Land category, Parcel area, Land value, Sale price
- **Contour**: Elevation label (m), Contour lines, Bathymetric contours, Depth label (m)
- **Water**: Canal, Stream, River line, Drain, Swimming pool, Sea, River, Lake, Pond
- **Green**: Woods, Grass, Farmland, Wetland, Sand, Glacier, National park, Protected area, Park, Recreation ground, Nature reserve, Historic district, Cemetery
- **Background**: Satellite, Default

Every group except Base has a Caption toggle and a caption format.

### Inferred: depth looks Korea-first

Four layers are classic Korean government datasets:
- "HD road map" (NGII precision road map)
- Households and Year built (the national building register, 건축물대장)
- Land value (official land price, 공시지가)
- Sale price (real-transaction price, 실거래가)

Chicago is the only other city named. My read: deep in Korea and a few cities, and only OSM/Overture-deep everywhere else.

## 3. Other tools (observed)

- **Globee**: a 3D globe of world datasets. The landing page lists no layers.
- **Colorgram**: a 5-color palette generator (space bar to generate).
  - Style filters: Auto, Concrete, Brick, Wood, Metal, Mono, Soft, Light, Dark, Warm, Cold, Pastel, Vintage, four seasons, Earth, Nature, Sky, Sea, Sunset, Night.
  - Exports: HEX, CSS, link, PNG, ASE.
  - A sample library of about 120 palettes.
- **LaserFish**: a Rhino plugin that makes laser-cut drawings "in under 3 minutes".
  - Regenerates walls from material thickness.
  - Adds kerf engraving so curved surfaces can bend.
  - Splits concave and convex surfaces at inflection points.
  - Line roles by color: outline pink, inner line red, engrave blue.
  - Numbered 3D assembly model.
  - Handles terrain / site models.

## 4. Rebuild map: archiMap feature → open source (suggested)

Difficulty is rough: **E** easy, **M** medium, **H** hard.

| Feature | Open source / method | License note | Diff. |
|---|---|---|---|
| Basemap | OpenFreeMap + MapLibre | OSM ODbL, OpenMapTiles attribution | E |
| Buildings, height, floors, use | Overture buildings (OSM + ML footprints, ~2.5B) | ODbL | E |
| Households, year built | National registries only: Korea building register, NYC PLUTO, Chicago | per source | M per country |
| Roads, rail, paths, bridges, tunnels | Overture transportation / OSM | ODbL | E |
| True-width roads | OSM `width`/`lanes` → buffer; national HD maps where open | ODbL / per source | M |
| Parcels, zoning, land value, sale price | National/city open data: VWorld (KR), MapPLUTO (NYC), Chicago | per source | M per country |
| POIs (businesses, facilities) | Overture places | CDLA-Permissive-2.0 | E |
| Infrastructure | OSM `power=*`, `man_made=*` | ODbL | E |
| Water, green, admin boundaries | Overture base / divisions, OSM | ODbL | E |
| Contours, slope | Copernicus DEM GLO-30 → GDAL contour / slope | free incl. commercial, attribution | E |
| Bathymetry | GEBCO grid | attribution | E |
| Sun path, shadow, sunlight hours | Computed: solar position (NOAA SPA / pvlib) + ray casting on extruded buildings | n/a | M |
| Sky view factor, view | Computed from buildings + DEM | n/a | M |
| Solar radiation | Computed sky model, or NASA POWER / PVGIS climate inputs | free | M |
| Wind | ERA5 reanalysis → wind rose; Global Wind Atlas | Copernicus licence; CC BY 4.0 | M |
| Thermal comfort | Copernicus ERA5-derived UTCI dataset | Copernicus licence | M |
| Surface temperature | Landsat 8/9 thermal band (LST) | public domain | M |
| Vegetation (NDVI) | Sentinel-2 | free, open | M |
| Trees | OSM trees, city inventories, Meta/WRI 1 m canopy height | ODbL / CC BY 4.0 | M |
| Population density | WorldPop, GHSL | CC BY 4.0 | E |
| Flood | JRC global flood hazard maps + national maps | CC BY 4.0 | M |
| Walkshed | OSM network + isochrones (pgRouting / Valhalla) | ODbL | M |
| Traffic noise | Modelled from road class and speed (simplified CNOSSOS-EU), or EU END noise maps | n/a / per source | H |
| Traffic congestion | No good free global source; local ITS open data only | per source | H |
| Satellite background | Sentinel-2 cloudless (EOX). Later years are non-commercial; check before use | check | M |
| Export PNG / SVG / PDF | Server render (matplotlib / cairo) or client SVG | n/a | E |
| Export DXF | ezdxf | MIT | E |
| Export 3DM | rhino3dm | MIT | E |
| Export STL | trimesh | MIT | E |
| Export SKP | SketchUp C SDK (license terms) or DXF route | check | H |
| Export RVT | No open writer; Autodesk APS (paid) or IFC (IfcOpenShell) as the open stand-in | — | H |

## 5. Gap: brief MVP vs. real archiMap

| | Brief MVP | archiMap |
|---|---|---|
| Area | 1 km² polygon | circle / rect / polygon, up to 9 km² |
| Layers | footprints, roads, parcels (2 cities), contours | ~150 across 16 groups |
| Environment | phase 4 (sun, shadow, wind) | 17 analyses, time-controlled |
| Building attributes | height only | 8 attributes |
| Diagrams | figure-ground, 3 presets | fully restylable layers + 7 diagram tools |
| Exports | DXF, 3DM, SVG/PNG/PDF | + SKP, RVT, STL |
| Site report | — | PRO+ |
| Accounts / plans | stub | trial + 3 tiers |
