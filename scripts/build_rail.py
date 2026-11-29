"""Build commuter rail data: stations (OpenStreetMap) and per-place distance to the nearest station.

- Stations: OpenStreetMap via the Overpass API, filtered to commuter and Amtrak operators.
- Per place: straight-line miles to the nearest station of any of those operators.

Outputs:
    data/rail_stations.csv
    data/rail.csv

Run from the project root, after build_places:
    python -m scripts.build_rail
"""

from __future__ import annotations

import csv
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from commute_calc import config
from commute_calc.geo import haversine_miles

# Public Overpass servers; tried in order, with retries, because they are often busy.
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
ATTEMPTS_PER_SERVER = 3
USER_AGENT = "commute-calc/0.1 (local personal project)"
RAW_DIR = config.DATA_DIR / "raw" / "rail"
STATIONS_CSV = config.DATA_DIR / "rail_stations.csv"
RAIL_CSV = config.DATA_DIR / "rail.csv"

# (south, west, north, east). Two boxes cover NJ, NY, and CT near the 90-minute area.
BOXES = {
    "nj_ny": (40.3, -75.0, 41.9, -73.4),
    "ct": (40.9, -73.6, 41.8, -71.8),
}
OPERATOR_PATTERN = "NJ ?Transit|New Jersey Transit|Metro-North|Long Island Rail Road|LIRR|Amtrak|Shore Line East"

STATION_FIELDS = ["station_id", "name", "operator", "lat", "lon"]
RAIL_FIELDS = ["place_key", "nearest_miles", "nearest_station", "nearest_operator"]


@dataclass(frozen=True)
class Station:
    station_id: str
    name: str
    operator: str
    lat: float
    lon: float


def overpass_query(south: float, west: float, north: float, east: float) -> str:
    box = f"({south},{west},{north},{east})"
    return f"""[out:json][timeout:200];
(
  node["railway"="station"]["operator"~"{OPERATOR_PATTERN}",i]{box};
  way["railway"="station"]["operator"~"{OPERATOR_PATTERN}",i]{box};
  node["railway"="station"]["network"~"{OPERATOR_PATTERN}",i]{box};
  way["railway"="station"]["network"~"{OPERATOR_PATTERN}",i]{box};
);
out center tags;"""


def fetch_box(name: str, bbox: tuple[float, float, float, float]) -> dict:
    cache = RAW_DIR / f"{name}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    query = overpass_query(*bbox)
    last_error: Exception | None = None
    for url in OVERPASS_URLS:
        for attempt in range(1, ATTEMPTS_PER_SERVER + 1):
            try:
                response = requests.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": USER_AGENT},
                    timeout=240,
                )
                response.raise_for_status()
                body = response.json()
            except (requests.RequestException, ValueError) as error:
                last_error = error
                time.sleep(10 * attempt)
                continue
            cache.write_text(json.dumps(body))
            return body
    raise RuntimeError(f"Overpass failed for {name}: {last_error}")


def normalize_operator(raw: str) -> str:
    if re.search(r"NJ ?Transit|New Jersey Transit", raw, re.I):
        return "NJ Transit"
    if re.search(r"Metro-North", raw, re.I):
        return "Metro-North"
    if re.search(r"Long Island Rail Road|LIRR", raw, re.I):
        return "LIRR"
    if re.search(r"Amtrak", raw, re.I):
        return "Amtrak"
    if re.search(r"Shore Line East", raw, re.I):
        return "Shore Line East"
    return raw or "unknown"


def parse_stations(elements: list[dict]) -> list[Station]:
    stations: dict[str, Station] = {}
    for element in elements:
        tags = element.get("tags", {})
        if "lat" in element:
            lat, lon = element["lat"], element["lon"]
        elif "center" in element:
            lat, lon = element["center"]["lat"], element["center"]["lon"]
        else:
            continue
        raw_operator = tags.get("operator") or tags.get("network") or ""
        station_id = f"{element['type']}/{element['id']}"
        stations[station_id] = Station(
            station_id=station_id,
            name=tags.get("name", "(unnamed)"),
            operator=normalize_operator(raw_operator),
            lat=lat,
            lon=lon,
        )
    return list(stations.values())


def build_rail_rows(places: list[dict[str, str]], stations: list[Station]) -> list[dict]:
    rows = []
    for place in places:
        lat, lon = float(place["lat"]), float(place["lon"])
        nearest_miles, nearest = min(
            ((haversine_miles(lat, lon, s.lat, s.lon), s) for s in stations),
            key=lambda pair: pair[0],
        )
        rows.append(
            {
                "place_key": place["place_key"],
                "nearest_miles": f"{nearest_miles:.2f}",
                "nearest_station": nearest.name,
                "nearest_operator": nearest.operator,
            }
        )
    return rows


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    elements: list[dict] = []
    for name, bbox in BOXES.items():
        body = fetch_box(name, bbox)
        elements.extend(body.get("elements", []))

    stations = parse_stations(elements)
    write_csv(
        STATIONS_CSV,
        STATION_FIELDS,
        [
            {
                "station_id": s.station_id,
                "name": s.name,
                "operator": s.operator,
                "lat": f"{s.lat:.6f}",
                "lon": f"{s.lon:.6f}",
            }
            for s in stations
        ],
    )

    with config.PLACES_CSV.open() as handle:
        places = list(csv.DictReader(handle))
    rows = build_rail_rows(places, stations)
    write_csv(RAIL_CSV, RAIL_FIELDS, rows)
    print(f"Stations: {len(stations)}; wrote {len(rows)} place rows to {RAIL_CSV}")


if __name__ == "__main__":
    main()
