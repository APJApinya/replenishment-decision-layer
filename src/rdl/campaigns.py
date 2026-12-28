"""Campaign log: measure what each campaign did, then find similar ones.

An uplift is always a multiplier on normal sales: 2.0 means sales doubled.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import load_yaml

LOG_COLUMNS = ["campaign_id", "type", "category", "discount", "month", "days", "uplift", "ran_out"]


def measure_uplift(before: float, during: float, others_before: float, others_during: float) -> float:
    """Sales against what they would have been without the campaign.

    All four are average weekly sales. `others` are comparable lines that were
    not in the campaign. Their change removes the season and store traffic.
    """
    expected = before * others_during / others_before
    return during / expected


@dataclass
class UpliftEstimate:
    uplift: float
    low: float
    high: float
    source: str                       # "planner", "similar campaigns" or "none"
    matches: pd.DataFrame = field(default_factory=pd.DataFrame)


def similarity(plan: dict, log: pd.DataFrame, weights: dict) -> pd.Series:
    """0 to 1 per logged campaign. Months wrap around, so December is next to January."""
    gap = (log["month"] - plan["month"]).abs()
    near = {
        "type": (log["type"] == plan["type"]).astype(float),
        "category": (log["category"] == plan["category"]).astype(float),
        "discount": (1 - (log["discount"] - plan["discount"]).abs() / 0.3).clip(lower=0),
        "month": 1 - np.minimum(gap, 12 - gap) / 6,
        "days": np.minimum(log["days"], plan["days"]) / np.maximum(log["days"], plan["days"]),
    }
    return sum(w * near[k] for k, w in weights.items()) / sum(weights.values())


def estimate_uplift(plan: dict, log: pd.DataFrame, settings: dict | None = None) -> UpliftEstimate:
    """The planner's own number if given, else the average of similar campaigns.

    A campaign that ran out of stock only shows a minimum uplift, so it counts
    only when it did better than the campaigns that had enough stock.
    """
    own = plan.get("planned_uplift")
    if own is not None and not pd.isna(own):
        return UpliftEstimate(float(own), float(own), float(own), "planner")
    cfg = settings or load_yaml("plan.yaml")["campaigns"]
    m = log.assign(similarity=similarity(plan, log, cfg["weights"]))
    # A different kind of campaign says little, however alike the rest is.
    m = m[(m["similarity"] >= cfg["min_similarity"]) & (m["type"] == plan["type"])]
    m = m.sort_values("similarity", ascending=False, kind="stable")
    ran_out = m["ran_out"].astype(bool)
    clean = m[~ran_out].head(cfg["max_matches"])
    if len(clean):
        floor = _average(clean)
        m = pd.concat([clean, m[ran_out & (m["uplift"] > floor)].head(cfg["max_matches"])])
    else:
        m = m.head(cfg["max_matches"])
    if not len(m):
        return UpliftEstimate(1.0, 1.0, 1.0, "none")
    return UpliftEstimate(_average(m), m["uplift"].min(), m["uplift"].max(), "similar campaigns", m)


def _average(m: pd.DataFrame) -> float:
    # Average on a log scale: x2 and x0.5 cancel out.
    return float(np.exp(np.average(np.log(m["uplift"]), weights=m["similarity"] ** 2)))
