import { test as base } from "@playwright/test";
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { once } from "node:events";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

interface Demo {
  origin: string;
  mcp_url: string;
  certificate_public_key_pin: string;
  content_repo: string;
  token: string;
}

/** The intranet edition on disposable content. `scheme` is how the browser reaches it. */
export const test = base.extend<{ demo: Demo; scheme: "http" | "https" }>({
  scheme: ["https", { option: true }],
  demo: async ({ scheme }, use) => {
    const backend = fileURLToPath(new URL("../../../../backend/", import.meta.url));
    const token = randomBytes(32).toString("hex");
    const child = spawn(join(backend, ".venv/bin/python"), [
      "-m", "devtools.intranet_demo", "--dist", "../web/dist", "--scheme", scheme,
    ], { cwd: backend, stdio: ["pipe", "pipe", "inherit"] });
    const lines = createInterface({ input: child.stdout });
    const exited = once(child, "close");
    const firstLine = once(lines, "line");
    const timer = setTimeout(() => child.kill("SIGTERM"), 25_000);
    try {
      child.stdin.write(token + "\n");
      const [value] = await Promise.race([firstLine, exited]);
      clearTimeout(timer);
      if (typeof value !== "string") throw new Error("The synthetic service did not start");
      await use({ ...JSON.parse(value) as Omit<Demo, "token">, token });
    } finally {
      clearTimeout(timer);
      lines.close();
      child.stdin.end();
      const terminate = setTimeout(() => child.kill("SIGTERM"), 3_000);
      try {
        await exited;
      } finally {
        clearTimeout(terminate);
      }
    }
  },
  context: async ({ playwright, demo, viewport, deviceScaleFactor }, use) => {
    const browser = await playwright.chromium.launch({
      args: [`--ignore-certificate-errors-spki-list=${demo.certificate_public_key_pin}`],
    });
    try {
      const context = await browser.newContext({viewport, deviceScaleFactor});
      await use(context);
    } finally {
      await browser.close();
    }
  },
});
