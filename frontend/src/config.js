// Dashboard BFF route served by Vercel Serverless Functions (/api/dashboard) and Vite dev middleware.
// Upstream Lambda URL & credentials remain server-side in API_URL / API_KEY / API_SIGNING_SECRET.
export const DASHBOARD_API_PATH = '/api/dashboard';

// Sport type display config
export const SPORT_CONFIG = {
  Run:        { icon: '🏃', label: 'Carrera' },
  Ride:       { icon: '🚴', label: 'Ciclismo' },
  Swim:       { icon: '🏊', label: 'Natación' },
  Hike:       { icon: '🥾', label: 'Senderismo' },
  Walk:       { icon: '🚶', label: 'Caminata' },
  Workout:    { icon: '💪', label: 'Entreno' },
  Yoga:       { icon: '🧘', label: 'Yoga' },
  VirtualRun: { icon: '🖥️', label: 'Virtual' },
  default:    { icon: '⚡', label: 'Actividad' },
};

// Precompute key order once at module load for substring matching (longer/more specific keys first)
const SORTED_SPORT_KEYS = Object.keys(SPORT_CONFIG)
  .filter((key) => key !== 'default')
  .toSorted((a, b) => b.length - a.length);

export function getSportConfig(sportType) {
  if (typeof sportType !== 'string' || !sportType.trim()) {
    return SPORT_CONFIG.default;
  }

  // 1. Try own-property exact match first (avoids prototype keys like toString/constructor)
  if (sportType !== 'default' && Object.hasOwn(SPORT_CONFIG, sportType)) {
    return SPORT_CONFIG[sportType];
  }

  // 2. Try case-insensitive substring match using precomputed key priority
  const sportTypeLower = sportType.toLowerCase();
  for (const key of SORTED_SPORT_KEYS) {
    if (sportTypeLower.includes(key.toLowerCase())) {
      return SPORT_CONFIG[key];
    }
  }

  return SPORT_CONFIG.default;
}

