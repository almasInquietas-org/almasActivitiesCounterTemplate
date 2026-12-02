"""
services.py - Business logic and dashboard data aggregation.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from api import api_config as config
from api.db import get_all_activities
from api.utils import normalize_utc_timestamp

TOP_ATHLETES_LIMIT = 10
DEFAULT_LAST_ACTIVITIES_LIMIT = config.DEFAULT_LAST_ACT
_TWO_PLACES = Decimal("0.01")


@dataclass(frozen=True)
class FilterCriteria:
    """Pre-compiled activity filter criteria for a single dashboard request."""

    target_club: str
    allowed_types: frozenset[str]
    title_exclusion: str
    start_date_utc: str

    @classmethod
    def from_config(cls, club_filter: str | None = None) -> "FilterCriteria":
        target_club = ((club_filter if club_filter is not None else config.CLUB_FILTER) or "").strip()
        act_type_raw = (config.ACT_TYPE_FILTER or "").strip().lower()
        allowed_types = frozenset(t.strip() for t in act_type_raw.split(",") if t.strip())
        title_exclusion = (config.ACT_TITLE_FILTER or "").strip().lower()
        raw_start = (config.START_DATE or "").strip()
        start_date_utc = (normalize_utc_timestamp(raw_start) or raw_start) if raw_start else ""
        return cls(
            target_club=target_club,
            allowed_types=allowed_types,
            title_exclusion=title_exclusion,
            start_date_utc=start_date_utc,
        )


def _to_decimal_km(raw_dist: object) -> Decimal:
    """Convert a finite numeric distance into a 2-decimal-place Decimal."""
    if raw_dist is None or isinstance(raw_dist, bool):
        return Decimal("0.00")
    try:
        if isinstance(raw_dist, Decimal):
            dec = raw_dist
        elif isinstance(raw_dist, (int, float)):
            dec = Decimal(str(raw_dist))
        else:
            return Decimal("0.00")
    except (InvalidOperation, ValueError):
        return Decimal("0.00")

    if not dec.is_finite():
        return Decimal("0.00")
    return dec.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _matches_filters(
    activity: dict,
    club_filter: str | None = None,
    *,
    criteria: FilterCriteria | None = None,
) -> bool:
    """
    Evaluates whether an activity satisfies club, sport type, title, and start date filters.
    """
    active_criteria = criteria if criteria is not None else FilterCriteria.from_config(club_filter=club_filter)

    # 1. Club filter
    if active_criteria.target_club:
        clubs = activity.get("clubs") or []
        if active_criteria.target_club not in clubs:
            return False

    # 2. Activity type / sport_type filter
    if active_criteria.allowed_types:
        act_type = str(activity.get("type") or "").strip().lower()
        sport_type = str(activity.get("sport_type") or "").strip().lower()
        if act_type not in active_criteria.allowed_types and sport_type not in active_criteria.allowed_types:
            return False

    # 3. Title filter (substring exclusion, case-insensitive)
    if active_criteria.title_exclusion:
        title = str(activity.get("title") or "").lower()
        if active_criteria.title_exclusion in title:
            return False

    # 4. Start date filter (canonical UTC comparison; undated activities are excluded)
    if active_criteria.start_date_utc:
        act_date = normalize_utc_timestamp(activity.get("start_date") or "")
        if not act_date or act_date < active_criteria.start_date_utc:
            return False

    return True


def build_dashboard_data(club_filter: str | None = None) -> dict:
    """
    Aggregates activities from ACTIVITIES table into the dashboard data structure:
    - total_km
    - total_activities
    - top_athletes (grouped by athlete_id, collision-free)
    - last_activities (sorted by date descending, max config.LAST_ACT)
    - config (goal_km, title, checkpoints)
    """
    all_activities = get_all_activities()
    criteria = FilterCriteria.from_config(club_filter=club_filter)

    total_km = Decimal("0.00")
    filtered_count = 0
    athletes_stats: dict[str, dict] = {}
    normalized_activities: list[dict] = []

    for act in all_activities:
        if not _matches_filters(act, criteria=criteria):
            continue

        filtered_count += 1
        dist_km = _to_decimal_km(act.get("distance_km"))
        total_km += dist_km

        # Athlete identification: primary key is athlete_id
        athlete_id = str(act.get("athlete_id") or act.get("athlete") or "unknown")
        athlete_name = str(act.get("athlete") or "").strip()
        start_date = normalize_utc_timestamp(act.get("start_date") or "")
        activity_id = str(act.get("activity_id") or act.get("id") or "")
        act_key = (start_date, activity_id)

        if athlete_id not in athletes_stats:
            has_name = bool(athlete_name and athlete_name != "Unknown")
            athletes_stats[athlete_id] = {
                "current_km": dist_km,
                "latest_key": act_key,
                "last_increment": dist_km,
                "latest_named_key": act_key if has_name else None,
                "latest_name": athlete_name if has_name else "Unknown",
            }
        else:
            stat = athletes_stats[athlete_id]
            stat["current_km"] += dist_km
            if act_key > stat["latest_key"]:
                stat["latest_key"] = act_key
                stat["last_increment"] = dist_km
            if athlete_name and athlete_name != "Unknown":
                if stat["latest_named_key"] is None or act_key > stat["latest_named_key"]:
                    stat["latest_named_key"] = act_key
                    stat["latest_name"] = athlete_name

        # Activity item representation
        moving_time = act.get("moving_time_seconds")
        if moving_time is None:
            moving_time = act.get("moving_time", 0)

        normalized_activities.append({
            "id": activity_id,
            "title": str(act.get("title") or ""),
            "athlete": athlete_name or "Unknown",
            "type": str(act.get("type") or ""),
            "sport_type": str(act.get("sport_type") or act.get("type") or ""),
            "distance_km": float(dist_km),
            "moving_time_seconds": int(moving_time or 0),
            "date": start_date,
        })

    # Compute top_athletes
    top_athletes = [
        {
            "athlete_id": ath_id,
            "athlete_name": stat["latest_name"],
            "currentKm": float(stat["current_km"].quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
            "lastIncrement": float(stat["last_increment"].quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        }
        for ath_id, stat in athletes_stats.items()
    ]

    # Sort top_athletes descending by currentKm
    top_athletes.sort(key=lambda a: a["currentKm"], reverse=True)
    top_athletes = top_athletes[:TOP_ATHLETES_LIMIT]

    # Sort last_activities descending by date
    normalized_activities.sort(key=lambda a: a["date"], reverse=True)
    limit = config.LAST_ACT if (config.LAST_ACT and config.LAST_ACT > 0) else DEFAULT_LAST_ACTIVITIES_LIMIT
    last_activities = normalized_activities[:limit]

    # Config section
    goal_km = config.GOAL_KM
    if goal_km is not None:
        checkpoints = sorted(config.CHECKPOINTS or [])
    else:
        checkpoints = []

    return {
        "total_km": float(total_km.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)),
        "total_activities": filtered_count,
        "top_athletes": top_athletes,
        "last_activities": last_activities,
        "config": {
            "goal_km": goal_km,
            "title": config.TITLE or config.DEFAULT_TITLE,
            "checkpoints": checkpoints,
        },
    }
