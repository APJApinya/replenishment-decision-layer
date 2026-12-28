"""Facing: the units needed just to fill the shelf, by week and by color."""
from __future__ import annotations

import numpy as np


def facing_for_week(full, minimum, warehouse_units, weekly_plan, full_cover_weeks: float = 4):
    """Full facing while the warehouse can support it, shrinking to the minimum.

    warehouse_units and weekly_plan are for the same color over all stores.
    """
    full, minimum = np.asarray(full, dtype=float), np.asarray(minimum, dtype=float)
    cover = np.asarray(warehouse_units, dtype=float) / np.maximum(weekly_plan, 1e-9)
    share = np.clip(cover / full_cover_weeks, 0, 1)
    return np.round(minimum + (full - minimum) * share)


def split_facing(total: int, sales: np.ndarray, min_per_color: int) -> np.ndarray:
    """Share a style's shelf between its colors by sales.

    Every color shown gets enough to look full (for example one of each size).
    When the shelf is too small for all of them, the slowest colors come off.
    """
    sales = np.asarray(sales, dtype=float)
    out = np.zeros(len(sales), dtype=int)
    n = len(sales) if min_per_color <= 0 else min(len(sales), int(total // min_per_color))
    if n == 0:
        return out
    shown = np.argsort(-sales, kind="stable")[:n]
    weights = sales[shown] if sales[shown].sum() > 0 else np.ones(n)
    out[shown] = min_per_color + whole_units(total - n * min_per_color, weights)
    return out


def whole_units(total: int, weights: np.ndarray) -> np.ndarray:
    """Split a whole number by weight into whole numbers that add up to it."""
    weights = np.asarray(weights, dtype=float)
    exact = total * weights / weights.sum()
    out = np.floor(exact + 1e-9).astype(int)
    rest = int(total) - out.sum()
    out[np.argsort(-(exact - out), kind="stable")[:rest]] += 1
    return out
