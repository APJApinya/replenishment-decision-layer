"""The weekly sales plan and the stock each store should start the week with.

  normal sales = last week's sales, plus sales missed because sizes ran out,
                 without last week's campaign lift
  plan         = normal sales x target growth x price x campaign
  target stock = plan + buffer + facing
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .campaigns import estimate_uplift
from .config import load_yaml
from .demand import DemandDistribution
from .facing import facing_for_week, whole_units


def service_level(margin: float, leftover_loss: float) -> float:
    """Share of weeks worth covering: a missed sale loses the margin, a leftover
    unit loses the markdown."""
    return margin / (margin + leftover_loss)


def normal_sales(sales, in_stock_share=1.0, lift=1.0, max_inventory_factor: float = 2.0):
    """Sales in a normal week with every size on the shelf.

    in_stock_share: share of the size curve that was available over the week.
    """
    inventory = np.minimum(1 / np.maximum(in_stock_share, 1e-9), max_inventory_factor)
    return np.asarray(sales, dtype=float) * inventory / lift


def weekly_plan(sales, growth, price=1.0, campaign=1.0, in_stock_share=1.0, last_lift=1.0,
                max_inventory_factor: float = 2.0):
    return normal_sales(sales, in_stock_share, last_lift, max_inventory_factor) * growth * price * campaign


class PlanHistory:
    """How far actual sales went over or under plan, for buffers.

    "Similar weeks" are weeks with a plan of about the same size: within a
    factor of two, because a plan of 5 misses by more, in percent, than one of 500.
    """

    def __init__(self, plan, actual, min_weeks: int = 30, fallback_spread: float = 2.0):
        plan, actual = np.ravel(plan).astype(float), np.ravel(actual).astype(float)
        keep = np.isfinite(plan) & np.isfinite(actual) & (plan > 0)
        self.plan, self.actual = plan[keep], actual[keep]
        self.min_weeks, self.spread = min_weeks, fallback_spread
        self._band = self._bands(self.plan)

    @staticmethod
    def _bands(plan):
        return np.round(np.log2(np.maximum(plan, 0.25))).astype(int)

    def outcomes(self, plan, points: int = 99) -> np.ndarray:
        """Lines x points: evenly likely sales outcomes for each plan."""
        plan = np.asarray(plan, dtype=float)
        q = (np.arange(points) + 0.5) / points
        out = np.empty((len(plan), points))
        bands = self._bands(plan)
        for b in np.unique(bands):
            i, h = bands == b, self._band == b
            if h.sum() >= self.min_weeks:
                # Misses grow with the square root of the plan inside a band.
                miss = (self.actual[h] - self.plan[h]) / np.sqrt(self.plan[h])
                out[i] = plan[i, None] + np.quantile(miss, q) * np.sqrt(plan[i, None])
            else:
                d = DemandDistribution(plan[i], plan[i] * self.spread)
                out[i] = np.stack([d.quantile(x) for x in q], axis=1)
        return np.maximum(out, 0)

    def buffer(self, plan, level: float) -> np.ndarray:
        """Units over plan that cover `level` of similar weeks, never below zero."""
        plan = np.asarray(plan, dtype=float)
        out = self.outcomes(plan)
        return np.maximum(np.ceil(np.quantile(out, level, axis=1) - plan - 1e-9), 0)


def share_warehouse(need: np.ndarray, available: float) -> np.ndarray:
    """When the warehouse is short, every store gets the same share of its need."""
    need = np.maximum(np.round(np.asarray(need, dtype=float)), 0).astype(int)
    if need.sum() <= available:
        return need
    return whole_units(int(available), need)


def plan_lines(lines: pd.DataFrame, campaigns: pd.DataFrame, log: pd.DataFrame,
               history: pd.DataFrame, settings: dict | None = None) -> pd.DataFrame:
    """Plan one week from a planner's tables (see examples/weekly_plan/)."""
    cfg = settings or load_yaml("plan.yaml")
    out = lines.copy()
    unknown = set(out["campaign_id"].dropna()) - set(campaigns["campaign_id"])
    if unknown:
        raise ValueError(f"campaign not in the campaign plan: {', '.join(sorted(unknown))}")
    est = {c["campaign_id"]: estimate_uplift(c, log, cfg["campaigns"])
           for c in campaigns.to_dict("records")}
    pick = lambda f, none: [none if pd.isna(c) else f(est[c]) for c in out["campaign_id"]]
    out["campaign_uplift"] = pick(lambda e: e.uplift, 1.0)
    out["uplift_source"] = pick(lambda e: e.source, "")
    out["plan"] = np.round(weekly_plan(
        out["last_week_sales"], 1 + out["target_growth"], out["price_factor"],
        out["campaign_uplift"], out["sizes_in_stock"], out["last_week_uplift"],
        cfg["max_inventory_factor"]))

    past = PlanHistory(history["plan"], history["actual"], cfg["min_similar_weeks"],
                       cfg["fallback_spread"])
    level = out["item_type"].map({k: service_level(**v) for k, v in cfg["service"].items()})
    if level.isna().any():
        raise ValueError(f"item_type must be one of: {', '.join(cfg['service'])}")
    own = out.pop("buffer_override")
    out["buffer"] = 0.0
    for lv in level.unique():
        i = level == lv
        out.loc[i, "buffer"] = past.buffer(out.loc[i, "plan"], lv)
    out["buffer"] = own.fillna(out["buffer"])

    color = [out["style"], out["color"]]
    out["facing"] = facing_for_week(
        out["full_facing"], out["min_facing"], out["warehouse_units"],
        out.groupby(color)["plan"].transform("sum"), cfg["facing"]["full_cover_weeks"])
    out["target_stock"] = out["plan"] + out["buffer"] + out["facing"]
    out["need"] = (out["target_stock"] - out["stock_now"] - out["on_order"]).clip(lower=0)
    out["send"] = 0
    for _, g in out.groupby(color):
        out.loc[g.index, "send"] = share_warehouse(g["need"], g["warehouse_units"].iloc[0])
    out["reason"] = [_reason(r) for r in out.to_dict("records")]
    return out


def _reason(r: dict) -> str:
    text = f"Sold {r['last_week_sales']:.0f} last week"
    if r["sizes_in_stock"] < 1:
        text += f" with {r['sizes_in_stock']:.0%} of sizes in stock"
    if r["last_week_uplift"] != 1:
        text += f", during a x{r['last_week_uplift']:.1f} campaign"
    text += f". Target {r['target_growth']:+.0%}"
    if r["price_factor"] != 1:
        text += f", price x{r['price_factor']:.2f}"
    if r["uplift_source"] == "none":
        text += f", campaign {r['campaign_id']} has no similar past campaign: enter an uplift"
    elif r["uplift_source"]:
        text += f", campaign x{r['campaign_uplift']:.1f} ({r['uplift_source']})"
    text += (f": plan {r['plan']:.0f} + buffer {r['buffer']:.0f} + facing {r['facing']:.0f}"
             f" = {r['target_stock']:.0f}.")
    if r["send"] < r["need"]:
        text += f" Needs {r['need']:.0f}, but the warehouse is short, so send {r['send']:.0f}."
    else:
        text += f" Send {r['send']:.0f}."
    return text
