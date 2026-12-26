"""Cities, distance and delivery time."""

import math

from app.errors import Refusal

CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
_OTHER_NAMES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "new delhi": "Delhi",
    "madras": "Chennai",
    "poona": "Pune",
}
ROAD_FACTOR = 1.3  # roads are longer than a straight line
SPEED_KMH = 25


def normalise_city(text: str) -> str:
    name = text.strip().lower()
    city = _OTHER_NAMES.get(name, name.title())
    if city not in CITY_CENTRES:
        raise Refusal("unknown_city", f"Twiggy delivers in: {', '.join(CITY_CENTRES)}.")
    return city


def travel_minutes(start: tuple[float, float], end: tuple[float, float]) -> int:
    """Road time between two (lat, lng) points, rounded up to a whole minute."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*start, *end))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    km = 2 * 6371 * math.asin(math.sqrt(h))
    return max(1, math.ceil(km * ROAD_FACTOR / SPEED_KMH * 60))
