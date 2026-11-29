"""Build data/climate.csv: NOAA 1991-2020 monthly normals for each place.

For each place, blends the IDW_NEIGHBORS nearest stations that have every field needed for
scoring (within STATION_SEARCH_MILES of the workplace). Station files are cached in data/raw/normals/.

Run from the project root, after build_places:
    python -m scripts.build_climate
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

import requests

from commute_calc import config
from commute_calc.geo import haversine_miles

NORMALS_URL = "https://www.ncei.noaa.gov/data/normals-monthly/1991-2020/access/{station}.csv"
INVENTORY_URL = "https://www.ncei.noaa.gov/data/normals-monthly/1991-2020/doc/inventory_30yr.txt"
RAW_DIR = config.DATA_DIR / "raw"
NORMALS_DIR = RAW_DIR / "normals"
INVENTORY_PATH = RAW_DIR / "inventory_30yr.txt"

# Only consider stations this close to the workplace. Places are within about 45 miles.
STATION_SEARCH_MILES = 70.0
# Blend this many nearest stations per place (inverse-distance weighted).
IDW_NEIGHBORS = 3
MIN_WEIGHT_MILES = 1.0
CLIMATE_FIELDS = ("winter_low_f", "summer_high_f", "annual_snow_in", "summer_rain_days")

WINTER_MONTHS = ("12", "01", "02")
SUMMER_MONTHS = ("06", "07", "08")
ALL_MONTHS = tuple(f"{m:02d}" for m in range(1, 13))

INVENTORY_RE = re.compile(
    r"^(\S+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(\S{2})\s+(.*)$"
)
OUTPUT_COLUMNS = [
    "place_key",
    "station_id",
    "station_miles",
    "winter_low_f",
    "summer_high_f",
    "annual_snow_in",
    "summer_rain_days",
]


@dataclass(frozen=True)
class Station:
    station_id: str
    lat: float
    lon: float
    state: str


def _download(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    dest.write_bytes(response.content)
    return dest


def parse_inventory(text: str) -> list[Station]:
    stations: list[Station] = []
    for line in text.splitlines():
        match = INVENTORY_RE.match(line.strip())
        if not match:
            continue
        station_id, lat, lon, _elev, state, _name = match.groups()
        if state in config.STATES:
            stations.append(Station(station_id, float(lat), float(lon), state))
    return stations


def nearby_stations(stations: list[Station]) -> list[Station]:
    return [
        s
        for s in stations
        if haversine_miles(s.lat, s.lon, config.WORK_LAT, config.WORK_LON) <= STATION_SEARCH_MILES
    ]


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value.strip())
    except ValueError:
        return None
    # NOAA uses 999.x and -9999 style codes for missing data.
    if abs(number) >= 990:
        return None
    return number


def station_metrics(csv_bytes: bytes) -> dict[str, float] | None:
    """Winter low, summer high, annual snow, summer rain days. None if any is missing."""
    monthly: dict[str, dict[str, str]] = {}
    for row in csv.DictReader(csv_bytes.decode("utf-8").splitlines()):
        row = {k.strip('"'): v for k, v in row.items() if k}
        month = (row.get("month") or "").strip()
        if month in ALL_MONTHS and (row.get("day") or "").strip() == "99":
            monthly[month] = row

    def series(column: str, months: tuple[str, ...]) -> list[float] | None:
        values = []
        for month in months:
            if month not in monthly:
                return None
            value = _number(monthly[month].get(column))
            if value is None:
                return None
            values.append(value)
        return values

    tmin = series("MLY-TMIN-NORMAL", WINTER_MONTHS)
    tmax = series("MLY-TMAX-NORMAL", SUMMER_MONTHS)
    snow = series("MLY-SNOW-NORMAL", ALL_MONTHS)
    rain_days = series("MLY-PRCP-AVGNDS-GE001HI", SUMMER_MONTHS)
    if None in (tmin, tmax, snow, rain_days):
        return None

    return {
        "winter_low_f": sum(tmin) / len(tmin),
        "summer_high_f": sum(tmax) / len(tmax),
        "annual_snow_in": sum(snow),
        "summer_rain_days": sum(rain_days),
    }


def load_station_metrics(stations: list[Station]) -> dict[str, dict[str, float]]:
    metrics: dict[str, dict[str, float]] = {}
    for station in stations:
        path = _download(
            NORMALS_URL.format(station=station.station_id),
            NORMALS_DIR / f"{station.station_id}.csv",
        )
        result = station_metrics(path.read_bytes())
        if result is not None:
            metrics[station.station_id] = result
    return metrics


def interpolate(
    place_lat: float,
    place_lon: float,
    stations: list[Station],
    metrics: dict[str, dict[str, float]],
) -> tuple[Station, float, dict[str, float]] | None:
    """Inverse-distance-weighted blend of the nearest stations.

    Returns (nearest station, its distance in miles, blended metrics). Blending avoids
    giving every town the exact same weather as its closest station.
    """
    ranked = sorted(
        (
            (haversine_miles(place_lat, place_lon, s.lat, s.lon), s)
            for s in stations
            if s.station_id in metrics
        ),
        key=lambda pair: pair[0],
    )[:IDW_NEIGHBORS]
    if not ranked:
        return None

    weights = [1.0 / max(miles, MIN_WEIGHT_MILES) ** 2 for miles, _ in ranked]
    total = sum(weights)
    blended = {
        field: sum(w * metrics[s.station_id][field] for w, (_, s) in zip(weights, ranked)) / total
        for field in CLIMATE_FIELDS
    }
    nearest_miles, nearest = ranked[0]
    return nearest, nearest_miles, blended


def build_rows(
    places: list[dict[str, str]],
    stations: list[Station],
    metrics: dict[str, dict[str, float]],
) -> tuple[list[dict], list[str]]:
    rows: list[dict] = []
    skipped: list[str] = []
    for place in places:
        result = interpolate(float(place["lat"]), float(place["lon"]), stations, metrics)
        if result is None:
            skipped.append(place["place_key"])
            continue
        station, miles, m = result
        rows.append(
            {
                "place_key": place["place_key"],
                "station_id": station.station_id,
                "station_miles": f"{miles:.2f}",
                "winter_low_f": f"{m['winter_low_f']:.1f}",
                "summer_high_f": f"{m['summer_high_f']:.1f}",
                "annual_snow_in": f"{m['annual_snow_in']:.1f}",
                "summer_rain_days": f"{m['summer_rain_days']:.1f}",
            }
        )
    return rows, skipped


def main() -> None:
    inventory_path = _download(INVENTORY_URL, INVENTORY_PATH)
    stations = nearby_stations(parse_inventory(inventory_path.read_text()))
    metrics = load_station_metrics(stations)

    with config.PLACES_CSV.open() as handle:
        places = list(csv.DictReader(handle))

    rows, skipped = build_rows(places, stations, metrics)
    config.CLIMATE_CSV.parent.mkdir(parents=True, exist_ok=True)
    with config.CLIMATE_CSV.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Stations in range: {len(stations)}, with complete normals: {len(metrics)}")
    print(f"Wrote {len(rows)} places to {config.CLIMATE_CSV}; skipped (no station): {len(skipped)}")


if __name__ == "__main__":
    main()
