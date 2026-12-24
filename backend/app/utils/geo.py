"""Haversine ETA math, coordinate fallback, and IST open-hours helpers.

Validated Phase 1 ETA formula:
    ETA = prep_minutes + ceil(haversine_km / 20.0 * 60) + 5 min pickup buffer
"""

from __future__ import annotations

import math
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from backend.app.config import settings

EARTH_RADIUS_KM = 6371.0
AVG_SPEED_KMH = 20.0
PICKUP_BUFFER_MINUTES = 5


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers between two (lat, lng) points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def travel_minutes(distance_km: float) -> int:
    """Compute delivery travel time at 20 km/h plus a 5-minute pickup buffer."""
    return math.ceil((max(0.0, distance_km) / AVG_SPEED_KMH) * 60.0) + PICKUP_BUFFER_MINUTES


def estimate_eta_minutes(
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
) -> int:
    """Compute end-to-end ETA in minutes using the validated Phase 1 formula."""
    dist_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    return int(prep_minutes) + travel_minutes(dist_km)


def parse_open_hours(open_hours: str) -> tuple[time, time]:
    """Parse 'HH:MM-HH:MM' into (start_time, end_time)."""
    parts = open_hours.strip().split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid open_hours format: {open_hours!r}")
    start_h, start_m = (int(x) for x in parts[0].strip().split(":"))
    end_h, end_m = (int(x) for x in parts[1].strip().split(":"))
    return time(hour=start_h, minute=start_m), time(hour=end_h, minute=end_m)


def is_late_night_hours(open_hours: str) -> bool:
    """Return True when open_hours wraps past midnight (e.g., '18:00-02:00')."""
    start_t, end_t = parse_open_hours(open_hours)
    return end_t < start_t


def is_within_open_hours(
    open_hours: str,
    now: datetime | None = None,
    tz_name: str | None = None,
) -> bool:
    """Check whether `now` falls within `open_hours` in IST (Asia/Kolkata by default).

    Handles overnight windows such as '18:00-02:00' cleanly.
    """
    tz = ZoneInfo(tz_name or settings.default_timezone)
    ref = now if now is not None else datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    local_time = ref.astimezone(tz).time().replace(second=0, microsecond=0)

    start_t, end_t = parse_open_hours(open_hours)
    if start_t == end_t:
        return True
    if end_t > start_t:
        return start_t <= local_time < end_t
    # Overnight wrap-around (e.g. 18:00-02:00)
    return local_time >= start_t or local_time < end_t
