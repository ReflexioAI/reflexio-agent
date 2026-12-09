import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests/web/e2e",
  webServer: {
    command: "uv run --locked python tests/web/serve_demo.py",
    wait: { stdout: /Open on this computer: (?<AGENT_TEST_URL>http:\/\/127\.0\.0\.1:\d+\/#[-\w]+)/ },
    gracefulShutdown: { signal: "SIGTERM", timeout: 5000 },
  },
});
