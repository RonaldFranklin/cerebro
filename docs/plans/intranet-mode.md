# Plan: intranet access mode

Decision record: [ADR-0032](../adr/0032-intranet-access-mode.md). Status: **planned**; no code is on `main`.

The behaviour was built and tested on the branch `edition/intranet` (pull requests #127 and #129 to #131), which is
the source to port from. It stays readable under the tag `archive/edition-intranet` after step 6.

## 1. Rules

- One pull request per step against `main`, with an independent review and green CI.
- The owner reviews and approves every pull request that holds an ADR or a security change, which is every step from 1
  to 5, and step 6 if it touches security. The agent does not merge them.
- No new dependency is planned. No domain rule changes.
- **Standard mode stays identical.** From step 2 on, no existing test file is edited to make a step pass. A step that
  cannot do without such an edit lists it, with the reason, for the owner.

## 2. Steps

| # | Pull request | Scope | Acceptance |
|---|---|---|---|
| 1 | ADR and plan | ADR-0032, this plan, index and status lines, the access rules of `AGENTS.md` section 4 | owner approves |
| 2 | Mode and startup checks | characterization tests of the standard mode, written and green **before** any change; `CEREBRO_ACCESS_MODE`, validation, content marker in `init-content`, composition choosing the adapters; image without `CEREBRO_PRIVATE_PORT` and mode-aware healthcheck; token and password commands and the stdio bridge refuse in intranet mode | every refusal of the ADR, before listening and without creating state, with a message naming the setting and no secret; the state database read with `mode=ro` (never `immutable`) and any doubt refusing; the marker checked with `lstat`; unset and `standard` behave as before; in the image the healthcheck gets 401 from `/mcp` in the configured mode's port; a valid intranet configuration still exits, saying the mode is not complete |
| 3 | MCP and attribution | static token authentication, client name, MCP wrapper, Cloudflare header refusal, startup warning; intranet mode serves `/mcp` only; domain model, architecture rules and accepted risks updated | wrong token 401 with nothing parsed; right token `restricted`, `read`, `write`, `core`; attribution in both protocol eras; `agent` fallback; token absent from output; `standard` MCP unchanged |
| 4 | Open UI and banner | shared browser rules and activity stream taking the access policy; open API; mode told to the page; banner; Health shows the mode and client activity | every screen works without sign-in over HTTP and HTTPS; foreign `Host`, `Origin`, cross-site and header-less requests refused; no cookie; banner on every screen; `standard` UI has no banner and keeps sign-in; `standard` never builds the open policy and rejects every unauthenticated API request other than sign-in; Cloudflare headers refused on browser routes too |
| 5 | Deployment and documents | `deploy/intranet/` Compose and `.env.example`, `docs/intranet/README.md` (with the conversion steps, the removal of tunnel and serve mappings, marking the content again after a restore, also in `deploy/backup.md`, and moving an instance of the edition branch: marker, Compose file, port, image), container smoke test, `SECURITY.md` and `docs/vision.md` | the guide's command blocks run in CI against Docker; the acknowledgement is left empty in the example, for the operator to set |
| 6 | Retire the branch | tag `archive/edition-intranet`; remove the `Edition guard` workflow and the marker check of `scripts/merge-pr.sh` if they reached `main`; update `AGENTS.md` | the tag points at the branch tip; the owner deletes the branch and its protection rules |

Step 2 does not serve anything in intranet mode, and no step before 4 serves an unauthenticated page.

## 3. Porting

| From the branch | On `main` |
|---|---|
| `authenticate_static_token.py`, `client_activity.py` | as they are, with their tests |
| `intranet_mcp.py` | as it is; the bearer pattern it shares with `mcp_http` gets a public name |
| `intranet_browser.py`, `intranet_activity.py` (mirrors) | not copied: `browser_api` and `browser_activity` take the access policy, and the open policy is a small module of its own |
| `bootstrap/intranet.py` | the intranet branch of `cerebro-mcp`'s composition; the origin parser is shared, with the allowed schemes as a parameter; no `cerebro-intranet` entry point |
| drift guard, `conftest.py` exclusions, Playwright exclusions | dropped: every existing test runs |
| web: removal of the session | the page keeps the session flow and skips it in intranet mode; the request header is sent in that mode only |
| `deploy/intranet/`, `docs/intranet/README.md`, `scripts/intranet-smoke.sh` | adapted to `cerebro-mcp` and the two new variables; the branch and sync instructions are dropped |

## 4. Tests in both modes

- The existing tests stay as they are and exercise the standard mode.
- Behaviour the modes share (MCP tools, reads, owner edits, history, health, live activity, the screens) also gets new
  tests that run once per mode. Intranet-only behaviour has its own tests. A mode set in the outer environment never
  leaks into a test.
- CI therefore runs both modes inside the backend and web checks, and the job `Intranet container` installs the
  intranet mode with Docker. It does not run the existing standard tests a second time in intranet mode: that would
  mean rewriting their sign-in and token setup. The owner may add the container job to the required checks once step 5
  merges.

## 5. Open items

- One real VS Code run (owner), to confirm that it repeats `Mcp-Session-Id`. If it does not, step 3 adds
  `X-Cerebro-Client` as the ADR describes.
- Pull requests #132 to #134 belong to the retired approach. Recommended: close them unmerged. The correction of
  #132 is already in ADR-0032. Step 6 then has no guard to remove.
