import React, { useState, useEffect, useCallback, useRef } from 'react'
import './App.css'
import { DASHBOARD_API_PATH } from './config.js'
import ActivityCarousel from './components/ActivityCarousel.jsx'
import checkpointFlag from '../images/checkpoint_flag.png'
import {
  computeProgressPercentage,
  normalizeCheckpoints,
  normalizeDashboardData,
  toFiniteNumber,
} from './utils/dashboardSafety.js'

// ---------------------------------------------------------------------------
// Query param helper — reads ?view= from the URL
// Valid values: 'counter' | 'ranking' | 'activities' | undefined (show all)
// ---------------------------------------------------------------------------
function getViewParam() {
  const params = new URLSearchParams(window.location.search);
  const raw = params.get('view')?.toLowerCase();
  if (raw === 'counter' || raw === 'ranking' || raw === 'activities') return raw;
  return null; // no filter → show everything
}

// ---------------------------------------------------------------------------
// Medal helper
// ---------------------------------------------------------------------------
function getMedal(rank) {
  if (rank === 1) return { emoji: '🥇', cls: 'medal top-1' };
  if (rank === 2) return { emoji: '🥈', cls: 'medal top-2' };
  if (rank === 3) return { emoji: '🥉', cls: 'medal top-3' };
  return { emoji: String(rank), cls: '' };
}

// ---------------------------------------------------------------------------
// Loading skeleton — adapts to active view
// ---------------------------------------------------------------------------
function LoadingSkeleton({ view }) {
  const showCounter   = !view || view === 'counter';
  const showRanking   = !view || view === 'ranking';
  const showActivities = !view || view === 'activities';

  return (
    <div className="stagger">
      {showCounter && (
        <div className="glass-card counter-section">
          <div className="skeleton skeleton-block" style={{ width: '40%', margin: '0 auto 12px' }} />
          <div className="skeleton skeleton-large" style={{ width: '70%', margin: '0 auto 16px' }} />
          <div className="skeleton skeleton-block" style={{ width: '100%' }} />
        </div>
      )}
      {showRanking && (
        <div className="glass-card leaderboard-section">
          <div className="skeleton skeleton-block" style={{ width: '50%', marginBottom: 20 }} />
          {[...Array(5)].map((_, i) => (
            <div key={i} className="skeleton skeleton-block" style={{ marginBottom: 10 }} />
          ))}
        </div>
      )}
      {showActivities && (
        <div className="glass-card" style={{ padding: 'var(--space-lg)' }}>
          <div className="skeleton skeleton-block" style={{ width: '50%', marginBottom: 20 }} />
          <div className="skeleton skeleton-large" style={{ width: '100%' }} />
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// KM Counter section — hides progress bar when goalKm is null
// ---------------------------------------------------------------------------
function CounterSection({ totalKm, goalKm, totalActivities, checkpoints = [] }) {
  const safeTotalKm = toFiniteNumber(totalKm, 0);
  const safeTotalActivities = Math.max(0, Math.trunc(toFiniteNumber(totalActivities, 0)));
  const hasGoal = typeof goalKm === 'number' && Number.isFinite(goalKm) && goalKm > 0;
  const percentage = hasGoal ? computeProgressPercentage(safeTotalKm, goalKm) : null;
  const roundedPercentage = hasGoal ? Math.round(percentage) : null;
  const normalizedCheckpoints = hasGoal ? normalizeCheckpoints(checkpoints, goalKm) : [];
  const activitiesLabel =
    safeTotalActivities === 1 ? '1 actividad registrada' : `${safeTotalActivities} actividades registradas`;

  return (
    <div className="glass-card counter-section">
      <div className="counter-label">Kilómetros recorridos</div>

      <div>
        <span className="counter-number" id="total-km-counter">
          {safeTotalKm.toLocaleString('es-ES', { minimumFractionDigits: 0, maximumFractionDigits: 2 })}
        </span>
        <span className="counter-unit">km</span>
      </div>

      {hasGoal ? (
        <div className="progress-section">
          <div className="progress-labels">
            <span>0 km</span>
            <span className="goal-label">META: {goalKm.toLocaleString('es-ES')} km</span>
          </div>
          <div
            className="progress-track"
            role="progressbar"
            aria-label="Progreso hacia la meta"
            aria-valuenow={roundedPercentage}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className="progress-fill" style={{ width: `${percentage}%` }} />

            {/* Checkpoint markers */}
            {normalizedCheckpoints.map(({ value: cp, position, key }) => {
              const achieved = safeTotalKm >= cp;
              return (
                <div
                  key={key}
                  className={`checkpoint-marker ${achieved ? 'achieved' : ''}`}
                  style={{ left: `${position}%` }}
                  title={`${cp.toLocaleString('es-ES')} km`}
                >
                  <img
                    src={checkpointFlag}
                    alt={achieved ? "Conseguido" : "Pendiente"}
                    className="checkpoint-flag"
                  />
                  <span className="checkpoint-label">
                    {cp >= 1000 ? `${(cp / 1000).toLocaleString('es-ES')}K` : cp.toLocaleString('es-ES')}
                  </span>
                </div>
              );
            })}
          </div>
          <p className="progress-pct">
            Progreso: <strong>{percentage.toFixed(1)}%</strong>
            {' '}·{' '}
            <span style={{ color: 'var(--text-muted)' }}>
              {activitiesLabel}
            </span>
          </p>
        </div>
      ) : (
        <p className="counter-activities-note">
          {activitiesLabel}
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Leaderboard section
// ---------------------------------------------------------------------------
function LeaderboardSection({ topAthletes }) {
  const athletes = Array.isArray(topAthletes) ? topAthletes : [];

  return (
    <div className="glass-card leaderboard-section">
      <div className="section-title">
        <span className="section-icon">🏆</span>
        Ranking de atletas
        <span style={{
          marginLeft: 'auto',
          fontSize: '0.75rem',
          fontWeight: 400,
          color: 'var(--text-muted)',
        }}>
          Top 10
        </span>
      </div>

      {athletes.length === 0 ? (
        <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
          Aún no hay atletas registrados.
        </p>
      ) : (
        <ol className="athlete-list" role="list">
          {athletes.map((athlete, index) => {
            const rank = index + 1;
            const medal = getMedal(rank);
            const currentKm = toFiniteNumber(athlete?.currentKm, 0);
            const lastIncrement = toFiniteNumber(athlete?.lastIncrement, 0);
            return (
              <li
                key={athlete?.athlete_id || `${athlete?.athlete_name || 'athlete'}-${rank}`}
                className={`athlete-row ${rank <= 3 ? `top-${rank}` : ''}`}
                id={`athlete-row-${rank}`}
              >
                <div className={`athlete-rank ${medal.cls}`}>
                  {medal.emoji}
                </div>

                <div className="athlete-info">
                  <div className="athlete-name">{athlete?.athlete_name || 'Atleta'}</div>
                  {lastIncrement > 0 && (
                    <div className="athlete-increment">
                      Última: <span>+{lastIncrement.toFixed(2)} km</span>
                    </div>
                  )}
                </div>

                <div>
                  <span className="athlete-km">
                    {currentKm.toLocaleString('es-ES', {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
                  </span>
                  <span className="athlete-km-unit">km</span>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main App
// ---------------------------------------------------------------------------
function App() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const abortControllerRef = useRef(null);

  // Read view once on mount — no need to re-read on navigation since the
  // page doesn't do client-side routing.
  const view = getViewParam();
  const shellClassName = view ? `dashboard-shell view-${view}` : 'dashboard-shell';

  // Derive which sections are visible
  const showCounter    = !view || view === 'counter';
  const showRanking    = !view || view === 'ranking';
  const showActivities = !view || view === 'activities';

  // Show header only in full-view mode (no ?view= param) or counter view
  const showHeader = !view || view === 'counter';

  const fetchData = useCallback(async () => {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setLoading(true);
    setError(null);
    try {
      const club = new URLSearchParams(window.location.search).get('club')?.trim();
      const requestUrl = club
        ? `${DASHBOARD_API_PATH}?club=${encodeURIComponent(club)}`
        : DASHBOARD_API_PATH;
      const response = await fetch(requestUrl, { signal: controller.signal });

      if (!response.ok) {
        const text = await response.text();
        throw new Error(`Error ${response.status}: ${text || response.statusText}`);
      }

      const json = await response.json();

      if (
        !json ||
        typeof json !== 'object' ||
        Array.isArray(json) ||
        typeof json.total_km === 'undefined'
      ) {
        throw new Error("Respuesta inesperada del servidor.");
      }

      if (controller.signal.aborted) {
        return;
      }

      setData(json);
    } catch (err) {
      if (err?.name === 'AbortError' || controller.signal.aborted) {
        return;
      }
      console.error('Error fetching data:', err);
      setError(err instanceof Error ? err.message : 'Error al cargar los datos.');
    } finally {
      if (!controller.signal.aborted && abortControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    fetchData();
    return () => {
      abortControllerRef.current?.abort();
    };
  }, [fetchData]);

  // --- Loading state ---
  if (loading) return (
    <main className={shellClassName}>
      {showHeader && (
        <header className="dashboard-header">
          <h1>Rides the Wave</h1>
          <p className="subtitle">Cargando datos...</p>
        </header>
      )}
      <LoadingSkeleton view={view} />
    </main>
  );

  // --- Error state ---
  if (error) return (
    <main className={shellClassName}>
      {showHeader && (
        <header className="dashboard-header">
          <h1>Rides the Wave</h1>
        </header>
      )}
      <div className="glass-card error-state">
        <h2>No se pudieron cargar los datos</h2>
        <p>{error}</p>
        <button className="btn-retry" onClick={fetchData} id="btn-retry">
          🔄 Reintentar
        </button>
      </div>
    </main>
  );

  // --- Data ---
  const normalized = normalizeDashboardData(data);

  return (
    <main className={shellClassName}>
      {/* ---- Header (full view and counter view only) ---- */}
      {showHeader && (
        <header className="dashboard-header">
          <h1>{normalized.title}</h1>
          <p className="subtitle">
            Cada kilómetro recorrido cuenta. Juntos llegamos más lejos.
          </p>
        </header>
      )}

      <div className="stagger">

        {/* ---- KM Counter + Progress ---- */}
        {showCounter && (
          <CounterSection
            totalKm={normalized.totalKm}
            goalKm={normalized.goalKm}
            totalActivities={normalized.totalActivities}
            checkpoints={normalized.checkpoints}
          />
        )}

        {/* ---- Leaderboard ---- */}
        {showRanking && (
          <LeaderboardSection topAthletes={normalized.topAthletes} />
        )}

        {/* ---- Activity Carousel ---- */}
        {showActivities && (
          <ActivityCarousel activities={normalized.lastActivities} />
        )}

      </div>
    </main>
  );
}

export default App