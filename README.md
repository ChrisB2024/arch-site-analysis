# archiMap rebuild

Draw a site in Newark (Essex + Hudson counties, NJ) and get:
- data-backed site-analysis diagrams (SVG, PNG, PDF)
- a CAD/3D site model (DXF, 3DM)

All of it is built from open data. Spec: [docs/specs/00-v1-spec.md](docs/specs/00-v1-spec.md) ([PDF](docs/specs/00-v1-spec.pdf)).

**Status:** Phase 0, scaffold. See spec §14 for the phase plan.

## Layout

```
apps/web/           Next.js + MapLibre GL 6 + OpenFreeMap      (spec M12)
services/api/       FastAPI: auth, projects, runs, quota holds  (M8)
services/worker/    ARQ worker: pipeline, reaper, expiry        (M9, M11)
packages/sitekit/   shared pipeline + `sitekit` CLI             (M1–M7)
infra/              Postgres roles, SeaweedFS (S3), env script
docs/               specs, research, tools
```

## Prerequisites

| Tool | Version | Used for |
|---|---|---|
| uv | 0.10+ | Python 3.13 workspace |
| Node + pnpm | 24 + 11 | web app |
| Docker + Compose | recent | local stack |
| pandoc + Chrome | any | spec PDF (optional) |

## Quickstart

```sh
make setup        # install from the lockfiles
make check        # lint, tests, typecheck, dependency audit (same gates as CI)
make env          # write .env with random local secrets (never committed)
make up           # PostGIS, Redis, SeaweedFS, migrations, API, worker; waits for healthy
make smoke        # GET /health/ready through the published port
pnpm dev          # web app on http://localhost:3000
```

`make help` lists every target. Step-by-step guide, with expected output and troubleshooting: [docs/running-locally.md](docs/running-locally.md).

## Security defaults

- Only the API is published, and only on `127.0.0.1:8000`.
- Postgres, Redis and S3 sit on an internal Docker network with no internet route.
- Each service has its own database role and S3 key with least privilege (spec §10.3).
- Migrations run in a one-shot container, as the only role allowed to change the schema.
