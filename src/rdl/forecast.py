"""Baseline forecasts behind one swappable interface.

A forecaster takes the sales history (days x items, oldest first) and the
dates of the next `horizon` days, and returns expected daily units with the
same shape (horizon x items). The engine never looks inside it, so a better
model can replace these baselines without touching anything else.
"""
from __future__ import annotations

from typing import Protocol

import numpy as np
import pandas as pd


class Forecaster(Protocol):
    name: str

    def predict(self, history: np.ndarray, future_dates: pd.DatetimeIndex) -> np.ndarray: ...


class SeasonalNaive:
    """Same weekday last week, repeated."""

    name = "seasonal_naive"

    def predict(self, history: np.ndarray, future_dates: pd.DatetimeIndex) -> np.ndarray:
        h = len(future_dates)
        last_week = history[-7:]
        if len(last_week) < 7:
            last_week = np.vstack([np.zeros((7 - len(last_week), history.shape[1])), last_week])
        reps = int(np.ceil(h / 7))
        return np.tile(last_week, (reps, 1))[:h].astype(float)


class MovingAverageWeekday:
    """Mean of the last `window` days, shaped by a weekday profile.

    The weekday profile is pooled across all items in the store over the last
    `profile_weeks` weeks, because single items are too sparse to estimate it.
    """

    def __init__(self, window: int = 28, profile_weeks: int = 8):
        self.window = window
        self.profile_weeks = profile_weeks
        self.name = f"ma{window}_weekday"

    def predict(self, history: np.ndarray, future_dates: pd.DatetimeIndex) -> np.ndarray:
        level = history[-self.window:].mean(axis=0) if len(history) else np.zeros(history.shape[1])
        profile = self._weekday_profile(history, future_dates[0])
        idx = np.asarray(future_dates.weekday)
        return profile[idx][:, None] * level[None, :]

    def _weekday_profile(self, history: np.ndarray, first_future: pd.Timestamp) -> np.ndarray:
        n = min(len(history), self.profile_weeks * 7)
        n -= n % 7
        if n < 7:
            return np.ones(7)
        totals = history[-n:].sum(axis=1)
        # Weekday of each history row: the day before first_future is the last row.
        wd = (first_future.weekday() - np.arange(n, 0, -1)) % 7
        by_wd = np.bincount(wd, weights=totals, minlength=7)
        mean = by_wd.mean()
        return by_wd / mean if mean > 0 else np.ones(7)


FORECASTERS = {
    "seasonal_naive": SeasonalNaive,
    "ma28": lambda: MovingAverageWeekday(28),
}


def wape(actual: np.ndarray, pred: np.ndarray) -> float:
    denom = np.abs(actual).sum()
    return float(np.abs(actual - pred).sum() / denom) if denom else float("nan")
