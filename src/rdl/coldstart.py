"""Cold start: expected sales for items with little or no history.

A new item borrows from the most similar established items in the same store
(same department, nearest price). Those items give both an expected rate and
how much such items differ from each other, which sets how fast the new
item's own sales take over (gamma-Poisson updating).
"""
from __future__ import annotations

import numpy as np


def similar_item_prior(rates, established, dept, price, k=50, wanted=None):
    """Prior (shape a, exposure b in days) per item, from similar items.

    wanted: which items need a prior (default all); others get a = 0, b = 1.
    a / b is the mean rate of the k nearest established items; b is how many
    days of the item's own sales weigh the same as the borrowed estimate.
    """
    n = len(rates)
    a, b = np.zeros(n), np.ones(n)
    log_price = np.log(np.maximum(np.nan_to_num(price, nan=np.nanmedian(price)), 0.01))
    for i in np.flatnonzero(np.ones(n, dtype=bool) if wanted is None else wanted):
        peers = np.flatnonzero(established & (dept == dept[i]))
        peers = peers[peers != i]
        if not len(peers):
            peers = np.flatnonzero(established)
            peers = peers[peers != i]
        if not len(peers):
            continue
        near = peers[np.argsort(np.abs(log_price[peers] - log_price[i]), kind="stable")[:k]]
        m, v = rates[near].mean(), rates[near].var()
        if m <= 0:
            continue
        b[i] = np.clip(m / v if v > 0 else 28.0, 1.0, 28.0)
        a[i] = m * b[i]
    return a, b
