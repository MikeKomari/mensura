import { defineConfig } from "@playwright/test";

// The e2e test runs the real `mensura serve` on a fixture project built by e2e/fixture.py
// (no network, fake target and judge) and drives the built static UI in ui/out.
const PORT = 8799;
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  retries: 0,
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off" },
  webServer: {
    command:
      `uv run --project .. python e2e/fixture.py e2e/.fixture && cd e2e/.fixture && ` +
      `uv run --project ../../.. mensura serve --port ${PORT} --static-dir ../../out`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
