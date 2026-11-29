"""Project constants. Change values here, not in the modules that use them."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
PLACES_CSV = DATA_DIR / "places.csv"
CLIMATE_CSV = DATA_DIR / "climate.csv"
DRIVE_CACHE_JSON = DATA_DIR / "drive_cache.json"
RAIL_CSV = DATA_DIR / "rail.csv"
RAIL_STATIONS_CSV = DATA_DIR / "rail_stations.csv"

# Workplace: central Mahwah, NJ
WORK_LAT = 41.0893
WORK_LON = -74.1438
WORK_NAME = "Mahwah, NJ"

# Places are populated places in these states.
STATES = ("NJ", "NY", "PA", "CT")

# Hard cap on the slider and the candidate set (rush-hour minutes).
MAX_COMMUTE_CAP_MIN = 90

# Offline drive-time model (straight-line miles -> minutes)
ROAD_DETOUR_FACTOR = 1.25
RUSH_SPEED_MPH = 35.0
OFFPEAK_SPEED_MPH = 45.0

# How much each factor matters (relative importance; normalized in scoring).
# Range factors (weather and train access) only count when you set a range for them.
DEFAULT_WEIGHTS = {
    "rush": 30.0,
    "offpeak": 10.0,
    "winter_low": 20.0,
    "summer_high": 20.0,
    "snow": 20.0,
    "rain_days": 10.0,
    "rail": 10.0,
}

# Factors the user sets a preferred range for, and the PlaceInput field behind each.
# All distances and weather values are compared against the range the same way.
RANGE_FIELDS = {
    "winter_low": "winter_low_f",
    "summer_high": "summer_high_f",
    "snow": "annual_snow_in",
    "rain_days": "summer_rain_days",
    "rail": "nearest_miles",
}

RANGE_LABELS = {
    "winter_low": "Winter low (°F, Dec–Feb avg)",
    "summer_high": "Summer high (°F, Jun–Aug avg)",
    "snow": "Snowfall (inches per year)",
    "rain_days": "Summer rain days (Jun–Aug)",
    "rail": "Straight-line miles to the nearest commuter train station",
}

# Groups shown on the page, in order.
RANGE_GROUPS = {
    "Weather": ["winter_low", "summer_high", "snow", "rain_days"],
    "Train access": ["rail"],
}

# Google Distance Matrix: weekday departure times (Unix seconds set at request time).
GOOGLE_DISTANCE_MATRIX_URL = "https://maps.googleapis.com/maps/api/distancematrix/json"
GOOGLE_BATCH_SIZE = 25
