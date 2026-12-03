import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import App from './App.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';

function mockJsonResponse(payload, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Internal Server Error',
    json: async () => payload,
    text: async () => (typeof payload === 'string' ? payload : JSON.stringify(payload)),
  };
}

describe('Dashboard App & ErrorBoundary', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/');
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    window.history.replaceState({}, '', '/');
  });

  it('renders fetched dashboard data inside .dashboard-shell without duplicate #root', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      mockJsonResponse({
        total_km: 125.5,
        total_activities: 4,
        config: {
          title: 'Club Almas',
          goal_km: 500,
          checkpoints: [125, 800],
        },
        top_athletes: [
          { athlete_id: 'a1', athlete_name: 'Laura M.', currentKm: 80.25, lastIncrement: 10.5 },
        ],
        last_activities: [
          {
            id: 'act1',
            sport_type: 'Run',
            title: 'Salida matinal',
            athlete: 'Laura M.',
            distance_km: 10.5,
            date: '2026-03-10',
          },
        ],
      }),
    );

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Club Almas' })).toBeTruthy();
    });

    const shell = container.querySelector('main.dashboard-shell');
    expect(shell).not.toBeNull();
    expect(container.querySelector('#root')).toBeNull();

    const progressBar = screen.getByRole('progressbar');
    expect(progressBar.getAttribute('aria-valuenow')).toBe('25');
    expect(progressBar.getAttribute('aria-label')).toBe('Progreso hacia la meta');
    const markers = container.querySelectorAll('.checkpoint-marker');
    expect(markers).toHaveLength(2);
    expect(markers[1].style.left).toBe('100%');

    expect(container.querySelector('ol.athlete-list[role="list"]')).not.toBeNull();
    expect(container.querySelectorAll('ol.athlete-list > li.athlete-row')).toHaveLength(1);
    expect(screen.getByText('4 actividades registradas')).toBeTruthy();
    expect(screen.getByText('1 actividad')).toBeTruthy();

    expect(screen.getByText('Laura M.')).toBeTruthy();
    expect(screen.getByText('Salida matinal')).toBeTruthy();
  });

  it('hides progress bar and avoids NaN when goal_km is 0 or null', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      mockJsonResponse({
        total_km: 42,
        total_activities: 2,
        config: { title: 'Sin Meta', goal_km: 0, checkpoints: [100] },
        top_athletes: [],
        last_activities: [],
      }),
    );

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Sin Meta' })).toBeTruthy();
    });

    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(container.textContent).not.toContain('NaN');
  });

  it('guards null numeric fields and invalid activity dates', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      mockJsonResponse({
        total_km: null,
        total_activities: null,
        config: { title: 'Test Guards', goal_km: null, checkpoints: [] },
        top_athletes: [
          { athlete_id: 'a1', athlete_name: 'Carlos', currentKm: null, lastIncrement: null },
        ],
        last_activities: [
          {
            id: 'act-bad-date',
            sport_type: 'Ride',
            title: 'Ruta sin fecha',
            athlete: 'Carlos',
            distance_km: null,
            date: 'not-a-date',
          },
          {
            id: 'act-date-only',
            sport_type: 'Run',
            title: 'Carrera local',
            athlete: 'Elena',
            distance_km: 5,
            date: '2026-03-10',
          },
        ],
      }),
    );

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByText('Ruta sin fecha')).toBeTruthy();
    });

    expect(container.textContent).not.toContain('Invalid Date');
    expect(screen.getByText('—')).toBeTruthy();
    const dates = container.querySelectorAll('.activity-card-date');
    expect(dates[1].textContent).toMatch(/10.*2026/);
  });

  it('forwards only club query param upstream and applies view-counter class', async () => {
    window.history.replaceState({}, '', '/?club=almas%20club&view=counter&foo=bar');
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      mockJsonResponse({
        total_km: 15,
        total_activities: 1,
        config: { title: 'Vista Contador', goal_km: 100, checkpoints: [] },
        top_athletes: [{ athlete_id: 'a1', athlete_name: 'Hidden', currentKm: 15 }],
        last_activities: [{ id: 'act1', title: 'Hidden Act', distance_km: 15 }],
      }),
    );

    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Vista Contador' })).toBeTruthy();
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy.mock.calls[0][0]).toBe('/api/dashboard?club=almas%20club');
    expect(container.querySelector('main.dashboard-shell.view-counter')).not.toBeNull();
    expect(screen.getByText('1 actividad registrada')).toBeTruthy();
    expect(screen.queryByText('Ranking de atletas')).toBeNull();
    expect(screen.queryByText('Últimas aportaciones')).toBeNull();
  });

  it('shows error state on HTTP 500 and recovers when retrying', async () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(mockJsonResponse('Upstream failure', 500))
      .mockResolvedValueOnce(
        mockJsonResponse({
          total_km: 88,
          total_activities: 3,
          config: { title: 'Recuperado', goal_km: 200, checkpoints: [] },
          top_athletes: [],
          last_activities: [],
        }),
      );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'No se pudieron cargar los datos' })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Reintentar/i }));

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Recuperado' })).toBeTruthy();
    });

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    consoleErrorSpy.mockRestore();
  });

  it('aborts in-flight fetch requests on unmount', () => {
    let capturedSignal = null;
    vi.spyOn(globalThis, 'fetch').mockImplementation((_url, options) => {
      capturedSignal = options?.signal ?? null;
      return new Promise(() => {});
    });

    const { unmount } = render(<App />);
    expect(capturedSignal).not.toBeNull();
    expect(capturedSignal.aborted).toBe(false);

    unmount();
    expect(capturedSignal.aborted).toBe(true);
  });

  it('ErrorBoundary renders recoverable alert UI when a child throws', () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    function ThrowingChild() {
      throw new Error('Boom');
    }

    render(
      <ErrorBoundary>
        <ThrowingChild />
      </ErrorBoundary>,
    );

    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('Algo salió mal');
    expect(screen.getByRole('button', { name: /Recargar/i })).toBeTruthy();
    consoleErrorSpy.mockRestore();
  });
});
