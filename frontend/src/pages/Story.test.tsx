import { describe, expect, it } from 'vitest';
import { PHONE_DRAWING_FLOOR, storyStageFloor } from './Story';

describe('the phone stage floor follows the measured band', () => {
  it('is 620 px before the band is measured and keeps the drawing floor under any band', () => {
    expect(storyStageFloor(0)).toBe(620);
    for (const band of [120, 212, 286, 380]) expect(storyStageFloor(band) - band).toBeGreaterThanOrEqual(PHONE_DRAWING_FLOOR);
  });

  it('stays within the shell bounds of 300 to 900 px', () => {
    expect(storyStageFloor(600)).toBe(900);
    expect(Number.isInteger(storyStageFloor(212.4))).toBe(true);
  });
});
