"""Build data/places.csv: populated places in NJ/NY/PA/CT within the offline rush cutoff.

Sources (downloaded into data/raw/ on first run):
- GeoNames US.zip (populated places, feature class P)
- Census county gazetteer (county names)

Run from the project root:
    python -m scripts.build_places
"""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

import requests

from commute_calc import config
from commute_calc.drive_time import estimate_minutes
from commute_calc.geo import haversine_miles

RAW_DIR = config.DATA_DIR / "raw"
GEONAMES_URL = "https://download.geonames.org/export/dump/US.zip"
COUNTY_GAZ_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2023_Gazetteer/"
    "2023_Gaz_counties_national.zip"
)
COUNTY_GAZ_TXT = "2023_Gaz_counties_national.txt"

# GeoNames US.txt column indexes
GN_ID, GN_NAME, GN_LAT, GN_LON, GN_CLASS, GN_CODE, GN_STATE, GN_COUNTY = 0, 1, 4, 5, 6, 7, 10, 11

OUTPUT_COLUMNS = ["place_key", "name", "state", "county", "lat", "lon", "miles", "rush_min", "offpeak_min"]


def _download(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, timeout=300)
    response.raise_for_status()
    dest.write_bytes(response.content)
    return dest


def _read_zip_member(zip_path: Path, member: str) -> bytes:
    with zipfile.ZipFile(zip_path) as archive:
        return archive.read(member)


def load_county_names(gazetteer_bytes: bytes) -> dict[tuple[str, str], str]:
    """Map (USPS state, 3-digit county code) -> county name."""
    names: dict[tuple[str, str], str] = {}
    reader = csv.DictReader(io.StringIO(gazetteer_bytes.decode("utf-8")), delimiter="\t")
    reader.fieldnames = [name.strip() for name in reader.fieldnames or []]
    for row in reader:
        row = {k: (v or "").strip() for k, v in row.items()}
        geoid = row["GEOID"]
        state = row["USPS"]
        if state in config.STATES:
            names[(state, geoid[2:])] = row["NAME"]
    return names


def build_rows(geonames_bytes: bytes, county_names: dict[tuple[str, str], str]) -> list[dict]:
    rows: list[dict] = []
    for raw in geonames_bytes.decode("utf-8").splitlines():
        fields = raw.split("\t")
        if len(fields) < 12:
            continue
        if fields[GN_CLASS] != "P" or fields[GN_STATE] not in config.STATES:
            continue

        state = fields[GN_STATE]
        lat = float(fields[GN_LAT])
        lon = float(fields[GN_LON])
        miles = haversine_miles(lat, lon, config.WORK_LAT, config.WORK_LON)
        rush_min = estimate_minutes(miles, "rush")
        if rush_min > config.MAX_COMMUTE_CAP_MIN:
            continue

        county_code = fields[GN_COUNTY]
        county = county_names.get((state, county_code), county_code)
        rows.append(
            {
                "place_key": fields[GN_ID],
                "name": fields[GN_NAME],
                "state": state,
                "county": county,
                "lat": f"{lat:.5f}",
                "lon": f"{lon:.5f}",
                "miles": f"{miles:.2f}",
                "rush_min": f"{rush_min:.1f}",
                "offpeak_min": f"{estimate_minutes(miles, 'offpeak'):.1f}",
            }
        )
    rows.sort(key=lambda r: float(r["rush_min"]))
    return rows


def write_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    geonames_zip = _download(GEONAMES_URL, RAW_DIR / "US.zip")
    county_zip = _download(COUNTY_GAZ_URL, RAW_DIR / "counties.zip")

    county_names = load_county_names(_read_zip_member(county_zip, COUNTY_GAZ_TXT))
    geonames_bytes = _read_zip_member(geonames_zip, "US.txt")
    rows = build_rows(geonames_bytes, county_names)
    write_csv(rows, config.PLACES_CSV)
    print(f"Wrote {len(rows)} places to {config.PLACES_CSV}")


if __name__ == "__main__":
    main()
