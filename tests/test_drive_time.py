from datetime import datetime

import pytest

from commute_calc import config
from commute_calc.drive_time import (
    DriveTime,
    GoogleBackoff,
    drive_times_for,
    estimate_minutes,
    next_weekday_at,
    offline_drive_time,
)

NOW = datetime(2026, 11, 28, 12, 0)  # Saturday


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http error")

    def json(self):
        return self._body


def fake_google(rush_seconds, offpeak_seconds, status="OK", element_status="OK"):
    calls = []
    rush_at = next_weekday_at(8, NOW)

    def http_get(url, params, timeout):
        calls.append(params)
        origins = params["origins"].split("|")
        seconds = rush_seconds if params["departure_time"] == rush_at else offpeak_seconds
        return FakeResponse(
            {
                "status": status,
                "rows": [
                    {
                        "elements": [
                            {
                                "status": element_status,
                                "duration": {"value": seconds},
                                "duration_in_traffic": {"value": seconds},
                            }
                        ]
                    }
                    for _ in origins
                ],
            }
        )

    return http_get, calls


def test_estimate_rush_is_slower_than_offpeak():
    assert estimate_minutes(20, "rush") > estimate_minutes(20, "offpeak")


def test_ninety_rush_minutes_is_about_42_straight_line_miles():
    miles = 90 / 60 * config.RUSH_SPEED_MPH / config.ROAD_DETOUR_FACTOR
    assert estimate_minutes(miles, "rush") == pytest.approx(90.0)
    assert miles == pytest.approx(42.0, abs=0.5)


def test_offline_marks_source_estimated():
    result = offline_drive_time(41.0893, -74.1438)  # at the workplace
    assert result.source == "estimated"
    assert result.rush_min == pytest.approx(0.0, abs=0.1)


def test_google_success_uses_traffic_times(tmp_path):
    http_get, _ = fake_google(rush_seconds=3600, offpeak_seconds=1800)
    places = {"p1": (41.0, -74.0)}
    result = drive_times_for(places, True, "KEY", tmp_path / "c.json", http_get=http_get, now=NOW)
    assert result["p1"] == DriveTime(rush_min=60.0, offpeak_min=30.0, source="google")


def test_google_failure_keeps_offline_estimate(tmp_path):
    http_get, _ = fake_google(0, 0, status="REQUEST_DENIED")
    places = {"p1": (41.0, -74.0)}
    result = drive_times_for(places, True, "KEY", tmp_path / "c.json", http_get=http_get, now=NOW)
    assert result["p1"].source == "estimated"


def test_element_failure_keeps_offline_estimate(tmp_path):
    http_get, _ = fake_google(0, 0, element_status="ZERO_RESULTS")
    places = {"p1": (41.0, -74.0)}
    result = drive_times_for(places, True, "KEY", tmp_path / "c.json", http_get=http_get, now=NOW)
    assert result["p1"].source == "estimated"


def test_no_key_never_calls_google(tmp_path):
    http_get, calls = fake_google(3600, 1800)
    places = {"p1": (41.0, -74.0)}
    result = drive_times_for(places, True, None, tmp_path / "c.json", http_get=http_get, now=NOW)
    assert calls == []
    assert result["p1"].source == "estimated"


def test_cache_prevents_repeat_calls_same_day(tmp_path):
    http_get, calls = fake_google(3600, 1800)
    places = {"p1": (41.0, -74.0)}
    cache = tmp_path / "c.json"
    drive_times_for(places, True, "KEY", cache, http_get=http_get, now=NOW)
    first_call_count = len(calls)
    drive_times_for(places, True, "KEY", cache, http_get=http_get, now=NOW)
    assert len(calls) == first_call_count


def many_places(count):
    return {f"p{i}": (41.0 + i * 0.001, -74.0) for i in range(count)}


def test_first_failed_batch_stops_further_requests(tmp_path):
    http_get, calls = fake_google(0, 0, status="REQUEST_DENIED")
    backoff = GoogleBackoff()
    drive_times_for(many_places(60), True, "KEY", tmp_path / "c.json", http_get=http_get, now=NOW, backoff=backoff)
    assert len(calls) == 1  # 60 places is 3 batches, but only the first was attempted
    assert backoff.active()


def test_backoff_blocks_new_google_requests_until_cooldown_ends(tmp_path):
    http_get, calls = fake_google(0, 0, status="REQUEST_DENIED")
    clock = {"now": 100.0}
    backoff = GoogleBackoff(cooldown_seconds=300, clock=lambda: clock["now"])
    places = many_places(3)
    cache = tmp_path / "c.json"

    drive_times_for(places, True, "KEY", cache, http_get=http_get, now=NOW, backoff=backoff)
    assert len(calls) == 1

    clock["now"] = 200.0  # still inside the cooldown
    result = drive_times_for(places, True, "KEY", cache, http_get=http_get, now=NOW, backoff=backoff)
    assert len(calls) == 1
    assert all(item.source == "estimated" for item in result.values())

    clock["now"] = 500.0  # cooldown over, so Google is tried again
    drive_times_for(places, True, "KEY", cache, http_get=http_get, now=NOW, backoff=backoff)
    assert len(calls) == 2


def test_cached_google_results_still_used_during_cooldown(tmp_path):
    good, _ = fake_google(3600, 1800)
    cache = tmp_path / "c.json"
    places = {"p1": (41.0, -74.0)}
    drive_times_for(places, True, "KEY", cache, http_get=good, now=NOW)

    backoff = GoogleBackoff()
    backoff.trip()
    bad, calls = fake_google(0, 0, status="REQUEST_DENIED")
    result = drive_times_for(places, True, "KEY", cache, http_get=bad, now=NOW, backoff=backoff)
    assert calls == []
    assert result["p1"].source == "google"
