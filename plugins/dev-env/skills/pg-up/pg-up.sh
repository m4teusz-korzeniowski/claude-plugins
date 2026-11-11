#!/bin/bash
# Idempotent local Postgres dev container: create if missing, start if stopped,
# no-op if already running. Auto-picks a free host port on creation so multiple
# projects' DB containers never collide.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: pg-up.sh -n <container_name> [-d <db_name> -u <db_user> -p <db_pass>] [-P <port>] [-i <image>] [-t <timeout>]

Required for a NEW container: -n -d -u -p
If the container already exists, only -n is required (existing config is reused as-is).

  -n   container name                (required)
  -d   POSTGRES_DB                   (required when creating)
  -u   POSTGRES_USER                 (required when creating)
  -p   POSTGRES_PASSWORD             (required when creating)
  -P   host port to bind             (default: 5432, auto-bumped if taken)
  -i   image                         (default: postgres:17-alpine)
  -t   readiness timeout in seconds  (default: 30)

All can also be set via env vars: CONTAINER_NAME, DB_NAME, DB_USER, DB_PASS, DB_PORT, IMAGE_NAME, READY_TIMEOUT.
CONTAINER_CLI picks docker or podman (default: docker if installed, otherwise podman).
EOF
  exit 1
}

CONTAINER_NAME="${CONTAINER_NAME:-}"
DB_NAME="${DB_NAME:-}"
DB_USER="${DB_USER:-}"
DB_PASS="${DB_PASS:-}"
DB_PORT="${DB_PORT:-5432}"
IMAGE_NAME="${IMAGE_NAME:-postgres:17-alpine}"
READY_TIMEOUT="${READY_TIMEOUT:-30}"

while getopts "n:d:u:p:P:i:t:h" opt; do
  case $opt in
    n) CONTAINER_NAME="$OPTARG" ;;
    d) DB_NAME="$OPTARG" ;;
    u) DB_USER="$OPTARG" ;;
    p) DB_PASS="$OPTARG" ;;
    P) DB_PORT="$OPTARG" ;;
    i) IMAGE_NAME="$OPTARG" ;;
    t) READY_TIMEOUT="$OPTARG" ;;
    h) usage ;;
    *) usage ;;
  esac
done

[ -z "$CONTAINER_NAME" ] && { echo "Missing -n container_name"; usage; }

CONTAINER_CLI="${CONTAINER_CLI:-}"
if [ -z "$CONTAINER_CLI" ]; then
  if command -v docker >/dev/null 2>&1; then CONTAINER_CLI=docker
  elif command -v podman >/dev/null 2>&1; then CONTAINER_CLI=podman
  else echo "Neither docker nor podman is installed."; exit 1
  fi
fi

if ! "$CONTAINER_CLI" info >/dev/null 2>&1; then
  echo "$CONTAINER_CLI is not running (docker daemon or podman machine). Start it and try again."
  exit 1
fi

port_in_use() {
  (exec 3<>/dev/tcp/127.0.0.1/"$1") 2>/dev/null && { exec 3>&- 3<&- 2>/dev/null; return 0; } || return 1
}

find_free_port() {
  local port=$1
  while port_in_use "$port"; do
    port=$((port + 1))
  done
  echo "$port"
}

wait_for_ready() {
  local user="$1" elapsed=0
  echo "Waiting for database to be ready..."
  until "$CONTAINER_CLI" exec "$CONTAINER_NAME" pg_isready -U "$user" >/dev/null 2>&1; do
    if [ "$elapsed" -ge "$READY_TIMEOUT" ]; then
      echo -e "\nTimed out waiting for database after ${READY_TIMEOUT}s."
      exit 1
    fi
    echo -n "."
    sleep 2
    elapsed=$((elapsed + 2))
  done
  echo -e "\nDatabase is ready."
}

EXISTS="$("$CONTAINER_CLI" ps -aq -f name=^/?${CONTAINER_NAME}$)"

if [ -n "$EXISTS" ]; then
  echo "$CONTAINER_NAME container already exists."

  # Recover connection details from the existing container instead of requiring them again.
  EXISTING_USER="$("$CONTAINER_CLI" inspect --format='{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_NAME" | sed -n 's/^POSTGRES_USER=//p')"
  EXISTING_DB="$("$CONTAINER_CLI" inspect --format='{{range .Config.Env}}{{println .}}{{end}}' "$CONTAINER_NAME" | sed -n 's/^POSTGRES_DB=//p')"
  EXISTING_PORT="$("$CONTAINER_CLI" inspect --format='{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$CONTAINER_NAME" 2>/dev/null || true)"
  QUERY_USER="${EXISTING_USER:-${DB_USER:-postgres}}"

  if [ -n "$DB_NAME" ] && [ -n "$EXISTING_DB" ] && [ "$DB_NAME" != "$EXISTING_DB" ]; then
    echo "Note: existing container's DB is '$EXISTING_DB', not requested '$DB_NAME'. Reusing existing container as-is."
  fi

  if [ ! "$("$CONTAINER_CLI" ps -q -f name=^/?${CONTAINER_NAME}$)" ]; then
    echo "Starting stopped container $CONTAINER_NAME..."
    "$CONTAINER_CLI" start "$CONTAINER_NAME" >/dev/null
  else
    echo "Container $CONTAINER_NAME is already running."
  fi

  wait_for_ready "$QUERY_USER"
  echo "Postgres ready: postgresql://${QUERY_USER}:***@localhost:${EXISTING_PORT:-$DB_PORT}/${EXISTING_DB:-$DB_NAME} (container: $CONTAINER_NAME)"
  exit 0
fi

[ -z "$DB_NAME" ] && { echo "Missing -d db_name (required to create a new container)"; usage; }
[ -z "$DB_USER" ] && { echo "Missing -u db_user (required to create a new container)"; usage; }
[ -z "$DB_PASS" ] && { echo "Missing -p db_pass (required to create a new container)"; usage; }

FREE_PORT="$(find_free_port "$DB_PORT")"
if [ "$FREE_PORT" != "$DB_PORT" ]; then
  echo "Port $DB_PORT is taken, using $FREE_PORT instead."
  DB_PORT="$FREE_PORT"
fi

echo "Creating and starting new container $CONTAINER_NAME..."
"$CONTAINER_CLI" run --name "$CONTAINER_NAME" \
  -e POSTGRES_DB="$DB_NAME" \
  -e POSTGRES_USER="$DB_USER" \
  -e POSTGRES_PASSWORD="$DB_PASS" \
  -p "$DB_PORT":5432 \
  -d "$IMAGE_NAME" >/dev/null

wait_for_ready "$DB_USER"
echo "Postgres ready: postgresql://${DB_USER}:***@localhost:${DB_PORT}/${DB_NAME} (container: $CONTAINER_NAME)"
