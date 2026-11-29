"""Load the checked-in place and climate files and join them."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from commute_calc import config
from commute_calc.scoring import PlaceInput


class MissingDataError(RuntimeError):
    """Raised when a required data file has not been built yet."""


@dataclass(frozen=True)
class Dataset:
    places: list[PlaceInput]  # offline drive times filled in, with climate
    skipped_no_climate: int


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise MissingDataError(
            f"{path.name} is missing. Run: python -m scripts.build_places && python -m scripts.build_climate"
        )
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def load_dataset(
    places_path: Path = config.PLACES_CSV,
    climate_path: Path = config.CLIMATE_CSV,
    rail_path: Path = config.RAIL_CSV,
) -> Dataset:
    place_rows = _read_csv(places_path)
    climate_by_key = {row["place_key"]: row for row in _read_csv(climate_path)}
    rail_by_key = {row["place_key"]: row for row in _read_csv(rail_path)}

    places: list[PlaceInput] = []
    skipped = 0
    for row in place_rows:
        climate = climate_by_key.get(row["place_key"])
        rail = rail_by_key.get(row["place_key"])
        if climate is None or rail is None:
            skipped += 1
            continue
        places.append(
            PlaceInput(
                place_key=row["place_key"],
                name=row["name"],
                state=row["state"],
                county=row["county"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                rush_min=float(row["rush_min"]),
                offpeak_min=float(row["offpeak_min"]),
                winter_low_f=float(climate["winter_low_f"]),
                summer_high_f=float(climate["summer_high_f"]),
                annual_snow_in=float(climate["annual_snow_in"]),
                summer_rain_days=float(climate["summer_rain_days"]),
                drive_source="estimated",
                station_id=climate["station_id"],
                nearest_miles=float(rail["nearest_miles"]),
                nearest_station=rail["nearest_station"],
                nearest_operator=rail["nearest_operator"],
            )
        )
    return Dataset(places=places, skipped_no_climate=skipped)
