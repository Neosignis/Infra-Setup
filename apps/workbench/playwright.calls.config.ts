import { defineConfig } from '@playwright/test';
import base from './playwright.config';
import { resolve } from 'node:path';
import { readdirSync } from 'node:fs';

const port = Number(process.env.NEOSIGNIS_CALL_TEST_PORT || 5196);
const language = process.env.NEOSIGNIS_CALL_TEST_LANGUAGE === '1';
const apiLib = resolve('../../.venv/lib');
const packages = language ? readdirSync(apiLib).filter(name => name.startsWith('python')).map(name => resolve(apiLib, name, 'site-packages')) : [];
export default defineConfig({
  ...base,
  testMatch: 'calls.spec.ts',
  use: { ...base.use, baseURL: `http://127.0.0.1:${port}` },
  webServer: {
    command: `exec ../../${language ? '.venv-ml' : '.venv'}/bin/python -m uvicorn neosignis.calls:app --app-dir ../../src --host 127.0.0.1 --port ${port} --no-access-log`,
    env: { NEOSIGNIS_CALL_STATIC_DIR: 'dist-call', NEOSIGNIS_CALL_ORIGINS: `http://127.0.0.1:${port}`,
      NEOSIGNIS_CALL_LANGUAGE_ENABLED: language ? '1' : '0', PYTHONPATH: [resolve('../../src'), ...packages].join(':') },
    url: `http://127.0.0.1:${port}/healthz`,
    timeout: 90000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 10000 },
  },
});
