"""The weekly sales plan and the stock each store should start the week with.

  normal sales = last week's sales, plus sales missed because sizes ran out,
                 without last week's campaign lift
  plan         = normal sales x target growth x price x campaign
  target stock = plan + buffer + facing
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .campaigns import estimate_uplift, impact_in_week, parse_date, weekly_impacts
from .config import load_yaml
from .demand import DemandDistribution
from .facing import facing_for_week, whole_units


def service_level(cost_of_goods: float, clearance_discount: float, max_level: float) -> float:
    """Share of weeks worth covering. A missed sale loses the margin. A leftover
    loses its cost less what it clears for, which is nothing if it clears above cost.
    All are shares of the full price. max_level caps the answer."""
    margin = 1 - cost_of_goods
    loss = max(cost_of_goods - (1 - clearance_discount), 0)
    return min(margin / (margin + loss), max_level)


def service_levels(service: dict) -> dict[str, float]:
    """The level per item type, from the settings in config/plan.yaml."""
    return {k: service_level(service["cost_of_goods"], d, service["max_level"])
            for k, d in service["clearance_discount"].items()}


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

    def similar_weeks(self, plan) -> np.ndarray:
        """How many past weeks had a plan of about the same size."""
        return np.array([(self._band == b).sum() for b in self._bands(np.asarray(plan, dtype=float))])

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
               history: pd.DataFrame, week, settings: dict | None = None) -> pd.DataFrame:
    """Plan the week starting on `week` from a planner's tables (examples/weekly_plan/)."""
    cfg = settings or load_yaml("plan.yaml")
    week = parse_date(week)
    out = lines.copy()
    unknown = set(out["campaign_id"].dropna()) - set(campaigns["campaign_id"])
    if unknown:
        raise ValueError(f"campaign not in the campaign sheet: {', '.join(sorted(unknown))}")
    now, before, source, nth = {}, {}, {}, {}
    for c in campaigns[campaigns["campaign_id"].isin(out["campaign_id"])].to_dict("records"):
        k = c["campaign_id"]
        # A campaign can't be its own evidence.
        e = estimate_uplift(c, log[log["campaign_id"] != k], cfg["campaigns"])
        fade = cfg["campaigns"]["fade"] if pd.isna(c["fade"]) else c["fade"]
        impacts = weekly_impacts(e.uplift, -(-c["days"] // 7), fade,
                                 [np.nan] + c["own"])
        now[k] = impact_in_week(c["start"], c["end"], impacts, week)
        before[k] = impact_in_week(c["start"], c["end"], impacts, week - pd.Timedelta(days=7))
        source[k] = e.source
        nth[k] = (week - c["start"]).days // 7 + 1 if c["start"] <= week <= c["end"] else np.nan
    ids = out["campaign_id"]
    out["campaign_uplift"] = ids.map(now).fillna(1.0).astype(float)
    out["last_week_uplift"] = ids.map(before).fillna(1.0).astype(float)
    # The planner's own number for this week or last week comes before the campaign sheet's.
    nothing = pd.Series(np.nan, index=out.index)
    typed = out.get("campaign_typed", nothing).astype(float)
    out["campaign_uplift"] = typed.fillna(out["campaign_uplift"])
    out["last_week_uplift"] = out.get("campaign_typed_before", nothing).astype(float).fillna(out["last_week_uplift"])
    out["campaign_week"] = ids.map(nth).astype(float)
    live = out["campaign_uplift"] != 1
    # As a list: a column without any campaign would otherwise be read as numbers, and refuse text.
    sources = ["typed" if pd.notna(t) else "" if pd.isna(k) else source.get(k, "") for k, t in zip(ids, typed)]
    out["uplift_source"] = pd.Series([x if on or x == "none" else "" for x, on in zip(sources, live)],
                                     index=out.index, dtype=object)
    # During and after a campaign, start from sales before it when they are known.
    # Otherwise take the lift back out of last week's sales.
    known = out["sales_before_campaign"].notna()
    out["base_sales"] = out["sales_before_campaign"].fillna(out["last_week_sales"])
    lift = out["last_week_uplift"].where(~known, 1.0)
    in_stock = out["sizes_in_stock"].where(~known, 1.0)
    out["normal"] = normal_sales(out["base_sales"], in_stock, lift, cfg["max_inventory_factor"])
    out["plan"] = np.round(weekly_plan(
        out["base_sales"], 1 + out["target_growth"], out["price_factor"],
        out["campaign_uplift"], in_stock, lift,
        cfg["max_inventory_factor"]))

    past = PlanHistory(history["plan"], history["actual"], cfg["min_similar_weeks"],
                       cfg["fallback_spread"])
    levels = service_levels(cfg["service"])
    level = out["item_type"].map(levels)
    if level.isna().any():
        raise ValueError(f"item_type must be one of: {', '.join(levels)}")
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
    if pd.notna(r["sales_before_campaign"]):
        text = f"Sold {r['base_sales']:.0f} a week before the campaign"
    else:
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
        when = f"campaign week {r['campaign_week']:.0f}" if r["campaign_week"] > 1 else "campaign"
        text += f", {when} x{r['campaign_uplift']:.1f} ({r['uplift_source']})"
    text += (f": plan {r['plan']:.0f} + buffer {r['buffer']:.0f} + facing {r['facing']:.0f}"
             f" = {r['target_stock']:.0f}.")
    if r["send"] < r["need"]:
        text += f" Needs {r['need']:.0f}, but the warehouse is short, so send {r['send']:.0f}."
    else:
        text += f" Send {r['send']:.0f}."
    return text
