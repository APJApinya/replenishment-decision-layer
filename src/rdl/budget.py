"""Split a total sales budget into weekly targets.

Each week gets the share it had last year (matched by holiday, see
seasonality.py). Campaigns move from year to year, so last year's campaign lift
is taken out of the shape first and this year's is put in.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def split_budget(budget: float, last_year: np.ndarray, last_year_lift: np.ndarray | float = 1.0,
                 this_year_lift: np.ndarray | float = 1.0) -> np.ndarray:
    """Weekly targets that add up to the budget. Lifts are multipliers (2.0 = double)."""
    shape = np.asarray(last_year, dtype=float) / last_year_lift * this_year_lift
    if (shape < 0).any() or shape.sum() <= 0:
        raise ValueError("last year's weekly sales must be positive to split a budget")
    return budget * shape / shape.sum()


def split_by_group(target: float, recent_sales: pd.Series) -> pd.Series:
    """Share one weekly target between stores or departments by recent sales."""
    return target * recent_sales / recent_sales.sum()


def growth(targets: np.ndarray) -> np.ndarray:
    """This week's target against last week's (1.2 = up 20%). The first is unknown."""
    targets = np.asarray(targets, dtype=float)
    out = np.full(len(targets), np.nan)
    out[1:] = targets[1:] / targets[:-1]
    return out
