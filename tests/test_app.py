from datetime import datetime

import pytest

from commute_calc import config
from commute_calc.app import create_app
from commute_calc.data import Dataset, MissingDataError
from commute_calc.scoring import PlaceInput

NOW = datetime(2026, 11, 28, 12, 0)


def place(key, rush, winter, summer=80.0, snow=30.0, rain=30.0):
    return PlaceInput(
        place_key=key,
        name=f"Town {key}",
        state="NJ",
        county="Bergen County",
        lat=41.0,
        lon=-74.0,
        rush_min=rush,
        offpeak_min=rush * 0.8,
        winter_low_f=winter,
        summer_high_f=summer,
        annual_snow_in=snow,
        summer_rain_days=rain,
        drive_source="estimated",
    )


DATASET = Dataset(
    places=[
        place("near", rush=15, winter=20),
        place("mid", rush=50, winter=30),
        place("far", rush=85, winter=28),
        place("too-far", rush=95, winter=35),
    ],
    skipped_no_climate=2,
)


def client_for(dataset=DATASET, api_key="", http_get=None, cache_path=None, tmp_path=None):
    # api_key="" means "no key", so tests never read the real .env key.
    app = create_app(
        dataset_loader=lambda: dataset,
        api_key=api_key,
        cache_path=cache_path or (tmp_path / "cache.json"),
        http_get=http_get or (lambda *a, **k: None),
    )
    app.config["TESTING"] = True
    return app.test_client()


def keys(payload):
    return [row["place_key"] for row in payload["places"]]


def test_index_page_renders(tmp_path):
    response = client_for(tmp_path=tmp_path).get("/")
    assert response.status_code == 200
    assert b"Commute Calc" in response.data
    assert b'id="max"' in response.data


def test_rank_respects_slider(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=60").get_json()
    assert set(keys(payload)) == {"near", "mid"}
    assert payload["skipped_no_climate"] == 2


def test_places_over_cap_never_returned_even_at_max_slider(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=999").get_json()
    assert "too-far" not in keys(payload)
    assert payload["max_minutes"] == config.MAX_COMMUTE_CAP_MIN


NO_WEATHER = "w_rush=100&w_offpeak=0&w_winter_low=0&w_summer_high=0&w_snow=0&w_rain_days=0"


def test_weights_and_ranges_change_order(tmp_path):
    client = client_for(tmp_path=tmp_path)
    commute = client.get(f"/api/rank?max_minutes=90&{NO_WEATHER}").get_json()
    weather = client.get(
        "/api/rank?max_minutes=90&w_rush=0&w_offpeak=0&w_winter_low=100"
        "&winter_low_min=29&winter_low_max=31"
    ).get_json()
    assert keys(commute) == ["near", "mid", "far"]  # shortest rush first
    assert keys(weather) == ["mid", "far", "near"]  # closest to a 29-31 winter low first


def test_blank_range_values_mean_no_limit(tmp_path):
    client = client_for(tmp_path=tmp_path)
    payload = client.get("/api/rank?max_minutes=90&winter_low_min=&winter_low_max=").get_json()
    assert payload["ranges"] == {}


def test_one_sided_range_is_accepted(tmp_path):
    payload = client_for(tmp_path=tmp_path).get(
        "/api/rank?max_minutes=90&winter_low_min=25"
    ).get_json()
    assert payload["ranges"] == {"winter_low": {"min": 25.0, "max": None}}
    out = {row["place_key"]: row["out_of_range"] for row in payload["places"]}
    assert out["near"] == ["winter_low"]  # winter low 20 is under 25
    assert out["mid"] == []


def test_strict_hides_places_outside_ranges(tmp_path):
    payload = client_for(tmp_path=tmp_path).get(
        "/api/rank?max_minutes=90&winter_low_min=25&strict=1"
    ).get_json()
    assert set(keys(payload)) == {"mid", "far"}
    assert payload["strict"] is True


def test_bounds_describe_the_data(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank").get_json()
    assert payload["bounds"]["winter_low"] == {"min": 20.0, "max": 30.0}


def test_min_above_max_is_400(tmp_path):
    response = client_for(tmp_path=tmp_path).get(
        "/api/rank?winter_low_min=40&winter_low_max=20"
    )
    assert response.status_code == 400


def test_non_numeric_range_is_400(tmp_path):
    response = client_for(tmp_path=tmp_path).get("/api/rank?snow_max=lots")
    assert response.status_code == 400


def test_banner_offline_when_no_key(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank").get_json()
    assert "offline estimates" in payload["banner"]
    assert payload["banner_kind"] == "offline"
    assert payload["google_enabled"] is False


def test_banner_partial_when_google_request_fails(tmp_path):
    class Denied:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"status": "REQUEST_DENIED", "error_message": "invalid key"}

    payload = client_for(
        api_key="KEY", http_get=lambda *a, **k: Denied(), tmp_path=tmp_path
    ).get("/api/rank?max_minutes=60").get_json()
    assert payload["banner_kind"] == "partial"
    assert all(row["drive_source"] == "estimated" for row in payload["places"])


def test_google_key_marks_google_rows(tmp_path):
    class Response:
        status_code = 200

        def __init__(self, body):
            self._body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self._body

    def http_get(url, params, timeout):
        origins = params["origins"].split("|")
        return Response(
            {
                "status": "OK",
                "rows": [
                    {"elements": [{"status": "OK", "duration": {"value": 1200}, "duration_in_traffic": {"value": 1200}}]}
                    for _ in origins
                ],
            }
        )

    payload = client_for(api_key="KEY", http_get=http_get, tmp_path=tmp_path).get("/api/rank?max_minutes=60").get_json()
    sources = {row["place_key"]: row["drive_source"] for row in payload["places"]}
    assert sources == {"near": "google", "mid": "google"}
    assert "typical weekday traffic" in payload["banner"]
    assert payload["banner_kind"] == "google"


def test_empty_result_gives_reason(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=5").get_json()
    assert payload["places"] == []
    assert "Raise the max commute" in payload["empty_reason"]


def test_bad_number_is_400(tmp_path):
    response = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=abc")
    assert response.status_code == 400


def test_negative_weight_is_400(tmp_path):
    response = client_for(tmp_path=tmp_path).get("/api/rank?w_rush=-5")
    assert response.status_code == 400


def test_missing_data_shows_error(tmp_path):
    def missing():
        raise MissingDataError("places.csv is missing")

    app = create_app(dataset_loader=missing, api_key=None, cache_path=tmp_path / "c.json")
    app.config["TESTING"] = True
    response = app.test_client().get("/api/rank")
    assert response.status_code == 500
    assert "places.csv is missing" in response.get_json()["error"]


def test_rows_include_coordinates_and_workplace_for_the_map(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=60").get_json()
    assert payload["workplace"]["lat"] == pytest.approx(config.WORK_LAT)
    assert payload["workplace"]["lon"] == pytest.approx(config.WORK_LON)
    row = payload["places"][0]
    assert row["lat"] == 41.0 and row["lon"] == -74.0


def test_stations_endpoint_returns_list(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/stations").get_json()
    assert "stations" in payload


def test_rank_range_for_train_access(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=90&rail_max=3").get_json()
    assert payload["ranges"] == {"rail": {"min": None, "max": 3.0}}


def test_states_param_filters_results(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?max_minutes=90&states=NJ").get_json()
    assert set(r["state"] for r in payload["places"]) <= {"NJ"}
    assert payload["states"] == ["NJ"]


def test_empty_states_param_returns_no_places(tmp_path):
    payload = client_for(tmp_path=tmp_path).get("/api/rank?states=").get_json()
    assert payload["places"] == []


def test_unknown_state_is_400(tmp_path):
    response = client_for(tmp_path=tmp_path).get("/api/rank?states=MA")
    assert response.status_code == 400
