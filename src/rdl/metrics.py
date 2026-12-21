"""Backtest metrics: lost sales, sell-through and overstock."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .simulate import SimResult


def summarize(r: SimResult, region: str) -> dict:
    demand = r.demand.sum()
    sales = r.sales.sum()
    available = r.opening_stock.sum() + r.receipts.sum()
    ending = r.on_hand_end[-1].sum()
    recent_weekly_demand = r.demand[-28:].sum() / 4

    active = r.demand.sum(axis=0) > 0
    stockout_days = ((r.on_hand_end[:, active] == 0)).sum()
    item_days = active.sum() * len(r.dates)

    return {
        "store_id": r.store_id,
        "region": region,
        "policy": r.policy,
        "demand_units": demand,
        "sales_units": sales,
        "lost_sales_units": demand - sales,
        "lost_sales_pct": (demand - sales) / demand if demand else np.nan,
        "sell_through_pct": sales / available if available else np.nan,
        "ending_stock_units": ending,
        "ending_weeks_of_cover": ending / recent_weekly_demand if recent_weekly_demand else np.nan,
        "avg_stock_units": r.on_hand_end.sum(axis=1).mean(),
        "stockout_item_day_pct": stockout_days / item_days if item_days else np.nan,
        "orders_placed": len(r.orders),
        "capacity_bound_orders": sum(o["capacity_bound"] for o in r.orders),
    }


def roll_up(rows: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Aggregate store rows, recomputing ratios from unit totals."""
    g = rows.groupby(by).agg(
        demand_units=("demand_units", "sum"),
        sales_units=("sales_units", "sum"),
        lost_sales_units=("lost_sales_units", "sum"),
        ending_stock_units=("ending_stock_units", "sum"),
        avg_stock_units=("avg_stock_units", "sum"),
    ).reset_index()
    g["lost_sales_pct"] = g["lost_sales_units"] / g["demand_units"]
    # Sell-through at roll-up: sales over (sales + ending stock), equivalent to
    # sales / available stock when nothing leaves the store except sales.
    g["sell_through_pct"] = g["sales_units"] / (g["sales_units"] + g["ending_stock_units"])
    return g
