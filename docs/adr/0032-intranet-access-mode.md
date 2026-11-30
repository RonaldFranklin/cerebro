# ADR-0032: Intranet access mode

- **Status:** accepted
- **Date:** 2026-11-30
- **Supersedes:** ADR I-0001 of the branch `edition/intranet` (the intranet *edition*; its tip will be kept under the
  tag `archive/edition-intranet`), whose content this record turns into a mode of the one application.
- **Amends, in intranet mode only:** [ADR-0005](0005-sensitivity-and-access-ceiling.md),
  [ADR-0010](0010-network-access.md), [ADR-0011](0011-single-user-instance.md),
  [ADR-0017](0017-cli-and-mcp-transports.md), [ADR-0019](0019-owner-browser-api.md),
  [ADR-0020](0020-direct-agent-writes.md) (it rejects caller attribution),
  [ADR-0021](0021-readable-note-ids.md) (quota per token), [ADR-0022](0022-core-scope.md),
  [ADR-0024](0024-create-replay-from-git.md) (replay bound to the token),
  [ADR-0027](0027-container-loopback-publication.md), [ADR-0028](0028-token-decides-public-access.md),
  [ADR-0029](0029-owner-browser-full-access-on-public-listener.md),
  [ADR-0031](0031-usage-counters-and-live-activity.md), the access, token and quota rules of
  [the domain model](../domain-model.md) and the single-user premise of [the vision](../vision.md).

## Context

Some instances run on a server inside a closed internal network, where the people who reach that network are trusted
with the whole knowledge base and access should be only a URL and one fixed token. This was built as a long-lived
branch that is never merged back. Two lines of code mean every fix has to travel by merge, and mirrored adapters can
drift. The owner decided that there is one code base, with the access model chosen by configuration, so that a fix
serves both.

The branch's record rejected a switch on `main` because it puts an unauthenticated mode within reach of every
instance. This record accepts that risk in exchange for one code base, and bounds it with the protections below.

## Decision

### Two access modes

- `CEREBRO_ACCESS_MODE` is `standard` or `intranet`. Unset means `standard`. Any other value, empty included, stops
  the start. It is read from the environment only.
- **`standard` is the behaviour of the application before this record, unchanged.** Agent tokens, the owner password,
  sessions, two listeners and every rule of the earlier records apply. The variables of the intranet mode have no
  effect in it.
- The composition root reads the mode once and builds only that mode's adapters. In `standard` mode no unauthenticated
  adapter is constructed. A request, header or stored value can never change the mode.

### Starting in intranet mode

The service starts only when all of these hold; otherwise it exits before listening, names the setting at fault and
never prints a secret:

- `CEREBRO_TOKEN` holds 32 to 512 characters of `A-Z a-z 0-9 _ ~ -`;
- `CEREBRO_INTRANET_NO_AUTH_ACKNOWLEDGED` is exactly `yes`;
- no setting of the standard access model is given: the options `--host`, `--private-port`, `--private-origin`,
  `--enable-public`, `--public-port`, `--public-origin`, `--public-ceiling` and `--public-browser-ceiling` (even with
  their default values), and the variable `CEREBRO_PRIVATE_PORT`;
- the state directory holds no owner password verifier and no agent token record, revoked and expired ones included;
- the content repository is marked for intranet use: a file `cerebro-intranet` in its `.git` directory, which is never
  committed. `cerebro init-content` run in intranet mode marks the repository it creates and never one that exists.
  Content set up for the standard mode is converted only by the operator creating that file, as the guide describes.
  The standard mode neither writes nor reads it.

The last two keep a standard instance from losing its authentication through changed variables, including a switch to
an empty state directory beside the same content and key. Their errors name what was found and send the operator to
the conversion steps of the guide; they never suggest another directory. All checks run before anything listens, read
only: a refused start creates and changes nothing. The marker must be a regular file, not a link. The state database
is opened read only, with its journal, and one that cannot be read, or has an unknown schema, stops the start.

The application has no setting of its own for Cloudflare or Cloudflare Access. Those live in the standard deployment,
which configures the application through the refused listener options.

The options `--config`, `--web-dist` and `--container` are accepted. A listed option is refused when it appears on the
command line, and a variable when it is present, even empty. `CEREBRO_HOST` and `--container` exclude each other.

### One image

The container image serves both modes. It no longer sets `CEREBRO_PRIVATE_PORT` (the application's default is the same
8765), and its healthcheck probes `/mcp` on the port of the configured mode. A standard instance behaves as before.

### Threat model of the intranet mode

- **The network is the boundary.** Whoever can open the web UI can read every note, including `restricted` ones, edit
  any note and read change history, health and live activity. Nothing identifies that person.
- **The token is the other key.** Whoever holds `CEREBRO_TOKEN` can read every note and create or update any note,
  including core (P0) notes, over MCP.
- **Attribution is not authentication.** The client name in commits and in the activity feed is what the client says
  about itself. Anyone with the token can use any name, except the reserved `owner`.
- **Still defended:** web pages on other origins that a network user visits cannot read data or change notes (exact
  `Host` check against DNS rebinding, exact `Origin` on mutations, no CORS, CSP). Anonymous MCP callers are refused
  before their body is parsed: at most 64 KiB of it is read, and a larger body is refused for its size. Also
  accidental secrets in notes; disk and backup exposure of `restricted` notes (encrypted at rest); runaway clients
  (size, concurrency and write-rate bounds).
- **Not defended:** a malicious or compromised host on the network, and anyone observing plain HTTP traffic, who can
  read the token and every note. HTTPS through an internal reverse proxy is recommended.
- **Not defended either:** anything that carries the listener beyond the network: a tunnel, a public reverse proxy, a
  `tailscale serve` or Funnel mapping left from a standard deployment. Cérebro cannot see what forwards to it. As a
  safeguard only, a request carrying `Cf-Connecting-IP` or `Cf-Access-Jwt-Assertion` is refused in intranet mode; such a
  header never grants or selects anything. Nor is detected an operator who marks standard content for intranet use.
- **Residual on plain HTTP:** browsers send Fetch Metadata only to secure contexts, so a web page a network user
  visits can open live activity streams it cannot read and hold all the stream slots. Only live activity is lost.

### One listener

- One HTTP listener, at the ceiling `restricted`, serves `/mcp` and the web UI. `CEREBRO_HOST` (numeric, default
  `127.0.0.1`; `--container` binds all the container's interfaces) and `CEREBRO_PORT` (default 8770, apart from the
  standard ports, so that an old forwarding rule does not reach it) place it.
- Any bind address is accepted. The operator is responsible for exposing it to the internal network only, and Cérebro
  cannot verify that.
- `CEREBRO_ORIGIN` is the one browser origin, `http` or `https` (default `http://localhost:<port>`). A browser request
  must carry that origin's `Host`.

### MCP: one static token

- The token is sent as `Authorization: Bearer`. The service keeps its SHA-256 digest, compares digests in constant
  time and removes the variable from its environment. It never logs, prints, stores or puts the token in an error.
  Protecting the file or environment that supplies it is the operator's task.
- It grants the ceiling `restricted` and the scopes `read`, `write` and `core`.
- Changing it means changing the variable and restarting. There is no revocation of a single client.

### Attribution by client name

- The name is the MCP `clientInfo.name`, lowercased and reduced to ASCII, matching `[a-z0-9][a-z0-9_-]{0,63}`: other
  characters become `-`, leading `-` and `_` are stripped, and the result is cut at 64 characters. An empty result,
  the reserved `owner`, or a name starting with `tok-` (the form of token ids) becomes `agent`. Every result is a
  valid agent name and credential id.
- It is the `Written-by` trailer of commits, the client of activity events and the key of usage counters, write quota
  and create replay.
- The transport stays stateless. Protocol revisions with a per-request envelope send the name in
  `params._meta["io.modelcontextprotocol/clientInfo"]`. Handshake revisions send it only in `initialize`; the service
  answers with an `Mcp-Session-Id` `<name>.<random>`, which the client repeats. The header is client input and is
  normalized again. Nothing is stored. A client that does not repeat it is `agent`. The envelope wins over
  `initialize`, and both over the header.
- A client that holds a session id may send `GET` and `DELETE`. After authentication, every method other than `POST`
  gets 405 and is not counted.
- If a supported client (Claude Code, Codex or VS Code) is found not to repeat the header, the service also accepts
  `X-Cerebro-Client`, set in that client's configuration, normalized the same way and used when neither the envelope
  nor `initialize` gives a name. Claude Code and Codex were seen to repeat it; VS Code was read in its source only.

### Web UI without authentication

- The UI opens with the owner's full experience at the ceiling `restricted`: editing, Recent changes, Health and Live
  activity. Owner edits are committed as `owner`. There are no passwords, sessions, CSRF tokens or cookies.
- In place of the `SameSite` cookie, every JSON request, reads included, requires `X-Cerebro-Request: 1`, and an API
  request whose `Sec-Fetch-Site` is present and is not `same-origin` or `none` is refused. Mutations require the exact
  `Origin` and a JSON content type. The live stream is exempt from the header, which `EventSource` cannot send, and
  keeps the Fetch Metadata check. CSP, no-store responses, input limits and Markdown sanitization are unchanged.
- **The mode is always visible.** Every screen carries a permanent banner "Intranet mode — no login", Health shows the
  access mode, and the service prints a warning when it starts. The server writes the mode into the page it serves in
  intranet mode; the page does not guess it, and no route is added to the standard mode.
- Health shows activity per client name in place of agent tokens, for at most the 100 most recently used.

### What the intranet mode refuses

`cerebro token`, `cerebro owner-password` and the stdio bridge `cerebro-mcp-stdio` exit with an explanation when
`CEREBRO_ACCESS_MODE=intranet`. Login, logout and session routes do not exist in this mode.

### One implementation

Behaviour common to the modes has one implementation. The request limits, error mapping and activity stream of the
browser take the access policy (session or open) as a parameter instead of being copied. The parameter has no default,
and the open policy can only be built from the configuration object that the startup checks return. Adapters that exist
for one mode only are separate modules. No domain rule changes.

## Consequences

- A fix to shared behaviour reaches both modes. A change to shared code must keep both modes' tests green.
- Every installation now carries an unauthenticated mode. It takes two variables, a token, none of the standard
  settings, a state directory without standard credentials and content marked for it. Tests prove that the standard
  composition never builds the open policy and rejects every unauthenticated MCP request and every unauthenticated API
  request other than sign-in.
- Making the browser rules shared changes code that the standard mode runs. Tests written against the current behaviour
  before that change, and the existing tests left unedited, are the evidence that it stays the same.
- In intranet mode there is no per-person or per-agent access control, audit identity or revocation. The write quota
  (default 60 attempts per rolling hour, `CEREBRO_WRITES_PER_HOUR`) applies per client name: it limits accidents, not
  abuse, and everyone using the same client software shares it and its create-replay space.
- Usage rows are kept per client name ever seen. Four live activity streams serve everyone viewing the graph.
- Over plain HTTP, browser features reserved to secure contexts (such as copying to the clipboard) do not work.
- Converting a standard instance keeps its notes, Git history and key; the operator removes the owner verifier and the
  state database with its token records, and marks the content. Counters, quota and create replay are keyed by token id
  in standard mode and by client name in intranet mode; generated token ids do not meet client names.
- In Git history and Recent changes, a `Written-by` name from intranet mode is what the client declared, not an
  authenticated identity, also after a conversion back.
- The branch `edition/intranet`, its marker files and the guard that kept it out of `main` are retired.

## Alternatives considered

- **Keep the long-lived edition branch** (ADR I-0001): no unauthenticated code on `main`, but two lines of code,
  mirrored adapters and recurring merges.
- **A separate entry point or image for the intranet mode:** the mode would be chosen by which command runs, with no
  single place to refuse incoherent configuration.
- **Copy the browser adapters per mode:** leaves standard code untouched, and every fix has to be made twice.
- **Check credentials only:** an empty state directory beside existing content would open it without authentication.
- **Allow standard settings and ignore them in intranet mode:** an operator would believe a ceiling or an identity
  layer applies when nothing does.
- **Per-agent tokens or a UI password in intranet mode:** rejected by the owner.
- **A stateful MCP session to remember `clientInfo`:** server memory, bounds and expiry for an identification label.
