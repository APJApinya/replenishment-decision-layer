"""Look ahead: run the weekly plan again for each coming week.

Every week starts with the stock the week before left behind, the DC fills the
stores up to target stock while it has units, and a store never sells more than
it holds. What it could not sell is counted as lost.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .actions import effect, with_effect
from .campaigns import parse_date
from .targets import split
from .weekly_plan import plan_lines, share_warehouse

LINE = ["store", "style", "color"]
COLUMNS = LINE + ["week", "normal", "growth", "price", "campaign", "boost", "base_plan", "plan", "opening", "delivered",
                  "sales", "lost", "closing", "target_stock", "unmet", "dc_arrivals", "dc_closing"]


def project(lines: pd.DataFrame, first: pd.DataFrame, campaigns: pd.DataFrame, log: pd.DataFrame,
            history: pd.DataFrame, week, weeks: int, growth: dict | None = None,
            arrivals: pd.DataFrame | None = None, settings: dict | None = None,
            actions: list[dict] | None = None, stock_targets: dict | None = None) -> pd.DataFrame:
    """One row per line and week, for `weeks` weeks from `week`.

    first: the plan for the first week (plan_lines) with `ship`, what really gets sent.
    growth: {week start: target against the week before}, 0.1 = +10%. Missing weeks count as 0.
    arrivals: week, style, color, units reaching the DC. They can go to stores from the week after.
    actions: what the user decided to do to sell more (rdl.actions). `first` must have them in it.
    base_plan: the plan without actions.
    stock_targets: {(week start, "style | color"): units} for all stores together, instead of the
    engine's own target stock. Not for the first week: that is in `first`.
    """
    lines, first = lines.reset_index(drop=True), first.reset_index(drop=True)
    week = parse_date(week)
    color = [lines["style"], lines["color"]]
    came = {}
    if arrivals is not None:
        for r in arrivals.to_dict("records"):
            k = (parse_date(r["week"]), r["style"], r["color"])
            came[k] = came.get(k, 0) + r["units"]
    growth = {pd.Timestamp(k): v for k, v in (growth or {}).items()}

    later = lines["later_campaigns"] if "later_campaigns" in lines else pd.Series("", index=lines.index)
    choices = [campaign_list(a, b) for a, b in zip(lines["campaign_id"], later.fillna(""))]
    dates = campaigns.set_index("campaign_id")[["start", "end"]].to_dict("index")

    items = lines["style"].astype(str) + " | " + lines["color"].astype(str)
    names = lines[LINE].astype(str).agg(" | ".join, axis=1)

    stock, dc = lines["stock_now"].astype(float), lines["warehouse_units"].astype(float)
    plan, normal, up = first, first["normal"], first["target_growth"]
    out = []
    for n in range(weeks):
        at = week + pd.Timedelta(weeks=n)
        e = effect(actions or [], names, at)
        if n:
            up = pd.Series(float(growth.get(at, 0)), index=lines.index)
            # `normal` has no campaign or missing sizes in it, so it goes in as sales before a campaign.
            plan = plan_lines(with_effect(lines, e).assign(
                campaign_id=pd.Series([running(c, dates, at) for c in choices], index=lines.index, dtype="string"),
                last_week_sales=normal, sales_before_campaign=normal, sizes_in_stock=1.0,
                target_growth=up, stock_now=stock, on_order=0.0, warehouse_units=dc),
                campaigns, log, history, f"{at:%Y-%m-%d}", settings)
            for (when, item), units in (stock_targets or {}).items():
                if when == at:
                    plan = _set_stock(plan, items == item, units, stock, dc)
        ship = plan["ship"] if n == 0 else plan["send"]
        delivered = ship + (lines["on_order"] if n == 0 else 0)
        sales = np.minimum(plan["plan"], stock + delivered)
        arriving = pd.Series([came.get((at, s, c), 0) for s, c in zip(*color)], dtype=float)
        dc = dc - ship.groupby(color).transform("sum") + arriving
        closing = stock + delivered - sales
        out.append(lines[LINE].assign(
            week=at, normal=normal, growth=up, price=lines["price_factor"],
            campaign=plan["campaign_uplift"], boost=e["boost"],
            base_plan=np.round(normal * (1 + up) * lines["price_factor"] * plan["campaign_uplift"]), plan=plan["plan"], opening=stock, delivered=delivered,
            sales=sales, lost=plan["plan"] - sales, closing=closing,
            target_stock=plan["target_stock"], unmet=(plan["need"] - ship).clip(lower=0),
            dc_arrivals=arriving, dc_closing=dc))
        stock, normal = closing, normal * (1 + up)
    return pd.concat(out, ignore_index=True)[COLUMNS]


def _set_stock(plan: pd.DataFrame, mine: pd.Series, units: float, stock: pd.Series, dc: pd.Series) -> pd.DataFrame:
    """Share the user's stock target over the stores like the engine's, and send up to it."""
    if not mine.any():
        return plan
    target = split(units, plan.loc[mine, "target_stock"])
    need = np.maximum(target - stock[mine], 0)
    plan = plan.copy()
    plan.loc[mine, "target_stock"], plan.loc[mine, "need"] = target.astype(float), need
    plan.loc[mine, "send"] = share_warehouse(need, dc[mine].iloc[0])
    return plan


def campaign_list(first, later: str = "") -> list[str]:
    """This week's campaign and the later ones ("C5, C6") as one list."""
    return [c for c in [None if pd.isna(first) else first, *(x.strip() for x in later.split(","))] if c]


def running(choices: list[str], dates: dict, week):
    """The first campaign in the list with days in this week. One campaign counts at a time."""
    for c in choices:
        if c in dates and dates[c]["start"] < week + pd.Timedelta(days=7) and dates[c]["end"] >= week:
            return c
    return pd.NA
