"""Glue between the data, drive-time provider, and scorer. Used by the web app."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any, Collection, Mapping

import requests

from commute_calc import config
from commute_calc.data import Dataset
from commute_calc.drive_time import GoogleBackoff, HttpGet, drive_times_for
from commute_calc.scoring import Range, range_bounds, score_places

MIN_SLIDER_MIN = 5
OFFLINE_BANNER = (
    "Drive times are offline estimates and do not include traffic. "
    "Add GOOGLE_MAPS_API_KEY to .env for typical weekday traffic times."
)
GOOGLE_BANNER = "Drive times use Google Distance Matrix (typical weekday traffic)."
PARTIAL_BANNER = "Some drive times are estimates because the Google request failed."


def clamp_slider(value: float) -> float:
    return max(MIN_SLIDER_MIN, min(float(config.MAX_COMMUTE_CAP_MIN), value))


def rank_places(
    dataset: Dataset,
    max_minutes: float,
    weights: Mapping[str, float],
    api_key: str | None,
    ranges: Mapping[str, Range] | None = None,
    strict: bool = False,
    states: Collection[str] | None = None,
    cache_path: Path = config.DRIVE_CACHE_JSON,
    http_get: HttpGet = requests.get,
    now: datetime | None = None,
    backoff: GoogleBackoff | None = None,
) -> dict[str, Any]:
    max_minutes = clamp_slider(max_minutes)

    # Google is only queried for places inside the slider, to keep request volume down.
    in_slider = {
        p.place_key: (p.lat, p.lon) for p in dataset.places if p.rush_min <= max_minutes
    }
    drive = drive_times_for(
        in_slider,
        use_google=bool(api_key),
        api_key=api_key,
        cache_path=cache_path,
        http_get=http_get,
        now=now,
        backoff=backoff,
    ) if in_slider else {}

    adjusted = []
    for place in dataset.places:
        times = drive.get(place.place_key)
        if times is not None:
            place = replace(
                place,
                rush_min=times.rush_min,
                offpeak_min=times.offpeak_min,
                drive_source=times.source,
            )
        adjusted.append(place)

    rows = score_places(adjusted, max_minutes, weights, ranges=ranges, strict=strict, states=states)

    estimated_rows = sum(1 for row in rows if row["drive_source"] == "estimated")
    if not api_key:
        banner_kind, banner = "offline", OFFLINE_BANNER
    elif estimated_rows:
        banner_kind, banner = "partial", PARTIAL_BANNER
    else:
        banner_kind, banner = "google", GOOGLE_BANNER

    return {
        "max_minutes": max_minutes,
        "weights": dict(weights),
        "ranges": {key: {"min": low, "max": high} for key, (low, high) in (ranges or {}).items()},
        "strict": strict,
        "states": sorted(states) if states is not None else list(config.STATES),
        "bounds": range_bounds(dataset.places),
        "banner": banner,
        "banner_kind": banner_kind,
        "google_enabled": bool(api_key),
        "count": len(rows),
        "skipped_no_climate": dataset.skipped_no_climate,
        "workplace": {"name": config.WORK_NAME, "lat": config.WORK_LAT, "lon": config.WORK_LON},
        "empty_reason": None if rows else "No places match. Raise the max commute or widen a range.",
        "places": rows,
    }
