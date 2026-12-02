/**
 * Coerces a value to a finite number or returns the provided fallback.
 */
export function toFiniteNumber(value, fallback = 0) {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : fallback;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return fallback;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

/**
 * Validates that goalKm is a finite positive number; otherwise returns null.
 */
export function toValidGoalKm(value) {
  const parsed = toFiniteNumber(value, null);
  return typeof parsed === 'number' && Number.isFinite(parsed) && parsed > 0
    ? parsed
    : null;
}

/**
 * Computes clamped [0, 100] goal completion percentage or null if no valid goal exists.
 */
export function computeProgressPercentage(totalKm, goalKm) {
  if (typeof goalKm !== 'number' || !Number.isFinite(goalKm) || goalKm <= 0) {
    return null;
  }
  const safeTotal = toFiniteNumber(totalKm, 0);
  return Math.min(Math.max((safeTotal / goalKm) * 100, 0), 100);
}

/**
 * Normalizes checkpoint values against a valid positive goalKm and clamps positions to [0, 100].
 */
export function normalizeCheckpoints(checkpoints, goalKm) {
  if (
    !Array.isArray(checkpoints) ||
    typeof goalKm !== 'number' ||
    !Number.isFinite(goalKm) ||
    goalKm <= 0
  ) {
    return [];
  }

  return checkpoints.reduce((acc, rawCp, idx) => {
    const value = toFiniteNumber(rawCp, null);
    if (value === null || value <= 0) {
      return acc;
    }
    acc.push({
      value,
      position: Math.min(Math.max((value / goalKm) * 100, 0), 100),
      key: `${value}-${idx}`,
    });
    return acc;
  }, []);
}

const DATE_FORMAT_OPTIONS = {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
};

/**
 * Formats an activity date/timestamp safely without returning "Invalid Date"
 * or shifting YYYY-MM-DD calendar dates across UTC timezones.
 */
export function formatActivityDate(value, locale = 'es-ES') {
  if (value === null || value === undefined || value === '') {
    return '—';
  }

  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return '—';

    const dateOnlyMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
    if (dateOnlyMatch) {
      if (typeof globalThis.Temporal !== 'undefined') {
        try {
          return globalThis.Temporal.PlainDate.from(trimmed).toLocaleString(
            locale,
            DATE_FORMAT_OPTIONS,
          );
        } catch {
          return '—';
        }
      }

      const year = Number(dateOnlyMatch[1]);
      const month = Number(dateOnlyMatch[2]);
      const day = Number(dateOnlyMatch[3]);
      // Construct local calendar date directly so YYYY-MM-DD does not shift backward west of UTC
      const localDate = new Date(year, month - 1, day);
      if (
        Number.isNaN(localDate.getTime()) ||
        localDate.getFullYear() !== year ||
        localDate.getMonth() !== month - 1 ||
        localDate.getDate() !== day
      ) {
        return '—';
      }
      return localDate.toLocaleDateString(locale, DATE_FORMAT_OPTIONS);
    }

    const parsedDate = new Date(trimmed);
    if (Number.isNaN(parsedDate.getTime())) {
      return '—';
    }
    return parsedDate.toLocaleDateString(locale, DATE_FORMAT_OPTIONS);
  }

  if (value instanceof Date || typeof value === 'number') {
    if (typeof value === 'number' && !Number.isFinite(value)) {
      return '—';
    }
    const parsedDate = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(parsedDate.getTime())) {
      return '—';
    }
    return parsedDate.toLocaleDateString(locale, DATE_FORMAT_OPTIONS);
  }

  return '—';
}

/**
 * Normalizes dashboard API JSON responses into safe defaults for UI components.
 */
export function normalizeDashboardData(raw) {
  const safeRaw = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
  const config =
    safeRaw.config && typeof safeRaw.config === 'object' && !Array.isArray(safeRaw.config)
      ? safeRaw.config
      : {};

  return {
    totalKm: toFiniteNumber(safeRaw.total_km, 0),
    totalActivities: Math.max(0, Math.trunc(toFiniteNumber(safeRaw.total_activities, 0))),
    goalKm: toValidGoalKm(config.goal_km),
    title:
      typeof config.title === 'string' && config.title.trim()
        ? config.title
        : 'Rides the Wave',
    checkpoints: Array.isArray(config.checkpoints) ? config.checkpoints : [],
    topAthletes: Array.isArray(safeRaw.top_athletes)
      ? safeRaw.top_athletes
          .filter((a) => a && typeof a === 'object')
          .map((a) => ({
            athlete_id: a.athlete_id ?? null,
            athlete_name:
              typeof a.athlete_name === 'string' && a.athlete_name.trim()
                ? a.athlete_name
                : 'Atleta',
            currentKm: toFiniteNumber(a.currentKm, 0),
            lastIncrement: toFiniteNumber(a.lastIncrement, 0),
          }))
      : [],
    lastActivities: Array.isArray(safeRaw.last_activities)
      ? safeRaw.last_activities.filter((act) => act && typeof act === 'object')
      : [],
  };
}
