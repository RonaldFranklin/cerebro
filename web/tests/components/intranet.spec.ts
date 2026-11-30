/** The intranet edition's interface: nobody signs in, and every request carries the header the service requires. */
import { expect, test, type Page, type Request } from "@playwright/test";

const summary = {id: "a", title: "A", summary: "A fixture summary."};
const overview = {core: [{...summary, body: "Body."}], core_words: 1, core_truncated: false, areas: ["research"], hubs: [summary]};
const node = {id: "a", title: "B", area: "research", type: "guide", priority: "P1", status: "current", sensitivity: "internal", summary: "B."};
const oldHash = "a".repeat(64);
const note = {...node, id: "example", title: "Field guide", hub: null, related: [], superseded_by: null, lang: "en",
  review_by: null, created: "2026-01-01", updated: "2026-01-01", section: null, members: null, body: "Original body.",
  content_hash: oldHash};
const passing = {validation: {ok: true, violations: []}, budget: {words: 2, soft: 1500, hard: 3000},
  broken_link_lines: [], sensitivity_lines: [], base_current: true};

async function workspace(page: Page) {
  const requests: Request[] = [];
  page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) requests.push(request); });
  await page.route("**/api/overview", route => route.fulfill({json: overview}));
  await page.route("**/api/graph?**", route => route.fulfill({json: {nodes: [node], edges: [], center: null}}));
  await page.route("**/api/search?**", route => route.fulfill({json: {results: []}}));
  return requests;
}

test("the overview opens without signing in, with every destination and no session request", async ({page}) => {
  const requests = await workspace(page);
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "Overview", exact: true})).toBeVisible();
  await expect(page.getByRole("banner").getByText("restricted · owner")).toBeVisible();
  await expect(page.getByRole("navigation", {name: "Workspace"}).getByRole("link")).toHaveCount(4);
  await expect(page.getByRole("button", {name: /sign (in|out)/i})).toHaveCount(0);
  await expect(page.getByLabel("Owner password")).toHaveCount(0);
  expect(requests.map(request => new URL(request.url()).pathname)).toEqual(["/api/overview"]);
  expect(requests[0].headers()["x-cerebro-request"]).toBe("1");
});

test("the old sign-in address opens the overview", async ({page}) => {
  await workspace(page);
  await page.goto("/login");
  await expect(page.getByRole("heading", {name: "Overview", exact: true})).toBeVisible();
});

test("the rail is reached from the keyboard and Escape dismisses every shown tooltip", async ({page}) => {
  await workspace(page);
  await page.goto("/");
  const graph = page.getByRole("link", {name: "Graph", exact: true});
  const notes = page.getByRole("link", {name: "Notes", exact: true});
  const shown = (link: typeof graph) => link.locator(".rail-tooltip");
  for (const name of ["Graph", "Notes", "Recent changes", "Health"]) {
    const link = page.getByRole("navigation", {name: "Workspace"}).getByRole("link", {name, exact: true});
    await expect(link).toHaveAttribute("aria-label", name);
    const box = (await link.boundingBox())!;
    expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
  }
  await expect(shown(graph)).toBeHidden();
  await page.getByRole("link", {name: "Cérebro home"}).focus();
  for (let i = 0; i < 2; i++) await page.keyboard.press("Tab");
  await expect(graph).toBeFocused();
  await graph.hover();
  await page.mouse.move(600, 600);
  await expect(shown(graph)).toBeVisible();
  await notes.hover();
  await expect(shown(notes)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(shown(graph)).toBeHidden();
  await expect(shown(notes)).toBeHidden();
  await graph.focus();
  await page.keyboard.press("Enter");
  await expect(graph).toHaveAttribute("aria-current", "page");
});

test("narrow screens keep the top bar in focus order", async ({page}) => {
  await workspace(page);
  await page.setViewportSize({width: 320, height: 700});
  await page.goto("/");
  const home = (await page.getByRole("link", {name: "Cérebro home"}).boundingBox())!;
  const search = (await page.getByRole("searchbox", {name: "Quick search"}).boundingBox())!;
  expect(home.y).toBeLessThanOrEqual(search.y);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("search state outlives query garbage collection", async ({page}) => {
  await workspace(page);
  await page.clock.install();
  await page.goto("/search");
  const input = page.getByRole("searchbox", {name: "Search notes"});
  await input.fill("retain while open");
  await input.press("Enter");
  await page.getByRole("navigation", {name: "Workspace"}).getByRole("link", {name: "Graph"}).click();
  await page.clock.fastForward(6 * 60_000);
  await page.goBack();
  await expect(input).toHaveValue("retain while open");
});

test("saving waits for the checks, and writes carry the request header and no token", async ({page}) => {
  const requests = await workspace(page);
  let writes = 0;
  await page.route("**/api/notes/example*", route => {
    if (route.request().method() !== "PUT") return route.fulfill({json: note});
    writes++;
    return route.fulfill({json: {content_hash: "c".repeat(64), commit: "c", validation: {ok: true, violations: []}, warnings: []}});
  });
  await page.route("**/api/notes/example/validate", route => route.fulfill({json:
    (route.request().postDataJSON().note.body as string).includes("broken") ? {...passing, broken_link_lines: [1],
      validation: {ok: true, violations: [{code: "broken_link", severity: "warning", field: "body", line: null}]}} : passing}));
  await page.goto("/editor/example");
  const status = page.getByRole("complementary", {name: "Validation"}).getByRole("status");
  const save = page.getByRole("button", {name: "Save & commit"});
  await expect(status).toHaveText("All checks pass.");
  await expect(save).toBeDisabled();
  const editor = page.getByRole("textbox", {name: "Markdown body"});
  await editor.fill("A broken link.");
  await expect(status).toHaveText("Saving is blocked while a check fails.");
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saving is blocked until the checks pass.")).toBeVisible();
  expect(writes).toBe(0);
  await editor.fill("A good note.");
  await expect(save).toBeEnabled();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Changes saved.", {exact: true})).toBeVisible();
  expect(writes).toBe(1);
  expect(requests.some(request => request.method() === "PUT")).toBe(true);
  for (const request of requests) {
    expect(request.headers()["x-cerebro-request"]).toBe("1");
    expect(request.headers()["x-csrf-token"]).toBeUndefined();
  }
});

test("health shows the check time, the content revision and the single entrance", async ({page}) => {
  await workspace(page);
  const report = {ok: true, notes_checked: 4, search_index_checked: true, issues: [], tokens: [],
    checked_at: "2026-11-30T08:31:00+00:00", content: {revision: "0123456789".repeat(4), state: "clean"},
    last_backup: {state: "never", completed_at: null, content_revision: null},
    listeners: [{name: "intranet", mcp_ceiling: "restricted", browser_ceiling: "restricted"}]};
  await page.route("**/api/health", route => route.fulfill({json: report}));
  await page.goto("/health");
  await expect(page.locator("header time")).toHaveAttribute("datetime", report.checked_at);
  await expect(page.locator("div[data-card=content]")).toContainText("HEAD 0123456");
  const section = page.getByRole("region", {name: "Entrances"});
  await expect(section.getByRole("heading", {level: 3})).toHaveText(["Intranet"]);
  await expect(section.locator("[data-tone=warning]")).toHaveCount(2);
});

test("a browser without the clipboard, as over plain HTTP, says the id was not copied", async ({page}) => {
  await workspace(page);
  await page.addInitScript(() => Object.defineProperty(Navigator.prototype, "clipboard", {get: () => undefined}));
  await page.route("**/api/notes/example*", route => route.fulfill({json: note}));
  await page.route("**/api/notes/example/neighbors**", route => route.fulfill({json: {nodes: [], edges: [], center: "example"}}));
  await page.route("**/api/notes/example/changes**", route => route.fulfill({json: {changes: [], next_cursor: null}}));
  await page.goto("/notes/example");
  await page.getByRole("button", {name: "Copy note id"}).click();
  await expect(page.getByText("The note id could not be copied.")).toBeVisible();
});

test("health lists the clients and their recent use, without token columns", async ({page}) => {
  await workspace(page);
  const report = {ok: true, notes_checked: 4, search_index_checked: true, issues: [],
    checked_at: "2026-11-30T08:31:00+00:00", content: {revision: "0123456789".repeat(4), state: "clean"},
    last_backup: {state: "never", completed_at: null, content_revision: null},
    listeners: [{name: "intranet", mcp_ceiling: "restricted", browser_ceiling: "restricted"}],
    tokens: [{client: "claude-code", ceiling: "restricted", scopes: ["core", "read", "write"], state: "active",
      usage_known: true, last_used: "2026-11-30T08:30:30+00:00", activity: [...Array(23).fill(0), 3]}] as object[]};
  await page.route("**/api/health", route => route.fulfill({json: report}));
  await page.goto("/health");
  const table = page.getByRole("table", {name: "Clients"});
  await expect(table.getByRole("columnheader")).toHaveText(["Client", "Last used", "Activity · 24 h"]);
  await expect(table.getByRole("rowheader")).toHaveText(["claude-code"]);
  await expect(table).toContainText("now");
  await expect(table).toContainText("3 requests");
  await expect(page.getByText("Agent tokens")).toHaveCount(0);
  await page.setViewportSize({width: 360, height: 780});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  report.tokens = [];
  await page.getByRole("button", {name: "Refresh report"}).click();
  await expect(page.getByText("No client has connected yet.")).toBeVisible();
  report.tokens = [{client: "agent", ceiling: "restricted", scopes: [], state: "active", usage_known: false,
    last_used: null, activity: []}];
  await page.getByRole("button", {name: "Refresh report"}).click();
  await expect(page.getByText("Client activity is unavailable.")).toBeVisible();
});
