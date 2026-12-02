import React from 'react';
import { getSportConfig } from '../config.js';
import { formatActivityDate, toFiniteNumber } from '../utils/dashboardSafety.js';

/**
 * ActivityCard — A single activity card in the carousel.
 * Displays: sport type badge, title, athlete name, distance, and date.
 * NO map/polyline — club API does not provide route data.
 */
function ActivityCard({ activity }) {
  const safeActivity = activity && typeof activity === 'object' ? activity : {};
  const sport = getSportConfig(safeActivity.sport_type || safeActivity.type);
  const formattedDate = formatActivityDate(safeActivity.date);
  const distanceText = toFiniteNumber(safeActivity.distance_km, 0).toFixed(2);

  return (
    <div className="activity-card">
      <div className="activity-card-type">
        <span>{sport.icon}</span>
        <span>{sport.label}</span>
      </div>

      <div className="activity-card-title" title={safeActivity.title}>
        {safeActivity.title || 'Actividad'}
      </div>

      <div className="activity-card-athlete">
        👤 {safeActivity.athlete || '—'}
      </div>

      <div>
        <span className="activity-card-distance">
          {distanceText}
        </span>
        <span className="activity-card-distance-unit">km</span>
      </div>

      <div className="activity-card-date">{formattedDate}</div>
    </div>
  );
}

export default ActivityCard;
