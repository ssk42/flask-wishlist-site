#!/usr/bin/env bash
# Deploy an exact, checked Wishlist revision to the home server (gifts.stevereitz.dev).
#
# Automates the runbook (docs/DEPLOY_HOME_SERVER.md) + skill stop-points:
#   exact git fast-forward  →  backup  →  revision assert  →  rebuild all images
#   →  verify candidate images  →  migrate / restart  →  smoke verify
# Runs FROM YOUR TERMINAL (this Mac can reach the LAN; CI runners cannot).
# Usage: ./scripts/deploy-home-server.sh --expected-main <checked-commit> [--skip-backup]
set -euo pipefail

SKIP_BACKUP=0
EXPECTED_MAIN=
while (( $# )); do
  case "$1" in
    --skip-backup) SKIP_BACKUP=1; shift ;;
    --expected-main)
      if (( $# < 2 )) || [[ -n "$EXPECTED_MAIN" || ! "$2" =~ ^[0-9a-f]{40}$ ]]; then
        echo '!! --expected-main requires exactly one full checked commit SHA' >&2
        exit 2
      fi
      EXPECTED_MAIN=$2
      shift 2 ;;
    *) echo "!! unknown arg: $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$EXPECTED_MAIN" ]]; then
  echo '!! supply --expected-main with the exact commit that passed the release checks' >&2
  exit 2
fi

HOST="steve@hp-server"                 # 192.168.1.251
APP_DIR="~/home-server/flask-app"      # code is baked into images (not bind-mounted)
COMPOSE_DIR="~/home-server"

# ---- 0. Preflight -----------------------------------------------------------
echo "== preflight: ssh reachable =="
ssh "$HOST" "echo ok" >/dev/null

# ---- 1. Fast-forward to the reviewed release, not whatever arrives next ---
echo "== release checkout: verify and fast-forward to $EXPECTED_MAIN =="
ssh "$HOST" bash -s -- "$EXPECTED_MAIN" <<'REMOTE'
  set -euo pipefail
  expected=$1
  fail() { echo "!! $*" >&2; exit 1; }
  cd "$HOME/home-server/flask-app" || fail 'Wishlist checkout unavailable'
  origin=$(git remote get-url origin) || fail 'Wishlist origin unavailable'
  case "$origin" in
    https://github.com/ssk42/flask-wishlist-site|https://github.com/ssk42/flask-wishlist-site.git|git@github.com:ssk42/flask-wishlist-site.git) ;;
    *) fail 'unexpected Wishlist origin' ;;
  esac
  [[ "$(git symbolic-ref --quiet --short HEAD)" == main ]] || fail 'Wishlist checkout must be on main'
  dirty=$(git status --porcelain --untracked-files=normal) || fail 'could not verify Wishlist checkout'
  [[ -z "$dirty" ]] || fail 'dirty worktree: deploy stopped before fetching main'
  previous=$(git rev-parse --verify HEAD)
  # No nested command can consume the rest of the remote script.
  git fetch --no-tags origin refs/heads/main </dev/null
  fetched=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
  [[ "$fetched" == "$expected" ]] || fail 'origin main differs from the checked release; run its checks before deploying'
  [[ "$(git rev-parse --verify HEAD)" == "$previous" && "$(git symbolic-ref --quiet --short HEAD)" == main ]] ||
    fail 'Wishlist checkout moved during fetch'
  dirty=$(git status --porcelain --untracked-files=normal) || fail 'could not verify Wishlist checkout after fetch'
  [[ -z "$dirty" ]] || fail 'Wishlist checkout became dirty during fetch'
  git merge-base --is-ancestor "$previous" "$expected" || fail 'refusing a non-fast-forward release'
  git merge --ff-only "$expected" </dev/null
  [[ "$(git rev-parse --verify HEAD)" == "$expected" ]] || fail 'released source does not match checked commit'
  printf 'Verified release checkout: %s\n' "$expected"
REMOTE

# ---- 2. Back up the database -----------------------------------------------
if [[ "$SKIP_BACKUP" == "1" ]]; then
  echo "== skipping backup (--skip-backup) =="
else
  echo "== creating a private, uniquely named database backup =="
  backup_receipt=$(ssh "$HOST" 'bash -s -- backup' <<'REMOTE'
    set -euo pipefail
    umask 077
    cd "$HOME/home-server"
    set -a
    source .env
    set +a

    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    pending=$(mktemp "$HOME/.wishlist-pending-$stamp.XXXXXXXX")
    cleanup_backup() {
      rm -f -- "$pending"
    }
    trap cleanup_backup EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM

    # Compose must not read the rest of this SSH script from stdin.
    docker compose exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" </dev/null > "$pending"
    if [[ ! -s "$pending" ]]; then
      echo '!! empty database backup; release stopped before containers changed' >&2
      exit 1
    fi
    # Publish the completed dump without overwriting an earlier backup.
    backup="$HOME/wishlist-backup-$stamp.${pending##*.}.sql"
    ln -- "$pending" "$backup"
    printf 'Database backup verified: %s\n' "$backup"
REMOTE
  )
  if [[ ! "$backup_receipt" =~ ^Database\ backup\ verified:\ /[^[:cntrl:]]*/wishlist-backup-[0-9]{8}T[0-9]{6}Z\.[a-zA-Z0-9]{8}\.sql$ ]]; then
    echo '!! remote command did not confirm a completed database backup; release stopped before containers changed' >&2
    exit 1
  fi
  printf '%s\n' "$backup_receipt"
fi

# ---- 3. Record the pre-deploy revision for diagnostics ----------------------
# Procfile release phase is disabled (# migration mismatch): the live DB may sit
# at a different revision than this repo. Capture current+heads for the log;
# the real assert happens when the FRESH image runs `flask db upgrade` below
# (it fails loudly on drift/multiple heads). Running it against the OLD running
# container would be meaningless — migrations/ is baked into the image.
echo "== pre-deploy alembic revisions (diagnostic) =="
revision_line='^[0-9a-f]{12}( \(head\))?$'
for action in current heads; do
  # Flask also writes its startup logs to stdout. Extract revision lines
  # without reflecting any unrelated stdout or stderr into the release log.
  if diagnostic=$(ssh "$HOST" "cd $COMPOSE_DIR && docker compose exec -T -e FLASK_APP=app.py flask_app flask db $action" </dev/null 2>/dev/null) &&
     revisions=$(printf '%s\n' "$diagnostic" | grep -E "$revision_line"); then
    printf 'Schema %s: %s\n' "$action" "${revisions//$'\n'/, }"
  else
    printf 'Schema %s: unavailable\n' "$action"
  fi
done

# ---- 4. Pause Watchtower only if it is running, and always restore it -------
watchtower_running=$(ssh "$HOST" "cd $COMPOSE_DIR && docker compose ps --status running --services watchtower")
case "$watchtower_running" in
  watchtower|'') ;;
  *) echo '!! could not verify Watchtower state' >&2; exit 1 ;;
esac
if [[ "$watchtower_running" == watchtower ]]; then
  watchtower_restore_on_exit=1
  restore_watchtower_on_exit() {
    local rc=$?
    trap - EXIT HUP INT TERM
    if (( watchtower_restore_on_exit )); then
      if ! ssh "$HOST" "cd $COMPOSE_DIR && docker compose start watchtower"; then
        echo '!! could not restore Watchtower; check its state before another release' >&2
        if (( rc == 0 )); then rc=1; fi
      fi
    fi
    exit "$rc"
  }
  trap restore_watchtower_on_exit EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  echo "== pausing Watchtower (it may auto-restart containers) =="
  ssh "$HOST" "cd $COMPOSE_DIR && docker compose stop watchtower"
fi

# ---- 5. Rebuild ALL three service images -----------------------------------
# Each service has its own image. Recheck the exact source within the same
# remote command as the build so a checkout moved since the backup is refused.
echo "== docker compose build flask_app celery_worker beat =="
ssh "$HOST" "set -e; cd $APP_DIR
  if [ \"\$(git rev-parse --verify HEAD)\" != '$EXPECTED_MAIN' ]; then
    echo '!! release checkout changed before the build' >&2
    exit 1
  fi
  dirty=\$(git status --porcelain --untracked-files=normal)
  if [ -n \"\$dirty\" ]; then
    echo '!! release checkout became dirty before the build' >&2
    exit 1
  fi
  cd $COMPOSE_DIR
  docker compose build flask_app celery_worker beat"

# ---- 6. Verify the newly built images BEFORE migration or recreation --------
echo "== verify candidate images without live services, credentials or data =="
verify_command="cd $APP_DIR && python3 scripts/verify-home-server-images.py --expected-main '$EXPECTED_MAIN'"
if ! image_receipt=$(ssh "$HOST" "$verify_command" </dev/null) ||
   [[ ! "$image_receipt" =~ ^Verified\ candidate\ images:\ (sha256:[0-9a-f]{64})\ (sha256:[0-9a-f]{64})\ (sha256:[0-9a-f]{64})$ ]]; then
  echo '!! candidate image verification did not confirm all three images; release stopped before migration' >&2
  exit 1
fi
echo "$image_receipt"
assert_images="$verify_command --assert-ids '${BASH_REMATCH[1]}' '${BASH_REMATCH[2]}' '${BASH_REMATCH[3]}'"

# The new migration files exist only in the rebuilt image. Recheck the image
# receipt against the resolved Compose tags immediately before each use.
echo "== flask db upgrade (fresh verified image; fails loudly on drift) =="
ssh "$HOST" "cd $COMPOSE_DIR && set -a && source .env && set +a && $assert_images && cd $COMPOSE_DIR && \
  docker compose run --rm -T --pull never flask_app flask db upgrade"

echo "== recreate Wishlist services and wait for readiness =="
ssh "$HOST" "cd $COMPOSE_DIR && set -a && source .env && set +a && $assert_images && cd $COMPOSE_DIR && \
  docker compose up -d --no-build --pull never --no-deps --force-recreate --wait --wait-timeout 120 flask_app celery_worker beat && \
  $assert_images --assert-running"

# ---- 7. Restore Watchtower if we paused it ----------------------------------
if [[ "$watchtower_running" == watchtower ]]; then
  echo "== restoring Watchtower =="
  ssh "$HOST" "cd $COMPOSE_DIR && docker compose start watchtower"
  watchtower_restore_on_exit=0
fi

# ---- 8. Smoke verify --------------------------------------------------------
echo "== smoke: /login returns 200; worker pings =="
if ! login_check=$(ssh "$HOST" "curl -fsS --max-time 8 -o /dev/null -w 'login:%{http_code}' http://127.0.0.1:5000/login") ||
   [[ "$login_check" != 'login:200' ]]; then
  echo '!! Wishlist origin did not return HTTP 200 after restart' >&2
  exit 1
fi
echo "$login_check"
if ! ssh "$HOST" "cd $COMPOSE_DIR && docker compose exec -T celery_worker celery -A celery_app inspect --timeout 8 ping >/dev/null"; then
  echo '!! Wishlist worker did not respond after restart' >&2
  exit 1
fi
echo 'Wishlist worker responded.'

echo "== authenticated API smoke =="
ssh "$HOST" "bash -s" <<'REMOTE'
  set -euo pipefail
  api=http://127.0.0.1:5000/api/v1
  # Only the login body encoder needs the credentials. Keep them out of the
  # curl processes and do not persist the response or use credentials as args.
  export -n FAMILY_PASSWORD WISHLIST_API_SMOKE_EMAIL
  unset SMOKE_EMAIL SMOKE_FAMILY_CODE
  token=$(
    (
      source ~/home-server/.env
      smoke_email=${WISHLIST_API_SMOKE_EMAIL:-sthreitz@gmail.com}
      SMOKE_EMAIL="$smoke_email" SMOKE_FAMILY_CODE="$FAMILY_PASSWORD" python3 -c '
import json, os, sys
json.dump({"email": os.environ["SMOKE_EMAIL"], "family_code": os.environ["SMOKE_FAMILY_CODE"]}, sys.stdout)
'
    ) | curl -fsS --connect-timeout 5 --max-time 10 -H 'Content-Type: application/json' \
      --data-binary @- "$api/auth/login" | python3 -c '
import json, re, sys
try:
    token = json.load(sys.stdin)["token"]
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{1,2048}", token):
        raise ValueError()
except (ValueError, KeyError, TypeError):
    sys.exit("API login returned no usable token.")
print(token)
'
  )
  auth_header() { printf 'Authorization: Bearer %s\n' "$token"; }

  # Revoke the temporary token even if the authenticated request fails.
  logout() {
    local rc=$? code
    trap - EXIT HUP INT TERM
    if ! code=$(auth_header | curl -fsS --connect-timeout 5 --max-time 10 -X POST -H @- \
      -o /dev/null -w '%{http_code}' "$api/auth/logout") || [[ "$code" != 200 ]]; then
      echo "API smoke could not revoke its temporary token." >&2
      if [[ "$rc" == 0 ]]; then rc=1; fi
    fi
    exit "$rc"
  }
  trap logout EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM

  # /me verifies authentication without reading any family gift records.
  code=$(auth_header | curl -fsS --connect-timeout 5 --max-time 10 -H @- \
    -o /dev/null -w '%{http_code}' "$api/me")
  if [[ "$code" != 200 ]]; then
    echo "Authenticated API smoke returned HTTP $code." >&2
    exit 1
  fi
  echo "Authenticated API: $code"
REMOTE

echo "== done. If any smoke step failed, check ~/home-server/wishlist-watch.log =="
