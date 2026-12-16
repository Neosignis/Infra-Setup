import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  await page.route('**/research/status', route => route.fulfill({ json: {
    available: true, busy: false, mode: 'experimental_buffered_video', model_family: 'popsign_rgb_pilot_v1', quality_validated: false, confidence_calibrated: false,
  } }));
});

for (const theme of ['dark', 'light'] as const) {
  test(`${theme} appearance works on desktop and mobile in both workspaces`, async ({ page }, testInfo) => {
    await page.addInitScript(value => localStorage.setItem('neosignis.theme', value), theme);
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await expect(page.getByRole('button', { name: `Switch to ${theme === 'dark' ? 'light' : 'dark'} mode` })).toBeVisible();
    // Main text, supporting text and the primary action must remain readable.
    const contrast = await page.evaluate(() => {
      const css = getComputedStyle(document.documentElement);
      const luminance = (name: string) => {
        const hex = css.getPropertyValue(name).trim().slice(1);
        const values = [0, 2, 4].map(index => parseInt(hex.slice(index, index + 2), 16) / 255)
          .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4);
        return values[0] * .2126 + values[1] * .7152 + values[2] * .0722;
      };
      return [['--text', '--surface'], ['--muted', '--surface'], ['--button-ink', '--button']].map(([a, b]) => {
        const [x, y] = [luminance(a), luminance(b)]; return (Math.max(x, y) + .05) / (Math.min(x, y) + .05);
      });
    });
    expect(contrast.every(value => value >= 4.5)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`${theme}-interpreter-desktop.png`), fullPage: true });
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: testInfo.outputPath(`${theme}-interpreter-mobile.png`), fullPage: true });
    await page.getByRole('button', { name: 'Contributor Studio', exact: true }).click();
    await expect(page.getByLabel('Signer code', { exact: true })).toBeVisible();
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: testInfo.outputPath(`${theme}-studio-mobile.png`), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: testInfo.outputPath(`${theme}-studio-desktop.png`), fullPage: true });
  });
}

test('changing appearance preserves the camera, recording and studio form data', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/');
  await page.getByRole('button', { name: 'Enable camera', exact: true }).click();
  await page.getByRole('button', { name: 'Record a message', exact: true }).click();
  await page.getByRole('button', { name: 'Switch to light mode' }).click();
  await expect(page.getByRole('button', { name: 'Finish message' })).toBeVisible();
  expect(await page.getByLabel('Interpreter camera preview').evaluate(element => {
    const stream = (element as HTMLVideoElement).srcObject as MediaStream;
    return stream.getVideoTracks().every(track => track.readyState === 'live');
  })).toBe(true);
  await expect.poll(async () => parseFloat(await page.locator('.recording-clock:visible').innerText())).toBeGreaterThanOrEqual(1);
  await page.getByRole('button', { name: 'Finish message' }).click();
  await expect(page.getByLabel('Message recording')).toBeVisible();
  await page.getByRole('button', { name: 'Contributor Studio', exact: true }).click();
  await page.getByLabel('Signer code', { exact: true }).fill('appearance-test');
  await page.getByRole('button', { name: 'Switch to dark mode' }).click();
  await expect(page.getByLabel('Signer code', { exact: true })).toHaveValue('appearance-test');
  await page.getByRole('button', { name: 'Interpreter', exact: true }).click();
  await expect(page.getByLabel('Message recording')).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  // Do not overwrite a later choice when the page reloads.
  await page.getByRole('button', { name: 'Switch to light mode' }).click();
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});
