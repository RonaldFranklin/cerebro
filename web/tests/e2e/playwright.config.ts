import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

export default defineConfig({
  testDir: ".",
  // The intranet edition: the upstream specs sign in, which it does not have. Their screens are covered here.
  testMatch: "intranet/**/*.spec.ts",
  workers: 1,
  timeout: 40_000,
  outputDir: join(tmpdir(), "cerebro-web-e2e", String(process.pid)),
  reporter: "list",
  use: {
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    screenshot: "off",
    trace: "off",
    video: "off",
  },
});
