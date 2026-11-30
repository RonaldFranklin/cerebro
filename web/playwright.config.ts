import { defineConfig } from "@playwright/test";

/**
 * Upstream tests of behaviour the intranet edition removed (ADR I-0001). Their files stay unedited, so that merging
 * `main` does not conflict; what still applies from them is covered by `intranet.spec.ts`.
 */
const removed = [
  // Lower-ceiling sessions: the edition has one ceiling, `restricted`.
  "lower-ceiling sessions cannot navigate to or request history",
  "a lower-ceiling session never asks for history",
  "the public listener never requests the health report",
  "lower-ceiling navigation omits private destinations and empty overview shows useful states",
  "a lower-ceiling session never opens the stream",
  "a lower-ceiling session is told why a view is refused",
  // Sign-in, sign-out and the sign-out button.
  "login provides a labelled password field and keyboard submission",
  "search state outlives query garbage collection and clears on sign-out",
  "the top bar shows the session ceiling and signs out",
  "the icon rail names every destination and shows a tooltip on focus",
  "narrow screens keep the focus order of the top bar",
  "Escape dismisses every shown rail tooltip when hover and focus overlap",
  // Asserts the CSRF header.
  "saving waits for the checks and stays blocked while one fails, broken links included",
  // Private and public entrances.
  "health shows the server's check time, the content revision and each entrance",
  // The agent token table, replaced by activity per client.
  "active tokens are listed with their use, revoked ones stay collapsed",
  "an expired group appears only when there is one, and unknown use is said plainly",
  "an instance without tokens says so",
];

export default defineConfig({
  testDir: "./tests/components",
  testIgnore: "**/session.spec.ts",
  grepInvert: new RegExp(removed.map(title => title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$").join("|")),
  use: { baseURL: "http://127.0.0.1:4179", trace: "off", screenshot: "off", video: "off" },
  webServer: {
    command: "pnpm exec vite --config tests/components/vite.config.ts",
    url: "http://127.0.0.1:4179",
    reuseExistingServer: false,
  },
});
