"""Day-by-day inventory simulation for one store.

M5 has no stock data, so we treat M5 daily sales as true demand and simulate
the stock a policy would have held. Each day:

  1. orders due today arrive,
  2. sales = min(on hand, demand); the rest is lost,
  3. on a review day the policy orders, arriving after the lead time.

The policy only sees *simulated* sales during the backtest, never true demand.
So when it runs out of stock its history shows zeros, exactly the censored
demand problem a real planner faces.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import StoreConfig
from .constraints import apply_constraints, round_to_pack


@dataclass
class SimResult:
    store_id: str
    policy: str
    dates: pd.DatetimeIndex
    items: list[str]
    demand: np.ndarray       # days x items
    sales: np.ndarray
    lost: np.ndarray
    receipts: np.ndarray
    on_hand_end: np.ndarray  # end-of-day stock
    opening_stock: np.ndarray
    orders: list[dict] = field(default_factory=list)


def simulate_store(
    store: StoreConfig,
    sales_matrix: pd.DataFrame,
    start: str,
    end: str,
    policy,
    case_pack: np.ndarray,
    moq: np.ndarray,
    capacity_units: int | None,
) -> SimResult:
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    hist_df = sales_matrix.loc[sales_matrix.index < start_ts]
    win_df = sales_matrix.loc[(sales_matrix.index >= start_ts) & (sales_matrix.index <= end_ts)]
    dates = win_df.index
    demand = win_df.to_numpy(dtype=float)
    n_days, n_items = demand.shape

    history = np.vstack([hist_df.to_numpy(dtype=float), np.zeros_like(demand)])
    h0 = len(hist_df)

    # Start the window holding the policy's own target, so every policy starts fair.
    opening = policy.target_stock(history[:h0], dates[0], store.review_period_days,
                                  store.lead_time_days)
    on_hand = round_to_pack(opening, case_pack, np.ones_like(moq)).astype(float)
    opening_stock = on_hand.copy()

    pipeline = np.zeros((n_days + store.lead_time_days + 1, n_items))
    sales = np.zeros_like(demand)
    lost = np.zeros_like(demand)
    receipts = np.zeros_like(demand)
    on_hand_end = np.zeros_like(demand)
    orders = []

    for t, day in enumerate(dates):
        receipts[t] = pipeline[t]
        on_hand += pipeline[t]

        if store.is_review_day(day):
            position = on_hand + pipeline[t + 1:].sum(axis=0)
            target = policy.target_stock(history[:h0 + t], day, store.review_period_days,
                                         store.lead_time_days)
            raw = np.maximum(target - position, 0)
            order = apply_constraints(raw, case_pack, moq, position, capacity_units)
            pipeline[t + store.lead_time_days] += order.qty
            orders.append({
                "date": day, "qty": order.qty, "raw_qty": raw, "target": target,
                "position": position, "capacity_bound": order.capacity_bound,
            })

        sold = np.minimum(on_hand, demand[t])
        sales[t] = sold
        lost[t] = demand[t] - sold
        on_hand -= sold
        on_hand_end[t] = on_hand
        history[h0 + t] = sold

    return SimResult(store.store_id, policy.name, dates, list(win_df.columns), demand, sales,
                     lost, receipts, on_hand_end, opening_stock, orders)
