"""The weekly plan as an engine policy, so it can run in the same backtest.

Same order step as the week 2 engine (pack, MOQ, capacity). What changes is the
demand behind it: recent sales x last year's week-on-week change, a buffer
taken from past plan misses, and facing added on top.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .allocate import allocate
from .censoring import correct_stockouts
from .config import load_yaml
from .engine import AllocationEngine
from .policies import Decision, ReviewContext
from .seasonality import last_year_dates
from .weekly_plan import PlanHistory

HISTORY_DAYS = 182


class PlanDemand:
    """Same questions as DemandDistribution, answered from past plan misses."""

    def __init__(self, plan: np.ndarray, outcomes: np.ndarray):
        self.mean, self.outcomes = plan, outcomes

    def take(self, i):
        return PlanDemand(self.mean[i], self.outcomes[i])

    def quantile(self, q):
        return np.ceil(np.quantile(self.outcomes, q, axis=1) - 1e-9)

    def prob_at_least(self, y):
        return (self.outcomes >= np.asarray(y)[:, None]).mean(axis=1)

    def expected_short(self, y):
        return np.maximum(self.outcomes - np.asarray(y)[:, None], 0).mean(axis=1)

    def expected_over(self, y):
        return np.maximum(np.asarray(y)[:, None] - self.outcomes, 0).mean(axis=1)


class PlanEngine(AllocationEngine):
    def __init__(self, chain_sales: pd.Series | None = None, events: pd.DataFrame | None = None,
                 name: str = "weekly plan", facing: float = 1, **settings):
        """chain_sales: daily units over all stores, for last year's shape.
        Only days before the review date are ever read. facing: units per item."""
        super().__init__(name=name, **settings)
        cfg = load_yaml("plan.yaml")
        self.base_days = 7 * int(cfg["base_weeks"])
        self.anchors = cfg["moving_holidays"]
        self.min_weeks, self.spread = cfg["min_similar_weeks"], cfg["fallback_spread"]
        self.chain_sales, self.events, self.facing = chain_sales, events, facing

    def growth(self, date: pd.Timestamp, days: int) -> float:
        """Last year's change from the base weeks to the days being planned."""
        if self.chain_sales is None:
            return 1.0
        d = pd.date_range(date - pd.Timedelta(days=self.base_days), periods=self.base_days + days)
        then = last_year_dates(d, self.events, self.anchors)
        known = self.chain_sales[self.chain_sales.index < date]
        s = known.reindex(then).to_numpy()
        if np.isnan(s).any():
            return 1.0
        return float(s[self.base_days:].mean() / s[:self.base_days].mean())

    def decide(self, ctx: ReviewContext) -> Decision:
        days = ctx.review_period_days + ctx.lead_time_days
        nb, info = self.demand_over(ctx, days)   # stock-out correction, new items, daily rate
        new = info["new_item"]
        g = self.growth(ctx.date, days)
        plan = np.where(new, nb.mean, nb.mean * g)

        outcomes = self._history(ctx, days).outcomes(plan)
        if new.any():  # no plan history of their own: keep the wider new-item range
            q = (np.arange(outcomes.shape[1]) + 0.5) / outcomes.shape[1]
            wide = nb.take(new)
            outcomes[new] = np.stack([wide.quantile(x) for x in q], axis=1)
        demand = PlanDemand(plan, outcomes)

        facing = np.where(ctx.listed_now & (info["daily_rate"] >= self.display_min_rate), self.facing, 0)
        # Facing stays on the shelf, so only stock above it can serve the plan.
        room = None if ctx.capacity_units is None else ctx.capacity_units - facing.sum()
        a = allocate(demand, ctx.position - facing, ctx.case_pack, ctx.moq, room,
                     self.service_level, ctx.listed_now, np.zeros(len(plan)), self.capacity_rule)
        info.update(cover_days=np.full(len(plan), days), growth=np.full(len(plan), g),
                    expected_demand=plan,
                    buffer=np.maximum(demand.quantile(self.service_level) - plan, 0), facing=facing,
                    stockout_risk_if_no_order=demand.prob_at_least(ctx.position + 1),
                    ideal_qty=a.ideal_qty, qty_before_capacity=a.unconstrained,
                    skipped_moq=a.skipped_moq, display_fill=a.display_fill)
        return Decision(a.qty, a.ideal_qty, ctx.position + a.ideal_qty, a.capacity_bound, info)

    def _history(self, ctx: ReviewContext, days: int) -> PlanHistory:
        """Replay the plan at earlier weekly reviews and compare with what sold."""
        sales, listed = ctx.history[-HISTORY_DAYS:], ctx.listed[-HISTORY_DAYS:]
        if self.correct:
            weekday = np.asarray((ctx.date.weekday() - np.arange(len(sales), 0, -1)) % 7)
            sales = correct_stockouts(sales, ctx.sold_out[-HISTORY_DAYS:], listed, weekday)
        total = np.vstack([np.zeros(sales.shape[1]), np.cumsum(sales, axis=0)])
        on = np.vstack([np.zeros(sales.shape[1]), np.cumsum(listed, axis=0)])
        plans, actuals = [], []
        for t in range(len(sales) - days, self.base_days - 1, -7):
            g = self.growth(ctx.date - pd.Timedelta(days=len(sales) - t), days)
            full = on[t + days] - on[t - self.base_days] == self.base_days + days
            plan = (total[t] - total[t - self.base_days]) / self.base_days * days * g
            plans.append(np.where(full, plan, np.nan))
            actuals.append(total[t + days] - total[t])
        if not plans:
            return PlanHistory([], [], self.min_weeks, self.spread)
        return PlanHistory(np.array(plans), np.array(actuals), self.min_weeks, self.spread)
