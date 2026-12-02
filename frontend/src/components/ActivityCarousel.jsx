import React from 'react';
import ActivityCard from './ActivityCard.jsx';

/**
 * ActivityCarousel — Horizontally scrollable list of recent activity cards.
 * All activities received from the backend are shown (count controlled by LAST_ACT on server).
 */
function ActivityCarousel({ activities }) {
  const safeActivities = Array.isArray(activities) ? activities : [];
  const activitiesCountLabel =
    safeActivities.length === 1 ? '1 actividad' : `${safeActivities.length} actividades`;

  if (safeActivities.length === 0) {
    return (
      <div className="carousel-section">
        <div className="section-title">
          <span className="section-icon">🏃</span>
          Últimas aportaciones
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
          Aún no hay actividades registradas.
        </p>
      </div>
    );
  }

  return (
    <div className="carousel-section">
      <div className="section-title">
        <span className="section-icon">🏃</span>
        Últimas aportaciones
        <span style={{
          marginLeft: 'auto',
          fontSize: '0.75rem',
          fontWeight: 400,
          color: 'var(--text-muted)',
        }}>
          {activitiesCountLabel}
        </span>
      </div>

      <div className="carousel-track">
        {safeActivities.map((activity, index) => (
          <ActivityCard key={activity?.id || index} activity={activity} />
        ))}
      </div>
    </div>
  );
}

export default ActivityCarousel;
