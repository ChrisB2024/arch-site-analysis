# Deploying archiMap: Railway + Vercel

For whoever deploys: what runs where, the one-time setup, and how to release. The rules behind it are in the spec: §2 (hosting rows), S11 and S12, §10.1, §10.3, and §16-14 and §16-38 to §16-41.

## Where it is

| | |
|---|---|
| Web | https://archimap-xi.vercel.app (Vercel project `archimap`) |
| API | https://api-production-3c9545b7.up.railway.app (answers only the web app, S12) |
| Railway | project `archimap`, environment `production`, region US East (`us-east4`) |

First deployed 2026-11-12, and checked end to end the same day: sign-up, find a site, generate, download.

## What runs where

| Piece | Host | Built from | Notes |
|---|---|---|---|
| web | Vercel | `apps/web` | `/api/*` is proxied to the API with a shared secret (S12) |
| api | Railway service `api` | `services/api/Dockerfile` | the only public Railway service |
| migrate | Railway service `migrate` | the same image, `API_ROLE=migrate` | runs the migrations and exits; the only holder of the migrator password |
| worker | Railway service `worker` | `services/worker/Dockerfile` | private; restarts itself after a stuck run |
| db | Railway service `db` + a volume at `/var/lib/postgresql` | `infra/postgres/Dockerfile` | Postgres 18 + PostGIS 3.6; creates the roles on first start |
| files | Railway bucket `files`, region `iad` | — | private, S3-compatible |

The data snapshot lives in the bucket (spec §7). At start-up, the api and worker fetch the one named by `SNAPSHOT_KEY` into `/snapshot` and check it against `SNAPSHOT_SHA256`, its manifest's hash. Today that is `newark-downtown@2026.11`: NJIT, University Heights, Rutgers-Newark, downtown, Penn Station, the western Ironbound and the Central Ward.

## One-time setup

Only the two log-ins need a person; everything else is the CLI. Run from the repo root.

### 0. Log in

```sh
railway login
vercel login
```

### 1. Project, services, volume, bucket

```sh
railway init --name archimap
for s in db migrate api worker; do railway add --service "$s"; done
# New services start in US West; students and the bucket are in the East.
for s in db migrate api worker; do railway service scale --service "$s" us-east=1 us-west=0; done
railway bucket create files --region iad
```

The volume has to be created **after** the move, with its region named: `railway volume add` puts it where the service last ran (US West), and a volume can't follow its service without a migration. With the ids from `railway status --json`:

```sh
railway api 'mutation($input: VolumeCreateInput!) { volumeCreate(input: $input) { id name } }' \
  --variables '{"input": {"projectId": "<project>", "environmentId": "<environment>",
    "serviceId": "<db service>", "mountPath": "/var/lib/postgresql", "region": "us-east4-eqdc4a"}}'
```

### 2. Variables

Secrets are generated here and sent straight to Railway; they are never printed or saved. Hex is used so they can sit in a database URL as-is.

```sh
secret() { openssl rand -hex 32; }
set_secret() { secret | railway variable set "$2" --stdin --service "$1" --skip-deploys; }

# db: the image and the four passwords
railway variable set RAILWAY_DOCKERFILE_PATH=infra/postgres/Dockerfile --service db --skip-deploys
for v in POSTGRES_PASSWORD MIGRATOR_DB_PASSWORD APP_API_DB_PASSWORD APP_WORKER_DB_PASSWORD; do
  set_secret db "$v"
done

DB='${{db.RAILWAY_PRIVATE_DOMAIN}}:5432/archimap'
S3=(
  'S3_ENDPOINT_URL=${{files.ENDPOINT}}' 'S3_BUCKET=${{files.BUCKET}}'
  'S3_ACCESS_KEY=${{files.ACCESS_KEY_ID}}' 'S3_SECRET_KEY=${{files.SECRET_ACCESS_KEY}}'
  'S3_REGION=${{files.REGION}}' 'S3_ADDRESSING_STYLE=virtual'
)

railway variable set --service migrate --skip-deploys \
  RAILWAY_DOCKERFILE_PATH=services/api/Dockerfile API_ROLE=migrate \
  "MIGRATOR_DATABASE_URL=postgresql+asyncpg://migrator:\${{db.MIGRATOR_DB_PASSWORD}}@$DB"

railway variable set --service api --skip-deploys \
  RAILWAY_DOCKERFILE_PATH=services/api/Dockerfile PORT=8000 MAIL_MODE=console \
  "DATABASE_URL=postgresql+asyncpg://app_api:\${{db.APP_API_DB_PASSWORD}}@$DB" "${S3[@]}"
set_secret api AUTH_SECRET

railway variable set --service worker --skip-deploys \
  RAILWAY_DOCKERFILE_PATH=services/worker/Dockerfile \
  "DATABASE_URL=postgresql://app_worker:\${{db.APP_WORKER_DB_PASSWORD}}@$DB" "${S3[@]}"
```

The proxy secret goes to both hosts, so it passes through one private temp file:

```sh
umask 077; f=$(mktemp); openssl rand -hex 32 > "$f"
railway variable set PROXY_SECRET --stdin --service api --skip-deploys < "$f"
# after step 5's `vercel link`:
vercel env add PROXY_SECRET production < "$f"
rm -f "$f"
```

### 2b. Data snapshot

Snapshots are built on a laptop from public data and never committed (spec §7). The region is a GeoJSON polygon in `infra/snapshots/`. The build takes about 90 s for `newark-downtown` and needs no Docker:

```sh
uv run sitekit snapshot build --region infra/snapshots/newark-downtown.geojson \
  --name newark-downtown --version 2026.11 --out snapshots/newark-downtown-2026.11
```

`publish.py` uploads it with the api's variables, so the bucket key stays in Railway. It prints the two settings that select it, which go to both services:

```sh
railway run --service api -- uv run --package archimap-api \
  python infra/snapshots/publish.py snapshots/newark-downtown-2026.11
for s in api worker; do
  railway variable set --service "$s" --skip-deploys SNAPSHOT_KEY=… SNAPSHOT_SHA256=…
done
```

A published snapshot is never replaced. A rebuild gets a new version, so a different snapshot under the same key is refused.

### 3. Deploy, in order

`railway up` uploads the repo minus `.gitignore`d files, and Railway builds the images. Railway's builder refuses a Docker cache mount without a literal service id, so the Dockerfiles use none.

```sh
railway up --service db --detach        # wait until the db deployment is active
railway up --service migrate --ci       # builds, migrates, exits 0
railway up --service api --detach
railway up --service worker --detach
railway domain --service api --port 8000   # prints https://api-….up.railway.app
```

### 4. Web

The CLI can't set a project's root directory, so the project is created through the API: `apps/web` as its root, Node 24 to match `engines`. `.vercelignore` limits the upload to the web app and the root pnpm files.

```sh
echo '{"name": "archimap", "framework": "nextjs", "rootDirectory": "apps/web"}' \
  | vercel api /v11/projects -X POST --input -
echo '{"nodeVersion": "24.x"}' | vercel api /v9/projects/<project id> -X PATCH --input -
vercel link --yes --project archimap

# --non-interactive matters: without it, `env add` can wait on a prompt that never shows.
vercel env add API_URL production --value https://api-….up.railway.app --no-sensitive --yes --non-interactive
vercel env add ENABLE_EXPERIMENTAL_COREPACK production --value 1 --no-sensitive --yes --non-interactive  # pnpm 11 as pinned
vercel deploy --prod --yes --non-interactive   # prints https://archimap-….vercel.app
```

The proxy secret is added from the temp file in step 2, with `--sensitive --yes --non-interactive`.

Then tell the API which origin may write (spec §10.1 B1):

```sh
railway variable set WEB_ORIGIN=https://archimap-….vercel.app --service api
```

### 5. Check

- Open the Vercel URL, create an account, find a site, generate, download.
- Sign-up links are printed to the API log until there is a mail provider (§16-38): `railway logs --service api | grep mail:verify`.
- `curl https://api-….up.railway.app/projects` answers 403 `direct_access` (S12).
- `curl https://api-….up.railway.app/health/ready` answers 200: database and bucket reachable.

## Releasing a change

- **Web:** `vercel deploy --prod`.
- **API or worker:** `railway up --service api --detach` and the same for `worker`.
- **A new migration:** `railway up --service migrate --ci` first, then api and worker. Railway can't order services, so this is two steps (§10.3).
- **New data snapshot:** build and publish it (step 2b), then set the two variables on api and worker without `--skip-deploys`. They restart on the new data; no rebuild. Runs already made keep the snapshot they were made with.

## Costs

Set a spending limit once, so a runaway service can't surprise you: `railway usage` shows the bill and manages limits.

- **Railway Hobby:** $5 a month, which includes $5 of usage. Four small, mostly idle services should stay close to that. The bucket is $0.015 per GB-month, with free downloads.
- **Vercel Hobby:** free, for non-commercial use. Move to Pro before archiMap charges anyone.

## The laptop afterwards

Once the hosted app works, the local stack can stop (`make down`, then `colima stop`). Docker's build cache inside Colima is the biggest reclaimable item (`docker system df`).
