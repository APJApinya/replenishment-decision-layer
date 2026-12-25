"""Policy interface and the simple baseline rule. The engine is in engine.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import pandas as pd

from .constraints import apply_constraints
from .forecast import Forecaster, MovingAverageWeekday


@dataclass
class ReviewContext:
    """What a planner can see on a review day. Arrays are per item, or days x items."""

    date: pd.Timestamp
    review_period_days: int
    lead_time_days: int
    history: np.ndarray      # units sold, oldest first
    sold_out: np.ndarray     # True where the day ended with no stock
    listed: np.ndarray       # True where the item was in the store's range
    listed_now: np.ndarray
    position: np.ndarray     # on hand + on order
    case_pack: np.ndarray
    moq: np.ndarray
    capacity_units: int | None
    dept: np.ndarray
    price: np.ndarray


@dataclass
class Decision:
    qty: np.ndarray
    raw_qty: np.ndarray
    target: np.ndarray
    capacity_bound: bool
    trace: dict = field(default_factory=dict)  # per-item arrays behind the quantity


class Policy(Protocol):
    name: str

    def decide(self, ctx: ReviewContext) -> Decision: ...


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

    def decide(self, ctx: ReviewContext) -> Decision:
        target = self.target_stock(ctx.history, ctx.date, ctx.review_period_days,
                                   ctx.lead_time_days)
        raw = np.maximum(target - ctx.position, 0)
        order = apply_constraints(raw, ctx.case_pack, ctx.moq, ctx.position, ctx.capacity_units)
        return Decision(order.qty, raw, target, order.capacity_bound)

    def reason(self, item_idx, target, position):
        return (f"Cover {self.weeks:g} weeks of recent sales: target {target:.0f}, "
                f"have {position:.0f} on hand and on order")
