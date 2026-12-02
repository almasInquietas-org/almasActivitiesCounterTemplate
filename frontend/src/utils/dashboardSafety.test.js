import assert from 'node:assert/strict';
import test from 'node:test';
import {
  computeProgressPercentage,
  formatActivityDate,
  normalizeCheckpoints,
  normalizeDashboardData,
  toFiniteNumber,
  toValidGoalKm,
} from './dashboardSafety.js';

test('toFiniteNumber coerces valid numbers/strings and falls back safely', () => {
  assert.equal(toFiniteNumber(42.5), 42.5);
  assert.equal(toFiniteNumber(' 18.25 '), 18.25);
  assert.equal(toFiniteNumber(0), 0);
  assert.equal(toFiniteNumber(-3), -3);
  assert.equal(toFiniteNumber(Number.NaN, 7), 7);
  assert.equal(toFiniteNumber(Number.POSITIVE_INFINITY, 7), 7);
  assert.equal(toFiniteNumber(Number.NEGATIVE_INFINITY, 7), 7);
  assert.equal(toFiniteNumber(null, 7), 7);
  assert.equal(toFiniteNumber(undefined, 7), 7);
  assert.equal(toFiniteNumber('', 7), 7);
  assert.equal(toFiniteNumber('   ', 7), 7);
  assert.equal(toFiniteNumber(true, 7), 7);
  assert.equal(toFiniteNumber(false, 7), 7);
  assert.equal(toFiniteNumber({}, 7), 7);
});

test('toValidGoalKm accepts only positive finite numbers', () => {
  assert.equal(toValidGoalKm(500), 500);
  assert.equal(toValidGoalKm('1200.5'), 1200.5);
  assert.equal(toValidGoalKm(0), null);
  assert.equal(toValidGoalKm('0'), null);
  assert.equal(toValidGoalKm(-10), null);
  assert.equal(toValidGoalKm(Number.NaN), null);
  assert.equal(toValidGoalKm(Number.POSITIVE_INFINITY), null);
  assert.equal(toValidGoalKm(null), null);
});

test('computeProgressPercentage handles zero/negative/null goals and clamps [0, 100]', () => {
  assert.equal(computeProgressPercentage(100, 0), null);
  assert.equal(computeProgressPercentage(100, -5), null);
  assert.equal(computeProgressPercentage(100, null), null);
  assert.equal(computeProgressPercentage(150, 100), 100);
  assert.equal(computeProgressPercentage(-20, 100), 0);
  assert.equal(computeProgressPercentage(25, 100), 25);
});

test('normalizeCheckpoints filters invalid entries, clamps positions, and assigns composite keys', () => {
  assert.deepEqual(normalizeCheckpoints([100, 500], 0), []);
  assert.deepEqual(normalizeCheckpoints('bad', 1000), []);

  const result = normalizeCheckpoints([500, 500, 0, -20, Number.NaN, 'abc', 1500], 1000);
  assert.deepEqual(result, [
    { value: 500, position: 50, key: '500-0' },
    { value: 500, position: 50, key: '500-1' },
    { value: 1500, position: 100, key: '1500-6' },
  ]);
});

test('formatActivityDate formats valid dates without day shift and guards invalid inputs', () => {
  const dateOnly = formatActivityDate('2026-03-10');
  assert.match(dateOnly, /10/);
  assert.match(dateOnly, /2026/);
  assert.notEqual(dateOnly, 'Invalid Date');

  const fullIso = formatActivityDate('2026-03-10T12:00:00Z');
  assert.match(fullIso, /2026/);
  assert.notEqual(fullIso, 'Invalid Date');

  for (const invalid of ['not-a-date', '2026-02-31', '2026-13-01', null, undefined, '', Number.NaN]) {
    assert.equal(formatActivityDate(invalid), '—');
  }
});

test('normalizeDashboardData coerces malformed or missing payload fields cleanly', () => {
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

  assert.equal(normalized.totalKm, 0);
  assert.equal(normalized.totalActivities, 12);
  assert.equal(normalized.goalKm, null);
  assert.equal(normalized.title, 'Rides the Wave');
  assert.deepEqual(normalized.checkpoints, []);
  assert.deepEqual(normalized.topAthletes, [
    { athlete_id: null, athlete_name: 'Atleta', currentKm: 0, lastIncrement: 3.5 },
  ]);
  assert.deepEqual(normalized.lastActivities, []);
});
