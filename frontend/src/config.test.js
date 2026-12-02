import { describe, expect, it } from 'vitest';
import { SPORT_CONFIG, getSportConfig } from './config.js';

describe('getSportConfig', () => {
  it('returns exact sport matches', () => {
    expect(getSportConfig('Run')).toEqual(SPORT_CONFIG.Run);
    expect(getSportConfig('VirtualRun')).toEqual(SPORT_CONFIG.VirtualRun);
  });

  it('matches longer substrings before shorter ones', () => {
    expect(getSportConfig('VirtualRunIndoor')).toEqual(SPORT_CONFIG.VirtualRun);
    expect(getSportConfig('TrailRun')).toEqual(SPORT_CONFIG.Run);
  });

  it('safely rejects Object.prototype keys', () => {
    for (const key of ['toString', 'constructor', '__proto__', 'valueOf', 'hasOwnProperty']) {
      const result = getSportConfig(key);
      expect(result).toEqual(SPORT_CONFIG.default);
      expect(typeof result).toBe('object');
    }
  });

  it('handles default, empty, whitespace, and non-string inputs', () => {
    for (const input of ['default', '', '   ', null, undefined, 123, {}]) {
      expect(getSportConfig(input)).toEqual(SPORT_CONFIG.default);
    }
  });
});
