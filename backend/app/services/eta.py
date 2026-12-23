"""
Delivery ETA calculation service.

Formula (per competition spec):
    ETA = prep_minutes + travel_minutes

When both restaurant and user delivery coordinates (`lat`, `lng`) are present:
- Calculates great-circle distance using the Haversine formula.
- Converts distance to estimated travel minutes assuming:
    - Average urban delivery speed: 20.0 km/h
    - Pickup / handoff buffer: 5 minutes
    - Minimum travel time: 5 minutes

When user delivery coordinates are NOT available:
- Uses a clearly documented city-level travel estimate (18 minutes) and flags
  `eta_method = "city_level_estimate"` and `distance_km = None`.
  Never claims an exact ETA without sufficient location data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0
AVG_URBAN_SPEED_KMH = 20.0
PICKUP_BUFFER_MINUTES = 5
MIN_TRAVEL_MINUTES = 5
CITY_LEVEL_ESTIMATED_TRAVEL_MINUTES = 18


@dataclass(frozen=True)
class ETAResult:
    """Structured ETA breakdown clearly separating prep vs. travel time."""

    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    distance_km: float | None
    eta_method: str  # "haversine_coordinates" | "city_level_estimate"
    eta_is_estimate: bool
    note: str


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate the great-circle distance in kilometers between two GPS points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def calculate_eta(
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> ETAResult:
    """Compute ETA = prep_minutes + travel_minutes with transparent basis."""
    safe_prep = max(0, int(prep_minutes))

    if user_lat is not None and user_lng is not None:
        dist = haversine_km(restaurant_lat, restaurant_lng, user_lat, user_lng)
        raw_travel = (dist / AVG_URBAN_SPEED_KMH) * 60.0 + PICKUP_BUFFER_MINUTES
        travel = max(MIN_TRAVEL_MINUTES, int(math.ceil(raw_travel)))
        return ETAResult(
            prep_minutes=safe_prep,
            travel_minutes=travel,
            eta_minutes=safe_prep + travel,
            distance_km=round(dist, 2),
            eta_method="haversine_coordinates",
            eta_is_estimate=True,
            note=(
                f"Estimated using Haversine distance ({dist:.2f} km at "
                f"{int(AVG_URBAN_SPEED_KMH)} km/h + {PICKUP_BUFFER_MINUTES} min buffer)."
            ),
        )

    return ETAResult(
        prep_minutes=safe_prep,
        travel_minutes=CITY_LEVEL_ESTIMATED_TRAVEL_MINUTES,
        eta_minutes=safe_prep + CITY_LEVEL_ESTIMATED_TRAVEL_MINUTES,
        distance_km=None,
        eta_method="city_level_estimate",
        eta_is_estimate=True,
        note=(
            "Exact delivery coordinates unavailable; using documented city-level "
            f"travel estimate ({CITY_LEVEL_ESTIMATED_TRAVEL_MINUTES} min)."
        ),
    )
