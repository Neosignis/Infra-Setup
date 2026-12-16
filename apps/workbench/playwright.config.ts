import { defineConfig, devices } from '@playwright/test';

const webPort = Number(process.env.NEOSIGNIS_E2E_WEB_PORT || 5175);
const apiPort = Number(process.env.NEOSIGNIS_E2E_API_PORT || 8010);
const workerPort = Number(process.env.NEOSIGNIS_E2E_WORKER_PORT || 8011);

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  timeout: 30_000,
  retries: 0,
  reporter: 'list',
  use: {
    ...devices['Desktop Chrome'],
    baseURL: `http://127.0.0.1:${webPort}`,
    acceptDownloads: true,
    permissions: ['camera'],
    launchOptions: {
      ...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } : {}),
      args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
    },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: `exec python3 ../../scripts/run_local_demo.py --web-port ${webPort} --api-port ${apiPort} --worker-port ${workerPort}`,
    url: `http://127.0.0.1:${webPort}`,
    reuseExistingServer: process.env.NEOSIGNIS_E2E_REUSE_SERVER === '1',
    timeout: 180_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 15_000 },
  },
});
