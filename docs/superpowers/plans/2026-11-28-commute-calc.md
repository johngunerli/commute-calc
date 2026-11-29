# Commute Calc Implementation Plan

> **For agentic workers:** Implement task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local web app that ranks populated places in NJ, NY, PA, and CT within a rush-hour drive of central Mahwah, NJ, using commute time and climate normals.

**Architecture:** Two build scripts produce checked-in data files (places, climate). A pure scoring module ranks rows. A drive-time provider returns offline estimates, or Google Distance Matrix times when `GOOGLE_MAPS_API_KEY` is set. A small Flask app serves a JSON API and one HTML page.

**Tech Stack:** Python 3.14, Flask, requests, python-dotenv, pytest.

## Global Constraints

- Max rush-hour commute the slider can set: 90 minutes.
- Mahwah workplace point: 41.0893, -74.1438.
- Weights (defaults, importance only): rush 30, off-peak 10, winter low 20, summer high 20, snow 20, rain days 10. Weather factors count only when the user sets a range for them.
- Humidity is represented by summer rain days (Jun–Aug days with >= 0.01 in precipitation) because NOAA 1991–2020 normals have no dew point.
- Weather preferences are user-set ranges. The app invents no weather model such as snow-day delay.
- Google key only from `.env` (`GOOGLE_MAPS_API_KEY`). Never committed.

## File Structure

- Create: `commute_calc/config.py` — constants (workplace, speeds, detour factor, weights, cutoff).
- Create: `commute_calc/geo.py` — haversine distance.
- Create: `commute_calc/drive_time.py` — offline estimator and Google Distance Matrix provider with disk cache.
- Create: `commute_calc/scoring.py` — pure ranking functions.
- Create: `commute_calc/data.py` — load places and climate CSVs.
- Create: `commute_calc/app.py` — Flask app: `/` page and `/api/rank`.
- Create: `scripts/build_places.py` — builds `data/places.csv` from GeoNames `US.txt` and Census county gazetteer.
- Create: `scripts/build_climate.py` — builds `data/climate.csv` from NOAA normals.
- Create: `templates/index.html` — the page.
- Create: `tests/test_geo.py`, `tests/test_drive_time.py`, `tests/test_scoring.py`, `tests/test_app.py`.

## Task 1: Config and geo helpers
- Produces: `haversine_miles(lat1, lon1, lat2, lon2) -> float`; constants in `config.py`.
- Tests: known distance Mahwah to Newark airport is about 28 miles (±0.5).

## Task 2: Offline drive-time estimator
- Produces: `estimate_minutes(miles: float, mode: str) -> float` where mode is `"rush"` or `"offpeak"`. Rush speed 35 mph, off-peak 45 mph, road detour 1.25.
- Tests: 90-minute rush estimate maps to about 42 straight-line miles; off-peak is always less than rush.

## Task 3: Places build script
- Produces: `data/places.csv` with columns `name, state, county, lat, lon, miles, rush_min, offpeak_min`, keeping only rows whose offline rush estimate is <= 90 minutes.
- Source: GeoNames `US.txt` (feature class P, states NJ/NY/PA/CT) and Census county gazetteer for county names.

## Task 4: Climate build script
- Produces: `data/climate.csv` with columns `place_key, station_id, station_miles, winter_low_f, summer_high_f, annual_snow_in, summer_rain_days`.
- Source: NOAA `normals-monthly/1991-2020/access/<station>.csv`; station list from `doc/inventory_30yr.txt`, filtered to NJ/NY/PA/CT.
- Nearest station with complete fields wins.

## Task 5: Scoring module
- Produces: `score_places(rows, max_rush_min, weights) -> list[dict]`. Filters by `max_rush_min`, scores 0–100 against the full 90-minute set, returns rank order.
- Tests: slider filter, weights changing the order, no scoring over places outside the cutoff.

## Task 6: Drive-time provider with Google fallback
- Produces: `get_drive_times(places, use_google: bool) -> dict[place_key, {rush_min, offpeak_min, source}]`.
- Google request failure keeps the offline estimate and marks `source="estimated"`.
- Tests use a fake HTTP client; no live calls.

## Task 7: Flask app and page
- Produces: `GET /api/rank?max_minutes=&w_rush=&...` returns ranked JSON with banner state. `GET /` serves the page.
- Tests: API with the fixture data.

## Task 8: Run instructions
- README with setup, data build commands, and how to add the `.env` key.
