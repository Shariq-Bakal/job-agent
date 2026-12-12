import { defineConfig, devices } from "@playwright/test";

// Browser tests against a TEST backend (backend/tests/e2e_server.py: temp database with sample
// jobs, DRY_RUN on, no keys, no internet) and a second Next.js dev server on its own port.
// The live app (ports 8010 and 3000) is never touched. Uses the installed Google Chrome.
const BACKEND_PORT = 8020;
const FRONTEND_PORT = 3020;

export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 30_000,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${FRONTEND_PORT}`,
    channel: "chrome",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "laptop", use: { viewport: { width: 1366, height: 768 } } },
    { name: "phone", use: { ...devices["Pixel 7"], channel: "chrome" } },
  ],
  webServer: [
    {
      command: `cd ../backend && E2E_BACKEND_PORT=${BACKEND_PORT} E2E_FRONTEND_PORT=${FRONTEND_PORT} .venv/bin/python -m tests.e2e_server`,
      url: `http://127.0.0.1:${BACKEND_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `NEXT_DIST_DIR=.next-e2e NEXT_PUBLIC_API_URL=http://localhost:${BACKEND_PORT} npx next dev --port ${FRONTEND_PORT}`,
      url: `http://localhost:${FRONTEND_PORT}`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
