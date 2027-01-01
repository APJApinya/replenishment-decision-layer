"""How coming weeks should differ from this one: the sales trend and Thai holidays.

Both are multipliers for all products together, one per week. Campaigns are not in
here: the weekly plan adds them per line from the campaign sheet.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import load_yaml
from .facing import whole_units

WEEK = pd.Timedelta(weeks=1)
YEAR = 52 * WEEK


def holidays_by_week(holidays: pd.DataFrame, weeks) -> pd.Series:
    """The holiday names in each week, in date order."""
    dates = pd.to_datetime(holidays["date"])
    return pd.Series([list(dict.fromkeys(holidays.loc[(dates >= w) & (dates < w + WEEK), "holiday"]))
                      for w in weeks], index=weeks, dtype=object)


def week_kind(holidays: pd.DataFrame, weeks, shop_ahead: list[str]) -> pd.Series:
    """What to compare a week with: 'Songkran', 'before Songkran', or None for an ordinary week."""
    now = holidays_by_week(holidays, weeks)
    after = holidays_by_week(holidays, [w + WEEK for w in weeks])
    out = []
    for here, following in zip(now, after):
        big = [h for h in here if h in shop_ahead]
        coming = [h for h in following if h in shop_ahead]
        out.append(big[0] if big else f"before {coming[0]}" if coming else here[0] if here else None)
    return pd.Series(out, index=weeks, dtype=object)


def suggest(sales: pd.DataFrame, holidays: pd.DataFrame, week, weeks: int,
            campaign_free: pd.DataFrame | None = None, settings: dict | None = None) -> pd.DataFrame:
    """One row per week from `week`: trend, holiday (multipliers) and where each came from.

    sales: columns week, key, sales, before `week`, the weeks a multiple of 7 days apart.
    campaign_free: the same without campaign weeks, for the recent trend.
    """
    cfg = settings or load_yaml("plan.yaml")["targets"]
    week = pd.Timestamp(week)
    ahead = pd.date_range(week, periods=weeks, freq=WEEK)
    out = pd.DataFrame(index=ahead)

    total = sales.groupby("week")["sales"].sum()
    past = total[(total.index < week - YEAR / 2) & (total.index >= week - 2 * YEAR)]
    kind = week_kind(holidays, list(past.index), cfg["shop_ahead"])
    effect = _effects(past, kind, cfg["ignore_effect"])
    coming = week_kind(holidays, list(ahead), cfg["shop_ahead"])
    out["holidays"] = [", ".join(([f"Week {k}"] if k and k.startswith("before ") else []) + h)
                       for h, k in zip(holidays_by_week(holidays, ahead), coming)]
    out["holiday"] = [effect.get(k, 1.0) for k in coming]
    out["holiday_source"] = [
        "" if k is None else f"{k}: no last-year sales to measure it" if k not in effect else
        f"{k}: no clear effect last year" if effect[k] == 1 else f"{k}: {effect[k] - 1:+.0%} last year"
        for k in coming]

    # Last year without its holiday weeks, smoothed, so one odd week does not move a target.
    clean = [k is None or effect.get(k, 1) == 1 for k in kind]
    grid = pd.date_range(week - YEAR, periods=weeks, freq=WEEK)
    if len(past):
        full = pd.date_range(past.index.min(), max(past.index.max(), grid[-1]), freq=WEEK)
        usual = past[clean].reindex(full).interpolate(limit_area="inside").rolling(3, center=True, min_periods=1).median()
        usual = usual.where(usual > 0).reindex(grid)
    if len(past) and pd.notna(usual.iloc[0]) and usual.notna().sum() >= min(weeks, 4):
        move = (usual / usual.iloc[0]) ** cfg["follow_last_year"]
        out["trend"] = move.ffill().clip(0.5, 2).to_numpy()
        out["trend_source"] = "last year"
    else:
        g = recent_trend(sales if campaign_free is None else campaign_free, week, cfg)
        out["trend"] = np.exp(np.concatenate([[0], np.cumsum(g * cfg["trend_fade"] ** np.arange(1, weeks))]))
        out["trend_source"] = "recent weeks" if g else "no trend found"
    return out


def _effects(past: pd.Series, kind: pd.Series, ignore: float) -> dict[str, float]:
    """Sales in each kind of holiday week against the ordinary weeks around it."""
    ordinary = past[kind.isna().to_numpy()]
    seen = {}
    for w, k in kind.dropna().items():
        near = ordinary[abs(ordinary.index - w) <= 4 * WEEK]
        if len(near) >= 3 and near.median() > 0:
            seen.setdefault(k, []).append(past[w] / near.median())
    found = {k: float(np.median(v)) for k, v in seen.items()}
    return {k: v if abs(v - 1) >= ignore else 1.0 for k, v in found.items()}


def recent_trend(sales: pd.DataFrame, week, cfg: dict) -> float:
    """Weekly growth (log) of all products together over the last weeks, 0 if too little is known."""
    n = cfg["trend_weeks"]
    start = pd.Timestamp(week) - n * WEEK
    slopes, weights = [], []
    for _, g in sales[(sales["week"] >= start) & (sales["week"] < pd.Timestamp(week))].groupby("key"):
        if len(g) >= n - 2 and g["sales"].sum() > 0:
            t = (g["week"] - start).dt.days / 7
            slopes.append(np.polyfit(t, np.log(np.maximum(g["sales"], 0.5)), 1)[0])
            weights.append(g["sales"].mean())
    if not slopes:
        return 0.0
    return float(np.clip(np.average(slopes, weights=weights), -cfg["max_weekly_trend"], cfg["max_weekly_trend"]))


def growth(factors: pd.DataFrame) -> dict:
    """{week: change against the week before}. The first week has its own target already."""
    level = factors["trend"] * factors["holiday"]
    before = level.shift(1)
    return (level / before.where(before > 0) - 1).iloc[1:].fillna(0).to_dict()


def split(total: int, weights) -> np.ndarray:
    """A whole number shared by weight. Without any weight, evenly."""
    weights = np.asarray(weights, dtype=float)
    return whole_units(int(total), weights if weights.sum() > 0 else np.ones(len(weights)))
