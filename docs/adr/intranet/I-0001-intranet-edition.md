# ADR I-0001: Intranet edition: single static token, no browser authentication

- **Status:** accepted
- **Date:** 2026-11-30
- **Applies to:** the long-lived branch `edition/intranet` only. It is never merged into `main`.
- **Supersedes on that branch:** [ADR-0010](../0010-network-access.md), [ADR-0019](../0019-owner-browser-api.md)
  (authentication, sessions, CSRF, two listeners), [ADR-0027](../0027-container-loopback-publication.md),
  [ADR-0028](../0028-token-decides-public-access.md) and
  [ADR-0029](../0029-owner-browser-full-access-on-public-listener.md).
- **Amends on that branch:** [ADR-0005](../0005-sensitivity-and-access-ceiling.md),
  [ADR-0011](../0011-single-user-instance.md), [ADR-0017](../0017-cli-and-mcp-transports.md),
  [ADR-0020](../0020-direct-agent-writes.md) (it rejects caller attribution),
  [ADR-0021](../0021-readable-note-ids.md) (quota per token), [ADR-0022](../0022-core-scope.md),
  [ADR-0024](../0024-create-replay-from-git.md) (replay bound to the token),
  [ADR-0031](../0031-usage-counters-and-live-activity.md) and the access, token and quota rules of
  [the domain model](../../domain-model.md).

## Context

One instance runs on a server inside a company's closed network. The people who reach that network are trusted with
the whole knowledge base. Access must be only a URL and one fixed token: no per-agent tokens, login, password,
identity proxy or public entrance. The rest of Cérebro stays as it is, and `main` keeps being merged into the edition.

## Threat model

- **The network is the boundary.** Whoever can open the web UI can read every note, including `restricted` ones, edit
  any note and read change history, health and live activity. Nothing identifies that person.
- **The token is the other key.** Whoever holds `CEREBRO_TOKEN` can read every note and create or update any note,
  including core (P0) notes, over MCP.
- **Attribution is not authentication.** The client name in commits and in the activity feed is what the client says
  about itself. Anyone with the token can use any name, except the reserved `owner`.
- **Still defended:** web pages on other origins that a network user visits cannot read data or change notes (exact
  `Host` check against DNS rebinding, exact `Origin` on mutations, no CORS, CSP); anonymous MCP callers (at most 64
  KiB of the body is read, and they are refused before it is parsed; a larger body is refused for its size);
  accidental secrets in notes; disk and backup exposure of `restricted` notes (encrypted at rest); runaway clients
  (size, concurrency and write-rate bounds).
- **Not defended:** a malicious or compromised host on the network, and anyone observing plain HTTP traffic, who can
  read the token and every note. HTTPS through an internal reverse proxy is recommended.
- **Residual on plain HTTP:** browsers send Fetch Metadata only to secure contexts, so a web page a network user
  visits can open live activity streams it cannot read and hold all the stream slots. Only live activity is lost.

## Decision

### One listener

- One HTTP listener with configurable host and port, serving `/mcp` and the web UI. Its ceiling is `restricted`.
  There is no public or private distinction, and the application relies on no identity or tunnel product.
- Any bind address is accepted. The default is loopback. The operator is responsible for exposing the listener to the
  internal network only, and Cérebro cannot verify that.
- One browser origin is configured, `http` or `https`. A browser request must carry that origin's `Host`.

### MCP: one static token

- The token comes from the environment variable `CEREBRO_TOKEN` only. The service refuses to start when it is
  missing, shorter than 32 characters, longer than 512 or holds a character outside `A-Z a-z 0-9 _ ~ -`.
- It is sent as `Authorization: Bearer`. The service keeps its SHA-256 digest and compares digests in constant time.
  The service never logs, prints or puts it in an error, and writes it nowhere. Protecting the file or environment
  that supplies it is the operator's task.
- It grants the ceiling `restricted` and the scopes `read`, `write` and `core`.
- Changing it means changing the variable and restarting. There is no revocation of a single client.

### Attribution by client name

- The name is the MCP `clientInfo.name`, lowercased and reduced to ASCII, matching `[a-z0-9][a-z0-9_-]{0,63}`: other
  characters become `-`, leading `-` and `_` are stripped, and the result is cut at 64 characters. An empty result, or
  the reserved `owner`, becomes `agent`. Every result is a valid agent name and credential id.
- It is the `Written-by` trailer of commits, the client of activity events and the key of usage counters, write quota
  and create replay.
- Where it is read from, because the transport stays stateless:
  - protocol revisions with a per-request envelope send it in
    `params._meta["io.modelcontextprotocol/clientInfo"]`;
  - handshake revisions send it only in `initialize`. The service answers with an `Mcp-Session-Id` `<name>.<random>`,
    from the normalized name; the client repeats that header on later requests. The header is client input: the name
    before the dot is normalized again, with the same fallback. The server stores no session, and a restart changes
    nothing. A client that does not repeat it is `agent`.
    If a supported client (Claude Code, Codex or VS Code) is found not to repeat the header, the service also
    accepts `X-Cerebro-Client`, set in that client's configuration, as a source of the name, normalized the same
    way and used when neither the envelope nor `initialize` gives one.
  - If a request carries more than one, the envelope wins over `initialize`, and both over the header.
- A client that holds a session id may send `GET` and `DELETE`. The service answers them with 405 after
  authentication and does not count them.

### Web UI: no authentication

- The UI opens directly with the owner's full experience at the ceiling `restricted`: editing, Recent changes,
  Health and Live activity. Owner edits are still committed as `owner`.
- Passwords, sessions, CSRF tokens and cookies do not exist in this edition. Mutations require the exact `Origin` and
  a JSON content type. The CSP, no-store responses, input limits and Markdown sanitization are unchanged.
- To replace what the `SameSite` cookie did against other web pages: every JSON request, reads included, requires the
  header `X-Cerebro-Request: 1`, and any API request whose `Sec-Fetch-Site` is present and is not `same-origin` or
  `none` is refused. The live activity stream is exempt from the header, which `EventSource` cannot send, and keeps
  the Fetch Metadata check.

### Removed from the edition

- Token issuing, listing and revocation from the CLI, and the agent token table in Health (replaced by activity per
  client name).
- The owner password command, login and logout routes, the session routes and the sign-in screen.
- The second listener and its settings, the stdio development bridge entry point and, from the deployment, Cloudflare
  and Tailscale.

"Removed" means that no entry point, route or screen of the edition reaches it. Upstream modules that only the removed
features use stay in the tree, unwired, so that merging `main` does not conflict on deleted files. An import contract
or test proves that the edition's composition does not import the removed inbound adapters.

### Unchanged

Deterministic write validation, the secret scanner, Git as the source of truth with attributed commits, quarantine,
encryption of `restricted` notes, the search and graph indexes and every other screen.

## Consequences

- Setup is a URL and a token.
- No per-person or per-agent access control, audit identity or revocation. Git history names client software, not
  people.
- The write quota (default 60 attempts per rolling hour) applies per client name. A client that changes its name gets
  a new quota, so it limits accidents, not abuse. Everyone using the same client software shares one quota and one
  create-replay space; the operator raises `CEREBRO_WRITES_PER_HOUR` if that is too low.
- Usage rows are kept per client name ever seen; the Health view bounds how many it shows.
- The limit of four live activity streams now serves everyone viewing the graph.
- Over plain HTTP, browser features restricted to secure contexts (such as copying to the clipboard) do not work.
- The edition mirrors parts of `main`'s inbound adapters. A test fails when a mirrored upstream file changes, so that a
  merge from `main` forces a review of the mirror.

## Alternatives considered

- **Per-agent tokens or a UI password:** rejected by the owner for this edition.
- **A stateful MCP session to remember `clientInfo`:** server memory, bounds and expiry for an identification label.
- **`User-Agent` as the name:** not what the client declares in the protocol, and often a library name.
- **A configuration switch on `main`:** it would put an unauthenticated mode in every instance's code path.
- **Deleting unused upstream modules:** smaller tree, recurring modify/delete conflicts.
