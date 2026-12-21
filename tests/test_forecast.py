import numpy as np
import pandas as pd

from rdl.forecast import MovingAverageWeekday, SeasonalNaive, wape


def test_seasonal_naive_repeats_last_week():
    hist = np.arange(14, dtype=float).reshape(14, 1)
    future = pd.date_range("2016-01-04", periods=10)
    out = SeasonalNaive().predict(hist, future)
    assert out[:, 0].tolist() == [7, 8, 9, 10, 11, 12, 13, 7, 8, 9]


def test_moving_average_flat_history_is_flat():
    hist = np.full((56, 3), 2.0)
    out = MovingAverageWeekday(28).predict(hist, pd.date_range("2016-01-04", periods=7))
    assert out.shape == (7, 3)
    assert np.allclose(out, 2.0)


def test_weekday_profile_aligns_with_dates():
    days = pd.date_range("2015-11-09", periods=56)  # starts on a Monday
    hist = np.where(days.weekday == 5, 8.0, 1.0)[:, None]  # Saturdays sell 8
    out = MovingAverageWeekday(28).predict(hist, pd.date_range(days[-1] + pd.Timedelta(days=1), periods=7))
    future = pd.date_range(days[-1] + pd.Timedelta(days=1), periods=7)
    sat = list(future.weekday).index(5)
    assert out[sat, 0] == out[:, 0].max()
    assert np.isclose(out[:, 0].sum(), hist[-7:, 0].sum())


def test_wape():
    assert wape(np.array([1.0, 1.0]), np.array([0.0, 2.0])) == 1.0
