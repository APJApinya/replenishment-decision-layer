"""What the user decides to do to sell more than expected.

Shipping more does not raise sales by itself. One of these has to change first:
  campaign   a marketing or promotion campaign: multiplies sales, fading by week
  layout     a different store layout: multiplies the shelf's facing, and sales if the user expects so
  new        a new item: its own extra sales, limited by the units bought for it
An action is a dict: kind, name, start (YYYY-MM-DD), weeks, and
  campaign, layout: keys (lines "store | style | color"), impact (sales multiplier)
  campaign: fade (share of the extra sales left each week). layout: facing (multiplier)
  campaign_typed: keys, impact (used for that one week instead of the campaign's own impact)
  new: sales (expected units a week), units (bought in total)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .campaigns import impact_in_week, weekly_impacts

NEW_STORE, NEW_COLOR = "All stores", "New item"


def last_day(action: dict) -> pd.Timestamp:
    return pd.Timestamp(action["start"]) + pd.Timedelta(days=7 * action["weeks"] - 1)


def in_week(action: dict, week) -> float:
    """The sales multiplier in the 7 days from `week`."""
    fade = action.get("fade", 1.0)
    return impact_in_week(action["start"], last_day(action), weekly_impacts(action["impact"], action["weeks"], fade), week)


def effect(actions: list[dict], keys, week) -> pd.DataFrame:
    """Per line: `boost` on sales and `facing` on the shelf in the week from `week`. Actions multiply.
    `campaign`: the planner's own campaign impact, or empty."""
    keys = pd.Series(list(keys), dtype="string")
    out = pd.DataFrame({"boost": np.ones(len(keys)), "facing": np.ones(len(keys)),
                        "campaign": np.full(len(keys), np.nan)})
    for a in actions:
        if a["kind"] == "new":
            continue
        mine = keys.isin(a["keys"]).to_numpy()
        if a["kind"] == "campaign_typed":
            if abs((pd.Timestamp(week) - pd.Timestamp(a["start"])).days) <= 3:
                out.loc[mine, "campaign"] = a["impact"]
            continue
        out.loc[mine, "boost"] *= in_week(a, week)
        if a["kind"] == "layout":
            out.loc[mine, "facing"] *= impact_in_week(a["start"], last_day(a), np.full(a["weeks"], a["facing"]), week)
    return out


def with_effect(lines: pd.DataFrame, e: pd.DataFrame) -> pd.DataFrame:
    """Lines with the actions in them, ready for plan_lines."""
    boost, facing = e["boost"].to_numpy(), e["facing"].to_numpy()
    return lines.assign(price_factor=lines["price_factor"] * boost, full_facing=lines["full_facing"] * facing,
                        min_facing=lines["min_facing"] * facing, campaign_typed=e["campaign"].to_numpy())


def new_items(actions: list[dict], week, weeks: int) -> pd.DataFrame:
    """New items as rows of rdl.outlook.project: they sell straight from the units bought."""
    rows = []
    for a in actions:
        if a["kind"] != "new":
            continue
        left, start = 0.0, pd.Timestamp(a["start"])
        for n in range(weeks):
            at = pd.Timestamp(week) + pd.Timedelta(weeks=n)
            after = at + pd.Timedelta(weeks=1)
            if n == 0:
                # If it started before this week, take off what it was expected to sell by now.
                sold = max((at - start).days // 7, 0) * a["sales"]
                left = float(max(a["units"] - sold, 0)) if start < after else 0.0
            demand = float(a["sales"]) if start < after and last_day(a) >= at else 0.0
            sales = min(demand, left)
            arriving = float(a["units"]) if after <= start < after + pd.Timedelta(weeks=1) else 0.0
            now, left = left, left - sales + arriving
            rows.append({"store": NEW_STORE, "style": a["name"], "color": NEW_COLOR, "week": at, "normal": demand,
                         "growth": 0.0, "price": 1.0, "campaign": 1.0, "boost": 1.0, "base_plan": 0.0,
                         "plan": demand, "opening": 0.0, "delivered": sales, "sales": sales, "lost": demand - sales,
                         "closing": 0.0, "target_stock": np.nan, "unmet": 0.0, "dc_arrivals": arriving,
                         "dc_closing": left, "dc_now": now if n == 0 else np.nan})
    return pd.DataFrame(rows)
