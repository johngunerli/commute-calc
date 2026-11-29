"""Drive-time estimates to the workplace.

Offline mode uses straight-line distance and a fixed speed model; it has no traffic.
Google mode calls the Distance Matrix API for typical weekday rush and off-peak times.
If a Google request fails, the offline estimate is kept and marked "estimated".
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Literal, Mapping

import requests

from commute_calc import config
from commute_calc.geo import haversine_miles

Source = Literal["google", "estimated"]
HttpGet = Callable[..., requests.Response]


@dataclass
class GoogleBackoff:
    """Pauses Google requests for a while after a failure, so a bad key does not slow every request."""

    cooldown_seconds: float = 300.0
    clock: Callable[[], float] = time.monotonic
    blocked_until: float = 0.0

    def active(self) -> bool:
        return self.clock() < self.blocked_until

    def trip(self) -> None:
        self.blocked_until = self.clock() + self.cooldown_seconds


@dataclass(frozen=True)
class DriveTime:
    rush_min: float
    offpeak_min: float
    source: Source


def estimate_minutes(miles: float, mode: Literal["rush", "offpeak"]) -> float:
    """Offline estimate of drive minutes for a straight-line distance in miles."""
    speed = config.RUSH_SPEED_MPH if mode == "rush" else config.OFFPEAK_SPEED_MPH
    road_miles = miles * config.ROAD_DETOUR_FACTOR
    return road_miles / speed * 60.0


def offline_drive_time(lat: float, lon: float) -> DriveTime:
    miles = haversine_miles(lat, lon, config.WORK_LAT, config.WORK_LON)
    return DriveTime(
        rush_min=round(estimate_minutes(miles, "rush"), 1),
        offpeak_min=round(estimate_minutes(miles, "offpeak"), 1),
        source="estimated",
    )


def next_weekday_at(hour: int, now: datetime | None = None) -> int:
    """Unix timestamp of the next weekday at the given local hour."""
    now = now or datetime.now()
    day = now + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    target = day.replace(hour=hour, minute=0, second=0, microsecond=0)
    return int(target.timestamp())


def load_cache(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_cache(path: Path, cache: Mapping[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2, sort_keys=True))


def _google_minutes(
    origins: list[tuple[str, float, float]],
    departure_unix: int,
    api_key: str,
    http_get: HttpGet,
) -> dict[str, float]:
    """Return {place_key: minutes} for one batch of origins to the workplace."""
    params = {
        "origins": "|".join(f"{lat},{lon}" for _, lat, lon in origins),
        "destinations": f"{config.WORK_LAT},{config.WORK_LON}",
        "departure_time": departure_unix,
        "traffic_model": "best_guess",
        "units": "imperial",
        "key": api_key,
    }
    response = http_get(config.GOOGLE_DISTANCE_MATRIX_URL, params=params, timeout=20)
    response.raise_for_status()
    body = response.json()
    if body.get("status") != "OK":
        raise RuntimeError(f"Distance Matrix status: {body.get('status')}")

    result: dict[str, float] = {}
    for (key, _, _), row in zip(origins, body["rows"]):
        element = row["elements"][0]
        if element.get("status") != "OK":
            raise RuntimeError(f"element status: {element.get('status')}")
        seconds = element.get("duration_in_traffic", element["duration"])["value"]
        result[key] = seconds / 60.0
    return result


def google_drive_times(
    places: Iterable[tuple[str, float, float]],
    api_key: str,
    cache_path: Path,
    http_get: HttpGet = requests.get,
    now: datetime | None = None,
    backoff: GoogleBackoff | None = None,
    allow_requests: bool = True,
) -> dict[str, dict[str, float]]:
    """Google rush and off-peak minutes per place, using a disk cache.

    Returns {place_key: {"rush_min": x, "offpeak_min": y}} for every place that
    succeeded. Places that failed are omitted, so callers keep the offline estimate.
    The first failed batch stops further requests and trips the backoff, if one is given.
    With allow_requests=False only cached results are returned.
    """
    cache = load_cache(cache_path)
    today = (now or datetime.now()).date().isoformat()
    rush_at = next_weekday_at(8, now)
    offpeak_at = next_weekday_at(13, now)
    pending = [p for p in places if cache.get(p[0], {}).get("date") != today]

    for start in range(0, len(pending) if allow_requests else 0, config.GOOGLE_BATCH_SIZE):
        batch = pending[start : start + config.GOOGLE_BATCH_SIZE]
        try:
            rush = _google_minutes(batch, rush_at, api_key, http_get)
            offpeak = _google_minutes(batch, offpeak_at, api_key, http_get)
        except (requests.RequestException, RuntimeError, KeyError, IndexError, ValueError):
            if backoff is not None:
                backoff.trip()
            break
        for key in rush:
            cache[key] = {
                "date": today,
                "rush_min": rush[key],
                "offpeak_min": offpeak.get(key, rush[key]),
            }

    save_cache(cache_path, cache)
    return {
        key: {"rush_min": value["rush_min"], "offpeak_min": value["offpeak_min"]}
        for key, value in cache.items()
        if value.get("date") == today
    }


def drive_times_for(
    places: Mapping[str, tuple[float, float]],
    use_google: bool,
    api_key: str | None,
    cache_path: Path,
    http_get: HttpGet = requests.get,
    now: datetime | None = None,
    backoff: GoogleBackoff | None = None,
) -> dict[str, DriveTime]:
    """Drive times for each place. Offline by default; Google when enabled and keyed."""
    offline = {key: offline_drive_time(lat, lon) for key, (lat, lon) in places.items()}
    if not (use_google and api_key):
        return offline

    google = google_drive_times(
        [(key, lat, lon) for key, (lat, lon) in places.items()],
        api_key,
        cache_path,
        http_get=http_get,
        now=now,
        backoff=backoff,
        allow_requests=backoff is None or not backoff.active(),
    )
    result: dict[str, DriveTime] = {}
    for key, base in offline.items():
        if key in google:
            result[key] = DriveTime(
                rush_min=round(google[key]["rush_min"], 1),
                offpeak_min=round(google[key]["offpeak_min"], 1),
                source="google",
            )
        else:
            result[key] = base
    return result
