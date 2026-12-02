import { describe, expect, it } from 'vitest';
import {
  computeProgressPercentage,
  formatActivityDate,
  normalizeCheckpoints,
  normalizeDashboardData,
  toFiniteNumber,
  toValidGoalKm,
} from './dashboardSafety.js';

describe('dashboardSafety helpers', () => {
  it('toFiniteNumber coerces valid numbers/strings and falls back safely', () => {
    expect(toFiniteNumber(42.5)).toBe(42.5);
    expect(toFiniteNumber(' 18.25 ')).toBe(18.25);
    expect(toFiniteNumber(0)).toBe(0);
    expect(toFiniteNumber(-3)).toBe(-3);
    expect(toFiniteNumber(Number.NaN, 7)).toBe(7);
    expect(toFiniteNumber(Number.POSITIVE_INFINITY, 7)).toBe(7);
    expect(toFiniteNumber(Number.NEGATIVE_INFINITY, 7)).toBe(7);
    expect(toFiniteNumber(null, 7)).toBe(7);
    expect(toFiniteNumber(undefined, 7)).toBe(7);
    expect(toFiniteNumber('', 7)).toBe(7);
    expect(toFiniteNumber('   ', 7)).toBe(7);
    expect(toFiniteNumber(true, 7)).toBe(7);
    expect(toFiniteNumber(false, 7)).toBe(7);
    expect(toFiniteNumber({}, 7)).toBe(7);
  });

  it('toValidGoalKm accepts only positive finite numbers', () => {
    expect(toValidGoalKm(500)).toBe(500);
    expect(toValidGoalKm('1200.5')).toBe(1200.5);
    expect(toValidGoalKm(0)).toBeNull();
    expect(toValidGoalKm('0')).toBeNull();
    expect(toValidGoalKm(-10)).toBeNull();
    expect(toValidGoalKm(Number.NaN)).toBeNull();
    expect(toValidGoalKm(Number.POSITIVE_INFINITY)).toBeNull();
    expect(toValidGoalKm(null)).toBeNull();
  });

  it('computeProgressPercentage handles zero/negative/null goals and clamps [0, 100]', () => {
    expect(computeProgressPercentage(100, 0)).toBeNull();
    expect(computeProgressPercentage(100, -5)).toBeNull();
    expect(computeProgressPercentage(100, null)).toBeNull();
    expect(computeProgressPercentage(150, 100)).toBe(100);
    expect(computeProgressPercentage(-20, 100)).toBe(0);
    expect(computeProgressPercentage(25, 100)).toBe(25);
  });

  it('normalizeCheckpoints filters invalid entries, clamps positions, and assigns composite keys', () => {
    expect(normalizeCheckpoints([100, 500], 0)).toEqual([]);
    expect(normalizeCheckpoints('bad', 1000)).toEqual([]);

    const result = normalizeCheckpoints([500, 500, 0, -20, Number.NaN, 'abc', 1500], 1000);
    expect(result).toEqual([
      { value: 500, position: 50, key: '500-0' },
      { value: 500, position: 50, key: '500-1' },
      { value: 1500, position: 100, key: '1500-6' },
    ]);
  });

  it('formatActivityDate formats valid dates without day shift and guards invalid inputs', () => {
    const dateOnly = formatActivityDate('2026-03-10');
    expect(dateOnly).toMatch(/10/);
    expect(dateOnly).toMatch(/2026/);
    expect(dateOnly).not.toBe('Invalid Date');

    const fullIso = formatActivityDate('2026-03-10T12:00:00Z');
    expect(fullIso).toMatch(/2026/);
    expect(fullIso).not.toBe('Invalid Date');

    for (const invalid of ['not-a-date', '2026-02-31', '2026-13-01', null, undefined, '', Number.NaN]) {
      expect(formatActivityDate(invalid)).toBe('—');
    }
  });

  it('normalizeDashboardData coerces malformed or missing payload fields cleanly', () => {
    const normalized = normalizeDashboardData({
      total_km: null,
      total_activities: '12',
      config: { goal_km: 0, checkpoints: 'invalid', title: '   ' },
      top_athletes: [
        { athlete_id: null, athlete_name: '', currentKm: null, lastIncrement: '3.5' },
        null,
      ],
      last_activities: 'invalid',
    });

    expect(normalized.totalKm).toBe(0);
    expect(normalized.totalActivities).toBe(12);
    expect(normalized.goalKm).toBeNull();
    expect(normalized.title).toBe('Rides the Wave');
    expect(normalized.checkpoints).toEqual([]);
    expect(normalized.topAthletes).toEqual([
      { athlete_id: null, athlete_name: 'Atleta', currentKm: 0, lastIncrement: 3.5 },
    ]);
    expect(normalized.lastActivities).toEqual([]);
  });
});
