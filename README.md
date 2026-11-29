# Commute Calc

Ranks populated places in NJ, NY, PA, and CT by commute to central Mahwah, NJ, and by climate, based on your weather preferences.

- Places: any populated place within a 90-minute rush-hour drive. The slider narrows the list.
- Commute: offline estimates by default. Add a Google key to use typical weekday traffic.
- Weather: NOAA 1991–2020 normals, blended from the nearest stations.
- Train access: straight-line miles to the nearest commuter rail or Amtrak station (OpenStreetMap data).

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install flask requests python-dotenv pytest
```

## Build the data (one time, needs internet)

```bash
.venv/bin/python -m scripts.build_places
.venv/bin/python -m scripts.build_climate
.venv/bin/python -m scripts.build_rail
```

This writes `data/places.csv` and `data/climate.csv`. Raw downloads go to `data/raw/` and are not committed.

## Google drive times (optional)

Put your key in `.env` at the project root, with no quotes:

```
GOOGLE_MAPS_API_KEY=your-key-here
```

The key must be a Google Maps Platform key, and the Distance Matrix API must be enabled for it, with billing turned on. If the request fails, the app keeps the offline estimate for that place and marks it.

## Run

```bash
.venv/bin/python -m commute_calc.app
```

Open http://127.0.0.1:5000.

## Test

```bash
.venv/bin/python -m pytest -q
```

Tests use fixture data and a fake HTTP client. They never call Google or NOAA.

## Layout

- `commute_calc/` — app code (config, geo, drive time, scoring, data loading, service, Flask app)
- `scripts/` — data builders
- `templates/index.html` — the page
- `data/` — built CSVs and caches
- `docs/superpowers/` — design spec and implementation plan
