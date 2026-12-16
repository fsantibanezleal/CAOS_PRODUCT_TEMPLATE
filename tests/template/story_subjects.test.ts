// EX-022: independent rendered-subject and numerical oracle; no production anchor metadata is consumed.
import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const require = createRequire(join(root, 'frontend/package.json'));
const { chromium } = require('playwright');
const { servePages } = require('@fasl-work/caos-app-shell/serve');
const output = resolve(process.argv[2]);
const baseline = process.argv.includes('--baseline');
const critical = process.argv.includes('--critical');
const choice = name => process.argv.find(value => value.startsWith(`--${name}=`))?.slice(name.length + 3);
const widths = choice('width') ? [Number(choice('width'))] : baseline || critical ? [390] : [390, 768, 1280];
const languages = choice('lang') ? [choice('lang')] : baseline ? ['en'] : critical ? ['en'] : ['en', 'es'];
const themes = choice('theme') ? [choice('theme')] : baseline ? ['light'] : ['light', 'dark'];
const cases = choice('case') ? [choice('case')] : baseline ? ['EX02_epidemic'] : critical ? ['EX02_epidemic', 'EX01_subcritical', 'CTRL_degenerate'] : ['EX02_epidemic', 'EX01_subcritical', 'CTRL_degenerate', 'EX03_fast_burn', 'EX04_slow_spread'];
await mkdir(output, { recursive: true });

// Independently evaluate the documented quarter-day recurrence, not the production simulator.
function reference(p, coverage = 0) {
  const immune = (p.N - p.I0) * coverage;
  let S = p.N - p.I0 - immune, I = p.I0, R = immune;
  const rows = [{ S, I, R, day: 0 }];
  for (let k = 1; k <= Math.round(p.days / .25); k++) {
    const infected = (p.beta / p.N) * S * I * .25, recovered = p.gamma * I * .25;
    S = Math.max(0, S - infected); I = Math.max(0, I + infected - recovered); R += recovered;
    rows.push({ S, I, R, day: k * .25 });
  }
  const peak = rows.reduce((best, row, i) => row.I > rows[best].I ? i : best, 0);
  return { rows, peak, attack: (R - immune) / p.N };
}
function expected(step, p, run, index, metric, lang) {
  const people = lang === 'es' ? 'personas' : 'people';
  const row = run.rows[index], peak = run.rows[run.peak];
  if (step === 'context') return [
    { id: 'r0', kind: 'r0', value: p.beta / p.gamma, decimals: 2, unit: lang === 'es' ? 'razón' : 'ratio' },
    { id: 'population', kind: 'population', value: p.N, decimals: 0, unit: people },
    { id: 'horizon', kind: 'day', value: row.day, decimals: 2, unit: lang === 'es' ? 'días' : 'days' },
  ];
  if (step === 'phase') return [
    { id: 'susceptible', kind: 'peak', value: peak.S, decimals: 0, unit: people },
    { id: 'infected', kind: 'peak', value: peak.I, decimals: 0, unit: people },
    { id: 'threshold', kind: 'threshold', value: p.gamma / p.beta * 100, decimals: 1, unit: '% S/N' },
  ];
  if (step === 'decision') return [0, .3, .6].map((coverage, i) => {
    const scenario = reference(p, coverage);
    return { id: ['v0', 'v30', 'v60'][i], kind: ['v0', 'v30', 'v60'][i],
      value: metric === 'attack' ? scenario.attack * 100 : scenario.rows[scenario.peak].I,
      decimals: metric === 'attack' ? 1 : 0, unit: metric === 'attack' ? '%' : people };
  });
  const next = run.rows[Math.min(index + 1, run.rows.length - 1)];
  return [
    { id: 'step', kind: 'step', value: index, decimals: 0, unit: lang === 'es' ? 'pasos de Euler' : 'Euler updates' },
    { id: 'infections', kind: 'infections', value: index === run.rows.length - 1 ? 0 : p.beta * row.S * row.I / p.N * .25, decimals: 2, unit: people },
    { id: 'balance', kind: 'balance', value: next.S + next.I + next.R - p.N, decimals: 6, unit: people },
  ];
}
async function settle(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all(document.getAnimations().filter(a => a.playState === 'running' && a.effect?.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {})));
    for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
  });
}
async function measure(page, specs, context) {
  const records = await page.evaluate(({ specs, lang }) => {
    const allText = selector => [...document.querySelectorAll(selector)];
    // These mappings are authored from visible semantics/marks, independently of data-story-subject.
    const subject = kind => {
      if (kind === 'r0') return allText('[data-system-diagram] text').filter(t => /^R₀ =/.test(t.textContent));
      if (kind === 'population') return allText('[data-system-diagram] text').filter(t => /^N =/.test(t.textContent));
      if (kind === 'day') return allText('[data-system-diagram] circle[data-linked-cursor-marker]');
      if (kind === 'peak') return allText('[data-phase-plane] circle[fill="var(--color-warn)"]');
      if (kind === 'threshold') return allText('[data-phase-plane] text').filter(t => t.textContent.includes('γ/β ='));
      if (kind === 'step') return allText('svg[data-euler-step] circle[data-linked-cursor-marker]');
      if (kind === 'infections') return allText('svg[data-euler-step] text').filter(t => /^S → I/.test(t.textContent));
      if (kind === 'balance') return allText('svg[data-euler-step] text').filter(t => /^(ΔN|population balance residual|residuo de balance poblacional)/.test(t.textContent));
      return allText(`[data-bar="${kind}"] > rect:not([data-bar-hit]), [data-bar="${kind}"] > circle`);
    };
    const visible = element => {
      const r = element.getBoundingClientRect();
      if (!r.width || !r.height) return false;
      for (let n = element; n; n = n.parentElement) {
        const css = getComputedStyle(n), box = n.getBoundingClientRect();
        if (css.display === 'none' || css.visibility === 'hidden' || Number(css.opacity) === 0) return false;
        if (/(hidden|clip|auto|scroll)/.test(css.overflowX) && (r.left < box.left - 1 || r.right > box.right + 1)) return false;
        if (/(hidden|clip|auto|scroll)/.test(css.overflowY) && (r.top < box.top - 1 || r.bottom > box.bottom + 1)) return false;
      }
      return true;
    };
    return specs.map(spec => {
      const nodes = subject(spec.kind), cards = allText(`[data-caos-callout="${spec.id}"]`), lines = allText(`[data-caos-callout-leader="${spec.id}"]`);
      if (nodes.length !== 1 || cards.length !== 1 || lines.length !== 1) return { id: spec.id, error: 'missing or duplicate card/visible subject/leader', subjects: nodes.length, cards: cards.length, leaders: lines.length };
      const target = nodes[0], card = cards[0], line = lines[0], strong = card.querySelector('strong');
      const box = target.getBoundingClientRect(), point = new DOMPoint(line.x1.baseVal.value, line.y1.baseVal.value).matrixTransform(line.getScreenCTM());
      const value = [...strong.childNodes].filter(n => n.nodeType === Node.TEXT_NODE).map(n => n.textContent).join('').trim();
      const unit = strong.querySelector('small')?.textContent.trim();
      const formatted = new Intl.NumberFormat(lang === 'es' ? 'es-CL' : 'en-US', { minimumFractionDigits: spec.decimals, maximumFractionDigits: spec.decimals }).format(spec.value);
      return { id: spec.id, value, expectedValue: formatted, unit, expectedUnit: spec.unit,
        subjectText: target.textContent, subjectVisible: visible(target), cardVisible: visible(strong),
        source: card.querySelector('.caos-callout-source')?.textContent.trim(),
        endpoint: { x: point.x, y: point.y }, subject: { x: box.left + box.width / 2, y: box.top + box.height / 2 },
        distance: Math.hypot(point.x - box.left - box.width / 2, point.y - box.top - box.height / 2) };
    });
  }, { specs, lang: context.lang });
  const problems = records.filter(r => r.error || !r.subjectVisible || !r.cardVisible || !r.source || r.distance > 2 || r.value !== r.expectedValue || r.unit !== r.expectedUnit);
  const layout = await page.evaluate(() => {
    const cards = [...document.querySelectorAll('[data-caos-callout]')].map(node => ({ id: node.getAttribute('data-caos-callout'), ...node.getBoundingClientRect().toJSON() }));
    const drawing = document.querySelector('.template-story-card')?.getBoundingClientRect().toJSON();
    return { status: document.querySelector('[data-story-annotations]')?.getAttribute('data-story-annotations'), cards, drawing,
      overlaps: cards.flatMap((a, i) => cards.slice(i + 1).filter(b => Math.min(a.right, b.right) - Math.max(a.left, b.left) > .5 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > .5).map(b => [a.id, b.id])),
      drawingClear: Boolean(drawing) && cards.every(card => card.bottom <= drawing.top + .5) };
  });
  if (layout.status !== 'ready' || layout.overlaps.length || !layout.drawingClear) problems.push({ error: 'callout readiness/card-card/drawing-header clearance', layout });
  const evidence = await page.locator('.template-story-evidence').innerText();
  const semantic = { regime: context.regime, evidence };
  if (context.step === 'phase') {
    const phrase = context.lang === 'es'
      ? { unseeded: /I permanece en cero/, declining: /máximo es la (primera muestra|muestra inicial)/, growing: /horizonte mostrado termina/, turning: /máximo interior/ }[context.regime]
      : { unseeded: /I remains zero/, declining: /maximum is the (first|initial) sample/, growing: /displayed horizon ends/, turning: /interior maximum/ }[context.regime];
    semantic.regimeCorrect = phrase.test(evidence) && !/trajectory turns when|trayectoria gira cuando/i.test(evidence);
    if (!semantic.regimeCorrect) problems.push({ error: 'phase prose contradicts the independently evaluated finite-trajectory regime', semantic });
  }
  if (context.step === 'method') {
    const terminal = specs.find(spec => spec.id === 'step').value === context.lastIndex;
    const source = records.find(record => record.id === 'step')?.source ?? '';
    const phrase = terminal ? (context.lang === 'es' ? /sin paso siguiente/ : /no following update/)
      : (context.lang === 'es' ? /Δt = 0,25 días/ : /Δt = 0\.25 day/);
    semantic.sourceCorrect = phrase.test(source);
    if (!semantic.sourceCorrect) problems.push({ error: 'selected update source contradicts actual dt or terminal no-update state', source, terminal });
  }
  if (await page.locator('[data-caos-callout]').count() !== 3) problems.push({ error: 'each admitted step requires exactly three cards' });
  return { context, records, semantic, layout, problems };
}
async function stablePositive(page, specs, context) {
  const initial = await measure(page, specs, context);
  assert.deepEqual(initial.problems, [], `Positive scene must be semantically valid before settling: ${JSON.stringify(initial.problems)}`);
  const started = Date.now(); let consecutive = 0, previous = null, last;
  while (Date.now() - started < 5000) {
    const frame = await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => {
      const cards = [...document.querySelectorAll('[data-caos-callout]')].map(node => {
        const rect = node.getBoundingClientRect();
        const style = getComputedStyle(node);
        return { id: node.getAttribute('data-caos-callout'), left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
          width: rect.width, height: rect.height, visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none' };
      });
      const drawing = document.querySelector('.template-story-card')?.getBoundingClientRect();
      const overlaps = cards.flatMap((card, i) => cards.slice(i + 1).filter(other =>
        Math.min(card.right, other.right) - Math.max(card.left, other.left) > .5 &&
        Math.min(card.bottom, other.bottom) - Math.max(card.top, other.top) > .5).map(other => [card.id, other.id]));
      return resolve({ status: document.querySelector('[data-story-annotations]')?.getAttribute('data-story-annotations'), cards,
        drawing: drawing ? { top: drawing.top, bottom: drawing.bottom, left: drawing.left, right: drawing.right } : null, overlaps });
    })));
    const geometry = frame.cards.flatMap(card => [card.left, card.top, card.width, card.height]);
    const unchanged = previous && geometry.length === previous.length && geometry.every((value, i) => Math.abs(value - previous[i]) <= .1);
    const frameValid = frame.status === 'ready' && frame.cards.length === 3 && frame.cards.every(card => card.visible) &&
      frame.drawing && !frame.overlaps.length && frame.cards.every(card => card.bottom <= frame.drawing.top + .5);
    consecutive = frameValid && unchanged ? consecutive + 1 : 0;
    previous = geometry;
    last = frame;
    if (consecutive >= 30) {
      const settled = await measure(page, specs, context);
      assert.deepEqual(settled.problems, [], `Positive scene must remain semantically valid after settling: ${JSON.stringify(settled.problems)}`);
      return { ...settled, stability: { consecutive_frames: consecutive, elapsed_ms: Date.now() - started, bound_ms: 5000, geometry_tolerance_css_px: .1, sampled_status: frame.status } };
    }
  }
  throw new Error(`Positive scene did not remain ready/clear/stable within5seconds: ${JSON.stringify(last)}`);
}

test('adversarial: story callouts identify visible subjects and live quantities', async () => {
const results = [], controls = [], captures = [];
const server = await servePages(join(root, 'frontend/dist'), '/', 0);
let browser, browserContext;
try {
  browser = await chromium.launch({ headless: true, args: ['--no-proxy-server'] });
  // Reuse one isolated browser context for this sequential matrix. browser.newPage() creates an implicit context each
  // time; repeated context teardown stalled local document navigation on the shared Windows runner before any response.
  browserContext = await browser.newContext();
  for (const width of widths) for (const lang of languages) for (const theme of themes) for (const caseId of cases) {
    const p = JSON.parse(await readFile(join(root, `data/derived/manifests/${caseId}.json`), 'utf8')).params, run = reference(p);
    console.log('Story subject profile', JSON.stringify({ width, lang, theme, caseId }));
    const page = await browserContext.newPage();
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 });
    const pending = new Set(), networkErrors = [];
    page.on('request', request => pending.add(request.url()));
    page.on('requestfinished', request => pending.delete(request.url()));
    page.on('requestfailed', request => { pending.delete(request.url()); networkErrors.push({ url: request.url(), failure: request.failure() }); });
    page.on('pageerror', error => networkErrors.push({ pageError: error.message }));
    await page.addInitScript(({ lang, theme }) => { localStorage.setItem('caos.lang', lang); localStorage.setItem('caos.theme', theme); }, { lang, theme });
    for (const step of ['context', 'phase', 'decision', 'method']) {
      try {
        await page.goto(`${server.url.replace(/\/$/, '')}/story/${step}?case=${caseId}`, { waitUntil: 'domcontentloaded' });
      } catch (error) {
        await writeFile(join(output, 'navigation-failure.json'), JSON.stringify({ width, lang, theme, caseId, step, error: error.message, currentUrl: page.url(), pending: [...pending], networkErrors, completedStates: results.length }, null, 2));
        throw error;
      }
      await page.locator('[data-caos-callout]').first().waitFor(); await settle(page);
      let index = step === 'method' ? 0 : run.peak, metric = 'attack';
      const context = { width, lang, theme, caseId, step, state: 'entry', lastIndex: run.rows.length - 1, regime: !(run.rows[run.peak].I > 0) ? 'unseeded' : run.peak === 0 ? 'declining' : run.peak === run.rows.length - 1 ? 'growing' : 'turning' };
      const specs = () => expected(step, p, run, index, metric, lang);
      const initialSpecs = specs();
      results.push(await stablePositive(page, initialSpecs, context));
      const plantHere = !baseline && width === 390 && lang === 'en' && theme === 'light' && caseId === 'EX02_epidemic';
      if (plantHere && step === 'context') {
        const old = await page.locator('[data-caos-callout-leader="r0"]').evaluate(line => {
          const previous = [line.getAttribute('x1'), line.getAttribute('y1')];
          const box = line.ownerSVGElement.viewBox.baseVal;
          line.setAttribute('x1', String(box.width * .1)); line.setAttribute('y1', String(box.height * .8));
          return previous;
        });
        const misplaced = await measure(page, initialSpecs, context);
        assert.ok(misplaced.problems.some(p => p.id === 'r0' && p.distance > 2), 'legal in-range wrong anchor must fail the actual endpoint oracle');
        controls.push({ name: 'legal-wrong-anchor', measurement: misplaced });
        await page.locator('[data-caos-callout-leader="r0"]').evaluate((line, previous) => { line.setAttribute('x1', previous[0]); line.setAttribute('y1', previous[1]); }, old);
        await page.evaluate(() => {
          const r0 = document.querySelector('[data-system-diagram] [data-story-subject="r0"]');
          const other = [...document.querySelectorAll('[data-system-diagram] text')].find(t => !t.hasAttribute('data-story-subject'));
          r0.setAttribute('data-test-original-subject', 'r0'); r0.removeAttribute('data-story-subject'); other.setAttribute('data-story-subject', 'r0'); other.setAttribute('data-test-planted-subject', '');
        });
        await settle(page);
        const wrong = await measure(page, initialSpecs, context);
        assert.ok(wrong.problems.some(p => p.id === 'r0'), 'legal visible wrong subject must fail the independently authored mapping');
        controls.push({ name: 'visible-wrong-subject', measurement: wrong });
        await page.evaluate(() => {
          document.querySelector('[data-test-planted-subject]').removeAttribute('data-story-subject');
          document.querySelector('[data-test-original-subject]').setAttribute('data-story-subject', 'r0');
        }); await settle(page);
        const reserved = await page.locator('.template-story-drawing').evaluate(node => Number.parseFloat(getComputedStyle(node).paddingTop));
        for (const fault of ['missing', 'hidden', 'duplicate']) {
          await page.evaluate(fault => {
            const subject = document.querySelector('[data-system-diagram] [data-story-subject="r0"]');
            if (fault === 'missing') subject.removeAttribute('data-story-subject');
            if (fault === 'hidden') subject.style.visibility = 'hidden';
            if (fault === 'duplicate') { const clone = subject.cloneNode(true); clone.setAttribute('data-test-duplicate', ''); subject.parentElement.append(clone); }
          }, fault); await settle(page);
          const refusal = await measure(page, initialSpecs, context);
          assert.ok(refusal.problems.length > 0, `${fault} subjects must fail, including when no cards render`);
          await page.locator('[data-story-annotations="unavailable"]').waitFor({ timeout: 5000 });
          assert.equal(await page.locator('[data-story-annotations]').getAttribute('data-story-annotations'), 'unavailable');
          assert.ok(await page.locator('.template-story-drawing').evaluate((node, reserved) => Number.parseFloat(getComputedStyle(node).paddingTop) >= reserved - .5, reserved), 'a refused transient subject must retain the last valid header reservation');
          controls.push({ name: `${fault}-subject-refusal`, measurement: refusal });
          await page.evaluate(fault => {
            const original = document.querySelector('[data-test-original-subject]');
            original.setAttribute('data-story-subject', 'r0'); original.style.removeProperty('visibility');
            if (fault === 'duplicate') document.querySelector('[data-test-duplicate]').remove();
          }, fault); await settle(page);
        }
        results.push(await stablePositive(page, initialSpecs, { ...context, state: 'restored-after-controls' }));
      }
      if (!baseline) {
        if (step === 'context' || step === 'method') {
          const slider = page.locator('input[type="range"]');
          await slider.press('Home'); await slider.press('ArrowRight'); index = 1; await settle(page);
          results.push(await stablePositive(page, specs(), { ...context, state: 'cursor1' }));
          await slider.press('End'); index = run.rows.length - 1; await settle(page);
          results.push(await stablePositive(page, specs(), { ...context, state: 'terminal' }));
        } else if (step === 'decision') {
          await page.getByRole('button', { name: lang === 'es' ? 'Pico de contagios' : 'Peak infections', exact: true }).click(); metric = 'peak'; await settle(page);
          results.push(await stablePositive(page, specs(), { ...context, state: 'peak-metric' }));
        }
        if (width === 390 && lang === 'es' && theme === 'dark' && caseId === 'EX02_epidemic') {
          await page.addStyleTag({ content: ':root, :root[data-theme] { --font-sans: Verdana, "DejaVu Sans", sans-serif !important; }' }); await settle(page);
          results.push(await stablePositive(page, specs(), { ...context, state: 'wider-font' }));
        }
      }
      if (!baseline && width === 390 && lang === 'en' && theme === 'light' && caseId === 'EX01_subcritical' && step === 'phase') {
        const paragraph = page.locator('.template-story-evidence p').first();
        const previous = await paragraph.innerText();
        await paragraph.evaluate(node => { node.textContent = 'The trajectory turns when susceptible fraction crosses the threshold.'; });
        const falseTurn = await measure(page, specs(), context);
        assert.ok(falseTurn.problems.some(problem => problem.error?.includes('phase prose')), 'false observed crossing in a declining trajectory must fail');
        controls.push({ name: 'false-regime-prose', measurement: falseTurn });
        await paragraph.evaluate((node, text) => { node.textContent = text; }, previous);
      }
      if (plantHere && step === 'method') {
        const source = page.locator('[data-caos-callout="step"] .caos-callout-source');
        const previous = await source.innerText();
        await source.evaluate(node => { node.textContent = 'Live engine · Δt = 0.25 day'; });
        const staleDt = await measure(page, specs(), context);
        assert.ok(staleDt.problems.some(problem => problem.error?.includes('selected update source')), 'configured dt cannot describe a terminal no-update sample');
        controls.push({ name: 'stale-terminal-dt-source', measurement: staleDt });
        await source.evaluate((node, text) => { node.textContent = text; }, previous);
      }
      if (plantHere && (step === 'method' || step === 'decision')) {
        const id = step === 'method' ? 'step' : 'v0';
        const strong = page.locator(`[data-caos-callout="${id}"] strong`);
        const previous = await strong.evaluate((node, stale) => {
          const text = [...node.childNodes].find(n => n.nodeType === Node.TEXT_NODE);
          const original = text.textContent; text.textContent = `${stale} `; return original;
        }, new Intl.NumberFormat('en-US', { minimumFractionDigits: initialSpecs[0].decimals, maximumFractionDigits: initialSpecs[0].decimals }).format(initialSpecs[0].value));
        const stale = await measure(page, specs(), context);
        assert.ok(stale.problems.some(p => p.id === id && p.value !== p.expectedValue), 'stale displayed cursor/metric must fail');
        controls.push({ name: step === 'method' ? 'stale-cursor' : 'stale-metric', measurement: stale });
        await strong.evaluate((node, original) => { [...node.childNodes].find(n => n.nodeType === Node.TEXT_NODE).textContent = original; }, previous);
      }
      const captureContext = { ...context, state: 'actual-capture', cursor: index, metric };
      const before = await stablePositive(page, specs(), captureContext);
      const file = `${width}-${lang}-${theme}-${caseId}-${step}.png`;
      const png = await page.screenshot({ path: join(output, file), fullPage: true });
      const after = await measure(page, specs(), captureContext);
      captures.push({ file, sha256: createHash('sha256').update(png).digest('hex'), before, after });
      assert.deepEqual(after.problems, [], 'the actual capture must retain the same valid ready scene');
      await writeFile(join(output, 'capture-receipts.partial.json'), JSON.stringify(captures, null, 2));
    }
    await writeFile(join(output, 'measurements.partial.json'), JSON.stringify({ results, controls, captures }, null, 2));
    await page.close();
  }
  await writeFile(join(output, 'measurements.json'), JSON.stringify({ results, controls, captures }, null, 2));
  const controlProfileIncluded = !baseline && widths.includes(390) && languages.includes('en') && themes.includes('light') && cases.includes('EX02_epidemic');
  if (controlProfileIncluded) assert.equal(controls.length, 9, 'all nine semantic fault controls executed');
  const failed = results.filter(r => r.problems.length);
  assert.deepEqual(failed, [], `Scientific subjects: ${JSON.stringify(failed.slice(0, 3))}`);
  console.log(`Story subjects: ${results.length} actual rendered states passed`);
} finally { await browserContext?.close(); await browser?.close(); await server.close(); }
});
