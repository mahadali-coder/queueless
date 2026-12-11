import { defineConfig, devices } from "@playwright/test";

// The browser test starts its own two servers on other ports than `make dev` (8000 and 3000).
// The gate chooses them (factory/scripts/browser_ports.py): free ones, 8010 and 3010 when those
// are free, so two gates can run on one machine. It hands them over as API_PORT and WEB_PORT.
// Run by hand, without them, the test uses 8010 and 3010. The backend start has
// --no-access-log, as in factory/scripts/dev.sh: uvicorn's log line holds the query of a request.
const backendPort = Number(process.env.API_PORT || 8010);
const frontendPort = Number(process.env.WEB_PORT || 3010);
const backendUrl = `http://127.0.0.1:${backendPort}`;
const frontendUrl = `http://127.0.0.1:${frontendPort}`;

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: true,
  reporter: "list",
  use: { baseURL: frontendUrl },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `uv run --frozen --project backend uvicorn app.main:app --app-dir backend/src --no-access-log --host 127.0.0.1 --port ${backendPort}`,
      cwd: "..",
      url: `${backendUrl}/health`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      // The address of the backend is read when the frontend is built.
      // `next dev` leaves types that name every page it saw, and the build checks them: a
      // page deleted since then would fail it. So they go first; the dev server makes them again.
      command: `rm -rf .next/dev/types && pnpm exec next build && pnpm exec next start --hostname 127.0.0.1 --port ${frontendPort}`,
      env: { API_URL: backendUrl, NEXT_TELEMETRY_DISABLED: "1" },
      url: frontendUrl,
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
});
