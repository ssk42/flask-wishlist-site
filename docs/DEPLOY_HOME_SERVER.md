# Deploying Wishlist on the home server

[The current hosted Wishlist](https://gifts.stevereitz.dev) is served by the
`flask_app` container in the home server’s existing `~/home-server` Compose
project. Its app checkout is `~/home-server/flask-app`, and the application
is baked into the container image. Use a machine with authorized LAN SSH access
and confirm the current serving image and commit before each release.

The GitHub Heroku workflow is a separate target and does not deploy this server.
The numbered phases below document the original API v1 rollout. They are not
instructions to repeat initial provisioning, backfill or migrations for every
release. Before a routine release, check the current CI and deployed revision,
choose the narrowest suitable deploy path, and preserve a verified rollback.
Do not copy environment values or gift records into a deploy log or status note.

The deploy requires a readable, clean Wishlist checkout on the host. If the checkout is missing, unreadable, or has local changes, stop before fetching or switching branches and resolve the checkout separately.

For an already configured host, first verify CI succeeded on the exact reviewed
main commit you intend to serve, then pass its full SHA from the LAN-connected
computer:

```sh
bash scripts/deploy-home-server.sh --expected-main "$CHECKED_MAIN_COMMIT"
```

The script refuses to run if upstream main no longer matches that SHA or the
host checkout is not clean and on main. It checks the same SHA and clean status
again before building. Do not substitute a newer main revision without checking
it first. If the script pauses Watchtower, it restores it on normal exit or a
recoverable failure; it leaves an initially stopped Watchtower stopped.

The database backup is written privately to a unique file. Only a completed, non-empty dump is published as a release backup. The deploy stops before changing containers if the remote command fails or does not confirm that it published the backup. An earlier backup is never overwritten.

After building, before migration or service replacement, the full deploy helper verifies the three newly built image IDs, checks the committed server/runtime file hashes and rejects extra runtime files in each image, runs dependency checks and a synthetic production startup/login probe (throwaway SQLite in the candidate container, including the real Sentry SDK with a discard transport) with networking disabled. The same startup probe verifies the committed first-party browser asset helper, anonymous shell/CSP, CSS/JS/font bytes and MIME types before migration or service replacement. The background task registry must also load. It stops before migration or service replacement on missing/mismatched images, changed checkout, dependency failure, or startup failure. It rechecks the verified image IDs and the resolved Compose service mappings before migration and recreation, forbids pulls or a second build during recreation, and verifies the image IDs of the actual running containers afterward. It refuses application-tree mounts that would override the verified image content.

The image admission check also rejects local environment files, application log artifacts (including rotated logs), and SQLite files, journals, sidecars and backups anywhere in the baked application tree, plus a pre-existing root instance directory. It checks only their filenames; it never reads their contents. The checked-in public `.env.example` remains allowed.

Before a full release, compare the installed names and versions in the verified serving image and newly admitted candidate image, even if `requirements.txt` did not change. Dependency resolvers can advance transitive or open-ended packages independently. On the home server, run the read-only comparison with the two full immutable image IDs:

```sh
python3 scripts/compare-home-server-dependencies.py --before "$SERVING_IMAGE_ID" --after "$CANDIDATE_IMAGE_ID"
```

The command runs `pip list` in temporary network-disabled containers, requires matching Linux platform, compares normalized package names, and reports added, removed and version-changed dependencies without printing any image configuration, environment values, direct URLs or application data. Review differences rather than assuming any change is harmless; a comparison is informational and does not replace candidate admission, `pip check` or normal test gates.

The full deploy helper then waits for the services to start, requires an HTTP 200 from the origin login, and requires the worker to answer. It stops and reports a failure if any of those checks fail. It then checks a temporary API session via `/api/v1/me` and then revokes it. It does not fetch gift records or log the login response. Set `WISHLIST_API_SMOKE_EMAIL` in the host environment to override the existing smoke account.

When rolling out the pinned first-party Bootstrap, HTMX and icon assets, run the read-only public asset check against the exact reviewed main SHA after the origin is updated:

```sh
python3 scripts/verify-public-wishlist-assets.py --commit "$CHECKED_MAIN_COMMIT"
```

The check uses only anonymous canonical login and versioned static URLs (including both font URL queries), compares each payload with the committed manifest/bytes and requires standard media types, matching integrity attributes and the same-origin script policy. A redirect, edge challenge, stale response or MIME mismatch is a failed verification, not a pass. Exercise the exact candidate under production Gunicorn before rollout, and keep this check separate from the installed-worker retirement/activation gate.

## Routine release verification

1. **Use the tested commit, not just a green branch.** Match the hosted push
   checks to the full main commit SHA. A job cancelled before running is not
   a pass. Check the database migration job and that the WishlistKit test
   step actually ran. A skipped full app build is not a native test result.
2. **Review resolved dependencies before switching.** When practical, release
   dependency changes separately from user-facing fixes. Compare the packages
   using `scripts/compare-home-server-dependencies.py` and run
   `python -m pip check` in the candidate. Existing unpinned or transitive dependencies can
   change even when the new declarations are exactly as reviewed. Check the
   image you will start, not just an older build, then confirm the installed
   versions again after rollout.
3. **Keep image rollback separate from database restore.** For a full
   release, preserve the known-serving web, worker and scheduler images.
   Confirm the backup completed and record the schema revision. Keep backup
   contents, environment values, and account and gift records out of logs.
4. **Confirm what actually serves.** Check the origin login, worker,
   authenticated smoke result, serving image IDs and changed public asset
   bytes; confirm unrelated services were not restarted. If a release
   activates the root offline worker, verify retirement before rollout.
   Removing the worker URL alone does not retire an installed worker.

## Facts established so far

| | |
|---|---|
| Host | `hp-server` → `192.168.1.251`, **Ubuntu 26.04 LTS**, Linux 7.0.0-28 |
| Access | SSH key installed for `steve@hp-server` (`ssh-copy-id` done) |
| Sleep | The box sleeps and ignored Wake-on-LAN — see [Keeping it awake](#keeping-it-awake) |

### Actual topology (from Phase 0)

Docker Compose, **not** systemd, and **not** this repo's `docker-compose.yml` —
it's a separate compose project in `~/home-server`:

| Container | Image | Ports |
|---|---|---|
| `flask_app` | `home-server-flask_app` (locally built) | `0.0.0.0:5000→5000` |
| `postgres_db` | `postgres:15-alpine` | `5432` (internal) |
| `redis` | `redis:7-alpine` | — (internal broker/cache) |
| `celery_worker` | `home-server-celery_worker` (locally built) | — (background tasks) |
| `celery_beat` | `home-server-beat` (locally built) | — (scheduler) |
| `cloudflared` | `cloudflare/cloudflared` | — (public ingress) |
| `vaultwarden` | `vaultwarden/server` | `0.0.0.0:8080→80` |
| `watchtower` | `containrrr/watchtower` | — (auto-updates vaultwarden only) |

Four consequences that change this deploy:

1. **Postgres, not SQLite** → back up with `pg_dump`, and migrations run inside
   the container. Note it's Postgres **15**, while this repo's own compose file
   pins 16 — don't "helpfully" align them; upgrading a live cluster is a
   separate, riskier job.
2. **Redis + a Celery worker + Celery beat now run** (added after the original
   runbook). APNs push fan-out enqueues to Celery and **does deliver**. Beat
   dispatches `update_stale_prices_async` every 6 hours so prices refresh
   automatically (a fix for the pre-2026-08-08 gap where nothing scheduled
   price refreshes).
3. **`cloudflared` means the app is publicly reachable**, so `/api/v1` will be
   too. The only gate is the family code, and `POST /api/v1/auth/login` is rate
   limited to 5/min — but Flask-Limiter without Redis falls back to per-process
   in-memory storage, so that limit is weaker than it looks. See
   [Public exposure](#public-exposure).
4. **watchtower may restart containers on its own.** If it auto-pulls
   `home-server-flask_app`, an unexpected restart mid-deploy is possible;
   consider pausing it during the migration.

### Per-service image naming + PYTHONPATH (gotchas that cost a deploy cycle)

- Each compose service with a `build:` gets its **own image** named
  `<project>-<service>` — `home-server-flask_app`, `home-server-celery_worker`,
  `home-server-beat`. `docker compose build flask_app` rebuilds **only** the web
  image; to redeploy the worker or beat you must
  `docker compose build celery_worker beat` / `home-server-beat` too. The
  containers do not share one image.
- The compose `celery_worker` and `beat` services set **`PYTHONPATH=/app`** in
  their environment. Without it the forked task processes cannot
  `import app` and every task dies with `ModuleNotFoundError: No module named
  'app'` even though the module is importable interactively from `/app`.
- The worker's healthcheck is `celery -A celery_app inspect ping` (the
  Dockerfile's default pings `:5000`, which the worker never serves, so it
  showed `unhealthy` permanently).

### Still unknown (Phase 0.5 answers these)

- Where the wishlist source lives, and whether it's **bind-mounted** into
  `flask_app` (a `git pull` on the host is enough) or **baked into the image**
  (requires `docker compose build`).
- The container's `DATABASE_URL` / `FAMILY_PASSWORD` / `REDIS_URL` wiring.
- The live Alembic revision.

For releases that change only CSS or templates, see the [web-only rollout checklist](DEPLOY_WEB_ONLY.md) before using the full application deploy below.

## What this deploy changes

1. Adds the `api_v1` blueprint (token-authenticated JSON API) — additive, no web routes change.
2. **Creates two tables** via migration `e20431cbf8bc`: `api_token`, `device`.
3. Adds Python deps: `httpx[http2]`, `pyjwt[crypto]`.
4. Optionally sets `APNS_*` env vars for push (the API works fine without them).

Step 2 is the only irreversible part. Phase 2 backs the database up first.

---

## Phase 0 — Discovery (read-only, safe)

The repo ships both a `Procfile` (gunicorn) and a `docker-compose.yml`
(postgres + redis + web), so how *this* box runs the app determines everything
below. Run this and paste the whole output back:

```bash
ssh steve@hp-server bash -s <<'EOF'
echo "── host ──"; hostname; uname -sr; (lsb_release -ds 2>/dev/null || head -1 /etc/os-release)
echo "── what is serving :5000 ──"; (sudo ss -ltnp 2>/dev/null || ss -ltnp) | grep -E ':5000|:8000' || echo "nothing on 5000/8000"
echo "── docker ──"; (docker ps --format '{{.Names}}\t{{.Image}}\t{{.Ports}}' 2>/dev/null || echo "no docker access")
echo "── systemd units mentioning wishlist/gunicorn ──"
systemctl list-units --type=service --no-pager 2>/dev/null | grep -iE 'wishlist|gunicorn|celery' || echo "none"
echo "── candidate app dirs ──"
for d in ~/wishlist ~/flask-wishlist-site /srv/wishlist /opt/wishlist /var/www/wishlist; do [ -d "$d" ] && echo "FOUND $d"; done
find ~ -maxdepth 3 -name 'app.py' -path '*wishlist*' 2>/dev/null | head
echo "── nginx/caddy in front? ──"; ls /etc/nginx/sites-enabled 2>/dev/null; ls /etc/caddy 2>/dev/null
EOF
```

**Stop here.** The output decides: Docker Compose vs systemd+gunicorn, the app
path, and whether a reverse proxy fronts it.

---

## Phase 1 — Get the API v1 code onto the server

API v1 currently lives on branch `worktree-api-v1` (PR #42). Two options:

**Preferred — merge first, deploy `main`:** merge PR #42 on GitHub, then the
server just pulls `main`. Keeps the box on a released branch.

**Or deploy the branch directly** (fine for a home server, but the box is then
on an unmerged branch — remember it):

```bash
ssh steve@hp-server
cd <APP_DIR_FROM_PHASE_0>
git remote -v                 # confirm it points at ssk42/flask-wishlist-site
git fetch origin
git status --porcelain        # MUST be empty; local edits would be clobbered below
```

If `git status` shows local changes, stop and inspect them — someone edited the
server copy directly, and that work is not in git.

```bash
git checkout main && git pull --ff-only origin main
#   ...or, for the unmerged branch:
# git fetch origin worktree-api-v1 && git checkout worktree-api-v1 && git pull --ff-only
```

---

## Phase 2 — Back up the database (do not skip)

**SQLite** (if Phase 0 showed no postgres container):

```bash
cd <APP_DIR>
cp instance/wishlist.sqlite ~/wishlist-backup-$(date +%F-%H%M).sqlite
ls -la ~/wishlist-backup-*.sqlite
```

**Postgres in Docker** (if Phase 0 showed a `postgres` container):

```bash
docker exec <PG_CONTAINER> pg_dump -U <PGUSER> <PGDATABASE> \
  > ~/wishlist-backup-$(date +%F-%H%M).sql
ls -la ~/wishlist-backup-*.sql
```

Confirm the backup file is non-empty before continuing.

---

## Phase 3 — Migration safety check (paste output back)

⚠️ The `Procfile` has its release phase commented out with
`# migration mismatch`, which means migrations have **not** been running
automatically and the live database may sit at a different Alembic revision than
this repo expects. Check before upgrading:

```bash
cd <APP_DIR>
export FLASK_APP=app.py
# match how the app is normally invoked — venv, or `docker compose exec web`
.venv/bin/flask db current    # where the live DB thinks it is
.venv/bin/flask db heads      # where the repo's migration chain ends
.venv/bin/flask db history | head -20
```

Expected healthy case: `current` is `4a8b3c9d1e2f` and `heads` is
`e20431cbf8bc` (the new api_token/device migration), i.e. exactly one step
behind.

**Stop and paste this back if:** `current` is empty, reports multiple heads, or
names a revision not in `history`. Forcing `db upgrade` through a mismatch is
how you corrupt a schema — don't.

---

## Phase 4 — Dependencies

**systemd/venv:**

```bash
cd <APP_DIR>
.venv/bin/pip install -r requirements.txt
.venv/bin/python -c "import httpx, jwt; print('deps ok')"
```

**Docker:** rebuild so the image picks up the new requirements:

```bash
cd <APP_DIR>
docker compose build web-prod   # or `web`, per Phase 0
```

Note: `pyjwt[crypto]` pulls in `cryptography`. On this Mac that needed a pinned
version (no wheel for the local Python), but Linux has wheels, so a plain
install should be fine. If it tries to compile from source, install
`build-essential libssl-dev libffi-dev python3-dev` first.

---

## Phase 5 — Run the migration

Only after Phase 2 (backup) and Phase 3 (clean revision check):

```bash
cd <APP_DIR>
export FLASK_APP=app.py
.venv/bin/flask db upgrade          # docker: docker compose exec web flask db upgrade
.venv/bin/flask db current          # should now report e20431cbf8bc
```

Verify the tables exist:

```bash
# SQLite
sqlite3 instance/wishlist.sqlite ".tables" | tr ' ' '\n' | grep -E 'api_token|device'
# Postgres
docker exec <PG_CONTAINER> psql -U <PGUSER> -d <PGDATABASE> -c '\dt' | grep -E 'api_token|device'
```

---

## Phase 6 — Restart and verify

For the serving home-server target, use the checked release helper at the top of this page. It publishes a private backup before changing containers, waits for the web app and worker, and prints the live schema where available. Continue only when the backup confirmation is present, the origin login returns `200`, the worker responds, and the temporary API session check succeeds and logs out.

Set a distinct production `FAMILY_PASSWORD` through the host’s private environment. Do not copy an example value, print a login response, save a token to a shared temporary location, or fetch real gift data for a release smoke test. Exercise claim privacy with synthetic test fixtures instead.

Independently confirm the exact running images and changed runtime files, the expected schema, and public static asset contents when assets changed. Check that the unrelated Compose services stayed in place and that Watchtower returned to its original state.

---

## Phase 7 — Point the iOS app at the server

`ios/WishlistKit/WishlistAPI.swift` currently hardcodes the dev URL:

```swift
public static let defaultBaseURL = URL(string: "http://localhost:8000")!
```

For a device on your LAN, that becomes `http://hp-server:5000` (or the IP).
Two caveats:

1. **Plain HTTP needs an ATS exception per domain.** The app and the extension
   currently except only `localhost`; add `hp-server`/the IP, or better, put
   HTTPS in front (Caddy gets you a local cert with almost no config) and drop
   the exceptions entirely.
2. **The Keychain token only persists on a signed build.** Unsigned simulator
   builds re-login each launch and the Share Extension can't read the token at
   all — expected, not a bug. TestFlight/device builds behave properly.

---

## Rollback

Before a full rollout, record the clean serving checkout’s exact revision, schema revision, and the running image IDs of `flask_app`, `celery_worker`, and `beat`. Keep each verified running image under a distinct rollback tag. Verify the tags before starting a build.

If a release command fails, inspect which phase finished and what is serving before retrying. Recheck the clean checkout, Compose state, schema, private backup confirmation, and Watchtower. A missing confirmation does not by itself establish whether the runtime changed.

If the schema did not change and the previous images are verified as compatible, roll back only the affected Wishlist services to those verified images. Keep unrelated containers and the database untouched. Verify origin login, worker readiness, asset contents, and serving image IDs, then reconcile the clean source checkout with the restored revision without changing upstream main. Use the [web-only release checklist](DEPLOY_WEB_ONLY.md) for a web-only rollback.

A schema change needs its own reviewed restoration plan. Do not run a database downgrade or restore over live data as a routine rollback step.

---

## Push notifications (optional, later)

The API is fully functional without these; push simply no-ops until all four are
set. Add to the service's environment (systemd drop-in or compose `environment:`):

```
APNS_KEY_ID=<10-char key id, e.g. the XXXX in AuthKey_XXXX.p8>
APNS_TEAM_ID=<10-char team id>
APNS_BUNDLE_ID=com.reitz.wishlist
APNS_USE_SANDBOX=true      # true for dev-signed builds, false for TestFlight
```

The signing key itself is a **file**, not an env var — a PKCS8 key is multi-line
PEM and `.env`/compose `environment:` handle that badly. Mount it and point at
it (`APNS_KEY_P8_PATH` takes precedence over inline `APNS_KEY_P8`):

```yaml
    volumes:
      - ./secrets/AuthKey_XXXXXXXXXX.p8:/run/secrets/apns.p8:ro
    environment:
      - APNS_KEY_P8_PATH=/run/secrets/apns.p8
```

All of it goes on **both** `flask_app` and `celery_worker` — the web app decides
whether push is enabled, the worker does the sending. An unreadable path logs an
error and leaves push disabled rather than failing the request that triggered it.

Get the `.p8` from the Apple Developer portal (Keys → new key → APNs). Delivery
runs through the existing Celery worker, so that must be running for pushes to
send.

## Cloudflare blocks non-browser clients (must fix for the iOS app)

Verified 2026-07-25: every request to `https://gifts.stevereitz.dev/api/v1/…`
from a non-browser client returns **HTTP 403 with Cloudflare's "Just a moment…"
managed-challenge page**, not JSON. TLS itself is healthy (valid cert, HTTP/2).

`URLSession` cannot solve a JavaScript challenge, so **the iOS app cannot use
this hostname until the API path is exempted.** In the Cloudflare dashboard:

> **Security → WAF → Custom rules → Create rule**
> - Field `URI Path`, operator `starts with`, value `/api/v1/`
> - Action: **Skip** → check *Managed Challenge* (and "All remaining custom
>   rules"), or use Configuration Rules to set Security Level → *Essentially Off*
>   for that path.

Verify from any machine — a JSON body rather than HTML means it worked:

```bash
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' \
  https://gifts.stevereitz.dev/api/v1/users     # want: 401 application/json
```

**Tradeoff to accept knowingly:** exempting `/api/v1/` removes Cloudflare's bot
protection from `POST /api/v1/auth/login`, leaving the family code exposed to
automated guessing. The app's own `5/min` limit is the only remaining brake —
and without Redis that limit is per-worker in memory (see below). Adding Redis
matters more once this exemption exists.

## Adding Redis + a Celery worker

Fixes two gaps at once: APNs push currently cannot deliver (no broker), and
Flask-Limiter silently falls back to per-process memory, so `5/min` is really
"5 per minute per gunicorn worker, reset on restart".

Add to `~/home-server/docker-compose.yml`:

```yaml
  redis:
    image: redis:7-alpine
    container_name: redis
    restart: always
    volumes:
      - ./redis-data:/data

  celery_worker:
    build: ./flask-app
    container_name: celery_worker
    restart: always
    command: celery -A celery_app worker --loglevel=info
    depends_on:
      - db
      - redis
    environment:
      - DATABASE_URL=postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/${POSTGRES_DB}
      - REDIS_URL=redis://redis:6379/0
      - SECRET_KEY=${SECRET_KEY}
      - FAMILY_PASSWORD=${FAMILY_PASSWORD}
      - FLASK_ENV=${FLASK_ENV}
```

…and add `REDIS_URL=redis://redis:6379/0` to `flask_app`'s `environment:` too
(both processes need it — the web app to enqueue and rate-limit, the worker to
consume). Then:

```bash
cd ~/home-server && docker compose up -d redis celery_worker flask_app && docker compose logs --tail=20 celery_worker
```

The worker log should show it connecting to `redis://redis:6379/0` and listing
the registered tasks (including `tasks.send_push`). Note `celery_worker` reuses
the same `build: ./flask-app`, so it stays in lockstep with the web image.

## Public exposure

`cloudflared` fronts this box, so anything on `:5000` is reachable from the
internet — including `/api/v1`. Worth doing before or soon after this deploy:

- **Verify the rate limit actually applies.** Flask-Limiter with no Redis uses
  per-process memory, so `5/min` on login is per-worker and resets on restart.
  Adding a redis service fixes this *and* unblocks Celery/push.
- **Confirm the family code is strong.** It is the only credential for both the
  website and the API; the development configuration default should not be what's
  running in production.
- **Prefer HTTPS via the tunnel** for the iOS app's base URL — a Cloudflare
  hostname gives you TLS for free, which means no ATS exceptions in the app and
  no plaintext family code on the wire.

## Keeping it awake

The box slept through five Wake-on-LAN packets, so WoL is likely disabled in
BIOS. For a server the family relies on:

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Also give it a **static DHCP reservation** on the router — `hp-server` only
resolves via the router's wildcard domain today, so its address can move, which
already sent one debugging session down a blind alley.
