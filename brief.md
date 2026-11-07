# Brief: clean-room rebuild of an architecture site-analysis tool

## Context
Reference product: MassLabs (masslabs-archi.com), a Seoul startup with one student subscription covering four tools:
- archiMap: user outlines an area anywhere → buildings, parcels, roads, terrain, environmental analysis → diagrams (PNG/SVG/DXF/PDF) and a 3D site model (Rhino 3DM; SketchUp via DXF). Plans cap area per run (1/4/9 km²) and runs per month (10/20/30).
- Globee: 3D globe of 50+ open world datasets. Colorgram: palette generator. LaserFish: Rhino plugin that turns models into laser-cut sheets.
From their public pages: MapLibre GL, OpenFreeMap tiles, Supabase, Next.js on Vercel, and almost entirely open data. The value is curation and clean CAD export, not the data.

Clean-room rule: never fetch, scrape or call any masslabs-archi.com page, asset, script or API. Build only from original open datasets.

## MVP scope: archiMap's core loop
User draws a polygon up to 1 km² and gets, in under ~60 s:
1. DXF: footprints, road edges, parcels (where available), contours, site boundary, on named layers.
2. 3DM: buildings extruded by height, sitting on a terrain mesh.
3. Figure-ground diagram as SVG/PNG/PDF in one of 3 style presets.
Out of scope: payments (stub plans), globe, palettes, Rhino plugin, mobile.

## Stack
- web: Next.js, MapLibre GL v5, terra-draw, OpenFreeMap basemap
- api: FastAPI, Pydantic, async SQLAlchemy, Alembic, Postgres + PostGIS
- worker: ARQ on Redis; DuckDB (spatial), shapely 2, pyproj, rasterio/GDAL, ezdxf, rhino3dm
- infra: Docker Compose, MinIO for files, GitHub Actions, pytest. No AWS/GCP accounts.

## Data (pin every version)
- Buildings + roads: Overture Maps GeoParquet, read by bbox from the public bucket with DuckDB. Height fallback: height → num_floors × 3.2 m → class default.
- Road width: buffer centerlines by width/lanes when tagged, else class defaults.
- Terrain: Copernicus DEM GLO-30.
- Parcels: NYC MapPLUTO and Chicago open data to start.
- A sources table records name, version, license, attribution text and coverage for each dataset.
- Cache by bbox; if remote reads break the 60 s budget, pre-extract a few metros locally.

## Pipeline
validate polygon → server-side area + quota check → fetch layers by bbox → clip to polygon → reproject to local UTM → shift origin to site centroid → build contours, road buffers, extrusions on DEM base heights → write DXF / 3DM / SVG → embed attribution → store, return signed URLs.

## Contracts
- POST /projects {name, boundary: GeoJSON Polygon}
- POST /projects/{id}/runs {layers[], formats[], style} → 202 {run_id}
- GET /runs/{id} → {status, progress, artifacts[], sources[]}
- GET /usage → {runs_left, max_area_km2}
- GET /sources?bbox= → coverage and licenses
Tables: users, plans, projects, runs, artifacts, usage_events, sources.

## Invariants
1. Attribution: every export credits each source used. OSM/Overture data is ODbL; share-alike applies to any derived database we publish.
2. Quotas: enforced server-side before enqueue; area computed on the server in an equal-area CRS, never taken from the client.
3. Coordinates: meters, local origin at the site centroid, CRS and offset written into the file.
4. Determinism: same polygon + options + pinned data → same geometry.
5. Geometry: valid, clipped to the boundary, no slivers.
6. Security: polygon validation (vertex cap, self-intersection, area), auth on every route, per-user isolation, expiring signed URLs, rate limits, no user-controlled paths, secrets from env.
7. Runs are idempotent, retry-safe and time-limited.

## Phases
0. Monorepo scaffold (apps/web, services/api, services/worker), Compose (PostGIS, Redis, MinIO), CI.
1. CLI first: polygon.geojson → DXF + 3DM, with golden-file tests on a fixed few-block site. I verify the files in Rhino before phase 2.
2. API + worker + web map: draw, run, status, download, quotas.
3. Diagram presets, parcels for 2 cities, true-width roads.
4. Environment: sun path, solstice shadows, ERA5 wind rose.

## Acceptance (MVP)
- 1 km² site → DXF + 3DM in under 60 s at p95.
- DXF opens cleanly in AutoCAD and Rhino with named layers, meter units and a local origin.
- Every export carries attribution; over-quota and invalid polygons are rejected, with tests.

## How to work
Before any code, write SPEC.md expanding this brief (invariants, contracts, data model, test plan, open questions) and stop for my review. Then go phase by phase; don't start the next phase until the current one's tests pass.