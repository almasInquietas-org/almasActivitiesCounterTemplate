import assert from 'node:assert/strict';
import test from 'node:test';
import { SPORT_CONFIG, getSportConfig } from './config.js';

test('getSportConfig returns exact sport matches', () => {
  assert.deepEqual(getSportConfig('Run'), SPORT_CONFIG.Run);
  assert.deepEqual(getSportConfig('VirtualRun'), SPORT_CONFIG.VirtualRun);
});

test('getSportConfig matches longer substrings before shorter ones', () => {
  assert.deepEqual(getSportConfig('VirtualRunIndoor'), SPORT_CONFIG.VirtualRun);
  assert.deepEqual(getSportConfig('TrailRun'), SPORT_CONFIG.Run);
});

test('getSportConfig safely rejects Object.prototype keys', () => {
  for (const key of ['toString', 'constructor', '__proto__', 'valueOf', 'hasOwnProperty']) {
    const result = getSportConfig(key);
    assert.deepEqual(result, SPORT_CONFIG.default);
    assert.equal(typeof result, 'object');
  }
});

test('getSportConfig handles default, empty, whitespace, and non-string inputs', () => {
  for (const input of ['default', '', '   ', null, undefined, 123, {}]) {
    assert.deepEqual(getSportConfig(input), SPORT_CONFIG.default);
  }
});
