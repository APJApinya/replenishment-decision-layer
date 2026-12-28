"""Sales slow down as sizes run out, and never exceed the stock on hand."""
from __future__ import annotations

import numpy as np

from .censoring import expected_demand_at_least
from .demand import DemandDistribution


def expected_sales(plan: np.ndarray, stock: np.ndarray, curve: np.ndarray,
                   spread: float = 2.0) -> np.ndarray:
    """Expected sales per line when demand is `plan` and stock is held by size.

    plan: per line. stock: lines x sizes. curve: share of demand per size.
    Each size sells at most what it has. A customer whose size is gone is
    counted as lost, not as buying another size.
    """
    mean = np.asarray(plan, dtype=float)[:, None] * curve
    stock = np.maximum(np.asarray(stock, dtype=float), 0)
    d = DemandDistribution(mean, mean * spread)
    return np.minimum(np.maximum(d.mean - d.expected_short(stock), 0), stock).sum(axis=1)


def project(plans: np.ndarray, stock: np.ndarray, curve: np.ndarray,
            receipts: np.ndarray | None = None, spread: float = 2.0):
    """Roll several weeks forward. Returns (sales, closing stock), weeks x lines.

    plans: weeks x lines. receipts: weeks x lines x sizes, in at the week's start.
    """
    stock = np.asarray(stock, dtype=float).copy()
    sales, closing = [], []
    for w, plan in enumerate(np.asarray(plans, dtype=float)):
        if receipts is not None:
            stock += receipts[w]
        mean = plan[:, None] * curve
        d = DemandDistribution(mean, mean * spread)
        sold = np.minimum(np.maximum(d.mean - d.expected_short(stock), 0), stock)
        stock -= sold
        sales.append(sold.sum(axis=1))
        closing.append(stock.sum(axis=1))
    return np.array(sales), np.array(closing)


def demand_with_all_sizes(sold: np.ndarray, sold_out: np.ndarray, curve: np.ndarray,
                          iterations: int = 20) -> np.ndarray:
    """Estimated sales per line had every size stayed in stock.

    sold, sold_out: lines x sizes. A size that ran out sold *at least* what it
    sold. How much more follows from the size curve and the sizes still there.
    """
    sold = np.asarray(sold, dtype=float)
    total = sold.sum(axis=1)
    for _ in range(iterations):
        mean = total[:, None] * curve
        total = np.where(sold_out, expected_demand_at_least(sold, mean), sold).sum(axis=1)
    return total


def split_sizes(target: np.ndarray, stock: np.ndarray, curve: np.ndarray, qty: np.ndarray) -> np.ndarray:
    """Send each line's quantity to the sizes furthest below target x curve."""
    out = np.zeros(stock.shape, dtype=int)
    for i in np.flatnonzero(np.asarray(qty) > 0):
        have = stock[i].astype(float).copy()
        want = np.maximum(target[i] * curve, 1e-9)
        gap = np.maximum(want - have, 0)
        # Fill the gaps in proportion, then hand out the rest one at a time.
        first = np.floor(gap * min(1.0, qty[i] / gap.sum())) if gap.sum() > 0 else gap
        out[i] = first
        have += first
        for _ in range(int(qty[i] - first.sum())):
            s = int(np.argmin((have + 0.5) / want))
            out[i, s] += 1
            have[s] += 1
    return out
