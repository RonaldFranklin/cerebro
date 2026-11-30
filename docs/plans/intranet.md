# Plan: intranet edition

Decision record: [ADR I-0001](../adr/intranet/I-0001-intranet-edition.md). Branch: `edition/intranet`,
created from `main` at `3be032d`. Status: steps 1 to 3 are implemented; step
4 is planned. Until step 4, the edition runs through `cerebro-intranet` while the upstream entry points still exist.

## 1. Rules of the branch

- Every pull request targets `edition/intranet`. The branch is never merged into `main`.
- One branch per step, named `intranet/<topic>` (Git cannot hold both `edition/intranet` and
  `edition/intranet/<topic>`).
- `AGENTS.md` applies: independent review, green CI, merge only with `scripts/merge-pr.sh`, and handover to the owner
  for ADR, security or dependency changes.
- No new dependency is planned.
- Edition decisions are numbered apart, in [`docs/adr/intranet/`](../adr/intranet/README.md) (`I-0001`, ...).
- Owner authorization (2026-11-30): pull requests of steps 2 to 4 are merged after an independent review and green CI
  while they follow ADR I-0001. A step that has to depart from it stops until the owner decides.
- Prefer new files. Change an upstream file only to wire the edition or to remove a feature from it.
- Domain code and existing use cases are not modified.

## 2. Design

| Concern | New code | Upstream code reused unchanged |
|---|---|---|
| Static token | `application/use_cases/authenticate_static_token.py` (standard library only; secret, listener and client name are explicit arguments) | `AuthenticateTokenRequest`, `AccessContext`, `hash_token_secret` |
| Client name | `adapters/inbound/intranet_mcp.py`, a wrapper around `http_app` | `mcp_http`, `mcp_tools` |
| Client activity in Health | `application/use_cases/client_activity.py` | `UsageCounters`, `RecordTokenUse`, `TokenActivityRow` |
| Browser API | `adapters/inbound/intranet_browser.py`, `adapters/inbound/intranet_activity.py` | `browser_http`, `browser_reads`, `browser_edit`, `browser_history`, `browser_assets` |
| Composition | `bootstrap/intranet.py`, entry point `cerebro-intranet` | `build_container`, `bootstrap/observe` |

**MCP wrapper.** It authenticates the bearer token first; a request that fails reaches `http_app` untouched and gets
401 with its body unparsed. For an authenticated request it reads the bounded body, takes the client name from
the `_meta` envelope, `initialize` or the session header, and keeps it in a context variable owned by that module. An
object there implements the authentication contract `http_app` expects, reads the variable (reset after each request)
and passes the name to the static use case. The wrapper removes the session header before `http_app` (which refuses
one), adds it to the `initialize` response and answers authenticated `GET` and `DELETE` with 405 itself.
The name is both the agent name and the credential id, so usage counters, activity, quota and `Written-by` follow it
without changing those use cases.

**Browser.** The new API installs the same read, edit and history routes with an owner context at `restricted`. It
keeps the `Origin`, content type, JSON depth, body size, control character and no-store rules of `browser_api`, and
adds the custom header and Fetch Metadata rules of the ADR. `browser_activity` requires a session cookie and imports
`browser_api`, so the activity stream is mirrored without the session checks, keeping its bounds, filtering and
shutdown behaviour. The edition imports neither upstream module.

`browser_http` is reused for the `Host` and `Origin` checks. The composition accepts an `http` or `https` origin; the
upstream parser accepts `https` only. Behind a reverse proxy the original `Host`, port included, must be forwarded
(nginx: `proxy_set_header Host $http_host`), or every page is refused.

**Drift guard.** A test records the content hash of each upstream file the edition mirrors (`browser_api.py`,
`browser_activity.py` and `bootstrap/mcp.py`, parts of which are copied into the composition). A merge that changes
one fails until someone ports the change and updates the hash.

**Upstream tests.** Tests of removed behaviour are excluded from collection in new `conftest.py` files (and Playwright
`testIgnore`), each exclusion with its reason, so upstream test files stay unedited. Where a file mixes removed and
retained behaviour, the retained cases are covered by edition tests before the file is excluded. In `web/`, component
tests of removed behaviour are excluded by title in `playwright.config.ts` and covered by `intranet.spec.ts`; the
end-to-end run covers every screen from `tests/e2e/intranet/`, since every upstream spec signs in. Only tests of removed
entry points are excluded: tests of use cases that stay in the tree keep running, so the coverage gate holds.

## 3. Configuration

| Variable | Meaning | Default |
|---|---|---|
| `CEREBRO_TOKEN` | the fixed MCP token (`openssl rand -hex 32`; base64 output has refused characters) | required |
| `CEREBRO_HOST` | numeric bind address | `127.0.0.1` (the container binds all its interfaces) |
| `CEREBRO_PORT` | listener port | `8765` |
| `CEREBRO_ORIGIN` | the URL people open, `http` or `https` | `http://localhost:<port>` |

The content, state, index, key, Git and quota settings are unchanged.

## 4. Steps

| # | Pull request | Scope | Acceptance |
|---|---|---|---|
| 1 | ADR and plan | ADR I-0001, this plan, branch note in `AGENTS.md`, CI on pushes to the branch | owner approves |
| 2 | MCP with a static token | static authentication, client name, wrapper, `cerebro-intranet` serving `/mcp` | missing or short token stops the start; wrong token 401 with the body unparsed; right token has `restricted`, `read`, `write`, `core`; attribution from `clientInfo` in both protocol eras; `agent` fallback; token absent from logs and output; session header checked with Claude Code, Codex and VS Code |
| 3 | Open UI and one listener | edition browser API, activity stream, web UI without sign-in, Health entrance, origin rules | UI and every screen work without sign-in, over HTTP and HTTPS; foreign `Host` and `Origin` refused; every fetch sends `X-Cerebro-Request` and the stream works without it; no cookie is set; browser tests pass |
| 4 | Removal, deployment, docs | client activity replaces the token table; token and password CLI commands removed; `cerebro-mcp` entry points replaced; Dockerfile; `deploy/intranet/compose.yaml`; `.env.example`; installation README for Claude Code, Codex and VS Code; sync guide | no entry point reaches a removed feature; Compose model test; documented commands checked |

Steps 3 and 4 branch from the edition after the previous step is merged. After each step, record progress in Cérebro.

## 5. Client check (step 2)

Run on 2026-11-30 against a throwaway instance with synthetic notes, through a proxy that recorded the identifying
headers and fields of each request.

| Client | How checked | Protocol | Name source | Commit trailer |
|---|---|---|---|---|
| Claude Code 2.1.332 | real run, tool calls | `2026-07-28` | `_meta` envelope | `claude-code` |
| Claude Code 2.1.332, handshake forced by the proxy | real run, tool calls | `2025-11-25` | session header, repeated on every later request | `claude-code` |
| Codex CLI 0.171.0-alpha.13.2 | real run, tool calls | `2025-06-18` | session header, repeated on every later request | `codex-mcp-client` |
| VS Code 1.148.0 | **source only**: its HTTP client stores `Mcp-Session-Id` from a response and sends it on later `POST`, `GET` and `DELETE` | not observed | session header (expected) | not observed |

No client failed to repeat the header, so `X-Cerebro-Client` is not implemented. **Pending (owner):** one real VS Code
run, which needs its graphical interface: add the server, create a note and check its `Written-by` trailer.

## 6. Bringing `main` into the edition

```bash
git fetch origin
git switch -c intranet/sync-YYYY-MM-DD origin/edition/intranet
git merge origin/main        # resolve, then run every quality gate
git push -u origin HEAD
gh pr create --base edition/intranet
```

A sync pull request must be merged with a **merge commit**. A squash would drop the link to `main` and bring the same
conflicts back on the next sync. `scripts/merge-pr.sh` squashes by default. A separate pull request to `main` adds a
`--merge` option with the same green-check guarantees (approved by the owner). Until it reaches this branch, the owner
merges sync pull requests with a merge commit once `gh pr checks <n> --watch` shows every check green.

The diff of a sync pull request holds all of `main`'s changes, already reviewed there. Its review covers the conflict
resolutions (`git show --remerge-diff` on the merge commit) and every drift guard update.

Files expected to conflict: `AGENTS.md`, `README.md`, `.env.example`, `.github/workflows/ci.yml`, `Dockerfile`,
`backend/pyproject.toml`, `adapters/inbound/cli.py`, `bootstrap/cli.py` and, in `web/`,
`src/main.tsx`, `src/api.ts`, `src/Shell.tsx`, `src/Health.tsx`, `src/TokenTable.tsx` and the test configuration.
