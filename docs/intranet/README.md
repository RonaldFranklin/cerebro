# Cérebro, intranet edition

One Cérebro instance for a closed internal network. Agents connect with a URL and one fixed token. The web UI has
**no login**.

> **Read this before installing.** Whoever can open the web UI reads every note, including `restricted` ones, and can
> edit any of them. Whoever holds the token does the same over MCP, including the core rules every agent receives.
> **Run it only on an internal network you trust, never on the internet.** Plain HTTP lets anyone who observes the
> traffic read the token and the notes: put an internal reverse proxy with HTTPS in front of it. The full threat
> model is in [ADR I-0001](../adr/intranet/I-0001-intranet-edition.md).

This is the branch `edition/intranet`. It is never merged into `main`; see
[bringing `main` into the edition](#bringing-main-into-the-edition). The root [README](../../README.md) and
`docs/deploy.md` describe the upstream edition: its tokens, password and two listeners do not apply here. Neither do
the files in `deploy/` outside `deploy/intranet/`, nor the steps of `CONTRIBUTING.md` that run a local instance (its
quality gates do apply).

## Install with Docker Compose

You need Linux, Docker Engine 28+ with Compose v2, Git and OpenSSL. Run the commands in Bash as a regular user, in
one terminal. Stop at the first command that fails.

### 1. Get the code and choose where data lives

```bash
git clone --branch edition/intranet https://github.com/RonaldFranklin/cerebro.git
cd cerebro
export CEREBRO_HOME="$HOME/cerebro-intranet"   # outside the repository
install -d -m 700 "$CEREBRO_HOME" "$CEREBRO_HOME/data" "$CEREBRO_HOME/data"/{content,state,index,secrets}
```

### 2. Configure

Copy [`deploy/intranet/.env.example`](../../deploy/intranet/.env.example), which explains every variable, and
generate the token:

```bash
env_file="$CEREBRO_HOME/cerebro.env"
(umask 077; test ! -e "$env_file" &&
 sed -e '/^CEREBRO_TOKEN=/d' -e "s|^DATA_DIR=.*|DATA_DIR=$CEREBRO_HOME/data|" \
     -e "s|^SERVICE_UID=.*|SERVICE_UID=$(id -u)|" -e "s|^SERVICE_GID=.*|SERVICE_GID=$(id -g)|" \
     deploy/intranet/.env.example > "$env_file" &&
 printf 'CEREBRO_TOKEN=%s\n' "$(openssl rand -hex 32)" >> "$env_file")
dc() { docker compose --env-file "$CEREBRO_HOME/cerebro.env" -f deploy/intranet/compose.yaml "$@"; }
```

Variables exported in your shell override the file, so do not export names it defines. Then edit
`$CEREBRO_HOME/cerebro.env`:

| Variable | Set it to |
|---|---|
| `CEREBRO_ORIGIN` | the URL people open, for example `https://cerebro.internal.example`. Any other host name is refused |
| `CEREBRO_BIND_ADDRESS` | `127.0.0.1` behind a reverse proxy on the same machine; otherwise an address of the internal network |
| `CEREBRO_PUBLISH_PORT` | the host port (default 8765) |
| `CEREBRO_GIT_NAME`, `CEREBRO_GIT_EMAIL` | the author of content commits |

The service refuses to start when `CEREBRO_TOKEN` is missing or shorter than 32 characters. To change the token,
edit the file, run `dc up -d` and update every client. There is no way to revoke a single client. The token is visible
to whoever can read this file or inspect the container.

Ports that Docker publishes bypass host firewalls such as `ufw` and `firewalld`: the bind address is what limits who
reaches the service.

### 3. Build and initialize

```bash
dc build
dc run --rm --no-deps cerebro cerebro init-content
(umask 077; key="$CEREBRO_HOME/data/secrets/fernet.key"
 test ! -e "$key" &&
 dc run --rm --no-deps -T cerebro python -c \
   'import sys; from cerebro.adapters.outbound.crypto import generate_key; sys.stdout.buffer.write(generate_key() + b"\n")' \
   > "$key.new" &&
 mv "$key.new" "$key")
```

**Save a copy of `fernet.key` outside this machine** (a password manager). Without it, restricted notes cannot be
recovered.

Choose your **areas**, the top-level topics of your knowledge (lowercase words joined by hyphens):

```bash
content="$CEREBRO_HOME/data/content/repo"
printf 'areas:\n  - projects\n  - infrastructure\n' > "$content/schema/areas.yaml"
git -C "$content" -c user.name='Cerebro Service' -c user.email='cerebro@example.invalid' -c commit.gpgsign=false \
  commit -m 'Add areas' -- schema/areas.yaml
```

### 4. Start

```bash
dc up -d --wait
curl -sS -o /dev/null -w 'MCP HTTP %{http_code}\n' http://127.0.0.1:8765/mcp
```

Expect `MCP HTTP 401`: the server is up and refuses requests without the token. Use your address and port if you
changed them. Open `CEREBRO_ORIGIN` in a browser: the overview appears without signing in.

### 5. HTTPS through an internal reverse proxy (recommended)

Set `CEREBRO_ORIGIN` to the `https://` URL, keep `CEREBRO_BIND_ADDRESS=127.0.0.1` and forward to the published port.
The proxy **must keep the original `Host` header, port included**, or every page is refused. It must not buffer
`/api/activity` (Cérebro asks for that with `X-Accel-Buffering: no`).

nginx, with a certificate from your internal authority:

```nginx
server {
    listen 443 ssl;
    server_name cerebro.internal.example;
    ssl_certificate     /etc/nginx/tls/cerebro.crt;
    ssl_certificate_key /etc/nginx/tls/cerebro.key;
    client_max_body_size 64k;
    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $http_host;
        proxy_http_version 1.1;
        proxy_read_timeout 1h;
    }
}
```

Without HTTPS the UI works, but the browser withholds features reserved to secure pages (copying a note id), the
token crosses the network in clear text, and a web page that a user of the network visits can occupy the four live
activity streams, without reading them.

## Connect clients

If your proxy's certificate comes from an internal authority, each client machine must trust it (some clients need
their own setting, such as `NODE_EXTRA_CA_CERTS` for programs that run on Node).

Every client needs the same two things: `<CEREBRO_ORIGIN>/mcp` and the token. Give each person the token through your
password manager, and keep it out of repositories. Replace `https://cerebro.internal.example` below.

Commits and the activity view name each client by what it calls itself (for example `claude-code` or
`codex-mcp-client`). That identifies the software, not the person, and anyone with the token can choose any name.
The write limit is also per name, so it is shared by everyone using the same client software.

For Claude Code and Codex, save the token in a private file first (the prompt keeps it out of shell history):

```bash
install -d -m 700 ~/.config/cerebro
(umask 077; IFS= read -rsp 'Cérebro token: ' t && printf '%s' "$t" > ~/.config/cerebro/intranet.token); echo
```

### Claude Code

Run in a terminal, outside a Claude Code session. The `headersHelper` reads the token at each connection, so it never
appears in `~/.claude.json`.

```bash
claude mcp add-json --scope user cerebro - <<'JSON'
{"type": "http", "url": "https://cerebro.internal.example/mcp",
 "headersHelper": "printf '{\"Authorization\":\"Bearer %s\"}' \"$(cat ~/.config/cerebro/intranet.token)\""}
JSON
claude mcp get cerebro
```

### Codex

```bash
codex mcp add cerebro --url https://cerebro.internal.example/mcp --bearer-token-env-var CEREBRO_TOKEN
cat >> ~/.bashrc <<'BASH'
codex() { CEREBRO_TOKEN="$(cat ~/.config/cerebro/intranet.token)" command codex -c shell_environment_policy.ignore_default_excludes=false "$@"; }
BASH
source ~/.bashrc
```

The last option keeps credential-named variables out of the commands Codex runs.

### VS Code

This configuration has not yet been run against the edition (the other two clients have). Run **MCP: Open User
Configuration** and add the server. VS Code asks for the token once and stores it encrypted.

```json
{
  "inputs": [{"type": "promptString", "id": "cerebro-token", "description": "Cérebro token", "password": true}],
  "servers": {
    "cerebro": {
      "type": "http",
      "url": "https://cerebro.internal.example/mcp",
      "headers": {"Authorization": "Bearer ${input:cerebro-token}"}
    }
  }
}
```

### Check

Ask each agent to call `cerebro_overview` and `cerebro_write_guide`; it offers six tools. After a write, **Recent
changes** and `git log` in the content repository show the client's name. `401` means a wrong token. Then add the
[global instructions](../client-setup.md#5-add-the-global-instructions) to each agent.

Clients that send an `Origin` header or a query string are refused, so browser-based and cloud chat connectors cannot
connect.

## Operate

In a new terminal, return to the repository and define `CEREBRO_HOME` and `dc` again.

```bash
dc exec cerebro cerebro health     # check content and index
dc logs cerebro                    # the service logs failures only, never requests or the token
dc stop                            # stop
dc up -d --wait                    # start again
```

**Back up** the notes and the state; the key stays in your password manager:

```bash
dc stop
(umask 077; tar -C "$CEREBRO_HOME/data" --exclude='quarantine-*' --exclude='cerebro-quarantine-in-progress' \
  -czf "$CEREBRO_HOME/backup-$(date +%Y%m%d-%H%M%S).tar.gz" content state)
dc up -d --wait
```

**Update:** back up, `git pull`, `dc build`, `dc up -d --wait`. To go back, check out the previous commit, build and
start; if the older release refuses the state, restore the backup.

## Bringing `main` into the edition

Maintainers do this. Fixes and features reach the edition by merging `main` into it, never the other way. The root
file `EDITION-INTRANET` marks this branch: the CI job `Edition guard` fails on `main` when it, or
`docs/adr/intranet/`, is present. Keep both here.

```bash
git fetch origin
git switch -c intranet/sync-$(date +%F) origin/edition/intranet
git merge origin/main        # resolve conflicts, then run every quality gate (CONTRIBUTING.md)
git push -u origin HEAD
gh pr create --base edition/intranet
```

Merge that pull request with a **merge commit**, never a squash: a squash drops the link to `main` and brings the same
conflicts back next time. Use `scripts/merge-pr.sh <n> --merge` once the branch has that option. Until then **the
owner** merges it with a merge commit, after `gh pr checks <n> --watch` shows every check green: an agent stops and
hands the pull request over. Review the conflict resolutions
(`git show --remerge-diff` on the merge commit) and every change listed below; the rest was reviewed on `main`.

### Files that usually conflict

| File | Keep |
|---|---|
| `AGENTS.md`, `README.md` | the branch note at the top, plus upstream's changes |
| `backend/pyproject.toml` | only the `cerebro` and `cerebro-intranet` scripts; upstream's dependencies |
| `Dockerfile` | `CEREBRO_HOST`, `CEREBRO_PORT`, the healthcheck variable and `cerebro-intranet` |
| `.github/workflows/ci.yml` | the `edition/intranet` push trigger and the `intranet-container` job |
| `backend/.../adapters/inbound/cli.py`, `bootstrap/cli.py` | no `token` or `owner-password` commands |
| `web/src/main.tsx` | no session or sign-in; add upstream's new routes to the edition's `App` |
| `web/src/api.ts` | the `X-Cerebro-Request` header and the nullable session |
| `web/src/Shell.tsx`, `Health.tsx`, `TokenTable.tsx` | no sign-out, one entrance, the client table |
| `web/playwright.config.ts`, `web/tests/e2e/playwright.config.ts` | the edition's exclusions |

A merge can also be clean and still need work:

- **Drift guard** (`backend/tests/integration/test_intranet_drift.py`) fails when `browser_api.py`,
  `browser_activity.py` or `bootstrap/mcp.py` changed. Port what applies into `intranet_browser.py`,
  `intranet_activity.py` and `bootstrap/intranet.py`, then record the new hash.
- **New upstream tests** that start `cerebro-mcp`, run a removed command or sign in will fail. Cover what still
  applies in a `test_intranet_*` or intranet spec file, then exclude the test in
  `backend/tests/integration/conftest.py` or the Playwright config.
- **New upstream end-to-end specs** are not run: the edition runs `web/tests/e2e/intranet/` only. Port new screens
  there.
- **New API requests** in the web UI must go through `request()` in `api.ts`, which adds the header the service
  requires.
