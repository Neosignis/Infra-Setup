import { test, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';

test('two separate browsers exchange video and text, reject a third seat, and rejoin', async ({ browser, baseURL }) => {
  test.setTimeout(90_000);
  const hostContext = await browser.newContext({ baseURL, permissions: ['camera', 'microphone'] });
  const guestContext = await browser.newContext({ baseURL, permissions: ['camera', 'microphone'], viewport: { width: 390, height: 844 } });
  const thirdContext = await browser.newContext({ baseURL, permissions: ['camera', 'microphone'] });
  try {
    const host = await hostContext.newPage(), guest = await guestContext.newPage();
    await host.goto('/#call');
    await host.getByRole('button', { name: 'Create a call', exact: true }).click();
    await expect(host.getByRole('status')).toHaveText('Waiting for your partner', { timeout: 20000 });
    const invite = await host.getByLabel('Invitation link').inputValue();
    expect(new URL(invite).search).toBe('');
    await guest.goto(invite);
    await guest.getByRole('button', { name: 'Join call', exact: true }).click();
    await expect(host.getByRole('status')).toHaveText('Connected', { timeout: 25000 });
    await expect(guest.getByRole('status')).toHaveText('Connected');
    for (const page of [host, guest]) {
      const play = page.getByRole('button', { name: 'Play partner audio/video' });
      if (await play.isVisible()) await play.click();
      await expect.poll(() => page.getByLabel('Partner video').evaluate((element: HTMLVideoElement) => element.videoWidth > 0 && !element.paused)).toBe(true);
    }
    await host.getByLabel('Message your partner').fill('Hello from the Mac');
    await host.getByRole('button', { name: 'Send message' }).click();
    await expect(guest.getByRole('log')).toContainText('Hello from the Mac');
    await guest.getByLabel('Message your partner').fill('Hello from the other location');
    await guest.getByRole('button', { name: 'Send message' }).click();
    await expect(host.getByRole('log')).toContainText('Hello from the other location');
    await expect(host).toHaveTitle('Neosignis · Video call');
    const screenshots = resolve('../../data/local/calls/qa');
    await mkdir(screenshots, { recursive: true });
    await host.screenshot({ path: resolve(screenshots, 'connected-desktop.png'), fullPage: true,
      mask: [host.getByLabel('Invitation link')], maskColor: '#dce4f7' });
    await guest.screenshot({ path: resolve(screenshots, 'connected-mobile.png'), fullPage: true });
    await host.getByRole('button', { name: 'Mute microphone', exact: true }).click();
    expect(await host.getByLabel('Your camera').evaluate((v: HTMLVideoElement) => (v.srcObject as MediaStream).getAudioTracks().every(t => !t.enabled))).toBe(true);
    await host.getByRole('button', { name: 'Turn camera off', exact: true }).click();
    expect(await host.getByLabel('Your camera').evaluate((v: HTMLVideoElement) => (v.srcObject as MediaStream).getVideoTracks().every(t => !t.enabled))).toBe(true);
    await host.getByRole('button', { name: 'Turn camera on', exact: true }).click();
    const third = await thirdContext.newPage(); await third.goto(invite);
    await third.getByRole('button', { name: 'Join call', exact: true }).click();
    await expect(third.getByRole('alert')).toContainText('seat is already in use');
    await guest.getByRole('button', { name: 'Leave call', exact: true }).click();
    await expect(host.getByRole('status')).toHaveText('Waiting for your partner');
    await expect.poll(() => guest.getByLabel('Your camera').evaluate((v: HTMLVideoElement) => v.srcObject === null)).toBe(true);
    await guest.getByRole('button', { name: 'Join call', exact: true }).click();
    await expect(host.getByRole('status')).toHaveText('Connected', { timeout: 20000 });
    await guest.getByLabel('Message your partner').fill('Rejoined successfully');
    await guest.getByRole('button', { name: 'Send message' }).click();
    await expect(host.getByRole('log')).toContainText('Rejoined successfully');
    expect(await guest.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await host.getByRole('button', { name: 'Leave call', exact: true }).click();
  } finally { await hostContext.close(); await guestContext.close(); await thirdContext.close(); }
});

test('proprietary letter suggestions stay private until shared', async ({ browser, baseURL }) => {
  test.skip(process.env.NEOSIGNIS_CALL_TEST_LANGUAGE !== '1', 'Requires the local proprietary letter checkpoint and ML environment');
  test.setTimeout(90_000);
  const hostContext = await browser.newContext({ baseURL, permissions: ['camera', 'microphone'] });
  const guestContext = await browser.newContext({ baseURL, permissions: ['camera', 'microphone'], viewport: { width: 390, height: 844 } });
  try {
    const host = await hostContext.newPage(), guest = await guestContext.newPage();
    await host.goto('/#call'); await host.getByRole('button', { name: 'Create a call', exact: true }).click();
    const invite = await host.getByLabel('Invitation link').inputValue();
    await guest.goto(invite); await guest.getByRole('button', { name: 'Join call', exact: true }).click();
    await expect(host.getByRole('status')).toHaveText('Connected', { timeout: 25000 });
    await expect(guest.getByRole('status')).toHaveText('Connected');
    const record = host.getByRole('button', { name: 'Record a letter', exact: true });
    await expect(record).toBeDisabled();
    await expect(host.getByRole('button', { name: 'Send as ASL', exact: true })).toBeDisabled();

    // A deterministic output checks private review and transport.
    await host.route('**/recognize-preview', route => route.fulfill({ json: {
      disposition: 'needs_review', reason: 'unverified_model', candidate_text: 'A', translated_text: null,
      confidence: null, quality_validated: false, segments: [], elapsed_s: .01, demo_preview: true,
      validation_correct: 8, validation_examples: 25,
    } }));
    await host.getByRole('checkbox', { name: /I understand this is unverified/ }).check();
    await record.click();
    await host.waitForTimeout(500);
    await host.getByRole('button', { name: /Finish sign/ }).click();
    await expect(host.getByText('Unverified suggestion: A', { exact: true })).toBeVisible();
    await expect(guest.getByRole('log')).not.toContainText('Unverified sign suggestion');
    await host.getByRole('button', { name: 'Share unverified suggestion', exact: true }).click();
    await expect(guest.getByRole('log')).toContainText('Unverified sign suggestion');
    expect(await host.getByLabel('Your camera').evaluate((v: HTMLVideoElement) => (v.srcObject as MediaStream).getVideoTracks().every(t => t.readyState === 'live'))).toBe(true);
    const screenshots = resolve('../../data/local/calls/qa'); await mkdir(screenshots, { recursive: true });
    await host.screenshot({ path: resolve(screenshots, 'language-desktop.png'), fullPage: true, mask: [host.getByLabel('Invitation link')], maskColor: '#dce4f7' });
    await guest.screenshot({ path: resolve(screenshots, 'language-mobile.png'), fullPage: true });
    expect(await guest.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await host.getByRole('button', { name: 'Leave call', exact: true }).click();
    await expect(host.getByRole('region', { name: 'Sign to text' })).toHaveCount(0);
  } finally { await hostContext.close(); await guestContext.close(); }
});
