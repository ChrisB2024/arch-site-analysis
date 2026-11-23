# archiMap rebuild: v1 spec

Status: **approved** by Chris 2026-11-06; amended during Phase 0 (see the last four rows of §2, and §16-20, §16-21) and Phase 1 (§7 data notes and fallback chains, §5.5 geometry by format, §8 step 4 clipping, §9 M3, §16-22) and Phase 2 (§4.1 transition function and expiry, §6.1 `missing` check, §5.4 and §9–§11 Postgres-backed queue, §5.3 auth, body cap and snapshot mount, §6.1 extra checks and auth tables, §10.3 worker column grants, §14 Phase 1 sign-off, §16-23; §5.3 run routes before Phase 3, idempotency keys, §16-34; S5 and §16-20 downloads through the API; §10.3 worker may insert `sources`; 2026-11-12 UX pass: §5.2 data area, `GET /coverage`, `GET /projects/{id}/runs`, run fields, download names; 2026-11-12 lots: §5.6, `/lots` routes, S10, M13, §16-3 resolved, §16-35 to §16-37; 2026-11-12 hosting: §2, S6, S11, S12, §10.1, §10.3, §16-14 resolved, §16-38 to §16-41; 2026-11-12 data: the hosted snapshot `newark-downtown`, fetched from the bucket, §5.2, §7, M8, M9, §10.2, §16-22, §16-35, §16-37 measured, §16-42; 2026-11-12 reaper and expiry: §4.1 rules, §10.3, §14; 2026-11-12 test suites: §12 integration and security, where each is tested; 2026-11-13: §14 Phase 2 exit; 2026-11-13 first student test: P1, §5.5 3DM credit line, lot labels, draped linework, rail and path layers, §7 condo units, §8 step 8, §16-43 to §16-46; 2026-11-13 viewer check: §5.5 opening view and Rhino 7 file format, license text without internal notes) and Phase 3 (§14 build order, assumption A2; §5.7 diagrams and solid–void, §9 M5 and M6, §15, §16-47 to §16-51; §5.7 sheets and presets; §8 step 6 and options; 2026-11-20 sheets end to end: §5.1 `--layers` / `--style`, §5.3 diagram runs and sheet downloads, §6.1 `artifacts.layer`); brief-guided analysis added as Phase 4 on 2026-11-11 (P4, §14, §15, §16-26 to §16-33, §17); 2026-11-20: §14 Phase 1 sign-off and merges, solid–void review; 2026-11-20 LiDAR heights: §7 `usgs-3dep-lpc`, `lidar.parquet` and the height chain, §12, §14, §15, §16-59 to §16-61; 2026-11-20 ideas: area context from live services and a phone flow, as Phases 5 and 6 (§1, §14, §16-52 to §16-58, §18).
Inputs: `brief.md`, `docs/research/masslabs-teardown.md`, `docs/research/ny-nj-sources.md`, `docs/research/site-analysis-taxonomy.md`, `docs/research/brief-guided-analysis-framework.md`.

Rule for everything below: anything unresolved lives in §16 Open questions. Where a default was needed to keep going, it is marked **(default, §16-n)**.

---

## 0. Problem

> NJIT 4th-year, 5th-year and M.Arch students starting a studio project on a Newark-area site currently gather each informant from scattered sources and diagram it by hand, and this eliminates it by turning a drawn site into data-backed informant diagrams and a CAD/3D site model in minutes, while the student keeps the judgment and the design response.

**Assumption A1.** Today's workflow is slow and produces thin analysis. This was not validated with users (Chris's call, 2026-10-25); usage will validate it:

| Metric | Definition | Target |
|---|---|---|
| Activation | share of signed-up students who finish a run and download a file | ≥ 50% (default, §16-13) |
| Retention | share who run a second project in a later studio or semester | ≥ 30% (default, §16-13) |
| Kill signal | high activation, near-zero retention | the outputs aren't reaching boards: interview students before building more |

**Causality chain.** Better-grounded boards for less effort → reuse every studio → word of mouth inside NJIT → paid plans.

---

## 1. Scope

What one run gives the student:

| # | Deliverable | Formats |
|---|---|---|
| 1 | **Site base**: analysis boundary, site lot, buildings (footprints + massing on terrain), roads (edges + centerlines), parcels, contours, terrain | DXF, 3DM |
| 2 | **Solid–void** (figure-ground) | SVG, PNG, PDF |
| 3 | **Zoning + existing uses** | SVG, PNG, PDF |
| 4 | **Circulation**: vehicular arrows weighted by traffic volume, pedestrian network, transit stops | SVG, PNG, PDF |
| 5 | **Climate**: sun path, shadows at solstices and equinox (9:00 / 12:00 / 15:00), wind rose | SVG, PNG, PDF |

- **Field-only informants** (White's tier C, see taxonomy) ship as **empty, labeled layers** in every format, ready for the student's site-visit notes. The list of layers is in §16-18.
- **Coverage:** Essex County + Hudson County, NJ. Sites outside are rejected (default, §16-1).
- **Area:** up to 1 km² per run (plan stub).
- **Out of scope for v1:**
  - payments (plans are stubbed)
  - views, noise, demographics, landmarks, travel times (planned for Phase 5, §18.1)
  - LiDAR heights (see the decision rule in §14)
  - renders, AI narrative
  - Globee, Colorgram, LaserFish
  - mobile (a phone flow is planned as Phase 6, §18.3)
  - SKP / RVT / STL export

---

## 2. Changes from `brief.md`

| Brief said | v1 spec says | Why |
|---|---|---|
| Parcels: NYC MapPLUTO + Chicago | NJ MOD-IV statewide parcels | target is NJIT / Newark |
| Terrain: Copernicus GLO-30 | USGS 3DEP 1 m | 30 m is too coarse for contours on a 1 km² site; coverage is NJ only |
| Units: meters | compute in meters, export in **m or ft** (default ft, §16-2) | US studios draw in feet |
| Sun, shadows, wind in phase 4 | in v1 (phase 3) | climate is one of the 5 v1 diagrams |
| Wind: ERA5 | NOAA hourly observations at Newark Liberty (EWR); ERA5 as fallback | a measured station sits next to every v1 site |
| Remote reads by bbox, cache | **pre-extracted regional snapshot**; runs never touch the network | 2 counties is small; meets 60 s, makes determinism easy, removes most "source down" failures |
| Figure-ground in 3 presets | four White-style condition diagrams in 3 presets | taxonomy research |
| Run: `status, progress` | full state machine incl. `partial`, `expired`; hold-based quota | §4 |
| Tables: 7 | + `run_sources` | runs must record which source versions they used |
| `SPEC.md` | `docs/specs/00-v1-spec.md` | one numbered folder for all specs |
| Files in MinIO | **SeaweedFS** (S3-compatible, Apache-2.0) | MinIO stopped publishing community images; storage code speaks plain S3, so the store can change again by config |
| MapLibre GL v5 | **MapLibre GL 6** | every v5 release has a critical XSS sanitizer bypass (GHSA-jrc7-96c5-q579), fixed only in 6.4.1+ |
| (Postgres version unstated) | Postgres 18 + PostGIS 3.6 (`imresamu/postgis`) | current stable; the official `postgis/postgis` images are amd64-only, this multi-arch build runs the same image on Apple Silicon and CI |
| (hosting unstated) | **Railway** for the API, worker, Postgres + PostGIS and file storage; **Vercel** for the web app (Chris, 2026-11-12, §16-14) | stop running everything on the laptop; each half on a host built for it |
| Files in SeaweedFS (row above) | hosted: a **Railway Bucket** (private, S3-compatible); SeaweedFS stays for the local stack | nothing to run or back up; storage code still speaks plain S3. Cost: one read-write key for API and worker (§10.3) |
| Job queue | ARQ + Redis (brief, Phase 0) → **the `runs` table** (Phase 2, Chris 2026-11-11) | the job and the run are one row: submitting *is* enqueueing, so a run can't exist without its job or the reverse; Redis and ARQ (maintenance mode) are removed |

---

## 3. Invariants

Rules the code must never break. Each has at least one test in §12.

### Technical

- **T1 Determinism.** Same boundary + site + options + snapshot version ⇒ same geometry (to 1 mm) and same diagram content. No wall-clock time, randomness or unordered iteration may reach pipeline output.
- **T2 Coordinates.**
  - Geometry is computed in meters in the site's UTM zone (Newark: EPSG:32618).
  - Exports use the run's unit.
  - XY origin = site centroid, rounded to the nearest whole meter.
  - Z stays true elevation (NAVD88), so contours read real heights.
  - CRS, origin offset (UTM meters and lon/lat) and unit are written into every file.
- **T3 Geometry.** Every exported geometry is:
  - valid
  - clipped to the boundary
  - snapped to a 1 mm grid
  - free of slivers (after clipping, pieces < 0.5 m² or < 0.1 m wide are dropped; line pieces < 0.1 m long too)
- **T4 Run states.** Only the transitions in §4.1 can happen. A status change and its artifact rows commit in one transaction.
- **T5 Runs** are:
  - idempotent: a re-run writes the same storage keys
  - retry-safe: only the current attempt can commit
  - time-limited: hard limit 300 s; target p95 ≤ 60 s
- **T6 One source of truth per fact.** Quota is derived from `runs`. `usage_events` is an append-only audit log, never read to decide anything.
- **T7 Server-side area.** Area is computed geodesically on WGS84 by **one** shared function, used by CLI, API and worker. A client-supplied area is never trusted.

### Product

- **P1 Attribution.** Every export credits every source used, visibly (on the drawing or sheet) and in file metadata. A 3DM shows one short credit line; its full credits are on Meta layers that are switched off when the file opens (§5.5, §16-43).
- **P2 Honest about limits.**
  - A missing layer is listed on the run and printed on the export, with its reason.
  - Estimated values are marked as estimated (e.g. estimated heights on their own layer).
  - Field-only informants are empty layers, never filled with guesses.
- **P3 Failures are free.** A failed run never costs a credit. Holds are released on failure; `succeeded` and `partial` runs are charged.
- **P4 Conditions only; the student decides.** (Rewritten 2026-11-11 for Phase 4. It used to say the tool never chooses which informants matter.)
  - The tool draws site conditions and never draws a design response.
  - The tool may propose which influences matter (defaults from the site's data, §17.3), always marked as a draft. The student sets the final weights.
  - The tool never records an observation or a judgment the student didn't make (§17.5).
- **P5 Visible state.** The student always knows a run's state: progress while running, a plain-language reason on failure.
- **P6 CAD-clean.** Exports open cleanly in Rhino 8 and AutoCAD with named layers, stated units and a local origin.

### Security

- **S1 Auth.** Every route except `/health`, `/health/ready` and the sign-up / log-in / verify / reset routes requires a verified, logged-in user. Authorization is enforced in the API, never in the UI.
- **S2 Isolation.** The user id comes only from the session, and every query is scoped to it. A resource the user doesn't own returns **404**.
- **S3 Validation.** All input is validated at the API boundary: polygons (§5.2), names, enums, sizes. A validation failure returns 422 with a code, never a 500.
- **S4 No user-controlled paths.** Storage keys are built only from server-generated ids. User input never reaches a file path, URL or shell.
- **S5 Downloads** are streamed through the API to the logged-in owner only, and only for `succeeded` / `partial` runs. The file store is never reachable from a browser, so there is no link to leak or expire (resolved 2026-11-11, §16-20).
- **S6 Rate limits** per user and per IP on run submission and auth routes, and per session on the lot routes (numbers: §16-39). Over a limit: 429 `rate_limited` with `Retry-After`. Counters live in the API process (default, §16-24).
- **S11 No shared caching.** The web app is served through a CDN that honours the origin's cache headers. Every API response carries `Cache-Control: no-store` unless the route sets its own, so one student's data can never be cached and served to another.
- **S12 One way in.** Hosted, the API has a public address, but answers only requests forwarded by the web app's proxy, which adds a shared secret (`X-Archimap-Proxy`). Anything else is 403 `direct_access`, except `/health` and `/health/ready` for the host's checks. Only behind that secret does the API trust the client address the proxy forwards, for S6.
- **S7 Secrets** come from the environment and are never logged. Each service gets least-privilege credentials (§10.3).
- **S8 Untrusted text.**
  - Remote data and our own exports are untrusted text: names are escaped before entering SVG/DXF/PDF.
  - Fetch URLs come only from the pinned manifest.
- **S9 Dependencies** are pinned with lockfiles and audited in CI.
- **S10 No personal data from tax records.** Of a tax record, the API sends a student only the lot's street address, municipality, block and lot (§5.6): never values, sale prices or the facility type, which can describe the owner. Parcel snapshots request only an allowlist of fields. Owner names, owner mailing addresses and deed references are never requested or written, and are filtered again even if a server returns them.

---

## 4. State machines and lifecycles

### 4.1 Run

States: `queued`, `running`, `succeeded`, `partial`, `failed`, `expired`.

| From | Event | To | Effect |
|---|---|---|---|
| — | submit; polygon valid, quota OK | `queued` | run row + hold in one transaction. The row is the job: nothing else to enqueue |
| — | submit; invalid / over quota / rate-limited | — | 422 / 403 / 429; **no row**; security event logged |
| `queued` | worker claims (oldest first, `FOR UPDATE SKIP LOCKED`) | `running` | `attempt += 1`, `started_at`, `heartbeat_at` |
| `running` | all requested layers built, files stored | `succeeded` | artifact rows + status in one transaction; charged |
| `running` | required layers built, ≥ 1 optional layer missing | `partial` | `missing[]` set; charged |
| `running` | required layer fails, hard timeout, or unhandled error | `failed` | `error_code` set; hold released |
| `running` | worker lost, `attempt < 3` | `queued` | set by the reaper; any worker may claim it again |
| `running` | worker lost, `attempt = 3` | `failed` | `error_code = worker_lost`; hold released |
| `failed` | student retries | *(new run)* | new row with `retry_of`; normal submit rules |
| `succeeded` / `partial` | 30 days after `finished_at` | `expired` | files deleted first, then status set; row kept |

Rules:

- **Required layers:** boundary, buildings, terrain. Everything else is optional.
- **Final states:** `succeeded`, `partial`, `failed`, `expired`. The only exit is `succeeded` / `partial` → `expired`.
- **Counted against the monthly quota:** `queued`, `running`, `succeeded`, `partial`, `expired`. An expired run was already charged.
- **Worker lost:** `heartbeat_at` older than 30 s while `running`. The reaper checks every minute.
- **Where the reaper and expiry run:** in every worker, once a minute between runs (`worker/sweep.py`), so there is no extra service. Several workers sweeping at once is safe: rows are taken `FOR UPDATE SKIP LOCKED`, and every move is a guarded update. A worker busy with a run sweeps when it finishes, at most 300 s later. A sweep that fails is logged and tried again; it never stops the worker doing runs. Expiry deletes the files, then sets `expired` and deletes the artifact rows in one transaction. A file that can't be deleted leaves the run as it was until the next sweep.
- **The queue is the `runs` table.** A worker polls for `queued` rows and claims one with `SELECT … FOR UPDATE SKIP LOCKED`, so two workers never take the same run and a `queued` run can never be without a job.
- **One function decides every move:** `sitekit.runstate.transition(run, event)`, pure, shared by the API, the worker and the reaper. Events: `claim`, `complete`, `fail`, `lose`, `expire`. `complete` takes `missing[]` and chooses `succeeded` or `partial` itself. Creating a run and retrying one are inserts, not transitions.
- **An expired run keeps its `missing[]`** (default, §16-23), so the row still says what was delivered.

### 4.2 Impossible by design

| State that must never exist | Prevented by |
|---|---|
| Finished run with an export that credits no source | writers take `sources` as a required argument; the verify step re-opens each file and checks the credits block before success |
| More credits held or spent in a month than the plan allows | check + insert in one transaction with the user row locked (§6.2) |
| Run on an invalid or oversized boundary | API validation + DB constraints (`ST_IsValid`, vertex and area ceilings) |
| A student reading another student's project, run or file | user id from session only; scoped queries; 404; files only via signed links |
| Storage path containing user input | key = `runs/{run_id}/{artifact_id}.{kind}`, enforced by a DB check |
| `succeeded` with files missing from storage | upload first; artifact rows + status commit together afterwards |
| `partial` with nothing missing, or `succeeded` with something missing | `transition` picks the status from `missing[]`; DB check: `partial` → non-empty, every other state except `expired` → empty |
| A run leaving a final state | one transition function with an allowed-moves table; every update is `UPDATE … WHERE status = :expected` |
| Two workers committing the same run | the claim bumps `attempt`; commits require `WHERE attempt = :mine` |
| Export without CRS, origin offset or unit | writers require them; golden tests check them |

### 4.3 Other lifecycles

| Entity | Lifecycle | On deletion |
|---|---|---|
| User | signed up → verified → active → deletion requested → deleted | projects, runs, files purged within 7 days; `usage_events` kept with `user_id` nulled |
| Project | active → deleted (soft) | its runs' files deleted at once; run rows kept until their quota month ends, then purged |
| Artifact | created with its run | deleted at run expiry or on project / user deletion |
| Source version | added → active → superseded | never deleted while any run references it |

---

## 5. Contracts

### 5.1 CLI (Phase 1)

```
sitekit snapshot build --region area.geojson --name golden-washington-park --version 2026.11 --out <new dir>
sitekit snapshot verify <dir>
sitekit run --boundary area.geojson [--site lot.geojson] \
            --formats dxf,3dm --unit ft --snapshot ./snapshots/2026.11 --out ./out \
            [--layers site_base,solid_void --style plain]
```

- `run` writes `site.<format>` for the site base, `<diagram>.<format>` for each sheet (e.g. `solid_void.pdf`), plus `manifest.json` = `{snapshot, crs, origin, unit, sources[], missing[], height_stats}`.
- Exit codes:

| Code | Meaning |
|---|---|
| `0` | succeeded |
| `3` | partial |
| `2` | invalid input (error code on stderr) |
| `1` | failed |

### 5.2 Polygon rules (one implementation, shared by CLI and API)

- GeoJSON `Polygon`, WGS84 lon/lat, one outer ring, **no holes** (v1).
- ≤ 500 vertices. Coordinates rounded to 7 decimals (~1 cm) before anything else.
- Closed, no self-intersection, no repeated consecutive points. **Reject, never auto-repair**, so the shape never changes silently.
- 500 m² ≤ geodesic area ≤ plan max.
- Entirely inside the **data area**: the coverage region, less anything the snapshot can't serve. A run reads the boundary plus a 50 m margin (§8 step 3), so the data area is the snapshot's extent shrunk by that margin, intersected with the coverage region. With the full Essex + Hudson snapshot this would be the two counties; with the golden snapshot it is the blocks around Washington Park; hosted v1 runs on `newark-downtown` (§7), about 4.5 × 3.9 km around NJIT and downtown. The API publishes it (`GET /coverage`) so the map can show it before anyone draws.
- `site` (optional): same rules except the area limits, and inside `boundary`. It is the student's own lot, and they pick it from the tax lots instead of drawing it (§5.6). A boundary drawn by hand has no site.

Error codes:

| Code | When |
|---|---|
| `not_polygon` | wrong GeoJSON type; malformed or non-finite coordinates; lon/lat out of range; ring not closed; fewer than 3 distinct vertices |
| `has_holes` | more than one ring |
| `too_many_vertices` | over the cap, checked **before** any geometry is built |
| `repeated_vertex` | two consecutive identical vertices after rounding |
| `self_intersection` | the ring crosses or touches itself |
| `too_small`, `too_large` | geodesic area outside the limits |
| `out_of_coverage` | not entirely inside the data area |
| `site_outside_boundary` | the site lot is not inside the boundary |

Every error names the field that failed (`boundary` or `site`).

### 5.3 HTTP API

- JSON, cookie session.
- Error body: `{code, message}`.
- Request bodies capped at 64 KB: over that, 413 `body_too_large`, before any route reads the body.
- Unknown fields in a request body are refused (422), not ignored.
- A malformed id in a path is a 404, the same as an id that doesn't exist.

| Route | Body | Success | Errors |
|---|---|---|---|
| `POST /projects` | `{name ≤ 120 chars, boundary, site?}` | 201 Project | 422 |
| `GET /projects` | — | 200 `[Project]` | — |
| `GET /projects/{id}` | — | 200 Project | 404 |
| `DELETE /projects/{id}` | — | 204 | 404 |
| `POST /projects/{id}/runs` | `{layers[], formats[], style, unit}` + header `Idempotency-Key` | 202 `{run_id}` | 403 `quota_exceeded` / `area_exceeds_plan`, 404, 409 `idempotency_conflict`, 422, 429 |
| `GET /projects/{id}/runs` | — | 200 `[Run]`, newest first, at most 20 | 404 |
| `GET /runs/{id}` | — | 200 Run | 404 |
| `GET /runs/{id}/files/{kind}` | — | 200, the site base file as an attachment | 404 |
| `GET /runs/{id}/files/{layer}/{kind}` | — | 200, a diagram's sheet as an attachment | 404 |
| `POST /runs/{id}/retry` | header `Idempotency-Key` | 202 `{run_id}` | 403, 404, 409 `not_failed`, 429 |
| `GET /usage` | — | 200 `{runs_left, runs_limit, period_end, max_area_km2}` | — |
| `GET /sources?bbox=` | — | 200 `[{id, version, name, license, attribution, coverage: full\|partial\|none}]` | 422 |
| `GET /coverage` | — | 200 `{data_area: GeoJSON Polygon or MultiPolygon, snapshot}` | — |
| `GET /lots?bbox=w,s,e,n` | — | 200 `{lots: [Lot], truncated}` | 422 |
| `GET /lots/search?q=` | — | 200 `{lots: [Lot]}`, at most 8, best first | 422 |
| `POST /lots/outline` | `{lot_ids: 1–100 ids, context_m: 25–500}` | 200 `{site, boundary, site_area_m2, boundary_area_m2}` | 422 `unknown_lot` / `lots_not_adjacent` / `too_large` / `lot_unusable` |
| `GET /health` | — | 200 *(no auth)* | — |

Auth routes come from the auth library (§16-4), under `/auth`: `register`, `request-verify-token`, `verify`, `login`, `logout`, `forgot-password`, `reset-password`, plus `GET /auth/me`.

- **Session:** a random token in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie, valid 14 days. The database stores only its SHA-256. Logging out deletes it; a password reset deletes all of that user's sessions.
- **Passwords:** 10–128 characters, not containing the email's name part; stored as argon2id.
- **Links:** verification links last 24 h, reset links 1 h.
- **Writes** must carry `Origin` equal to the web app's origin, or get 403 `bad_origin`.
- **Known gap:** sign-up answers `register_user_already_exists`, which reveals that an email has an account. Log-in and forgot-password do not. Rate limits (S6) bound it.

Payload shapes:

```json
// Project
{ "id": "uuid", "name": "Studio 5 – Broad St", "area_km2": 0.62,
  "boundary": { "type": "Polygon", "coordinates": [...] }, "site": null,
  "created_at": "2026-11-06T15:00:00Z" }

// Run
{ "id": "uuid", "status": "partial", "progress": 100,
  "created_at": "2026-11-12T15:00:00Z", "layers": ["site_base", "solid_void"],
  "formats": ["3dm", "dxf", "pdf"], "unit": "ft", "style": "plain",
  "missing": [{ "layer": "zoning_uses", "reason": "no_coverage" }],
  "error_code": null,
  "artifacts": [{ "layer": "site_base", "kind": "dxf", "url": "/runs/<id>/files/dxf", "bytes": 482113, "sha256": "…" },
                { "layer": "solid_void", "kind": "pdf", "url": "/runs/<id>/files/solid_void/pdf", "bytes": 91204, "sha256": "…" }],
  "sources": [{ "id": "overture-buildings", "version": "2026-10-15.0",
                "license": "ODbL-1.0", "attribution": "© OpenStreetMap contributors, Overture Maps Foundation" }] }
```

- `artifacts` is empty unless the run is `succeeded` / `partial`. Each `url` is a path on this API. The site base comes first, then each diagram's sheets; within each, by format.
- `style` is `null` for a run without a diagram: it changes nothing there.
- A download is sent as `Content-Disposition: attachment` with **no file name**, and `Content-Security-Policy: sandbox`, so an SVG opened from it can't run anything (B6). The web app names the file from the project name (the link's `download` attribute), in the student's own browser, so no user input ever reaches a header the server writes (S4).
- Option values:

| Option | Allowed values |
|---|---|
| `layers` | subset of `site_base, solid_void, zoning_uses, circulation, climate` (`site_base` always included) |
| `formats` | subset of `dxf, 3dm, svg, png, pdf` |
| `style` | one of 3 preset ids (names §16-12) |
| `unit` | `m`, `ft` |

- **What is built so far** (Phase 3): `layers` may name `site_base` and `solid_void`, and `style` only `plain`. Anything else is 422. The pipeline's option rules (§8) are checked at submit, so a sheet format without a diagram, or a diagram without a sheet format, is 422 `invalid_options` with a message naming what to fix, and no run is made.
- **Canonical options.** Stored and hashed as `{layers, formats, unit}`, sorted and without repeats, plus `style` (default `plain`) when the run has a diagram. A run without a diagram has no style, so sending one or not is the same request.
- **Idempotency.** Same key + same body → the same `run_id`. Same key + different body → 409.
  - `Idempotency-Key` is required on both run-creating routes: 1–128 visible ASCII characters. Missing or malformed → 422.
  - "Same body" means the same choices: order and repeats in `layers` / `formats` don't matter.
  - A retry's key is checked against the run it retries, so the first submit's key can't be replayed as its retry (409).
  - Keys are kept as long as the run row (§16-34).
- **A run whose project was deleted** reads as 404, like the project.

### 5.4 The job

There is no job message. A worker claims a `queued` row from `runs` (§4.1) and reads everything it needs from Postgres. Workers poll once a second when idle.

### 5.5 What every exported file contains

- **Unit** in the header: DXF `$INSUNITS` (2 = ft, 6 = m); 3DM `ModelUnitSystem`.
- **Opening.** A DXF states its extents (`$EXTMIN` / `$EXTMAX`) and opens framed on them (its `*Active` viewport), so a viewer that trusts the header doesn't open on an empty view. Text counts by its anchor and height, not its measured width, which would need font files. A 3DM is written in the Rhino 7 file format, which Rhino 7 and 8 both open.
- **Metadata:**
  - CRS (`EPSG:32618`)
  - origin offset (UTM easting/northing in m; lon/lat)
  - unit
  - snapshot version, run id
  - attribution text, data-license line (§16-15). A source's license text is shown to students (in files and on the run page) without our own internal notes, such as the "(see spec §16)" in the `newark-downtown` manifest's NJOGIS entry; the snapshot and the `sources` table keep it as recorded.
  - Storage: DXF header custom properties; 3DM document strings + EarthAnchorPoint (verify rhino3dm support); SVG `<metadata>`; PDF document info.
- **Visible:**
  - DXF: attribution, licenses and origin text on `META-*` layers, just below the boundary's bounding box.
  - 3DM: one short credit line on `Meta::Credit`, centered below the boundary: the copyright holders of the ODbL data, and where the rest is. The full attribution, licenses and origin text are on `Meta::Attribution` and `Meta::Origin`, which are switched off when the file opens. Why: rhino3dm can only write text as text dots, which Rhino draws at a fixed size on screen and in front of the model, so seven lines of them buried the site in the first student test (§16-43).
  - SVG / PNG / PDF: a sheet footer.
- **Geometry by format.** DXF is a 2D drawing: linework at z = 0, contours at their true elevation. 3DM adds building solids standing on the terrain and the terrain mesh. Its flat linework (boundary, lot, road edges, centerlines, rail, paths, lot lines and lot labels) is draped on the terrain mesh, 10 cm above it so a shaded view shows it; bridges and tunnels are draped too (§16-45). 3DM lot labels are switched off when the file opens; each lot line also carries its block-lot as its object name. Each 3DM building carries `id`, `height_m`, `height_source` and `base_elevation_m` as user text. Metadata keys are prefixed `archimap_` (CRS, origin easting/northing/lon/lat, unit, snapshot, run id, attribution, licenses).
- **Layers** (draft; names are Chris's call):

| DXF layer | 3DM path | Content |
|---|---|---|
| `SITE-BOUNDARY` | `Site::Boundary` | analysis area outline |
| `SITE-LOT` | `Site::Lot` | site lot outline, if given |
| `BLDG-FOOTPRINT` | `Buildings::Footprints` | closed outlines |
| — | `Buildings::Massing` | extrusions, measured height |
| — | `Buildings::Massing (estimated)` | extrusions, estimated height |
| `ROAD-EDGE` | `Roads::Edges` | buffered road outlines |
| `ROAD-CENTERLINE` | `Roads::Centerlines` | road centerlines: every segment that isn't rail or a path |
| `RAIL-CENTERLINE` | `Rail::Centerlines` | rail track (Overture subtype `rail`): heavy rail, light rail, subway |
| `PATH-CENTERLINE` | `Paths::Centerlines` | footways (sidewalks, crossings), steps, paths, pedestrian streets, cycleways, bridleways |
| `PARCEL` / `PARCEL-LABEL` | `Parcels::Lines` / `Parcels::Labels` | lot lines, one block/lot label per tax lot (3DM: switched off when the file opens) |
| `TOPO-MAJOR` / `TOPO-MINOR` | `Terrain::Contours::Major` / `::Minor` | contours at true elevation |
| — | `Terrain::Mesh` | terrain mesh |
| `META-ATTRIBUTION`, `META-ORIGIN` | `Meta::Attribution`, `Meta::Origin` | credits and licenses; origin marker + offset text (3DM: switched off when the file opens) |
| — | `Meta::Credit` | the 3DM's one visible credit line |
| `FIELD-ACTIVITY`, `-ATTITUDES`, `-SENSORY`, `-UTILITIES` | `Field::Activity`, … | empty field-only layers (§16-18) |

Diagram SVGs use one group per symbol type: `FIG-VOID`, `FIG-SOLID`, `CIRC-VEHICULAR`, `CIRC-PEDESTRIAN`, `CIRC-TRANSIT`, `CLIM-SUNPATH`, `CLIM-SHADOW-<date>-<time>`, `CLIM-WINDROSE`, `ZONE-<district>`, `USE-<class>`. Every diagram also has the base groups `SITE-LOT` (if a lot was given) and `SITE-BOUNDARY`, named like their DXF layers. The student can then redraw over each group separately.

---

### 5.6 Lots: picking the site instead of drawing it

Drawing an outline is the hard way to say where a site is. A student can instead **type its address or click it on the map**: the lot becomes the project's `site`, and the tool proposes the `boundary` around it.

```json
// Lot
{ "id": "0714_31_7", "address": "447 Mayor Gibson", "also": "Broad Street",
  "place": "Newark City", "block": "31", "lot": "7", "area_m2": 178.2,
  "outline": { "type": "Polygon", "coordinates": [...] } }
```

- **A lot** is one tax parcel of the snapshot, identified by its `PAMS_PIN` and reduced to the outer ring of its largest part. Only lots lying wholly inside the data area (§5.2), less a 10 m inset, are offered: so anything a student can pick, they can save and run.
- **What is sent** (S10): address, municipality, block, lot, area and outline. `address` is null for parcels with no tax record; they can still be clicked.
- **`also`** is the street's name on the map when the tax record spells it differently. Newark's tax records call Broad Street "MAYOR GIBSON"; a student types what the map says. The names are learned from the snapshot, not hand-listed: when no road beside a tax street's lots carries that street's name, and one road name runs beside at least 60% of them (at least 3 lots), that road name is the street's other name (§16-37).
- **`GET /lots?bbox=`** returns the lots meeting the box, for the map to draw. Over 3,000, it returns none and `truncated: true`: the map asks the student to zoom in.
- **`GET /lots/search?q=`** matches a street address, however it is typed: `Street` or `St`, a number inside a range (`44` finds `42-50 PARK PL`, on the same side of the street), town, state and zip ignored. A number that matches nothing returns the nearest numbers on that street.
- **`POST /lots/outline`** turns picked lots into the two polygons a project needs:
  - `site`: the lots merged into one outline. Lots that don't touch are refused (`lots_not_adjacent`).
  - `boundary`: the site's bounding rectangle, square to the export's grid, grown by `context_m` on every side and clipped to the data area.
  - Both are passed through the same validation as drawn polygons (§5.2) **before** they are returned, with the caller's plan limits. A proposal the API would then refuse can't be produced: over the plan's area it is `too_large`, and anything else that fails is `lot_unusable`.
  - Same lots and context, same polygons (T1).
- The route proposes; `POST /projects` still decides. The student may drag the proposed boundary's corners before saving, and what they save is validated again like any other input.
- **Where it runs:** the lots are held in the API's memory, read from the snapshot at start-up (§16-35).
- **In the web app** the student picks how much to include around the lot: 250, 500 or 1,000 ft (§16-36).

### 5.7 Diagrams (Phase 3)

A **diagram** is a list of **groups**, drawn back to front. A group is one symbol type:

| Field | Meaning |
|---|---|
| `id` | the SVG group's name (§5.5), capitals, digits and hyphens |
| `role` | what a preset styles. The roles are a fixed list, and every preset styles every role, so a group without a style can't exist |
| `shapes` | geometry in local meters on the 1 mm grid, inside the boundary (T3) |
| `estimated` | true when the shapes come from an estimate (P2) |

- **M5 never sees the preset.** It decides what is drawn; the sheet writer (M6) applies the preset, which decides how. A preset can therefore change a color or a line weight, never a shape.
- **P4.** A diagram holds conditions only. The group ids a diagram may use are listed here; anything else fails its tests.
- **T1.** Shapes are normalized and sorted by their bounding box (`minx, miny, maxx, maxy`), so the order buildings arrive in never changes the diagram. Two shapes with the same box are ordered by their geometry's bytes (WKB).
- **T3 has one implementation.** M5 doesn't clip. M4 hands it buildings already clipped to the boundary; a shape that leaves the boundary is refused, never trimmed.

**Solid–void** (`solid_void`). Groups, back to front:

| Group | Role | Shapes |
|---|---|---|
| `FIG-VOID` | `void` | the boundary minus the solids |
| `FIG-SOLID` | `solid` | the model's buildings, merged where they touch or overlap: one polygon per connected mass |
| `SITE-LOT` | `lot` | the site lot's outline; the group is left out when the run has no lot |
| `SITE-BOUNDARY` | `boundary` | the analysis area's outline |

- **Solids and void tile the boundary:** together they cover it exactly and they never overlap (to the 1 mm grid). A preset can then draw either one dark.
- **A courtyard is void.** A hole in a building stays a hole in its solid.
- **Buildings only (default, §16-47).** Tree canopy is not drawn: no snapshot has it.
- **Touching means touching (default, §16-48).** Buildings merge only where their footprints share an edge or overlap. A gap in the data, however small, stays a gap: nothing is repaired.
- Underground buildings are already left out of the model (M4). Building parts above ground level, such as skybridges, count as solid (default, §16-49).
- No estimates: footprints are data, and heights aren't used.

**Sheets** (M6). One sheet per diagram, written as SVG, PDF and PNG from one drawing, so the three formats show the same thing. Sheets are printed as they are, at a stated scale (Chris, 2026-11-19):

- **Scale.** The largest scale on the ladder at which the area fits on the largest page (default, §16-50):
  - ft: 1" = 100'-0", 200'-0", 400'-0", 800'-0"
  - m: 1:1000, 1:2000, 1:5000, 1:10 000
- **Page.** At that scale, the smallest ARCH sheet that fits the area: A 9 × 12", B 12 × 18", C 18 × 24", D 24 × 36", E 36 × 48", portrait or landscape, whichever the area's shape fits first. An area that fits no ARCH E sheet even at the smallest scale fails the run with `write_failed` (default, §16-51); a run fails before anything is charged (P3).
- **Layout.** A 1/2" margin. The drawing area has a border, and the boundary's bounding box sits centered in it with at least 1/4" clear. Under it, the footer:
  - the diagram's title, the snapshot and the run id
  - a scale bar and the scale in words; a north arrow pointing to true north (UTM grid north is off by about half a degree in Newark)
  - the full attribution, licenses and origin text (P1)
- **Groups.** Each diagram group is one named SVG group (§5.5). Groups are drawn back to front in the diagram's order, styled by the preset for their role.
- **Text.** Data text is plain text: escaped, never read as markup or math. The font is DejaVu Sans, which ships with the drawing library, so no system font changes the output (T1). SVG text stays text, so it can be edited; the PDF embeds the font.
- **PNG** at 200 dpi, lowered so the long side is at most 6000 px.
- **Metadata:** the `archimap_` strings (§5.5) as JSON in the SVG's `<metadata>` description; as PDF document info entries; as PNG text chunks.
- **B6.** No scripts, external references, embedded images or foreign objects in an SVG or PDF.
- **Verify (§8 step 8).** SVG and PDF are re-opened: the metadata matches, and the full attribution is in the sheet's text. A PNG is re-opened, and its metadata and pixel size are checked. Its footer is drawn by the same code as the SVG and PDF, which are checked, but text in pixels can't be read back.

**Presets.** A preset styles every role (§5.7): fill, stroke color and width in points, optional dash. A preset without a style for a role can't be made. Until Chris designs the three (§16-12), there is one rough preset, `plain`: black solids, white void, the site lot in red, the boundary in black and heaviest.

---

## 6. Data model

### 6.1 Tables (Postgres 18 + PostGIS 3.6)

```
plans        id pk, name unique, runs_per_month int > 0, max_area_m2 int > 0

users        id uuid pk, email citext unique, plan_id → plans, created_at, deleted_at,
             hashed_password, is_active, is_verified,
             is_superuser check (not is_superuser)   -- the library needs the column; v1 has no admin

sessions     token_hash char(64) pk, user_id → users on delete cascade, created_at, expires_at

projects     id uuid pk, user_id → users, name varchar(120), area_m2 numeric,
             boundary geometry(Polygon,4326) not null, site geometry(Polygon,4326) null,
             created_at, deleted_at,
             unique (id, user_id),
             check ST_IsValid(boundary), check ST_NPoints(boundary) <= 501,
             check ST_NumInteriorRings(boundary) = 0,              -- no holes (§5.2)
             check ST_Area(boundary::geography) <= 9e6,            -- global ceiling
             check site is null or (ST_IsValid(site) and ST_Within(site, boundary))

runs         id uuid pk, project_id, user_id, status run_status, options jsonb,
             options_hash char(64), snapshot text, attempt int default 0,
             max_attempts int default 3, missing jsonb default '[]', error_code text,
             retry_of uuid → runs, progress smallint check 0..100, idempotency_key text,
             created_at, started_at, heartbeat_at, finished_at,
             -- a run's owner is always its project's owner:
             fk (project_id, user_id) → projects (id, user_id),
             unique (user_id, idempotency_key),
             -- expired is exempt: it keeps the missing[] of the run it was (§16-23)
             check (status = 'expired'
                    or (status = 'partial') = (jsonb_array_length(missing) > 0)),
             check ((status = 'failed')  = (error_code is not null)),
             check (status not in ('succeeded','partial','failed','expired')
                    or finished_at is not null),
             check (attempt between 0 and max_attempts),
             index (user_id, created_at)

artifacts    id uuid pk, run_id → runs, layer text, kind artifact_kind,
             storage_key text unique, bytes bigint, sha256 char(64), created_at,
             unique (run_id, layer, kind),
             check (layer ~ '^[a-z][a-z0-9_]{0,31}$'),
             -- the site base is the CAD files, a diagram is the sheets
             check ((layer = 'site_base') = (kind in ('dxf', '3dm'))),
             check (storage_key = 'runs/' || run_id || '/' || id || '.' || kind)

sources      (id text, version text) pk, name, license, attribution, url,
             coverage geometry(MultiPolygon,4326), retrieved_at

run_sources  (run_id, source_id) pk, source_version, fk (source_id, source_version) → sources

usage_events id bigserial pk, user_id null, run_id null, kind usage_kind, at timestamptz,
             detail jsonb
             -- append-only: the app roles have INSERT, never UPDATE or DELETE
```

### 6.2 Quota hold, the one transaction that matters

```sql
BEGIN;
SELECT 1 FROM users WHERE id = :uid FOR UPDATE;           -- one submit per user at a time
SELECT count(*) FROM runs
 WHERE user_id = :uid AND created_at >= :period_start
   AND status IN ('queued','running','succeeded','partial','expired');
-- count >= plan.runs_per_month       → ROLLBACK, 403 quota_exceeded
-- project.area_m2 > plan.max_area_m2 → ROLLBACK, 403 area_exceeds_plan
INSERT INTO runs (..., status = 'queued');
INSERT INTO usage_events (kind = 'run_held', ...);
COMMIT;
-- the committed row is the job (§4.1): there is no separate enqueue step that could fail.
```

Period = calendar month in America/New_York (default, §16-6).

---

## 7. Data sources (v1)

Every row gets pinned (version + sha256) in the snapshot manifest and mirrored into `sources`.

| id | Used for | Source | License | Status |
|---|---|---|---|---|
| `overture-buildings` | footprints, height, floors | Overture Maps, buildings theme | ODbL-1.0 | **pinned** `2026-10-21.0` |
| `overture-transportation` | road centerlines, class, width, bridge/tunnel level (no lane counts) | Overture Maps, transportation theme | ODbL-1.0 | **pinned** `2026-10-21.0` |
| `osm-nj` | sidewalks, crossings, transit stops (fallback) | OpenStreetMap NJ extract | ODbL-1.0 | pin date |
| `usgs-3dep-lpc` | building heights (roof elevations) | USGS 3DEP lidar point cloud, same project as the DEM | public domain | **pinned** project `NJ_NE6County_B23` (2023 lidar); tiles listed by the TNM API, read from a local folder (§16-59) |
| `usgs-3dep-1m` | terrain, contours, building bases | USGS 3DEP 1 m DEM | public domain | **pinned** project `NJ_NE6County_B23` (2023 lidar, published 2026-09-17); NAD83 / UTM 18N, NAVD88 m |
| `nj-modiv-parcels` | parcels, property class, value, year built, stories (`BLDG_DESC`), dwellings | NJOGIS Parcels and MOD-IV Composite | NJOGIS terms, verify | **pinned** to data edit date `2026-08-18`; S10 field allowlist |
| `nj-zoning` | zoning districts | NJGIN Municipal Zoning / city maps | verify | verify per municipality (§16-7) |
| `njdot-traffic` | traffic volume → arrow weight | NJDOT traffic counts | verify | verify local-street coverage (§16-9) |
| `njt-gtfs`, `path-gtfs` | bus, light rail, PATH stops | NJ Transit, PANYNJ | developer license, verify | §16-8 |
| `noaa-isd-ewr` | wind rose | NOAA ISD hourly, Newark Liberty | public domain | pin year range |
| `tiger-counties` | coverage region | US Census TIGERweb | public domain | TIGERweb current, retrieval date recorded |

**Snapshot.**
- `sitekit snapshot build` downloads every source once for the region, clips, and writes GeoParquet (vectors) + COG (rasters) + `manifest.json` (id, version, license, attribution, sha256 per file).
- Runs read only the snapshot. A new snapshot is a new version, and old runs keep theirs.
- **Hosted v1 runs on `newark-downtown@2026.11`:** NJIT, University Heights, Rutgers-Newark, downtown, Penn Station, the western Ironbound and the Central Ward, about 4.5 × 3.9 km (region: `infra/snapshots/newark-downtown.geojson`, plus the 100 m margin). 18,887 buildings, 21,124 parcels, 7,310 road segments; 49 MB, 45 MB of it terrain; built in 90 s. The full Essex + Hudson snapshot waits until students need sites outside it.
- **Where a snapshot lives.** Snapshots are never committed; the golden one is test data. Hosted, a snapshot is published to the bucket under `snapshots/{name}-{version}/`, manifest last (`infra/snapshots/publish.py`), and the API and worker fetch it into `SNAPSHOT_DIR` at start-up. Two settings pin it: `SNAPSHOT_KEY` names it and `SNAPSHOT_SHA256` is its manifest's hash, which covers every file's hash, so a file changed in the bucket stops a service from starting instead of reaching a drawing. Locally, the stack mounts a snapshot directory read-only. Moving the hosted app to a new snapshot is a publish, two variables and a restart, not a rebuild (§16-42).
- **LiDAR roof elevations (Phase 3).** Computed when the snapshot is built, never in a run, so runs stay offline and repeatable (T1). Output: `lidar.parquet`, one row per Overture building with enough points: its `id`, `roof_z` (NAVD88 m) and `points`. The rule (numbers are defaults, §16-60):
  - The footprint is shrunk 1 m inward, so walls, eaves and street trees fall outside it.
  - Only points inside the shrunk footprint count, except ground (class 2), noise (7, 18), water (9), bridge decks (17) and withheld points.
  - With at least 20 points, `roof_z` is the 90th percentile of their elevations: near the top of the roof, but not a chimney or an antenna. With fewer, the building has no row.
  - The tiles are the ones the TNM API lists for the region's bbox in the pinned project. The builder reads them from a folder (the download server refuses scripted requests, §16-59). Every listed tile must be there at the size TNM states, and each one's sha256 is recorded in the manifest.
  - The tiles' CRS must be NAD83 / UTM 18N with NAVD88 heights in meters, the DEM's; anything else stops the build.
- Overture attribution is composed from the upstream datasets actually present (e.g. OpenStreetMap, Microsoft ML Buildings, TomTom).
- The worker has no internet access, so its image must ship DuckDB's extensions pre-installed.
- Parcel data quirks for M3: `YR_CONSTR = 0` means unknown; `BLDG_DESC` encodes stories (e.g. `22SB` = 22 stories). M3 reads the leading number before `S` (`2.5SF` → 2.5, `3SF1UG` → 3); anything else, or 0, is unknown.
- **Condominium units are rows of their lot.** Each unit has the lot's `PAMS_PIN` plus a qualifier (`PCLQCODE`, e.g. `C0200`) and its own small outline inside the lot. M3 merges the rows of one tax lot (`PCL_MUN`, block, lot) into one parcel: outlines unioned, each field taken from the lot's own row (no qualifier) first, then from the units in `PAMS_PIN` order; dwellings summed. In `newark-downtown` that is 411 rows in 17 lots; three of those lots drew 145 of the 304 lot labels in the first student test. The lot picker (M13) still lists units separately (§16-44).
- The DEM's NAD83 / UTM 18N grid is used as WGS 84 / UTM 18N, unshifted. PROJ's default NAD83 → WGS 84 transformation (EPSG:1188) is a null shift too; the ~1 m datum difference is below the building and road data's accuracy, and it avoids resampling the DEM.

**Fallback chains** (road widths and the 3.2 m floor height are still drafts for Chris to set):

| What | Chain | Recorded as |
|---|---|---|
| Building height | LiDAR: `roof_z` minus the building base, if that is at least 2 m (Chris, 2026-11-20: LiDAR before Overture) → Overture `height` → floors × 3.2 m (Overture `num_floors`, else MOD-IV stories from `BLDG_DESC`) → median measured height (LiDAR or Overture) of the site's buildings in the same MOD-IV property class (needs ≥ 5 measured) → median of all the site's measured buildings (≥ 5) → 6 m. The base is taken under the clipped footprint, so a building cut by the boundary keeps its true roof elevation. Decided by Chris 2026-11-10: estimates follow what is typical around the site, not a fixed table. | `height_source` ∈ `lidar, measured, floors, class_median, area_median, fallback`; the last three are "estimated" |
| Road width | Overture `width_rules` (only a rule covering the whole segment) → class default (motorway 22, trunk 18, primary 15, secondary 12, tertiary 10, residential / unclassified / living street 9, service 5 m). Overture has no lane counts. Footways, rail, water and tunnels get a centerline but no surface. | `measured` or `class_default`, counted in the manifest |
| Contours | DEM smoothed (Gaussian σ = 2 m); interval 1 m (unit m) or 2 ft (unit ft); every 5th is major; lines simplified to 5 cm | — |
| Terrain mesh | 2 m grid, cut exactly at the boundary (cut cells are kept whatever their size, so the edge has no notches) | — |
| Building base | minimum DEM elevation under the footprint | — |

---

## 8. Pipeline

Pure function of (boundary, site, options, snapshot). Used identically by the CLI and the worker.

| Step | What happens | Progress |
|---|---|---|
| 1 | validate inputs (§5.2) | 5% |
| 2 | pick UTM zone from centroid; compute rounded origin | — |
| 3 | read snapshot layers for bbox + 50 m margin | 30% |
| 4 | clip, reproject, shift origin, snap to 1 mm, drop slivers, sort by stable id (see below) | 45% |
| 5 | build terrain mesh, contours, road edges, massing on terrain | 70% |
| 6 | diagrams (Phase 3) | 85% |
| 7 | write files with metadata + attribution | 95% |
| 8 | verify: re-open each file; check units, origin, attribution (the full credit in the file; on a layer that is switched on, the DXF's full credit or the 3DM's credit line), geometry inside boundary | 100% |

- **Step 4 clipping.** Buildings and parcels are clipped to the boundary. Road centerlines and terrain cover the read area (boundary + 50 m): a street drawn along the boundary still has a curb inside it, and contours need terrain past the line. M4 clips what it builds from them with M3's clip functions, so T3 has one implementation.
- **Step 6 and sheets (Phase 3).** Step 6 builds the diagrams named in `layers` (all but `site_base`) with M5. Step 7 writes the site base in each CAD format asked for (`dxf`, `3dm`), and each diagram as a sheet in each sheet format asked for (`svg`, `png`, `pdf`), styled by `style` (§5.7). Step 8 verifies the sheets as §5.7 says. All or nothing still holds: a sheet that fails to write or verify fails the run.
- **Options** are refused before anything runs (422 at the API):
  - `layers` includes `site_base`, has no repeats, and names only diagrams that are built (so far `solid_void`)
  - `formats`: at least one, no repeats
  - a sheet format needs a diagram, and a diagram needs a sheet format: nothing asked for is silently skipped
  - `style` is a preset id (default `plain`, §16-12)
- **Returns** `ExportBundle {files, sheets, sources_used, missing[], stats}`: `files` is the site base by format, `sheets` the diagrams by (diagram, format).
- **On failure** returns `PipelineError(code, layer)`.
- **Worker's part after the pipeline:** upload to `runs/{run_id}/{artifact_id}.{kind}`, then commit artifact rows + status in one transaction. The site base's files and every sheet are artifacts, each with its `layer`. An artifact's id comes from its run, layer and kind, so a second attempt overwrites the first attempt's file.

---

## 9. Modules

Repo layout:

```
apps/web/            Next.js, MapLibre GL 6, terra-draw, OpenFreeMap
services/api/        FastAPI, Pydantic, async SQLAlchemy, Alembic
services/worker/     worker loop (claims runs from Postgres) + reaper + cron
packages/sitekit/    shared Python: geometry, sources, layers, build, diagrams, writers, pipeline, CLI
infra/               docker compose, SeaweedFS (S3) / Postgres init
docs/specs/, docs/research/
```

Each module is a black box: callers depend only on its inputs and outputs.

| Module | In | Out | Invariants | Security |
|---|---|---|---|---|
| **M1 `sitekit.geometry`** | GeoJSON, plan limits, coverage | `Site` (polygons, area_m2, centroid) or `ValidationError(code)` | pure; never repairs; the only area function | first code touching untrusted input: size caps before parsing |
| **M2 `sitekit.sources`** | region, version | snapshot files + manifest; `SourceRef`s | every read goes through the manifest; no network at run time | HTTPS only, host allowlist, sha256, size caps |
| **M3 `sitekit.layers`** | snapshot, `Site` | `LayerSet` (local frame, layers, terrain, sources) + `missing[]` + dropped counts | T2, T3 (roads, terrain: read area); stable order; site outside the snapshot → `out_of_snapshot` | data geometry gets M1's checks; failures dropped and counted, never repaired |
| **M4 `sitekit.build`** | `LayerSet` | `SiteModel` | buildings sit on terrain; every building has `height_source` | — |
| **M5 `sitekit.diagrams`** (Ph 3) | `SiteModel`, the diagrams asked for | `DiagramSet` (§5.7: groups per symbol type) | P4; T1; never sees the preset; field layers empty | — |
| **M6 `sitekit.writers`** | model + `ExportMeta` (unit, CRS, origin, sources); for sheets (Ph 3), a `DiagramSet` + preset | bytes per format | refuses to write without sources / metadata | escapes all text; no scripts, external refs or XREFs |
| **M7 `sitekit.pipeline`** | `Site`, options (layers, formats, style, unit), snapshot | `ExportBundle` / `PipelineError` | T1; required vs optional layers; progress callback | — |
| **M8 `services/api`** | HTTP; the snapshot (`SNAPSHOT_DIR`: mounted locally, fetched from the bucket hosted, §7), for the data area and the lots | JSON; `queued` run rows | S1–S6; quota hold; idempotency keys | the main attack surface |
| **M9 `services/worker`** | a claimed `runs` row; the snapshot, as M8 | files in SeaweedFS; run row updates | claim with attempt bump; heartbeat; atomic commit; 300 s limit | no access to `users` |
| **M10 storage** (api + worker) | ids, bytes | keys, signed URLs | keys from ids only | scoped credentials |
| **M11 reaper / cron** | clock | state repairs, expiry | lost → `queued`/`failed`; daily expiry | — |
| **M13 `sitekit.lots`** | snapshot, data area | lots by map view or address; a `site` + `boundary` proposal | T1; S10 (four fields only); every proposal passes M1 before it leaves | search text is untrusted: plain token comparison, never a pattern built from it |
| **M12 `apps/web`** | student | API calls | never a security boundary; shows missing layers and estimated heights plainly | CSP; no raw HTML from data |

### Failure modes (answered before building)

| Module | Invalid input | Dependency down | Slow | Compromised | Student sees |
|---|---|---|---|---|---|
| M1 | 422 + code | n/a (pure) | can't be: input capped | n/a | "Your outline crosses itself — redraw it" |
| M2/M3 | snapshot sha mismatch → worker refuses to start | snapshot missing → health check fails | local reads; per-layer timing logged | tampered snapshot caught by manifest hashes | rare `data_unavailable` failure |
| M4 | degenerate geometry dropped and counted | — | bounded by 1 km² | — | estimated-height layer, counts in manifest |
| M6 | missing sources → raises → run fails | library bug → run fails | — | hostile names escaped | failure with reason; no credit spent |
| M8 | 422 | DB down → 503 | 5 s request timeout | stolen session: one account's blast radius; rate limits | clear error, never a stack trace |
| M9 | can't: it only works on rows it claimed | SeaweedFS down → 3 upload retries → `failed`, hold released | 300 s hard limit | role limits it to `runs`, `artifacts`, `runs/*` files | progress, then final status |
| M11 | — | — | — | — | "Files expired — regenerate" |
| M12 | client checks are convenience only | tiles down → "map unavailable" message | polling backs off | CSP; React escaping | — |

---

## 10. Security

### 10.1 Trust boundaries

| # | Crossing | Trust | Controls |
|---|---|---|---|
| B1 | browser → API | untrusted | session auth; CSRF (SameSite=Lax cookie + Origin check on writes); Pydantic + geometry validation; 64 KB cap; rate limits; hosted, only through the web app's proxy (S12) |
| B1a | web app proxy (Vercel) → API (Railway) | trusted once the secret matches | shared secret header (S12); TLS both ways; `Cache-Control: no-store` (S11) |
| B2 | API / worker → Postgres | trusted | least-privilege roles; parameterized queries only; constraints as the last line |
| B3 | API → `runs` table → worker | trusted | the row was validated by the API and the DB constraints; the worker role can't change its inputs (§10.3) |
| B4 | snapshot build → public data hosts | semi-trusted | HTTPS; host allowlist from manifest; sha256; size caps; geometry validation; text escaped |
| B5 | API / worker → file store | internal | local: per-service SeaweedFS keys scoped to `runs/`. Hosted: the Railway Bucket's one key, over TLS (§10.3) |
| B6 | our exports → student's Rhino / AutoCAD / browser | our output is their input | escaped text; no scripts or external refs in SVG/PDF; no XREFs in DXF |
| B7 | browser → OpenFreeMap tiles | third party | CSP allowlist; tiles never reach the API |

### 10.2 Threat model

| Component | Data | Who reaches it | If the attacker controls input | If its storage is breached |
|---|---|---|---|---|
| API | emails, sessions, project polygons | anyone on the internet (auth past login) | vertex bombs, huge bodies, injection, id enumeration → caps, validation, UUIDs, 404s | emails + argon2 hashes (slow to crack); polygons show where students work (low sensitivity) |
| Worker | polygons, public data, generated files | nothing: it has no listening port and only reads `runs` | can't: its input is a row from our own DB | — |
| Snapshot builder | public datasets | operator CLI only | poisoned upstream file → sha256 pin + validation | tampered snapshot → wrong geometry for everyone; caught by manifest hashes at start-up, and hosted the manifest's own hash is pinned in the settings (§7) |
| Web | session cookie | the student | XSS via names → escaping + CSP | — |
| SeaweedFS | exports (public-data derived) | api (presign), worker (write) | — | low sensitivity; links short-lived |
| Postgres | all of the above | api, worker roles | — | full user list; backups encrypted; no payment data in v1 |

Regulation: emails are personal data, so account deletion is supported (§4.3). No education records are stored (not a FERPA system). No payment data in v1.

### 10.3 Least privilege

| Principal | Can | Cannot |
|---|---|---|
| DB role `app_api` | read/write own-scoped `users`, `projects`; read/insert/delete `sessions`; insert `runs`; insert `usage_events`; read `artifacts`, `sources`, `run_sources` | DDL; update/delete `usage_events`; write `artifacts` |
| DB role `app_worker` | read `runs`, `projects`, `sources`; update `runs` (state columns only: status, attempt, missing, error_code, progress, timestamps); insert `artifacts`, `run_sources`, `usage_events`, `sources` (mirrors the snapshot's source versions at start-up); for expiry, read `artifacts.run_id` and `storage_key` and delete `artifacts` | read `users`; read any other `artifacts` column; DDL |
| DB role `migrator` | DDL, Alembic only, never at runtime. Hosted, migrations run in their own one-shot `migrate` service, so no running service holds these credentials | — |
| S3 key `api` | read `runs/*` (to stream downloads) | write, delete. **Hosted gap:** a Railway Bucket has one read-write key, so the API's key can also write and delete. The API's code never does; revisit if buckets gain scoped keys (§16-41) |
| S3 key `worker` | write, delete `runs/*` | anything else |
| Network | local: only `web` and `api` ports exposed. Hosted: only the web app (Vercel) and the API's domain (Railway, S12) are public | local: Postgres, SeaweedFS reachable from outside compose. Hosted: Postgres, worker, `migrate` reachable from outside Railway's private network |

Defense in depth:
- **Network:** TLS in front of `web` and `api` (§16-14); rate limits.
- **Application:** validation, authn, authz, CSRF.
- **Data:** DB constraints, scoped roles, encrypted backups.
- **Operations:** separate security log, alerts on spikes (§13), secrets rotatable through env.

---

## 11. Data flow

```
browser ──polygon──▶ api ──validate──▶ postgres.projects
browser ──options──▶ api ──hold (one tx)──▶ postgres.runs ◀──claim (SKIP LOCKED)── worker
worker  ──read─────▶ local snapshot (GeoParquet / COG)
worker  ──files────▶ minio runs/{run_id}/… ──then rows──▶ postgres.artifacts + runs
browser ──poll─────▶ api ──presign──▶ browser ──signed GET──▶ minio
```

- **Who sees what:**
  - polygons and files: the owner only (plus the operator, through the DB)
  - upstream data providers: nothing at run time, because the snapshot is local
- **Every arrow is also a bottleneck to watch:** the hold transaction (one per user at a time), the worker pool, SeaweedFS uploads.

---

## 12. Test plan

| Layer | What | When |
|---|---|---|
| **Unit** | M1: one test per error code; area vs reference polygons (±0.1%); vertex cap; rounding; site-within-boundary | every push |
| | CRS / origin: zone choice, rounding, local ↔ lon/lat round trip within 1 mm | every push |
| | Transitions: every (state, event) pair, legal → expected state, illegal → raises | every push |
| | Quota: 10 concurrent submits with 1 credit → exactly 1 run; a failed run frees its credit; expired still counts | every push |
| | Writers: refuse without sources; escaping (`<script>`, `../`, DXF control codes in names) | every push |
| | Build: height chain, width chain, contour interval by unit, sliver removal; LiDAR roof rule on synthetic point tiles | every push |
| | Sheets (Ph 3): scale ladder and page choice; drawing to scale; groups in order and styled by the preset; full credits printed; metadata in all three formats; hostile text stays text; same bytes twice; presets refuse missing roles and bad colors | every push |
| | Diagrams (Ph 3), solid–void: solids and void tile the boundary; touching buildings merge; courtyards stay void; group names and order; building order doesn't matter; 1 mm grid, inside the boundary | every push |
| | Lots: address search (ranges, renamed streets, town / zip noise, near misses); map view and its cap; outlines (one lot, several, not touching, clipped at the data-area edge, over the plan); only the four S10 fields are exposed | every push |
| **Property-based** (hypothesis) | random valid polygons in coverage → valid output inside boundary; random garbage → 422 code, never an exception | every push |
| **Golden** (Phase 1+) | fixed site near NJIT + small frozen snapshot subset, both committed → re-open DXF/3DM; compare layers, entity counts, bboxes, sample coordinates (1 mm), units, origin, attribution. Not byte equality (file timestamps). Goldens change only via `make golden-update` + reviewed diff | every push |
| **Integration** (compose) | happy path; partial (site without zoning coverage); crash once → succeeded; crash 3× → failed + credit back; hard timeout; SeaweedFS down; two workers racing for one run → exactly one claims it; expiry. **Where:** `make test-stack` (`tests/integration`) drives the compose stack over HTTP, nothing faked: the happy path with every download checked by hash, crash once, crash 3×, expiry, SeaweedFS down. Two workers racing and the hard timeout are tested a level down, where they can be made to happen on cue (worker `test_runs`, `test_job`). Partial needs an optional layer the snapshot lacks, so it waits for Phase 3's layers | every pull request and push to main |
| **Security** | cross-user access → 404 on every route; unauthenticated → 401 everywhere except `/health`, `/health/ready` and the ways into an account (register, log in, verify, reset); expired link refused; 100k-vertex polygon rejected < 100 ms; oversized body; rate limit; CSRF Origin check. **Where:** `services/api/tests/test_security.py` sweeps the app's own route table for the 401 and 404 checks, so a new route is covered, or fails the suite until it is; it also has the expired verify and reset links. Elsewhere: body and vertex caps (`test_projects`), a 1M-vertex polygon refused in under 100 ms (sitekit `test_geometry`), CSRF Origin and forged tokens (`test_auth`), rate limits and the proxy secret (`test_edge`) | every pull request and push to main |
| **Performance** | 20 sites ≤ 1 km² across Essex / Hudson → p95 ≤ 60 s on the reference machine (§16-14) | nightly / manual |
| **Manual acceptance** | Chris, end of Phase 1, in Rhino 8 + AutoCAD: opens clean, units right, layers named, origin near 0,0, contours at real elevations, heights plausible, attribution visible | phase gate |

The brief's acceptance criteria map to: performance (60 s p95), manual acceptance (DXF clean in AutoCAD + Rhino), and unit/security (attribution, quota and invalid-polygon rejections).

---

## 13. Instrumentation

Three streams, kept separate with different access:

- **Product analytics** (no emails):
  - signup, project created, run submitted, run finished (status, duration), artifact downloaded (kind), returning user
  - feeds A1's metrics (§0)
- **Operations:** per-stage durations, failure codes, partial reasons, queue depth, worker heartbeats.
- **Security log** (restricted):
  - logins, failed logins, quota and validation rejections (codes only), rate-limit hits
  - 404s on ids the user doesn't own, a sign of enumeration
  - alert on spikes
- **Never logged:** emails, session tokens, secrets, signed URLs. Logs are JSON keyed by `run_id` / `user_id`.

---

## 14. Phases

Don't start the next phase until the current phase's tests pass.

| Phase | Delivers | Exit |
|---|---|---|
| **0** | monorepo layout (§9); compose with PostGIS, Redis, SeaweedFS (S3); CI (lint, tests, `pip-audit`, `npm audit`); `/health`; pinned lockfiles | `docker compose up` healthy; CI green |
| **1** | `sitekit snapshot build` (Essex + Hudson); `sitekit run` → DXF + 3DM site base; golden tests on the NJIT site | unit + golden tests pass; Chris signs off in Rhino (+ AutoCAD) |
| **2** | API + worker + web: auth, draw, projects, runs, status, downloads, quota holds, reaper, expiry | integration + security tests pass |
| **3** | diagrams 2–5 in 3 presets, SVG/PNG/PDF; field-only layers | diagram goldens; Chris's visual review |
| **4** | **brief-guided analysis** (§17): brief + site in → rough board → tweak by chat, next question or sketch photo | §17.7 tests pass; one NJIT student uses it on a real studio brief (§16-33) |
| **5** | v2, ordered by usage data: LiDAR heights, views, noise, demographics, landmarks, travel times, render-ready context; **area context** from places, traffic and population data, read through the brief (§18.1, §18.2) | — |
| **6** | **phone flow** (§18.3): brief + site in from a phone, site analysis back | §18.4 tests pass |

**Phase 1 exit (2026-11-11).** Unit and golden tests pass, and Chris has explained M1 and M7 back. Chris chose to start Phase 2 before the Rhino / AutoCAD sign-off, on a `phase-2` branch stacked on `phase-1`. **Signed off 2026-11-20:** an architecture student ran the product and opened its files in AutoCAD (Rhino 8 was checked in the first student test, 2026-11-13). Phases 1, 2 and 3 so far merged to `main` the same day (PRs #1 to #3).

**Phase 2 exit (2026-11-13).** Everything in its Delivers column is built and hosted, and Chris checked the hosted app end to end: sign-up, find a site, generate, download. In CI on PR #2, the integration suite passes (5 tests against the compose stack), and so do the database, API and security tests (292). Phase 2 merged after Phase 1, on 2026-11-20.

**Decision rule for heights.** Phase 1 reports the share of buildings with a measured height on the golden site. If it is under 50%, LiDAR-derived heights move into Phase 3.

**Result (2026-11-07):** in the golden snapshot, 162 of 454 Overture buildings (36%) have a height, and 269 (59%) have neither height nor floors. **LiDAR heights move into Phase 3.** Meanwhile, the height chain adds MOD-IV stories (`BLDG_DESC`) after Overture floors.

**Phase 3 order (2026-11-16).** Solid–void is built first. It needs no new data, and it brings the whole sheet pipeline into existence: M5, the SVG/PNG/PDF writers, one preset, the run options and the web controls. The order of the other pieces (zoning + uses, circulation, climate, field-only layers) is not decided yet. **LiDAR heights started 2026-11-20** (Chris): they need no student answer, and later diagrams use heights.

**Assumption A2.** Solid–void is a diagram students have to produce for reviews, so shipping it first is useful on its own. Not validated: we don't know which diagram the first student tester needs next, or what they draw it in (Chris's call, 2026-11-16). The first student who downloads a solid–void sheet tells us; if they need a different diagram first, that one moves up.

**Solid–void reviewed (2026-11-20).** Chris checked a hosted solid–void PDF (`newark-downtown`, ARCH C, 1" = 100'-0", `plain`) and sent it to the student who did the AutoCAD sign-off. A2 waits on their answer, and so does the order of the other Phase 3 pieces.

---

## 15. Who builds what

Learning-first: Chris writes the parts where the system's guarantees live. The agent scaffolds the rest with TODOs and failing tests that define "done". Before any merge, Chris explains the code back (Feynman check).

| Chris implements | Agent scaffolds, Chris reviews |
|---|---|
| M1 polygon validation + area | snapshot builder (M2) |
| Run transition function (§4.1) | layer readers, build steps (M3, M4) |
| Quota hold transaction (§6.2) | writers (M6) |
| Worker claim / heartbeat / commit with attempt token | web UI wiring (M12) |
| Pipeline orchestration (M7): written by the agent at Chris's request (2026-11-10); Chris reviews it and explains it back before merge | compose, CI, Alembic setup |
| Diagram rules (M5, §5.7), from a scaffold with failing tests (Chris, 2026-11-16) | sheet writers: SVG, PNG, PDF (M6) |
| Pipeline step 6, sheets and their checks (M7, §8), from a scaffold with failing tests (Chris, 2026-11-19) | |
| | Brief-guided analysis (§17): written by the agent (Chris, 2026-11-11); Chris reviews it and explains it back before merge |
| | Lots (M13, §5.6): written by the agent (Chris, 2026-11-12) |
| | LiDAR heights (M2, M3, M4; §7): written by the agent (Chris, 2026-11-20); Chris reviews it and explains it back before merge |

---

## 16. Open questions

| # | Question | Default until answered |
|---|---|---|
| 1 | Sites outside Essex + Hudson: reject, or allow with global data (Overture + GLO-30)? Evidence (`docs/research/njit-studio-sites.md`): regular-semester sites found are all in Newark / Jersey City; abroad studios are summer-only. | reject with `out_of_coverage` |
| 2 | Default export unit | ft |
| 3 | Does the student also mark a site lot inside the analysis area (draw or click parcels)? | **resolved 2026-11-12 (Chris):** yes, by picking tax lots: type the address or click the lot (§5.6). The lot is the `site`; the analysis area is proposed around it. A hand-drawn area has no site lot |
| 4 | Auth: library and sign-up rule (any email, or `@njit.edu` only)? | **resolved 2026-11-11 (Chris):** fastapi-users, email + password (argon2), email verification, any email |
| 5 | Plan stub numbers | 10 runs / month, 1 km² |
| 6 | Quota month timezone | calendar month, America/New_York |
| 7 | Newark-area zoning source and per-municipality coverage | NJGIN Municipal Zoning; missing → `partial` |
| 8 | NJ Transit GTFS license terms allow our use? | fall back to OSM stops |
| 9 | Traffic-volume coverage on local streets | road-class weights where no count exists, marked estimated |
| 10 | LiDAR heights v1 or v2 | **resolved by the §14 rule: Phase 3** |
| 11 | Contour interval | 1 m / 2 ft, major every 5th |
| 12 | The 3 style presets: names and look | Chris designs them in Phase 3. Until then, one rough preset, `plain` (§5.7; Chris, 2026-11-19) |
| 13 | A1 targets | 50% activation, 30% retention |
| 14 | Where it runs for real students (VPS? reference machine for the 60 s test?) and TLS setup | **resolved 2026-11-12 (Chris): Railway + Vercel** (§2). TLS from both hosts. The 60 s test runs on the Railway worker. How-to: `docs/deploying.md` |
| 15 | ODbL: are DXF/3DM exports Produced Works or Derivative Databases? | treat as possibly derivative: label exported data "available under ODbL" in every file |
| 16 | 30-day file retention OK? | yes |
| 17 | AutoCAD available for the Phase 1 check? | NJIT Autodesk education license |
| 18 | Which field-only layers ship empty (e.g. observed activity, attitudes, sensory, utilities)? | those four |
| 19 | Postgres row-level security as a second isolation layer? | no in v1; scoped queries + tests |
| 20 | Downloads: publish the S3 endpoint (behind TLS) so signed links work in the browser, or stream files through the API? | **resolved 2026-11-11 (default taken for the Friday build): stream through the API.** Simplest and tightest: no public store, no TLS for it. Revisit if files grow past a few tens of MB |
| 21 | Replace ARQ + Redis with a Postgres-backed queue (`SELECT … FOR UPDATE SKIP LOCKED` on `runs`)? Job state would *be* run state: enqueue joins the hold transaction, and orphaned or lost jobs disappear as failure modes. ARQ is in maintenance mode. | **resolved 2026-11-11 (Chris): Postgres-backed queue.** Redis and ARQ removed (§2, §4.1, §5.4) |
| 22 | M3 reads every row's geometry and filters near the site in Python (core DuckDB has no geometry functions, and runs need no extensions). Fast on the golden snapshot (0.3 s); is it fast enough on the full Essex + Hudson snapshot? | measure when that snapshot is built; if slow, snapshot format 2 adds bbox columns for row-group pruning. **Measured on `newark-downtown`** (18,887 buildings, 2026-11-12): a 500 ft site makes both files in 1.5 s; the 1 km² maximum, downtown, in 11.7 s at 464 MB peak. Fine at this size; the two counties are still unmeasured |
| 23 | The first draft's check `(status = 'partial') = (missing non-empty)` rejects expiring a partial run unless expiry erases `missing[]`. Keep the list on expired runs (the check exempts `expired`), or clear it? | keep it: the run page can still say what the expired files contained |
| 24 | With Redis gone, where do rate-limit counters (S6) live? In the API process is simplest but resets on restart and doesn't span several API instances. | in-process while there is one API instance; move to a Postgres table before running more than one |
| 25 | Which mail provider sends verification and reset emails? The API has a `Mailer` interface; without a provider it refuses to send. | none yet: the local stack prints the link to the API log (`MAIL_MODE=console`), and by default skips verification altogether (`SKIP_EMAIL_VERIFICATION=true`, Chris 2026-11-12) so a supervised test needs no link. Both are local-only. A provider is needed before real students sign up |
| 26 | §17: which language model and provider, and what spending cap per student per month? | none chosen; decide when Phase 4 starts. The model sits behind one interface, like `Mailer` |
| 27 | §17: how long are uploaded briefs, photos and voice notes kept? Briefs are the instructor's writing; photos may show people. | 30 days, as §16-16; private to the uploader; never shown to or used for another student |
| 28 | §17.3: which site facts move which default weights, and at what thresholds ("steep", "short walk")? | the placeholder table in the framework doc; tune after the first student |
| 29 | §17: does a chat tweak cost quota? | no: only a run that produces export files is charged |
| 30 | §17 vs T1: model text is not reproducible. | T1 covers geometry and data diagrams only. Model text is stored when generated and never silently regenerated |
| 31 | §17 vs S8: a brief or a sketch label can carry instructions aimed at the model. | the model has no tools; it can only return board edits that pass a schema check, and its text is escaped like any other untrusted text |
| 32 | §17: phone capture on the site visit, while "mobile" is out of scope for v1. | a responsive web page in Phase 4; no native app |
| 33 | §17: who is the first student, and what do we watch? | one NJIT student on a real studio brief; watch what they tweak first and where they stop. Change the tool from that |
| 34 | §5.3 said idempotency keys are kept 24 h, but the key lives on the run row (`unique (user_id, idempotency_key)`), so it lasts as long as the row. Add a purge, or keep it? | keep it: clients send a fresh UUID per request, and a longer memory only makes replays safer |
| 35 | §5.6: the lots live in the API's memory, built at start-up. Fine for the golden snapshot (under 1,000 lots). The full Essex + Hudson snapshot has a few hundred thousand: how long does start-up take and how much memory does it hold? | in memory; measure when that snapshot is built. If too heavy, load the lots into PostGIS instead. **On `newark-downtown`:** 19,059 lots, built in 1.2 s, holding about 90 MB |
| 36 | §5.6: how much to include around a lot. White asks for three to four blocks of neighborhood context; Newark's blocks run 250 to 600 ft. | 250 / 500 / 1,000 ft, starting at 500. Ask the first student which they used |
| 37 | §5.6: the rule that learns a street's map name (60% of at least 3 lots, 20 m reach) is tuned on the golden snapshot, where it finds exactly two: Broad Street (43 lots the tax records put on MAYOR GIBSON) and Dr. Martin Luther King Jr. Boulevard (59 on ML KING BLVD). Does it hold across two counties? | keep it; review its output when the full snapshot is built. **On `newark-downtown`** it learns 56, nearly all right (Harrison's numbered streets, New Jersey Railroad Avenue, Paterson Street, Irvine Turner Boulevard). One is known wrong: 4 corner lots on DR MLK JR BLVD get Orange Street. Requiring a single road above the share would drop it, and three right ones with it (Schuyler Avenue, 7th Avenue, East Park Street), so the rule stays. A wrong name only adds a hint and a search hit |
| 38 | Hosted sign-up with no mail provider (§16-25): print verification links to the API log (Chris forwards them), or skip verification? Skipping lets anyone with the URL claim any email address. | log the links (`MAIL_MODE=console`); skipping stays local-only |
| 39 | S6 numbers. | per IP, set high enough for a studio logging in together from one campus address: log-in 30 per 5 min; sign-up 30 per hour; reset and verify-token requests 10 per hour; other auth posts 60 per hour. Per session (per IP when logged out): run submit and retry 30 per hour; lot search and map 120 per minute; lot outline 60 per minute. Tune with real use |
| 40 | Deploying: upload from the CLI (`railway up`, `vercel deploy`) or deploy on every push to GitHub? Auto-deploy wants a branch that is always releasable, and Phase 1 and 2 are not on `main` yet. | the CLI, until `main` holds Phase 2 |
| 41 | Hosted, the API holds the bucket's read-write key (§10.3). Accept it, or keep separate keys by running SeaweedFS on Railway too? | accept it for v1: one fewer service to run; nothing in the API writes files |
| 42 | Hosted, how does the snapshot reach the API and worker: baked into their images, or published to the bucket and fetched at start-up? | the bucket (§7). Snapshots are never committed, so an image build can't see one. Changing it means updating two variables, not rebuilding, and the data lives with the app rather than on a laptop. Start-up fetches 49 MB from the same region |
| 43 | First student test (2026-11-13, a 3DM in Rhino 8): 304 lot labels and 7 credit lines, all text dots, buried the site. rhino3dm writes text only as text dots (its `Text` has no constructor), and Rhino draws a dot at a fixed size on screen, in front of the model. How do labels and credits show? | **resolved 2026-11-13 (Chris):** lot labels and the full credits are switched off when the file opens; one short credit line stays visible, naming the copyright holders of the ODbL data and pointing to the Meta layers. If NJOGIS's terms (§7, still unverified) ask for a visible credit, it joins that line. Labels drawn as real text (a stroke font) would fix it properly: later, if students ask for labels |
| 44 | §5.6: the lot picker lists each condominium unit as its own lot, with a small outline inside the building's lot (§7). Merge the units as M3 does, so clicking a condo building picks the whole lot? | not yet: exports merge them. Merge in M13 next |
| 45 | 3DM draped lines: a bridge's or tunnel's centerline and road edge follow the ground under it (a bridge dips into the river valley), since decks aren't modeled | accept for v1 |
| 46 | Address search across towns: the first test's "101 Warren St" found Harrison's lot first (no Newark lot has that number; Newark's "90-102 Warren St" came second). The result list shows the town. Rank by distance to the map view, or ask when an address matches in two towns? | none yet: ask the student which site they meant, then decide |
| 47 | Solid–void: the taxonomy research lists "buildings + tree canopy". Draw canopy? No snapshot has a canopy source. | buildings only |
| 48 | Solid–void: neighbors drawn with a few centimeters between them stay separate solids with a hairline of void. Close gaps under some width so a row of houses reads as one block? | no: merge only footprints that touch or overlap |
| 49 | Solid–void: a skybridge or another part that floats above the ground is drawn as solid, though you can walk under it. Leave these out, or put them in their own group? | solid |
| 50 | Sheet scales and pages: which scales does a studio print at, and on which paper? | the §5.7 ladder (ft: 1" = 100' to 800'; m: 1:1000 to 1:10 000), ARCH A to E. **Paper resolved 2026-11-19 (Chris):** no cap; a big area prints on ARCH E at the larger scale rather than on smaller paper at a smaller one. The scales are still open |
| 51 | An area too long for an ARCH E sheet at the smallest scale (a 1 km² strip 10 km long) | the run fails with `write_failed` |
| 52 | §18.1: Google Maps Platform (Places, Roads, traffic). Its terms forbid storing its content beyond short caches (place ids excepted), showing it off a Google map, and building datasets from it, so Google data can't go into a snapshot, a DXF / 3DM or a printed sheet. It also breaks T1 (results change over time), S8 (fetch URLs only from the pinned manifest) and the worker's no-internet rule (§7). Use it at all, and if so where? | not in exports or diagrams. Open data first: Overture places (CDLA-Permissive-2.0) for what's in the area, NJDOT counts for traffic (§7), Census ACS for population. Google, if used, only for a live map view in the web app, outside the snapshot, after reading the current terms |
| 53 | §18.1: which population facts, at what geography (block group or tract), and how are they worded so a board describes an area, not the people in it? | ACS 5-year at block-group level: population, age, household size, income, tenure, commute mode, car ownership. Counts and shares only, each with its margin of error; never a label for a group |
| 54 | §18.1: "metropolis" context: what does the student need beyond the analysis area: city-scale transit lines, distances to downtown / NJIT / Penn Station, the region's map? | a small locator inset on the sheet with transit lines and named anchors, from the snapshot; ask the first student |
| 55 | §18.2: how much may the brief change the analysis: only weights and which diagrams lead (§17.3), or also which data is fetched and how a finding is worded? | weights, order and the draft findings' wording; the data and the diagrams stay the same for the same site (T1) |
| 56 | §18.3: phone flow: a responsive web page (§16-32) or an installable web app (PWA, offline queue for a site visit with no signal)? Native apps? | responsive web page first; PWA if students hit no-signal sites; no native app |
| 57 | §18.3: on a phone, which outputs come back: the board on screen only, or also the DXF / 3DM and PDF sheets to forward to a laptop? | the board on screen, plus a link to the same run's files on the desktop site; no CAD viewing on the phone |
| 58 | §18.3: picking a site on a phone: type the address, use the phone's location, or tap the lot (§5.6)? | address search and tap the lot; location only to center the map, asked for once and never stored |
| 59 | LiDAR tiles: USGS serves `NJ_NE6County_B23`'s point cloud only from rockyweb, which answers scripted requests with HTTP 429 and a bot check; its AWS copies hold the metadata and previews only. How does the builder get tiles? | **for `newark-downtown` (Chris, 2026-11-20):** Chris downloads its 16 tiles (5.2 GB) in a browser into a folder the builder reads. The full Essex + Hudson snapshot needs many more: ask USGS for scripted access, or find another copy (NOAA Digital Coast, NJOGIS) before then |
| 60 | LiDAR roof rule numbers: 1 m inward, ≥ 20 points, 90th percentile, classes left out, 2 m minimum height. A tree over a low roof still raises it. | these; compare with Overture's measured heights on `newark-downtown` and tune |
| 61 | A building built after the 2023 flight has ground points (or none) where its roof is, and falls through to Overture or floors; one demolished since may still carry an old Overture footprint and a 2023 roof. | accept: the chain covers the first; the second follows Overture's data |

---

## 17. Brief-guided analysis (Phase 4)

Added 2026-11-11 at Chris's direction. The full design, with the reasons behind it, is `docs/research/brief-guided-analysis-framework.md`. This section is the part the code must honor. Contracts and tables are written when Phase 4 starts, not before: they depend on what Phases 2 and 3 end up shipping.

### 17.1 What it is

A chatbot for site analysis. The student puts in a brief and a site and gets a rough board back; everything after that is a tweak.

### 17.2 Flow

| Step | What happens |
|---|---|
| **In** | brief (paste or upload) + site (the project's boundary). Optional: a one-line position, photos, sketches. Nothing else is required before the first result |
| **Out** | the rough board: brief card, influence wheel with default weights, one data diagram and draft finding per influence, and the gaps only the student can fill |
| **Tweak** | say it in chat, answer the next question, or upload a sketch photo. The tool files each tweak under the right influence. Every question can be skipped |

### 17.3 The influence wheel

- Eleven influences (White): location, neighborhood context, size and zoning, legal, natural features, man-made features, circulation, utilities, sensory, human and cultural, climate.
- Weights: **core** (at most 3), **supporting** (at most 4), **baseline** (the rest).
- **Default weights come from the site's data**, each with the site fact behind it (§16-28).
- **The student sets the weights.** The tool asks once to confirm a change.
- No influence can be removed. Size and zoning, legal, circulation and climate always keep at least their data diagram.

### 17.4 Rules for the tool's questions

- A question names one influence and quotes its reason: a site fact, a brief phrase, or the student's own words. No reason, no question.
- At most 2 follow-ups per answer.
- Questions are about conditions. Design responses are blank frames the student draws in (P4).
- Off-wheel ideas go to a parked list, never into a question.

### 17.5 Evidence

Everything on the board carries one tag: **data** (named source), **observed** (the student, with date and time), **judged** (the student's rating or reading), **unknown** (asked, not answered). Anything the tool proposes is a **suggestion** until the student accepts it. This extends P2.

### 17.6 Sketches

- Photo upload only.
- The student pins the sketch to the site base with two points and confirms any numbers the tool reads from it.
- Rough dimensions are stored with their method (paced, counted, compared, measured) and shown as estimates.
- The sketch appears on the board as drawn. The tool never redraws it.

### 17.7 Tests that define "done"

- Brief + site with no other input produces a complete rough board.
- A question with no quoted reason, or a reason not found in its source, is rejected before it reaches the student.
- A third follow-up is never sent.
- The tool cannot write an `observed` or `judged` item; only a student action can.
- A weight change by the student is never overridden by a later default.
- Core and supporting limits hold; a removed influence is impossible.
- One student's brief, photos and answers are never readable by another (S2).
- Model output that fails the schema check changes nothing on the board (§16-31).

---

## 18. Area context and the phone flow (Phases 5 and 6)

Added 2026-11-20 at Chris's direction, as ideas. Like §17, contracts and tables are written when each phase starts; until then the open questions (§16-52 to §16-58) hold the defaults.

### 18.1 Richer area context

What a student wants to know about the area beyond what the site base shows:

| What | Example | Candidate sources | Notes |
|---|---|---|---|
| **What's around** | shops, schools, parks, churches, transit, vacant lots, by type and distance | Overture places; OSM; Google Places (§16-52) | a points layer by category, plus a walk-distance ring |
| **Building details** | use, year built, stories, value class | MOD-IV (§7, S10 still applies), Overture buildings | partly built: M3 already reads these |
| **Roads and traffic** | class, width, volume, peak direction | Overture, NJDOT counts (§7), Google traffic (§16-52) | live traffic is a moment, not a fact: if shown, it carries its date and time |
| **Metropolitan context** | where the site sits in the city and region: transit lines, anchors, distances | GTFS (§7), Overture, TIGER | §16-54 |
| **Who lives there** | population, age, households, income, tenure, how people get to work | Census ACS 5-year | area facts only, with margins of error (§16-53); never about a person |

Every new source goes through §7: pinned in the snapshot manifest, licensed for export, credited (P1). A source that can't be pinned or exported (§16-52) can only feed a live view in the web app, marked as such, and never a file.

### 18.2 Read through the project

The brief (§17) decides how the area context is used, not just which diagrams are drawn. Examples: a library brief raises schools, transit and walk distance; a housing brief raises population, tenure and noise; a market brief raises what's around and foot traffic. Each emphasis is a §17.3 default weight with the site fact and the brief phrase behind it, so the student can see why and change it. How far the brief may reach is §16-55.

### 18.3 Phone flow

The use case: a student away from a desk thinks "I need to finish my site analysis", opens the site on their phone, puts in the brief, picks the site, and gets the analysis back.

| Step | On the phone |
|---|---|
| **In** | paste the brief or upload a photo or PDF of it; find the site by address or tap the lot (§16-58) |
| **Wait** | the run's progress (P5); the student can leave and come back |
| **Out** | the rough board (§17.2) readable on a phone screen; the files wait on the desktop site (§16-57) |
| **Tweak** | chat, answer the next question, or take a photo of a sketch (§17.6) |

Same API, auth and quota as the desktop site: the phone flow is a set of screens, not a second backend. Form: §16-56.

### 18.4 Tests that define "done" (Phase 6)

- On a 390 px wide screen, a student can sign in, put in a brief, pick a site, start a run and read the board, with no sideways scrolling.
- A run started on the phone shows up on the desktop site with the same files.
- Location, if granted, centers the map and is never sent to the API or stored.
- Every S-invariant holds on the phone screens as on the desktop ones (the same API routes, so the same security tests).
