#!/usr/bin/env bash
# Install the intranet edition on disposable data with the documented commands (docs/intranet/README.md), check
# that it answers, and remove it. Needs Docker with Compose; builds the image.
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
home=$(mktemp -d)
export COMPOSE_PROJECT_NAME=cerebro-intranet-smoke
dc=(docker compose --env-file "$home/cerebro.env" -f "$repo/deploy/intranet/compose.yaml")
cleanup() {
    status=$?
    (( status == 0 )) || "${dc[@]}" logs --no-color || true
    "${dc[@]}" down --timeout 10 || true
    rm -rf -- "$home"
    exit "$status"
}
trap cleanup EXIT

install -d -m 700 "$home/data" "$home/data"/{content,state,index,secrets}
token=$(openssl rand -hex 32)
port=${SMOKE_PORT:-18765}
(umask 077; cat > "$home/cerebro.env" <<ENV
CEREBRO_TOKEN=$token
CEREBRO_ORIGIN=http://localhost:$port
CEREBRO_PUBLISH_PORT=$port
DATA_DIR=$home/data
SERVICE_UID=$(id -u)
SERVICE_GID=$(id -g)
CEREBRO_GIT_NAME="Cerebro Service"
CEREBRO_GIT_EMAIL=cerebro@example.invalid
ENV
)

"${dc[@]}" build
"${dc[@]}" run --rm --no-deps cerebro cerebro init-content
(umask 077; "${dc[@]}" run --rm --no-deps -T cerebro python -c \
    'import sys; from cerebro.adapters.outbound.crypto import generate_key; sys.stdout.buffer.write(generate_key() + b"\n")' \
    > "$home/data/secrets/fernet.key")
"${dc[@]}" up --detach --wait

url=http://localhost:$port
expect() {
    local want=$1 got
    shift
    got=$(curl -sS -o "$home/body" -w '%{http_code}' "$@")
    [[ "$got" == "$want" ]] || { echo "error: expected HTTP $want, got $got for: ${*: -1}" >&2; exit 1; }
}
list='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
json=(-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')
expect 401 "$url/mcp"
expect 401 "${json[@]}" -H "Authorization: Bearer $(openssl rand -hex 32)" -d "$list" "$url/mcp"
expect 200 "${json[@]}" -H @<(printf 'Authorization: Bearer %s\n' "$token") -d "$list" "$url/mcp"
grep -q cerebro_write "$home/body"
expect 200 "$url/"
grep -q 'cerebro-style-nonce' "$home/body"
expect 200 -H 'X-Cerebro-Request: 1' "$url/api/health"
expect 403 "$url/api/overview"
expect 400 -H 'Host: other.invalid' "$url/"
if "${dc[@]}" logs --no-color | grep -qF "$token"; then
    echo "error: the token appears in the service log" >&2
    exit 1
fi
echo "intranet smoke test passed"
