"""The allocation engine: a policy that plans each store to its own calendar.

For each review it
  1. corrects past sales for days the shelf was empty (censoring.py),
  2. forecasts with any Forecaster, leaning on similar items for new ones
     (coldstart.py),
  3. covers demand until the next order can arrive: review cycle + lead time,
  4. picks quantities under pack, MOQ and capacity (allocate.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .allocate import allocate
from .censoring import correct_stockouts
from .coldstart import similar_item_prior
from .config import load_yaml
from .demand import DemandDistribution
from .forecast import Forecaster, MovingAverageWeekday
from .policies import Decision, ReviewContext

LOOKBACK_DAYS = 91
RATE_DAYS = 28


class AllocationEngine:
    def __init__(self, forecaster: Forecaster | None = None, name: str = "engine", **settings):
        cfg = {**load_yaml("engine.yaml"), **settings}
        self.forecaster = forecaster or MovingAverageWeekday(28)
        self.name = name
        self.service_level = float(cfg["service_level"])
        self.display_minimum = float(cfg["display_minimum"])
        self.display_min_rate = float(cfg["display_min_rate"])
        self.correct = bool(cfg["correct_stockouts"])
        self.cold_start_days = int(cfg["cold_start_days"])
        self.similar_items = int(cfg["similar_items"])
        self.launch_factor = float(cfg["launch_factor"])
        self.capacity_rule = cfg["capacity_rule"]

    def decide(self, ctx: ReviewContext) -> Decision:
        cover_days = ctx.review_period_days + ctx.lead_time_days
        demand, info = self.demand_over(ctx, cover_days)
        orderable = ctx.listed_now
        display = np.where(info["daily_rate"] >= self.display_min_rate, self.display_minimum, 0)
        a = allocate(demand, ctx.position, ctx.case_pack, ctx.moq, ctx.capacity_units,
                     self.service_level, orderable, display, self.capacity_rule)
        info.update(
            cover_days=np.full(len(ctx.position), cover_days),
            expected_demand=demand.mean,
            stockout_risk_if_no_order=demand.prob_at_least(ctx.position + 1),
            ideal_qty=a.ideal_qty,
            qty_before_capacity=a.unconstrained,
            skipped_moq=a.skipped_moq,
            display_fill=a.display_fill,
        )
        return Decision(qty=a.qty, raw_qty=a.ideal_qty,
                        target=ctx.position + a.ideal_qty,
                        capacity_bound=a.capacity_bound, trace=info)

    def demand_over(self, ctx: ReviewContext, days: int) -> tuple[DemandDistribution, dict]:
        """Demand distribution over the next `days`, plus what drove it."""
        sales = ctx.history[-LOOKBACK_DAYS:]
        listed = ctx.listed[-LOOKBACK_DAYS:]
        sold_out = ctx.sold_out[-LOOKBACK_DAYS:]
        weekday = np.asarray((ctx.date.weekday() - np.arange(len(sales), 0, -1)) % 7)
        corrected = correct_stockouts(sales, sold_out, listed, weekday) if self.correct else sales

        future = pd.date_range(ctx.date, periods=days, freq="D")
        mean = self.forecaster.predict(corrected, future).sum(axis=0)

        # New items: blend own sales with similar items, by days on sale.
        n_listed = ctx.listed.sum(axis=0)
        new = ctx.listed_now & (n_listed < self.cold_start_days)
        n_recent = listed[-RATE_DAYS:].sum(axis=0)
        rate = np.divide(corrected[-RATE_DAYS:].sum(axis=0), n_recent,
                         out=np.zeros(len(mean)), where=n_recent > 0)
        rate_var = rate / np.maximum(n_recent, 1)
        if new.any():
            a, b = similar_item_prior(rate, ctx.listed_now & ~new, ctx.dept, ctx.price,
                                      self.similar_items, wanted=new)
            a = a * self.launch_factor
            own_days = np.minimum(n_listed, len(corrected))
            own = (corrected * listed).sum(axis=0)
            post_a, post_b = a + own, b + own_days
            rate = np.where(new, post_a / post_b, rate)
            rate_var = np.where(new, post_a / post_b ** 2, rate_var)
            mean = np.where(new, rate * days, mean)

        # Variance: day-to-day noise plus not knowing the true rate.
        var = mean * self._dispersion(corrected, listed, new) + rate_var * days ** 2
        raw_rate = np.divide(sales[-RATE_DAYS:].sum(axis=0), n_recent,
                             out=np.zeros(len(mean)), where=n_recent > 0)
        return DemandDistribution(mean, var), {
            "daily_rate": mean / days,
            "recorded_rate": raw_rate,
            "days_sold_out": (sold_out & listed)[-RATE_DAYS:].sum(axis=0),
            "new_item": new,
        }

    @staticmethod
    def _dispersion(sales, listed, new) -> np.ndarray:
        """Variance-to-mean ratio of weekly sales, pulled toward the store's."""
        n = len(sales) // 7 * 7
        if n < 28:
            return np.full(sales.shape[1], 1.5)
        weekly = sales[-n:].reshape(-1, 7, sales.shape[1]).sum(axis=1)
        full = listed[-n:].all(axis=0) & ~new
        m, v = weekly.mean(axis=0), weekly.var(axis=0, ddof=1)
        ok = full & (m > 0)
        if not ok.any():
            return np.full(sales.shape[1], 1.5)
        store = v[ok].sum() / m[ok].sum()
        own = np.divide(v, m, out=np.full(len(m), store), where=ok)
        w = len(weekly) / (len(weekly) + 13)
        return np.maximum(np.where(ok, w * own + (1 - w) * store, store), 1.0)
