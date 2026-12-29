"""Look ahead: run the weekly plan again for each coming week.

Every week starts with the stock the week before left behind, the DC fills the
stores up to target stock while it has units, and a store never sells more than
it holds. What it could not sell is counted as lost.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .campaigns import parse_date
from .weekly_plan import plan_lines

LINE = ["store", "style", "color"]
COLUMNS = LINE + ["week", "normal", "growth", "price", "campaign", "plan", "opening", "delivered",
                  "sales", "lost", "closing", "target_stock", "unmet", "dc_arrivals", "dc_closing"]


def project(lines: pd.DataFrame, first: pd.DataFrame, campaigns: pd.DataFrame, log: pd.DataFrame,
            history: pd.DataFrame, week, weeks: int, growth: dict | None = None,
            arrivals: pd.DataFrame | None = None, settings: dict | None = None) -> pd.DataFrame:
    """One row per line and week, for `weeks` weeks from `week`.

    first: the plan for the first week (plan_lines) with `ship`, what really gets sent.
    growth: {week start: target against the week before}, 0.1 = +10%. Missing weeks count as 0.
    arrivals: week, style, color, units reaching the DC. They can go to stores from the week after.
    """
    lines, first = lines.reset_index(drop=True), first.reset_index(drop=True)
    week = parse_date(week)
    color = [lines["style"], lines["color"]]
    came = {}
    if arrivals is not None:
        for r in arrivals.to_dict("records"):
            k = (parse_date(r["week"]), r["style"], r["color"])
            came[k] = came.get(k, 0) + r["units"]
    growth = {parse_date(k): v for k, v in (growth or {}).items()}

    stock, dc = lines["stock_now"].astype(float), lines["warehouse_units"].astype(float)
    plan, normal, up = first, first["normal"], first["target_growth"]
    out = []
    for n in range(weeks):
        at = week + pd.Timedelta(weeks=n)
        if n:
            up = pd.Series(float(growth.get(at, 0)), index=lines.index)
            # `normal` has no campaign or missing sizes in it, so it goes in as sales before a campaign.
            plan = plan_lines(lines.assign(
                last_week_sales=normal, sales_before_campaign=normal, sizes_in_stock=1.0,
                target_growth=up, stock_now=stock, on_order=0.0, warehouse_units=dc),
                campaigns, log, history, f"{at:%Y-%m-%d}", settings)
        ship = plan["ship"] if n == 0 else plan["send"]
        delivered = ship + (lines["on_order"] if n == 0 else 0)
        sales = np.minimum(plan["plan"], stock + delivered)
        arriving = pd.Series([came.get((at, s, c), 0) for s, c in zip(*color)], dtype=float)
        dc = dc - ship.groupby(color).transform("sum") + arriving
        closing = stock + delivered - sales
        out.append(lines[LINE].assign(
            week=at, normal=normal, growth=up, price=lines["price_factor"],
            campaign=plan["campaign_uplift"], plan=plan["plan"], opening=stock, delivered=delivered,
            sales=sales, lost=plan["plan"] - sales, closing=closing,
            target_stock=plan["target_stock"], unmet=(plan["need"] - ship).clip(lower=0),
            dc_arrivals=arriving, dc_closing=dc))
        stock, normal = closing, normal * (1 + up)
    return pd.concat(out, ignore_index=True)[COLUMNS]
