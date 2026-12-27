"""ETA estimate: straight-line distance x road factor at a fixed speed, plus waiting time."""
import math
from datetime import datetime

from ..models import utcnow

SPEED_KMH = 20
ROAD_FACTOR = 1.3
PREP_MINUTES = 15
ASSIGN_MINUTES = 3


def distance_km(a: dict, b: dict) -> float:
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b["lng"] - a["lng"]) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def travel_minutes(a: dict, b: dict) -> float:
    return distance_km(a, b) * ROAD_FACTOR / SPEED_KMH * 60


def eta_minutes(status: str, accepted_at: datetime | None, restaurant: dict, dropoff: dict,
                rider: dict | None) -> int | None:
    if status in ("DELIVERED", "CANCELLED"):
        return None
    if status == "PICKED_UP":
        # With the rider offline, fall back to the full restaurant-to-customer leg.
        return max(1, math.ceil(travel_minutes(rider or restaurant, dropoff)))
    waiting = 0.0
    if status in ("PLACED", "ACCEPTED"):
        elapsed = (utcnow() - accepted_at).total_seconds() / 60 if accepted_at else 0
        waiting = max(1.0, PREP_MINUTES - elapsed)
    to_restaurant = travel_minutes(rider, restaurant) if rider else ASSIGN_MINUTES
    return max(1, math.ceil(max(waiting, to_restaurant) + travel_minutes(restaurant, dropoff)))
