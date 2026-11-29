"""Flask web app: one page plus a JSON ranking API."""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Callable

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from commute_calc import config
from commute_calc.data import Dataset, MissingDataError, load_dataset
from commute_calc.drive_time import GoogleBackoff, HttpGet
from commute_calc.service import rank_places

TEMPLATE_DIR = config.ROOT / "templates"
WEIGHT_PARAMS = {f"w_{key}": key for key in config.DEFAULT_WEIGHTS}


def _optional_float(value: str | None) -> float | None:
    if value is None or value.strip() == "":
        return None
    return float(value)


def _parse_ranges(args) -> dict[str, tuple[float | None, float | None]]:
    ranges = {}
    for key in config.RANGE_FIELDS:
        low = _optional_float(args.get(f"{key}_min"))
        high = _optional_float(args.get(f"{key}_max"))
        if low is not None or high is not None:
            ranges[key] = (low, high)
    return ranges


def _parse_states(args) -> set[str] | None:
    """None means no state filter (all states). An empty value means no states are selected."""
    if "states" not in args:
        return None
    raw = args.get("states", "").strip()
    if raw == "":
        return set()
    states = {part.strip().upper() for part in raw.split(",") if part.strip()}
    unknown = states - set(config.STATES)
    if unknown:
        raise ValueError(f"Unknown states: {sorted(unknown)}")
    return states


def _parse_weights(args) -> dict[str, float]:
    weights = dict(config.DEFAULT_WEIGHTS)
    for param, key in WEIGHT_PARAMS.items():
        if param in args:
            weights[key] = float(args[param])
    return weights


def create_app(
    dataset_loader: Callable[[], Dataset] = load_dataset,
    api_key: str | None = None,
    cache_path: Path = config.DRIVE_CACHE_JSON,
    http_get: HttpGet = requests.get,
) -> Flask:
    load_dotenv(config.ROOT / ".env")
    if api_key is None:
        api_key = os.getenv("GOOGLE_MAPS_API_KEY", "")
    key = api_key.strip() or None

    app = Flask(__name__, template_folder=str(TEMPLATE_DIR))
    cached: dict[str, Dataset] = {}
    backoff = GoogleBackoff()

    def get_dataset() -> Dataset:
        if "data" not in cached:
            cached["data"] = dataset_loader()
        return cached["data"]

    @app.get("/")
    def index():
        groups = [
            {
                "title": title,
                "factors": [
                    {"key": key, "label": config.RANGE_LABELS[key], "weight": config.DEFAULT_WEIGHTS[key]}
                    for key in keys
                ],
            }
            for title, keys in config.RANGE_GROUPS.items()
        ]
        return render_template(
            "index.html",
            groups=groups,
            range_keys=list(config.RANGE_FIELDS),
            states=list(config.STATES),
            rush_weight=config.DEFAULT_WEIGHTS["rush"],
            offpeak_weight=config.DEFAULT_WEIGHTS["offpeak"],
            cap=config.MAX_COMMUTE_CAP_MIN,
        )

    @app.get("/api/stations")
    def api_stations():
        if not config.RAIL_STATIONS_CSV.exists():
            return jsonify({"stations": [], "error": "rail_stations.csv is missing; run python -m scripts.build_rail"})
        with config.RAIL_STATIONS_CSV.open(newline="") as handle:
            rows = [
                {
                    "name": row["name"],
                    "operator": row["operator"],
                    "lat": float(row["lat"]),
                    "lon": float(row["lon"]),
                }
                for row in csv.DictReader(handle)
            ]
        return jsonify({"stations": rows})

    @app.get("/api/rank")
    def api_rank():
        try:
            dataset = get_dataset()
        except MissingDataError as error:
            return jsonify({"error": str(error), "places": []}), 500

        try:
            max_minutes = float(request.args.get("max_minutes", 60))
            weights = _parse_weights(request.args)
            ranges = _parse_ranges(request.args)
            states = _parse_states(request.args)
        except ValueError as error:
            return jsonify({"error": f"Bad request: {error}"}), 400
        strict = request.args.get("strict", "") in ("1", "true", "on")

        try:
            payload = rank_places(
                dataset,
                max_minutes=max_minutes,
                weights=weights,
                ranges=ranges,
                strict=strict,
                states=states,
                api_key=key,
                cache_path=cache_path,
                http_get=http_get,
                backoff=backoff,
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify(payload)

    return app


if __name__ == "__main__":
    create_app().run(debug=True, port=5000)
