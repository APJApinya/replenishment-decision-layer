"""Replenishment policies. Week 1 has the simple baseline rule only."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
import pandas as pd

from .forecast import Forecaster, MovingAverageWeekday


class Policy(Protocol):
    name: str

    def target_stock(self, history: np.ndarray, review_date: pd.Timestamp,
                     review_period_days: int, lead_time_days: int) -> np.ndarray: ...

    def reason(self, item_idx: int, target: float, position: float) -> str: ...


@dataclass
class CoverWeeksPolicy:
    """Baseline: "reorder to cover X weeks" of forecast sales.

    This is the rule many planners use in a spreadsheet. It ignores lead time,
    review cycle and stock-outs on purpose, because that is the benchmark the
    decision layer has to beat.
    """

    weeks: float
    forecaster: Forecaster = None

    def __post_init__(self):
        if self.forecaster is None:
            self.forecaster = MovingAverageWeekday(28)
        self.name = f"cover_{self.weeks:g}w"

    def target_stock(self, history, review_date, review_period_days, lead_time_days):
        days = int(round(self.weeks * 7))
        future = pd.date_range(review_date, periods=days, freq="D")
        return self.forecaster.predict(history, future).sum(axis=0)

    def reason(self, item_idx, target, position):
        return (f"Cover {self.weeks:g} weeks of recent sales: target {target:.0f}, "
                f"have {position:.0f} on hand and on order")
