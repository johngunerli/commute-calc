import pytest

from commute_calc.geo import haversine_miles


def test_mahwah_to_newark_airport_is_about_28_miles():
    # Newark Liberty Airport: 40.6895, -74.1745
    miles = haversine_miles(41.0893, -74.1438, 40.6895, -74.1745)
    assert miles == pytest.approx(27.7, abs=0.5)


def test_zero_distance_for_same_point():
    assert haversine_miles(41.0, -74.0, 41.0, -74.0) == pytest.approx(0.0)
