"""The weather in a city, from Open-Meteo (free, no key). Only a hint: nothing depends on it."""

import logging
import time

import httpx2

from app import geo
from app.config import settings
from app.schemas import Weather

log = logging.getLogger("twiggy.weather")

KEEP_SECONDS = 30 * 60
_known: dict[str, tuple[float, Weather | None]] = {}  # city -> (when we asked, the answer)


def read(code: int, celsius: float) -> Weather:
    """Turn a WMO weather code into a word we can use."""
    if code >= 95:
        sky = "stormy"
    elif code >= 51:  # drizzle, rain, snow and showers
        sky = "rainy"
    elif code in (45, 48):
        sky = "foggy"
    else:
        sky = "cloudy" if code == 3 else "clear"
    return Weather(sky=sky, celsius=round(celsius))


def last_known(city: str) -> Weather | None:
    """Without asking anyone, so that a chat never waits for the weather."""
    asked_at, answer = _known.get(city, (0.0, None))
    return answer if time.monotonic() - asked_at < KEEP_SECONDS else None


async def now_in(city: str) -> Weather | None:
    """None if the service does not answer. The site then suggests by time of day alone."""
    asked_at, answer = _known.get(city, (float("-inf"), None))
    if time.monotonic() - asked_at < KEEP_SECONDS:
        return answer
    # Only the city centre is sent, never the user's address.
    lat, lng = geo.CITY_CENTRES[city]
    where = {"latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code"}
    try:
        async with httpx2.AsyncClient(timeout=3) as http:
            reply = (
                (await http.get(settings.weather_url, params=where))
                .raise_for_status()
                .json()["current"]
            )
        answer = read(reply["weather_code"], reply["temperature_2m"])
    except Exception as error:  # an outage or a changed reply must not break the page
        log.warning("no weather for %s: %s", city, error)
        answer = None
    _known[city] = (time.monotonic(), answer)
    return answer
