"""Ranking. Pure functions: no I/O, no HTTP.

Commute (rush, off-peak) is scored by min-max normalization across the full candidate set
(places within MAX_COMMUTE_CAP_MIN): shorter is better.

Range factors (weather and train access) are scored against ranges the user sets by hand. A value inside its range scores 100.
Outside, the score falls linearly with the distance to the range, measured against how much
that metric varies across the candidate set (the full spread scores 0).
A range factor with no range set is ignored.

The slider only decides which scored places are shown, so it never changes a score.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Collection, Mapping, Optional, Sequence

from commute_calc import config

WEIGHT_KEYS = tuple(config.DEFAULT_WEIGHTS.keys())
RANGE_KEYS = tuple(config.RANGE_FIELDS.keys())

Range = tuple[Optional[float], Optional[float]]  # (low, high); None means no limit on that side


@dataclass(frozen=True)
class PlaceInput:
    place_key: str
    name: str
    state: str
    county: str
    rush_min: float
    offpeak_min: float
    winter_low_f: float
    summer_high_f: float
    annual_snow_in: float
    summer_rain_days: float
    drive_source: str  # "google" or "estimated"
    lat: float = 0.0
    lon: float = 0.0
    station_id: str = ""
    nearest_miles: float = 0.0
    nearest_station: str = ""
    nearest_operator: str = ""


def _validate_weights(weights: Mapping[str, float]) -> dict[str, float]:
    unknown = set(weights) - set(WEIGHT_KEYS)
    if unknown:
        raise ValueError(f"Unknown weight keys: {sorted(unknown)}")
    cleaned = {key: float(weights.get(key, 0.0)) for key in WEIGHT_KEYS}
    if any(value < 0 for value in cleaned.values()):
        raise ValueError("Weights must be zero or positive")
    return cleaned


def _clean_ranges(ranges: Mapping[str, Range]) -> dict[str, Range]:
    unknown = set(ranges) - set(RANGE_KEYS)
    if unknown:
        raise ValueError(f"Unknown range factors: {sorted(unknown)}")
    cleaned: dict[str, Range] = {}
    for key, (low, high) in ranges.items():
        if low is None and high is None:
            continue
        if low is not None and high is not None and low > high:
            raise ValueError(f"{key}: minimum is above maximum")
        cleaned[key] = (low, high)
    return cleaned


def _distance_outside(value: float, bounds: Range) -> float:
    low, high = bounds
    if low is not None and value < low:
        return low - value
    if high is not None and value > high:
        return value - high
    return 0.0


def _commute_score(value: float, low: float, high: float) -> float:
    if high == low:
        return 100.0
    return max(0.0, min(100.0, (high - value) / (high - low) * 100.0))


def range_bounds(places: Sequence[PlaceInput]) -> dict[str, dict[str, float]]:
    """Min and max of each range factor over the candidate set. Used for UI hints."""
    candidates = [p for p in places if p.rush_min <= config.MAX_COMMUTE_CAP_MIN] or list(places)
    if not candidates:
        return {}
    result: dict[str, dict[str, float]] = {}
    for key, attr in config.RANGE_FIELDS.items():
        values = [getattr(p, attr) for p in candidates]
        result[key] = {"min": round(min(values), 1), "max": round(max(values), 1)}
    return result


def score_places(
    places: Sequence[PlaceInput],
    max_rush_min: float,
    weights: Mapping[str, float],
    ranges: Mapping[str, Range] | None = None,
    strict: bool = False,
    states: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Rank the places that fit within max_rush_min. Returns rows sorted best first.

    ranges: preferred (low, high) per range factor. strict=True drops places outside any range.
    states: only show places in these states (None means all). Scores are not affected.
    """
    cleaned_weights = _validate_weights(weights)
    cleaned_ranges = _clean_ranges(ranges or {})

    active = {"rush": cleaned_weights["rush"], "offpeak": cleaned_weights["offpeak"]}
    for key in cleaned_ranges:
        active[key] = cleaned_weights[key]
    total_weight = sum(active.values())
    if total_weight <= 0:
        raise ValueError("At least one factor with a weight above zero is needed")

    candidates = [p for p in places if p.rush_min <= config.MAX_COMMUTE_CAP_MIN]
    if not candidates:
        return []

    rush_range = (min(p.rush_min for p in candidates), max(p.rush_min for p in candidates))
    offpeak_range = (min(p.offpeak_min for p in candidates), max(p.offpeak_min for p in candidates))
    spreads = {}
    for key, attr in config.RANGE_FIELDS.items():
        values = [getattr(p, attr) for p in candidates]
        spreads[key] = max(values) - min(values)

    scored: list[dict[str, Any]] = []
    for place in candidates:
        if place.rush_min > max_rush_min:
            continue
        if states is not None and place.state not in states:
            continue

        components: dict[str, float] = {
            "rush": _commute_score(place.rush_min, *rush_range),
            "offpeak": _commute_score(place.offpeak_min, *offpeak_range),
        }
        out_of_range: list[str] = []
        for key, bounds in cleaned_ranges.items():
            distance = _distance_outside(getattr(place, config.RANGE_FIELDS[key]), bounds)
            if distance > 0:
                out_of_range.append(key)
            spread = spreads[key]
            if spread > 0:
                fraction = min(distance / spread, 1.0)
            else:
                fraction = 1.0 if distance > 0 else 0.0
            components[key] = 100.0 * (1.0 - fraction)

        if strict and out_of_range:
            continue

        total = sum(active[key] * components[key] for key in active) / total_weight
        scored.append(
            {
                "place_key": place.place_key,
                "name": place.name,
                "state": place.state,
                "county": place.county,
                "lat": place.lat,
                "lon": place.lon,
                "rush_min": round(place.rush_min, 1),
                "offpeak_min": round(place.offpeak_min, 1),
                "winter_low_f": round(place.winter_low_f, 1),
                "summer_high_f": round(place.summer_high_f, 1),
                "annual_snow_in": round(place.annual_snow_in, 1),
                "summer_rain_days": round(place.summer_rain_days, 1),
                "nearest_miles": round(place.nearest_miles, 2),
                "nearest_station": place.nearest_station,
                "nearest_operator": place.nearest_operator,
                "out_of_range": out_of_range,
                "drive_source": place.drive_source,
                "total_score": round(total, 1),
                "components": {k: round(v, 1) for k, v in components.items()},
            }
        )

    scored.sort(key=lambda row: row["total_score"], reverse=True)
    for index, row in enumerate(scored, start=1):
        row["rank"] = index
    return scored
