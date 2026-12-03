import { defineConfig } from "@playwright/test";

const E2E_BACKEND_PORT = process.env.E2E_BACKEND_PORT ?? "18000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:5173",
    headless: true,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "..\\.venv\\Scripts\\python.exe ..\\scripts\\run_e2e_backend.py",
      env: { E2E_BACKEND_PORT },
      url: `http://127.0.0.1:${E2E_BACKEND_PORT}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173",
      env: { VITE_API_PROXY_TARGET: `http://127.0.0.1:${E2E_BACKEND_PORT}` },
      url: "http://127.0.0.1:5173",
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
