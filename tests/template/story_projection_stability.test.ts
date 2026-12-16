// EX-026: a story-step change produces one stable callout projection, not a burst of leader-line DOM mutations.
import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = resolve(import.meta.dirname, '../..');
const require = createRequire(join(root, 'frontend/package.json'));
const { chromium } = require('playwright');
const { servePages } = await import(pathToFileURL(join(root, 'frontend/node_modules/@fasl-work/caos-app-shell/gate/serve.mjs')).href);

test('adversarial: story callout leaders settle after a step change', async () => {
  const server = await servePages(join(root, 'frontend/dist'), '/', 0);
  const browser = await chromium.launch({ headless: true, args: ['--no-proxy-server'] });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.addInitScript(() => {
      localStorage.setItem('caos.lang', 'en');
      localStorage.setItem('caos.theme', 'light');
    });
    await page.goto(`${server.url.replace(/\/$/, '')}/story/context?case=EX02_epidemic`, { waitUntil: 'domcontentloaded' });
    await page.locator('.template-story-stage[data-story-annotations="ready"]').waitFor();
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(document.getAnimations().filter(a => a.playState === 'running' && a.effect?.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => undefined)));
      for (let frame = 0; frame < 6; frame++) await new Promise(requestAnimationFrame);
    });
    await page.evaluate(() => {
      window.__storyLeaderMutations = 0;
      new MutationObserver(records => {
        window.__storyLeaderMutations += records.filter(record => record.target.matches?.('[data-caos-callout-leader]')
          && ['x1', 'y1', 'x2', 'y2'].includes(record.attributeName ?? '')).length;
      }).observe(document, { subtree: true, attributes: true });
    });
    await page.locator('a[data-story-link="phase"]').click();
    await page.locator('a[data-story-link="phase"][aria-current="step"]').waitFor();
    await page.waitForTimeout(3000);
    const result = await page.evaluate(() => ({
      mutations: window.__storyLeaderMutations,
      calls: document.querySelectorAll('[data-story] [data-caos-callout]').length,
      stageAnimation: getComputedStyle(document.querySelector('[data-story] [data-stage]')).animationName,
    }));
    const { mutations } = result;
    assert.ok(mutations <= 15, `one step change caused ${mutations} leader-coordinate mutations in 3 seconds`);
    assert.equal(result.calls, 3, 'the step keeps its three visible callouts');
    assert.notEqual(result.stageAnimation, 'none', 'the story keeps its visible eased stage transition');
    assert.equal(await page.locator('.template-story-stage[data-story-annotations="ready"]').count(), 1, 'callout annotation stays available after settling');
  } finally {
    await browser.close();
    await server.close();
  }
});

test('adversarial: mobile story annotations settle across descendant motion and locale change', async () => {
  const server = await servePages(join(root, 'frontend/dist'), '/', 0);
  const browser = await chromium.launch({ headless: true, args: ['--no-proxy-server'] });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.addInitScript(() => {
      localStorage.setItem('caos.lang', 'en');
      localStorage.setItem('caos.theme', 'dark');
    });
    await page.goto(`${server.url.replace(/\/$/, '')}/story/phase?case=EX02_epidemic`, { waitUntil: 'domcontentloaded' });
    const ready = page.locator('.template-story-stage[data-story-annotations="ready"]');
    await ready.waitFor({ timeout: 15000 });
    assert.equal(await page.locator('[data-story] [data-caos-callout]').count(), 3);
    await page.evaluate(() => localStorage.setItem('caos.lang', 'es'));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await ready.waitFor({ timeout: 15000 });
    await page.locator('a[data-story-link="method"]').click();
    await page.locator('a[data-story-link="method"][aria-current="step"]').waitFor();
    await ready.waitFor({ timeout: 15000 });
    assert.equal(await page.locator('[data-story] [data-caos-callout]').count(), 3);
  } finally {
    await browser.close();
    await server.close();
  }
});

test('adversarial: a cold mobile decision step waits for all three late-rendered bar subjects', async () => {
  const server = await servePages(join(root, 'frontend/dist'), '/', 0);
  const browser = await chromium.launch({ headless: true, args: ['--no-proxy-server'] });
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.addInitScript(() => {
      localStorage.setItem('caos.lang', 'en');
      localStorage.setItem('caos.theme', 'light');
      window.__storyUnavailableFrames = 0;
      new MutationObserver(() => {
        if (document.querySelector('.template-story-stage[data-story-annotations="unavailable"]')) window.__storyUnavailableFrames += 1;
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-story-annotations'] });
    });
    await page.goto(`${server.url.replace(/\/$/, '')}/story/decision?case=EX02_epidemic`, { waitUntil: 'domcontentloaded' });
    await page.locator('.template-story-stage[data-story-annotations="ready"]').waitFor({ timeout: 15000 });
    const result = await page.evaluate(() => ({
      unavailableFrames: window.__storyUnavailableFrames,
      callouts: document.querySelectorAll('[data-story] [data-caos-callout]').length,
      metricControls: document.querySelectorAll('[data-stage-panel] .template-story-metric').length,
      metricsInsideStage: document.querySelectorAll('[data-stage] .template-story-metric').length,
      subjects: ['v0', 'v30', 'v60'].map(id => document.querySelectorAll(`[data-bar="${id}"] > rect:not([data-bar-hit]), [data-bar="${id}"] > circle`).length),
    }));
    assert.equal(result.unavailableFrames, 0, 'the first chart layout never presents an unavailable state for declared subjects');
    assert.equal(result.callouts, 3, 'the comparison step retains all three scenario annotations');
    assert.equal(result.metricControls, 1, 'the metric selector remains available in the evidence panel');
    assert.equal(result.metricsInsideStage, 0, 'leader lines cannot cross the metric selector');
    assert.deepEqual(result.subjects, [1, 1, 1], 'each callout maps to exactly one rendered bar subject');
  } finally {
    await browser.close();
    await server.close();
  }
});
