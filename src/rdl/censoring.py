"""Stock-out correction: estimate demand on days the shelf ran empty.

A day that ends with no stock only tells us demand was *at least* what sold.
Dropping those days would bias the estimate down, because busy days are the
ones that sell out. Instead each such day is replaced by its expected demand
given that demand was at least the units sold (Poisson, fitted by EM).

The output is a corrected history in the same shape as the sales history, so
any forecaster can use it unchanged.
"""
from __future__ import annotations

import numpy as np
from scipy.special import pdtrc


def expected_demand_at_least(sold: np.ndarray, mean: np.ndarray) -> np.ndarray:
    """E[D | D >= sold] for D ~ Poisson(mean)."""
    mean = np.maximum(mean, 1e-9)
    out = mean.astype(float)  # an empty shelf all day (sold 0) says nothing extra
    k = sold >= 1
    s, m = sold[k].astype(float), mean[k]
    # pdtrc(j, m) is P(D > j), so P(D >= s) = pdtrc(s - 1, m).
    p_ge = pdtrc(s - 1, m)
    p_ge_less_one = np.where(s >= 2, pdtrc(np.maximum(s - 2, 0), m), 1.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        e = m * p_ge_less_one / p_ge
    # Far in the tail the ratio is 0/0; demand is then essentially what sold.
    out[k] = np.where(np.isfinite(e), np.maximum(e, s), s)
    return out


def correct_stockouts(
    sales: np.ndarray,
    sold_out: np.ndarray,
    listed: np.ndarray,
    weekday: np.ndarray,
    iterations: int = 30,
) -> np.ndarray:
    """Return sales with sold-out days replaced by estimated demand.

    All arrays are days x items. Days with stock left over are never changed.
    An item with no usable day at all keeps its recorded sales.
    """
    sold_out = sold_out & listed
    items = np.flatnonzero(sold_out.any(axis=0))
    if not len(items):
        return sales.astype(float)

    sales = sales.astype(float)
    cens, on = sold_out[:, items], listed[:, items]
    clear = on & ~cens
    s = sales[:, items]

    # Days on sale per weekday and item, for the whole store.
    days_on = np.stack([listed[weekday == w].sum(axis=0) for w in range(7)]).astype(float)
    # Units sold on days we never adjust: by weekday (store) and by item.
    settled = np.where(sold_out, 0, sales * listed)
    settled_by_weekday = np.bincount(weekday, weights=settled.sum(axis=1), minlength=7)
    settled_by_item = settled[:, items].sum(axis=0)

    # Start from the days with stock, then alternate: fill the sold-out days,
    # refit item rates, refit the store's weekday shape. The shape has to be
    # refitted too, or weekdays with more empty shelves look like quiet days.
    n_on, n_clear = on.sum(axis=0), clear.sum(axis=0)
    rate = np.divide(settled_by_item, n_clear,
                     out=s.sum(axis=0) / np.maximum(n_on, 1), where=n_clear > 0)
    store_rate = np.divide((sales * listed).sum(axis=0), listed.sum(axis=0),
                           out=np.zeros(sales.shape[1]), where=listed.any(axis=0))
    profile = np.ones(7)
    row, col = np.nonzero(cens)
    wd, sold = weekday[row], s[row, col]
    fill = sold
    for _ in range(iterations):
        fill = expected_demand_at_least(sold, rate[col] * profile[wd])
        exposure = np.maximum(profile @ days_on[:, items], 1e-9)
        rate = (settled_by_item + np.bincount(col, weights=fill, minlength=len(items))) / exposure
        store_rate[items] = rate
        expected = days_on @ store_rate
        got = settled_by_weekday + np.bincount(wd, weights=fill, minlength=7)
        profile = np.divide(got, expected, out=np.ones(7), where=expected > 0)

    out = sales.copy()
    out[row, items[col]] = fill
    return out
