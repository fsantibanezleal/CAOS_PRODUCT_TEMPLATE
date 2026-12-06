import { describe, expect, it } from 'vitest';
import { simulate } from '../engine/sir';
import type { Selection } from './model';
import { phaseNarrative } from './phaseNarrative';

const params = { N: 100000, I0: 50, beta: .55, gamma: .2, days: 160 };
function selection(changes: Partial<typeof params> = {}, coverage = 0): Selection {
  const p = { ...params, ...changes };
  return { data: { manifest: { params: p } }, beta: p.beta, gamma: p.gamma, coverage,
    run: simulate({ ...p, vaccinated: coverage }) } as Selection;
}

describe('finite-trajectory phase descriptions', () => {
  it('distinguishes an unseeded trajectory from an outbreak turning point', () => {
    expect(phaseNarrative(selection({ I0: 0 })).kind).toBe('unseeded');
  });
  it('does not claim an interior turn for subcritical or initially immunised cases', () => {
    expect(phaseNarrative(selection({ beta: .1 })).kind).toBe('declining');
    expect(phaseNarrative(selection({}, .9)).kind).toBe('declining');
  });
  it('adversarial: the same R0 does not imply an observed turn before the horizon', () => {
    const short = selection({ days: 1 }), complete = selection();
    expect(short.beta / short.gamma).toBe(complete.beta / complete.gamma);
    expect(phaseNarrative(short).kind).toBe('growing');
    expect(phaseNarrative(complete).kind).toBe('turning');
  });
  it('identifies an observed interior maximum without asserting an exact continuous time', () => {
    expect(phaseNarrative(selection()).kind).toBe('turning');
  });
});
