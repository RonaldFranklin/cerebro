/**
 * The intranet edition against its real service. Ported from the upstream specs, without sign-in and the second
 * listener (ADR I-0001).
 */
import { expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { test } from "./fixture";

test("search, inspect sections and follow visible hub members", async ({ page, demo }) => {
  const violations: string[] = [];
  await page.exposeFunction("recordPolicyViolation", (directive: string) => violations.push(directive));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", event =>
      (window as unknown as {recordPolicyViolation: (directive: string) => void}).recordPolicyViolation(event.effectiveDirective)
    );
  });
  await page.goto(demo.origin + "/search");
  const results = page.getByRole("region", { name: "Results" });
  await expect(results.getByRole("link", { name: "SSH access" })).toBeVisible();
  const search = page.getByRole("searchbox", { name: "Search notes" });
  await search.fill("SSH");
  await search.press("Enter");
  const matched = results.getByRole("link", { name: "SSH access" });
  await matched.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", {name: "SSH access", exact: true})).toBeVisible();
  await expect(page.locator("pre code")).toHaveText(/ssh -V/);
  const sections = page.getByRole("navigation", {name:"Sections"});
  await sections.getByRole("link", { name:"Configuration", exact:true }).click();
  await expect(page.getByRole("link", {name:"Read full note"})).toBeVisible();
  await expect(page.locator("pre code")).toHaveCount(0);
  await page.getByRole("link", {name:"Read full note"}).click();
  await expect(page.locator("pre code")).toHaveCount(1);
  await page.getByRole("navigation", {name:"Breadcrumb"}).getByRole("link", {name:"infrastructure"}).click();
  const members = page.getByRole("region", {name:"Hub members"});
  await expect(members.getByRole("link", {name:"SSH access"})).toBeVisible();
  await members.getByRole("link", {name:"Docker conventions"}).click();
  await expect(page.getByRole("heading", {name:"Docker conventions", exact:true})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByRole("heading", {name:"Docker conventions", exact:true})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(violations).toEqual([]);
});

test("the build carries the license of every font it ships", () => {
  for (const font of ["inter", "jetbrains-mono", "space-grotesk"]) {
    const file = (path: string) => readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
    const shipped = file(`dist/licenses/${font}-OFL.txt`);
    expect(shipped).toContain("SIL Open Font License");
    expect(shipped).toBe(file(`node_modules/@fontsource-variable/${font}/LICENSE`));
  }
});

test("the three Latin fonts are served by the application under the production CSP", async ({page, demo}) => {
  const violations: string[] = [];
  await page.exposeFunction("recordFontViolation", (directive: string) => violations.push(directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", event =>
    (window as unknown as {recordFontViolation(directive:string):void}).recordFontViolation(event.effectiveDirective)));
  const served: {origin: string; path: string; status: number; type: string}[] = [];
  page.on("response", response => {
    const url = new URL(response.url());
    if (url.pathname.endsWith(".woff2")) served.push({origin: url.origin, path: url.pathname,
      status: response.status(), type: response.headers()["content-type"]});
  });
  await page.goto(demo.origin);
  await expect(page.getByRole("heading", {name:"Overview", exact:true})).toBeVisible();
  await page.goto(demo.origin + "/notes/server-ssh-access");
  await expect(page.getByRole("heading", {name:"SSH access", exact:true})).toBeVisible();
  const loaded = () => page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].filter(face => face.status === "loaded").map(face => face.family.replaceAll('"', "")).sort();
  });
  await expect.poll(loaded).toEqual(["Inter", "JetBrains Mono", "Space Grotesk"]);
  expect(await page.evaluate(() => document.fonts.size)).toBe(3);
  for (const file of served) {
    expect(file).toEqual({origin: demo.origin, status: 200, type: "font/woff2",
      path: expect.stringMatching(/^\/assets\/(inter|jetbrains-mono|space-grotesk)-latin-wght-normal-[\w-]+\.woff2$/)});
  }
  expect(new Set(served.map(file => file.path)).size).toBe(3);
  expect(violations).toEqual([]);
});

test("the production worker lays out a selectable WebGL graph under the served CSP", async ({page, request, demo}) => {
  const violations: string[] = [];
  await page.exposeFunction("recordGraphViolation", (directive: string) => violations.push(directive));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", event => {
      (window as unknown as {recordGraphViolation(directive:string):void}).recordGraphViolation(event.effectiveDirective);
    });
  });
  const worker = page.waitForEvent("worker");
  await page.goto(demo.origin + "/graph");
  const workerUrl = new URL((await worker).url());
  expect(workerUrl.origin).toBe(demo.origin);
  expect(workerUrl.pathname).toMatch(/^\/assets\/.+\.js$/);
  await expect(page.getByRole("region", {name:"Live activity"}).getByText("streaming", {exact:true})).toBeVisible();
  // An agent's read reaches the open page, named by its client.
  const read = await request.post(demo.mcp_url, {
    headers: {Authorization: `Bearer ${demo.token}`, Accept: "application/json, text/event-stream", "Mcp-Session-Id": "codex.1"},
    data: {jsonrpc: "2.0", id: 1, method: "tools/call", params: {name: "cerebro_read", arguments: {id: "server-ssh-access"}}},
  });
  expect(read.status()).toBe(200);
  await expect(page.getByRole("region", {name:"Live activity"})).toContainText("codex");
  const surface = page.locator("[data-renderer='ready'] .sigma-surface");
  await expect(surface).toBeVisible();
  expect(await surface.locator("canvas").evaluateAll(items => items.some(canvas =>
    canvas instanceof HTMLCanvasElement && (canvas.getContext("webgl2") || canvas.getContext("webgl"))))).toBe(true);
  await expect(page.getByRole("button", {name:"Explore Synthetic vault catalog"})).toBeVisible();
  await expect(page.getByRole("combobox", {name:"Area",exact:true}).getByRole("option", {name:"Area: security", exact:true})).toHaveCount(1);
  await page.getByRole("button", {name:"Explore Infrastructure", exact:true}).click();
  await expect(page.getByRole("button", {name:"Back to global graph"})).toBeVisible();
  await expect(surface).toBeVisible();
  await page.getByRole("combobox", {name:"Color by",exact:true}).selectOption("type");
  await expect(page.getByText("Color by type", {exact:true})).toBeVisible();
  await expect(surface).toBeVisible();
  await page.getByRole("button", {name:"Back to global graph"}).click();
  await page.getByRole("combobox", {name:"Priority", exact:true}).selectOption("P0");
  await expect(page.getByRole("button", {name:/^Explore /})).toHaveCount(1);
  await expect(surface).toBeVisible();
  await surface.click();
  const panel = page.getByRole("complementary", {name:"Selected note"});
  await expect(panel.getByRole("heading", {name:"Core rules", exact:true})).toBeVisible();
  await panel.getByRole("link", {name:"Open note", exact:true}).click();
  await expect(page.getByRole("heading", {name:"Core rules", exact:true})).toBeVisible();
  expect(violations).toEqual([]);
});

test("the graph stays navigable without WebGL", async ({page, demo}) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function(this: HTMLCanvasElement, ...args: Parameters<typeof original>) {
      if (String(args[0]).includes("webgl")) return null;
      return Reflect.apply(original, this, args);
    } as typeof original;
  });
  await page.goto(demo.origin + "/graph");
  await expect(page.locator("[data-renderer='fallback']")).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const explore = page.getByRole("button", {name:"Explore Infrastructure",exact:true});
  await explore.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("radio",{name:"1 hop", exact:true})).toBeChecked();
  await page.getByRole("radio",{name:"2 hops", exact:true}).check();
  await page.getByRole("link",{name:"Infrastructure", exact:true}).click();
  await expect(page.getByRole("heading",{name:"Infrastructure",exact:true})).toBeVisible();
});

test("inspect an agent’s committed note and explicitly save an owner edit under the production CSP", async ({page, demo}) => {
  const violations: string[] = [];
  await page.exposeFunction("reportViolation", (directive: string) => violations.push(directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", event =>
    (window as unknown as {reportViolation(directive:string):void}).reportViolation(event.effectiveDirective)));
  const git = (...args:string[]) => execFileSync("git", ["-C", demo.content_repo, ...args], {encoding:"utf8"}).trim();
  const before = git("rev-parse", "HEAD");
  await page.goto(demo.origin + "/search");
  const query = page.getByRole("searchbox", {name:"Search notes"});
  await query.fill("SSH");
  await query.press("Enter");
  await page.getByRole("link",{name:"SSH access",exact:true}).click();
  await expect(page.getByRole("heading",{name:"SSH access",exact:true})).toBeVisible();
  const prose = page.locator(".markdown-body");
  await expect(prose).toHaveAttribute("lang", "en");
  await expect(prose).toHaveAttribute("translate", "yes");
  const command = prose.locator("pre code");
  await expect(command).toHaveText(/ssh -V/);
  expect(await command.evaluate(node => node.closest('[translate]')?.getAttribute("translate"))).toBe("no");
  await page.getByRole("link",{name:"Graph",exact:true}).click();
  await page.getByRole("button",{name:"Explore SSH access",exact:true}).click();
  await expect(page.getByRole("radio",{name:"1 hop",exact:true})).toBeChecked();
  expect(git("log","-1","--format=%B").split("\n")).toContain("Written-by: fixture-agent");
  await page.goto(demo.origin + "/notes/island-hub");
  await expect(page.locator(".markdown-body")).toContainText("Collect the infrastructure handover notes here.");

  await page.goto(demo.origin + "/notes/server-ssh-access");
  await page.getByRole("link",{name:"Edit note",exact:true}).click();
  const body = page.getByRole("textbox",{name:"Markdown body"});
  await expect(body).toBeVisible();
  await body.focus();
  await page.keyboard.press("Control+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type("Verified in the disposable browser fixture.");
  await page.keyboard.press("Enter");
  await page.keyboard.type("[[docker-");
  await page.keyboard.press("Control+Space");
  const suggestion = page.getByRole("option", {name:"docker-conventions", exact:true});
  await expect(suggestion).toBeVisible();
  await suggestion.click();
  const geometry = await page.locator(".cm-editor").evaluate(node => ({
    width:node.clientWidth, height:node.clientHeight,
    content:getComputedStyle(node.querySelector(".cm-content")!).whiteSpace,
    nonce:[...document.querySelectorAll("style")].some(tag => tag.nonce &&
      tag.nonce === document.querySelector<HTMLMetaElement>('meta[name="cerebro-style-nonce"]')?.content),
  }));
  expect(geometry.width).toBeGreaterThan(250);
  expect(geometry.height).toBeGreaterThan(90);
  expect(["pre", "pre-wrap", "break-spaces"]).toContain(geometry.content);
  expect(geometry.nonce).toBe(true);
  await page.getByRole("button",{name:"Preview",exact:true}).click();
  await expect(page.locator(".editor-preview")).toContainText("Verified in the disposable browser fixture.");
  const save = page.waitForResponse(res => res.request().method() === "PUT" && res.url().endsWith("/api/notes/server-ssh-access"));
  await page.getByRole("button",{name:"Save & commit",exact:true}).click();
  const saved = await save;
  expect(saved.status()).toBe(200);
  expect((await saved.json()).commit).toBe(git("rev-parse","HEAD"));
  expect(git("rev-parse","HEAD^")).toBe(before);
  expect(git("log","-1","--format=%B").trim()).toBe("Update note: server-ssh-access\n\nWritten-by: owner");
  expect(violations).toEqual([]);
});

test("a concurrent owner edit survives inspection of a conflicted draft", async ({page, context, demo}) => {
  await page.goto(demo.origin + "/editor/server-ssh-access");
  const body = page.getByRole("textbox",{name:"Markdown body"});
  await body.focus();
  await page.keyboard.press("Control+End");
  await page.keyboard.press("Enter");
  await page.keyboard.type("Pending owner amendment.");
  const other = await context.newPage();
  await other.goto(demo.origin + "/editor/server-ssh-access");
  const summary = "Another owner tab updated the runbook summary in this disposable fixture.";
  await other.getByLabel("Summary",{exact:true}).fill(summary);
  await other.getByRole("button",{name:"Save & commit",exact:true}).click();
  await expect(other.getByText("Changes saved.",{exact:true})).toBeVisible();
  await other.close();
  const before = execFileSync("git",["-C",demo.content_repo,"rev-parse","HEAD"],{encoding:"utf8"}).trim();
  const conflict = page.waitForResponse(res => res.request().method() === "PUT");
  await page.getByRole("button",{name:"Save & commit",exact:true}).click();
  expect((await conflict).status()).toBe(409);
  await expect(body).toContainText("Pending owner amendment.");
  await page.getByRole("button",{name:"Reload stored note",exact:true}).click();
  await expect(page.getByRole("button",{name:"Keep my changes",exact:true})).toBeVisible();
  expect(execFileSync("git",["-C",demo.content_repo,"rev-parse","HEAD"],{encoding:"utf8"}).trim()).toBe(before);
  await page.getByRole("button",{name:"Keep my changes",exact:true}).click();
  await expect(page.getByLabel("Summary",{exact:true})).toHaveValue(summary);
  await expect(body).toContainText("Pending owner amendment.");
  await page.getByRole("button",{name:"Save & commit",exact:true}).click();
  await expect(page.getByText("Changes saved.",{exact:true})).toBeVisible();
});

test("health findings link to their notes", async ({page, demo}) => {
  const violations: string[] = [];
  await page.exposeFunction("recordHealthViolation", (directive: string) => violations.push(directive));
  await page.addInitScript(() => document.addEventListener("securitypolicyviolation", event =>
    (window as unknown as {recordHealthViolation(directive:string):void}).recordHealthViolation(event.effectiveDirective)));
  const response = page.waitForResponse(res => new URL(res.url()).pathname === "/api/health");
  await page.goto(demo.origin + "/health");
  await expect(page.getByRole("heading", {name:"Health", exact:true})).toBeVisible();
  const broken = page.locator('a[href="/notes/broken-link-note?history=true"]').first();
  await expect(broken).toBeVisible();
  const health = await response;
  expect(health.status()).toBe(200);
  expect(health.headers()["cache-control"]).toContain("no-store");
  const report = await health.json();
  expect(report.search_index_checked).toBe(true);
  expect(report.issues).toEqual(expect.arrayContaining([
    expect.objectContaining({subject:"island-hub",code:"orphan_note",severity:"warning"}),
    expect.objectContaining({subject:"broken-link-note",code:"broken_link"}),
    expect.objectContaining({subject:"fixture-vault-catalog",code:"orphan_note"}),
  ]));
  await expect(page.locator('a[href="/notes/island-hub?history=true"]').first()).toBeVisible();
  await expect(page.locator('a[href="/notes/fixture-vault-catalog?history=true"]').first()).toBeVisible();
  await broken.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading",{name:"Broken link note",exact:true})).toBeVisible();
  expect(violations).toEqual([]);

});

test("the owner can trace the agent update from history to its note", async ({page, demo}) => {
  await page.goto(demo.origin);
  await page.getByRole("navigation").getByRole("link", {name:"Recent changes"}).click();
  await expect(page).toHaveURL(demo.origin + "/changes");
  const button = page.getByRole("button", {name:/Island hub.*fixture-agent/});
  await expect(button).toContainText("Updated");
  const timestamp = await button.locator("time").getAttribute("datetime");
  expect(Number.isFinite(Date.parse(timestamp ?? ""))).toBe(true);
  await button.focus();
  const response = page.waitForResponse(res => /^\/api\/changes\/[0-9a-f]+$/.test(new URL(res.url()).pathname));
  await page.keyboard.press("Enter");
  const detail = await response;
  expect(detail.headers()["cache-control"]).toContain("no-store");
  await expect(page.getByRole("region", {name:"Commit diff"})).toContainText("Collect the infrastructure handover notes here.");
  await page.getByRole("link", {name:"Open note"}).click();
  await expect(page.getByRole("heading", {name:"Island hub",exact:true})).toBeVisible();
  await expect(page.getByText("Collect the infrastructure handover notes here.", {exact:false}).first()).toBeVisible();
  await expect(page.getByRole("region", {name:"History"}).getByRole("listitem").filter({hasText:"fixture-agent"})).toBeVisible();

});

test("no cookie is stored and pages of another origin cannot read the service", async ({page, context, demo}) => {
  await page.goto(demo.origin);
  await expect(page.getByRole("heading", {name:"Overview", exact:true})).toBeVisible();
  expect(await context.cookies()).toEqual([]);
  // Another origin that reaches the same service cannot read it: no response allows it (no CORS). The service's own
  // refusals are checked by the backend tests.
  const other = await context.newPage();
  await other.goto(demo.origin.replace("localhost", "127.0.0.1"));
  const outcomes = await other.evaluate(async origin => Promise.all(([{}, {"X-Cerebro-Request": "1"}] as Record<string, string>[]).map(async headers => {
    try { return String((await fetch(origin + "/api/overview", {headers})).status); } catch { return "blocked"; }
  })), demo.origin);
  expect(outcomes).toEqual(["blocked", "blocked"]);
});

test.describe("over plain HTTP", () => {
  test.use({scheme: "http"});

  test("the owner reads, edits and watches live activity", async ({page, request, demo}) => {
    expect(demo.origin).toMatch(/^http:/);
    await page.goto(demo.origin + "/graph");
    const activity = page.getByRole("region", {name:"Live activity"});
    await expect(activity.getByText("streaming", {exact:true})).toBeVisible();
    await request.post(demo.mcp_url, {
      headers: {Authorization: `Bearer ${demo.token}`, Accept: "application/json, text/event-stream"},
      data: {jsonrpc: "2.0", id: 1, method: "tools/call", params: {name: "cerebro_read", arguments: {id: "server-ssh-access"}}},
    });
    await expect(activity).toContainText("agent");
    await page.goto(demo.origin + "/editor/server-ssh-access");
    await page.getByLabel("Summary",{exact:true}).fill("Edited by the owner over plain HTTP in this disposable fixture.");
    await page.getByRole("button",{name:"Save & commit",exact:true}).click();
    await expect(page.getByText("Changes saved.",{exact:true})).toBeVisible();
    expect(execFileSync("git",["-C",demo.content_repo,"log","-1","--format=%B"],{encoding:"utf8"})).toContain("Written-by: owner");
    for (const [path, heading] of [["/changes", "Recent changes"], ["/health", "Health"]]) {
      await page.goto(demo.origin + path);
      await expect(page.getByRole("heading", {name:heading, exact:true})).toBeVisible();
    }
  });
});
