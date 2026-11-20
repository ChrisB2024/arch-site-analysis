# Running and checking the project locally

Run every command from the repo root. In VS Code, open a terminal with `` Ctrl+` `` and it starts there. `make help` lists every `make` command.

## 0. One-time setup

Skip anything already done.

```sh
make setup        # install Python (uv) and web (pnpm) dependencies from the lockfiles
make env          # write .env with random local secrets; never committed, refuses to overwrite
colima start      # start the Docker VM (needed only for sections 5 and 6)
```

## 1. The quality gate: `make check`

```sh
make check
```

It runs, in order:
- the linter (ruff for Python, eslint for the web app)
- the Python tests
- the web typecheck
- a known-vulnerability scan of every pinned dependency

These are the same checks CI runs on every push, minus the Docker stack.

A pass looks like this:

```
All checks passed!                  ← ruff lint
39 files already formatted          ← ruff format
67 passed                           ← pytest
No known vulnerabilities found      ← Python dependency audit
1 vulnerabilities found             ← pnpm audit: expected, see below
Severity: 1 moderate
```

The one moderate finding is in dev-only lint tooling (`minimatch`). It never ships to users and sits below the failure threshold (high), so it doesn't fail the check.

If any step fails, `make` stops there and prints the error. To fix lint and formatting automatically:

```sh
make fmt
```

## 2. Run the M1 tests by name

```sh
uv run pytest packages/sitekit/tests/test_geometry.py -vv
```

This prints all 40 tests by name: the exact list of what `sitekit.geometry` promises. Use `-vv`: the project's config already passes `-q`, so a single `-v` only cancels it out. To run just one, or the ones matching a word:

```sh
uv run pytest packages/sitekit/tests/test_geometry.py -vv -k bowtie
```

## 3. Use the validator by hand

Validate the golden site:

```sh
uv run python -c "
import json
from shapely.geometry import shape
from sitekit.geometry import validate
g = 'packages/sitekit/tests/golden/washington-park/'
cov = shape(json.load(open(g + 'snapshot/coverage.geojson'))['geometry'])
site = validate(json.load(open(g + 'boundary.geojson'))['features'][0]['geometry'], coverage=cov)
print(round(site.area_m2), 'm²', site.centroid)
"
```

Expect about `383000 m²` and a centroid near Washington Park, about `(-74.173, 40.744)`.

Now break it. A bowtie, where the outline crosses itself, must be rejected, never repaired:

```sh
uv run python -c "
from shapely.geometry import box
from sitekit.geometry import validate, ValidationError
bowtie = {'type': 'Polygon', 'coordinates': [[[-74.175, 40.742], [-74.172, 40.745],
          [-74.172, 40.742], [-74.175, 40.745], [-74.175, 40.742]]]}
try:
    validate(bowtie, coverage=box(-74.4, 40.6, -73.98, 40.9))
except ValidationError as e:
    print('rejected:', e)
"
```

Expect `rejected: boundary: self_intersection`. Other things to try: a polygon in Philadelphia (`out_of_coverage`), a 10 m square (`too_small`), or a ring with a repeated point (`repeated_vertex`).

## 4. The CLI and the golden snapshot

```sh
uv run sitekit --version
uv run sitekit snapshot verify packages/sitekit/tests/golden/washington-park/snapshot
```

`verify` re-hashes every data file against `manifest.json` and prints the layer counts: 454 buildings, 954 road segments, 910 parcels, plus the DEM and coverage. If any file is changed or missing, it refuses and names the file.

## 5. The backend stack (Docker)

Colima must be running (`colima start`).

```sh
make up       # build + start everything; returns once the API and worker are healthy
make smoke    # readiness check through the API → {"status":"ok"}
make ps       # status of every container
make logs     # follow live logs; Ctrl+C stops following (the stack keeps running)
make down     # stop the stack; data volumes are kept
make test-db  # schema tests against the real Postgres (starts and migrates the db)
```

The first `make up` builds images and takes a few minutes; later runs take seconds. What's running:

| Container | What it is |
|---|---|
| `db` | Postgres 18 + PostGIS |
| `s3` | SeaweedFS file storage |
| `migrate` | one-shot: applies database migrations, then exits |
| `api` | FastAPI on http://127.0.0.1:8000 (only `/health` and `/health/ready` exist so far) |
| `worker` | claims queued runs from Postgres and runs the pipeline |

To see readiness report a failure honestly:

```sh
docker compose stop s3 && make smoke     # → {"status":"unavailable","failed":["s3"]}, HTTP 503
docker compose start s3                  # wait ~10 s for it to become healthy
make smoke                               # → {"status":"ok"}
```

## 6. The web app

```sh
pnpm dev
```

Open http://localhost:3000. You should see the map at NJIT with OpenFreeMap / OpenStreetMap attribution in the corner. `Ctrl+C` stops it.

## When you're done

```sh
make down && colima stop    # stop the stack, then free the ~6 GB the VM holds
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Cannot connect to the Docker daemon` | `colima start` |
| `run 'make env' first` | `make env` |
| `VIRTUAL_ENV … does not match the project environment` | harmless: uv uses the project's `.venv` anyway; `deactivate` silences it |
| `address already in use` on port 8000 or 3000 | another copy is running: `make down`, or stop the other `pnpm dev` |
| `make smoke` fails right after `make up` | give it ~10 s, then `make ps` to see which container isn't healthy, and `make logs` for why |
| lint or format errors in `make check` | `make fmt`, then run `make check` again |

## Committing your work

```sh
git status                      # see what changed
make check                      # must pass before committing
git add -A
git commit -m "Short description of the change"
git push                        # CI runs the same checks on GitHub
```
