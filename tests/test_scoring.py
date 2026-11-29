import pytest

from commute_calc import config
from commute_calc.scoring import PlaceInput, range_bounds, score_places


def make_place(key, rush, offpeak=None, winter=25.0, summer=80.0, snow=30.0, rain=30.0):
    return PlaceInput(
        place_key=key,
        name=f"Town {key}",
        state="NJ",
        county="Bergen County",
        lat=41.0,
        lon=-74.0,
        rush_min=rush,
        offpeak_min=offpeak if offpeak is not None else rush * 0.7,
        winter_low_f=winter,
        summer_high_f=summer,
        annual_snow_in=snow,
        summer_rain_days=rain,
        drive_source="estimated",
    )


FIXTURE = [
    make_place("a", rush=20, winter=30, summer=78, snow=10, rain=20),
    make_place("b", rush=50, winter=20, summer=85, snow=40, rain=40),
    make_place("c", rush=80, winter=28, summer=75, snow=20, rain=25),
    make_place("d", rush=95, winter=35, summer=70, snow=5, rain=15),  # over the 90 cap: never ranked
]

ZERO = {key: 0.0 for key in config.DEFAULT_WEIGHTS}


def only(**weights):
    return ZERO | weights


def by_key(rows):
    return {row["place_key"]: row for row in rows}


def test_slider_filters_out_places_over_max_rush():
    rows = score_places(FIXTURE, 60, config.DEFAULT_WEIGHTS)
    assert {row["place_key"] for row in rows} == {"a", "b"}


def test_places_over_cap_never_appear_even_with_slider_at_max():
    rows = score_places(FIXTURE, 999, config.DEFAULT_WEIGHTS)
    assert "d" not in [row["place_key"] for row in rows]


def test_ranks_are_sequential_and_scores_sorted_descending():
    rows = score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges={"winter_low": (25, None)})
    assert [row["rank"] for row in rows] == list(range(1, len(rows) + 1))
    totals = [row["total_score"] for row in rows]
    assert totals == sorted(totals, reverse=True)


def test_value_inside_range_scores_100_and_outside_falls_linearly():
    # Candidate winter lows are 30, 20, 28, so the spread is 10.
    rows = by_key(
        score_places(FIXTURE, 90, only(winter_low=1.0), ranges={"winter_low": (29, 31)})
    )
    assert rows["a"]["components"]["winter_low"] == 100.0  # 30 is inside 29..31
    assert rows["c"]["components"]["winter_low"] == 90.0  # 1 below the range: 1/10 of the spread
    assert rows["b"]["components"]["winter_low"] == 10.0  # 9 below the range: 9/10 of the spread
    assert rows["a"]["out_of_range"] == []
    assert rows["b"]["out_of_range"] == ["winter_low"]


def test_one_sided_range_only_limits_one_side():
    # Max snow 25. Candidate snowfall 10, 40, 20 -> spread 30; b is 15 over.
    rows = by_key(score_places(FIXTURE, 90, only(snow=1.0), ranges={"snow": (None, 25)}))
    assert rows["a"]["components"]["snow"] == 100.0
    assert rows["c"]["components"]["snow"] == 100.0
    assert rows["b"]["components"]["snow"] == 50.0


def test_weights_and_ranges_change_the_order():
    commute = score_places(FIXTURE, 90, only(rush=1.0))
    weather = score_places(FIXTURE, 90, only(winter_low=1.0), ranges={"winter_low": (29, 31)})
    assert [r["place_key"] for r in commute] == ["a", "b", "c"]  # shortest rush first
    assert [r["place_key"] for r in weather] == ["a", "c", "b"]  # closest to 29..31 first


def test_weather_weight_is_ignored_without_a_range():
    heavy_weather_weight = only(rush=1.0, winter_low=1000.0, snow=1000.0)
    rows = score_places(FIXTURE, 90, heavy_weather_weight)  # no ranges set
    assert [r["place_key"] for r in rows] == ["a", "b", "c"]
    assert all("winter_low" not in r["components"] for r in rows)


def test_strict_drops_places_outside_any_range():
    rows = score_places(
        FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges={"winter_low": (25, None)}, strict=True
    )
    assert {r["place_key"] for r in rows} == {"a", "c"}  # b has winter low 20
    loose = score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges={"winter_low": (25, None)})
    assert {r["place_key"] for r in loose} == {"a", "b", "c"}


def test_scores_use_full_candidate_set_not_slider_subset():
    ranges = {"winter_low": (29, 31)}
    wide = by_key(score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges=ranges))
    narrow = by_key(score_places(FIXTURE, 30, config.DEFAULT_WEIGHTS, ranges=ranges))
    assert wide["a"]["total_score"] == narrow["a"]["total_score"]


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        score_places(FIXTURE, 90, ZERO)  # no weight above zero
    with pytest.raises(ValueError):
        score_places(FIXTURE, 90, {**config.DEFAULT_WEIGHTS, "rush": -1})
    with pytest.raises(ValueError):
        score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges={"winter_low": (40, 20)})
    with pytest.raises(ValueError):
        score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, ranges={"humidity": (1, 2)})
    with pytest.raises(ValueError):
        score_places(FIXTURE, 90, {**ZERO, "winter_low": 5.0})  # weather weight but no range set


def test_empty_result_when_slider_cuts_everything():
    assert score_places(FIXTURE, 5, config.DEFAULT_WEIGHTS) == []


def test_identical_places_all_score_100():
    same = [make_place("x", rush=30), make_place("y", rush=30)]
    rows = score_places(same, 90, config.DEFAULT_WEIGHTS, ranges={"snow": (None, 10)})
    # Same snow for both, and it is over the range, but the spread is zero: both fully penalized equally.
    assert rows[0]["total_score"] == rows[1]["total_score"]
    rows = score_places(same, 90, config.DEFAULT_WEIGHTS, ranges={"snow": (None, 40)})
    assert all(row["total_score"] == 100.0 for row in rows)


def test_range_bounds_cover_the_candidate_set_only():
    bounds = range_bounds(FIXTURE)
    assert bounds["winter_low"] == {"min": 20.0, "max": 30.0}  # d (35) is over the cap
    assert bounds["snow"] == {"min": 10.0, "max": 40.0}


def test_train_distance_range_scores_like_other_ranges():
    # Miles to the nearest train: a, b, c are 1, 4, 9 miles away; the cap is 3 miles.
    places = [
        PlaceInput(**{**make_place(k, rush=r).__dict__, "nearest_miles": m})
        for k, r, m in [("a", 20, 1.0), ("b", 50, 4.0), ("c", 80, 9.0)]
    ]
    rows = by_key(score_places(places, 90, only(rail=1.0), ranges={"rail": (None, 3)}))
    assert rows["a"]["components"]["rail"] == 100.0
    assert rows["a"]["out_of_range"] == []
    assert rows["b"]["out_of_range"] == ["rail"]
    assert rows["c"]["components"]["rail"] < rows["b"]["components"]["rail"]


def test_train_range_strict_hides_far_places():
    places = [
        PlaceInput(**{**make_place(k, rush=r).__dict__, "nearest_miles": m})
        for k, r, m in [("a", 20, 1.0), ("b", 50, 4.0)]
    ]
    rows = score_places(places, 90, config.DEFAULT_WEIGHTS, ranges={"rail": (None, 3)}, strict=True)
    assert [r["place_key"] for r in rows] == ["a"]


def test_state_filter_hides_other_states_without_changing_scores():
    places = [
        PlaceInput(**{**make_place("a", rush=20).__dict__, "state": "NJ"}),
        PlaceInput(**{**make_place("b", rush=30).__dict__, "state": "NY"}),
    ]
    everything = by_key(score_places(places, 90, config.DEFAULT_WEIGHTS))
    only_ny = score_places(places, 90, config.DEFAULT_WEIGHTS, states={"NY"})
    assert [r["place_key"] for r in only_ny] == ["b"]
    assert only_ny[0]["total_score"] == everything["b"]["total_score"]


def test_empty_state_set_shows_nothing():
    assert score_places(FIXTURE, 90, config.DEFAULT_WEIGHTS, states=set()) == []
