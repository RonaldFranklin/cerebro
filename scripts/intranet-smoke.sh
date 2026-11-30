#!/usr/bin/env bash
# Install the intranet edition on disposable data by running the bash blocks of sections 2 to 4 of
# docs/intranet/README.md as written, check that it serves and records writes, and remove it.
# Needs Docker with Compose, builds the image and uses the default port 8765.
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd -- "$repo"
export CEREBRO_HOME
CEREBRO_HOME=$(mktemp -d)
export COMPOSE_PROJECT_NAME=cerebro-intranet-smoke
dc() { docker compose --env-file "$CEREBRO_HOME/cerebro.env" -f deploy/intranet/compose.yaml "$@"; }
cleanup() {
    status=$?
    if [[ -e "$CEREBRO_HOME/cerebro.env" ]]; then
        (( status == 0 )) || dc logs --no-color || true
        dc down --timeout 10 || true
    fi
    rm -rf -- "$CEREBRO_HOME"
    exit "$status"
}
trap cleanup EXIT

# The directories of section 1, which otherwise clones the repository.
install -d -m 700 "$CEREBRO_HOME/data" "$CEREBRO_HOME/data"/{content,state,index,secrets}

section() {
    awk -v title="### $1. " '
        index($0, "### ") == 1 || index($0, "## ") == 1 { inside = index($0, title) == 1 }
        inside && /^```bash$/ { code = 1; next }
        code && /^```$/ { code = 0 }
        inside && code' docs/intranet/README.md
}
for number in 2 3 4; do
    commands=$(section "$number")
    [[ -n "$commands" ]] || { echo "error: section $number of the guide has no commands" >&2; exit 1; }
    eval "$commands"
done
[[ -s "$CEREBRO_HOME/data/secrets/fernet.key" ]] || { echo "error: no key was created" >&2; exit 1; }

token=$(sed -n 's/^CEREBRO_TOKEN=//p' "$CEREBRO_HOME/cerebro.env")
[[ ${#token} -eq 64 ]] || { echo "error: no token was generated" >&2; exit 1; }
url=http://localhost:8765
expect() {
    local want=$1 got
    shift
    got=$(curl -sS -o "$CEREBRO_HOME/body" -w '%{http_code}' "$@")
    [[ "$got" == "$want" ]] || { echo "error: expected HTTP $want, got $got for: ${*: -1}" >&2; exit 1; }
}
json=(-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream')
mcp() { expect 200 "${json[@]}" -H @<(printf 'Authorization: Bearer %s\n' "$token") -H 'Mcp-Session-Id: smoke.1' -d "$1" "$url/mcp"; }
list='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
expect 401 "$url/mcp"
expect 401 "${json[@]}" -H "Authorization: Bearer $(openssl rand -hex 32)" -d "$list" "$url/mcp"
mcp "$list"
grep -q cerebro_write "$CEREBRO_HOME/body"
mcp '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"cerebro_write","arguments":{
  "operation":"create","request_id":"smoke-1","body":"Synthetic entry point.",
  "frontmatter":{"area":"projects","type":"hub","title":"Smoke hub","priority":"P1","sensitivity":"restricted",
  "summary":"A synthetic hub written by the container check to prove that writes are committed."}}}}'
grep -q note_id "$CEREBRO_HOME/body" || { cat "$CEREBRO_HOME/body" >&2; exit 1; }
git -C "$CEREBRO_HOME/data/content/repo" log -1 --format=%B | grep -qx 'Written-by: smoke'
dc exec -T cerebro cerebro health
expect 200 "$url/"
grep -q 'cerebro-style-nonce' "$CEREBRO_HOME/body"
expect 200 -H 'X-Cerebro-Request: 1' "$url/api/health"
expect 403 "$url/api/overview"
expect 400 -H 'Host: other.invalid' "$url/"
if dc logs --no-color | grep -qF -f <(printf '%s\n' "$token"); then
    echo "error: the token appears in the service log" >&2
    exit 1
fi
echo "intranet smoke test passed"
