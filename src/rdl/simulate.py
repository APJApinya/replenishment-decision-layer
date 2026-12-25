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
from .policies import ReviewContext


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
    listed: np.ndarray | None = None,
    dept: np.ndarray | None = None,
    price: np.ndarray | None = None,
    known_history: np.ndarray | None = None,
) -> SimResult:
    """Run one policy over [start, end].

    listed: days x items for the whole matrix, True once an item is in range.
    known_history: per item, False hides everything before `start`, so the
    policy meets the item as a new one (the cold-start test).
    """
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    hist_df = sales_matrix.loc[sales_matrix.index < start_ts]
    win_df = sales_matrix.loc[(sales_matrix.index >= start_ts) & (sales_matrix.index <= end_ts)]
    dates = win_df.index
    demand = win_df.to_numpy(dtype=float)
    n_days, n_items = demand.shape

    history = np.vstack([hist_df.to_numpy(dtype=float), np.zeros_like(demand)])
    h0 = len(hist_df)
    on_sale = np.ones_like(history, dtype=bool) if listed is None else listed[:len(history)].copy()
    if known_history is not None:
        history[:h0, ~known_history] = 0
        on_sale[:h0, ~known_history] = False
    sold_out = np.zeros_like(on_sale)
    dept = np.zeros(n_items) if dept is None else dept
    price = np.ones(n_items) if price is None else price

    def context(t, day, position, min_order):
        h = h0 + t
        return ReviewContext(day, store.review_period_days, store.lead_time_days, history[:h],
                             sold_out[:h], on_sale[:h], on_sale[h], position, case_pack,
                             min_order, capacity_units, dept, price)

    # Start the window holding the policy's own choice from an empty store
    # (whole packs, no MOQ), so every policy starts fair.
    opening = policy.decide(context(0, dates[0], np.zeros(n_items), np.ones_like(moq)))
    on_hand = opening.qty.astype(float)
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
            order = policy.decide(context(t, day, position, moq))
            pipeline[t + store.lead_time_days] += order.qty
            orders.append({
                "date": day, "qty": order.qty, "raw_qty": order.raw_qty, "target": order.target,
                "position": position, "on_hand": on_hand.copy(),
                "capacity_bound": order.capacity_bound, "trace": order.trace,
            })

        sold = np.minimum(on_hand, demand[t])
        sales[t] = sold
        lost[t] = demand[t] - sold
        on_hand -= sold
        on_hand_end[t] = on_hand
        history[h0 + t] = sold
        sold_out[h0 + t] = on_hand <= 0

    return SimResult(store.store_id, policy.name, dates, list(win_df.columns), demand, sales,
                     lost, receipts, on_hand_end, opening_stock, orders)
