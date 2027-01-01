"""How much more sells at a discount: a starting effect per discount, corrected by past weeks.

Every discounted week in the sales history is one piece of evidence: its sales against
the full-price weeks around it. Measured price promotions in the campaign sheet count too.
It is worked out again from all data each time, so a new week of sales updates it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import load_yaml

SEEN = ["item", "category", "week", "discount", "normal", "lift", "source"]


def discount_weeks(sales: pd.DataFrame, skip=(), settings: dict | None = None) -> pd.DataFrame:
    """Past discounts and what they did.

    sales: item, category, week, sales, sell_price, full_price, and stock_end if known, per item
    and week over all stores. skip: (item, week) pairs to leave out, such as campaign and big
    holiday weeks, because their sales have another reason too.
    """
    cfg = settings or load_yaml("plan.yaml")["price_effect"]
    known = sales[(sales["full_price"] > 0) & sales["sell_price"].notna()]
    known = known[np.array([(i, w) not in skip for i, w in zip(known["item"], known["week"])], dtype=bool)]
    known = known.assign(off=1 - known["sell_price"] / known["full_price"])
    enough = known.groupby("item")["off"].transform("max") >= cfg["smallest_discount"] - 1e-9
    rows, day = [], np.timedelta64(1, "D")
    for item, g in known[enough].groupby("item", sort=False):
        g = g.assign(empty=g["stock_end"].eq(0) if "stock_end" in g else False)
        week, sold = g["week"].to_numpy(dtype="datetime64[ns]"), g["sales"].to_numpy(dtype=float)
        full = (g["off"] < cfg["smallest_discount"] - 1e-9).to_numpy()
        for w, s, d, c, empty in zip(week, sold, g["off"], g["category"], g["empty"]):
            # A week that sold out shows less than people wanted.
            if d < cfg["smallest_discount"] - 1e-9 or empty:
                continue
            near = sold[full & (abs((week - w) / day) <= 7 * cfg["weeks_around"])]
            if len(near) >= 3 and near.mean() >= cfg["smallest_normal"]:
                rows.append([item, c, pd.Timestamp(w), d, near.mean(), s / near.mean(), "sales history"])
    return pd.DataFrame(rows, columns=SEEN)


def promotions(log: pd.DataFrame, start: dict) -> pd.DataFrame:
    """Measured price promotions from the campaign log, except those that ran out of stock."""
    mine = log[log["type"].astype(str).str.contains("price", case=False) & ~log["ran_out"].astype(bool)]
    mine = mine[mine["discount"] > 0]
    return pd.DataFrame({"item": mine["campaign_id"], "category": mine["category"],
                         "week": mine["campaign_id"].map(start), "discount": mine["discount"],
                         "normal": np.nan, "lift": mine["uplift"], "source": "campaign sheet"}, columns=SEEN)


@dataclass
class PriceEffect:
    seen: pd.DataFrame
    cfg: dict

    def __post_init__(self):
        self._off = self.seen["discount"].to_numpy(dtype=float)
        self._lift = self.seen["lift"].to_numpy(dtype=float)
        # What is learned is how far real lifts are above or below the starting effect.
        self._ratio = self._lift / self.start(self._off)
        # A big seller says more than an item that sells three a week.
        self._vote = (self.seen["normal"].to_numpy(dtype=float) / self.cfg["full_vote"]).clip(0, 1)
        self._vote[np.isnan(self._vote)] = 1
        self._category = self.seen["category"].astype(str).str.lower().to_numpy(dtype=object)
        self._points, self._sums = np.unique(self._off.round(2)), {}

    def start(self, discount):
        """The starting effect, on straight lines between the levels in the settings."""
        level = sorted(self.cfg["start"].items())
        return np.interp(discount, [0, *(d for d, _ in level)], [1, *(x for _, x in level)])

    def _near(self, discounts: np.ndarray, i=slice(None)) -> np.ndarray:
        """Per discount asked (row) and past discount (column): is it similar?"""
        return abs(self._off[i] - discounts[:, None]) <= self.cfg["similar_discount"] + 1e-9

    def _average(self, discounts: np.ndarray, category: str, skip=None) -> np.ndarray:
        """The starting effect, corrected by the past lifts at similar discounts."""
        w = np.where(self._category == category, 1.0, self.cfg["other_category"]) * self._vote
        known = discounts is self._points
        if not (known and category in self._sums):
            near = self._near(discounts)
            sums = near @ (w * self._ratio), near @ w
            if known:
                self._sums[category] = sums
        else:
            sums = self._sums[category]
        total, votes = sums
        if skip is not None:
            mine = self._near(discounts, [skip])[:, 0] * w[skip]
            total, votes = total - mine * self._ratio[skip], votes - mine
        k = self.cfg["start_counts_as"]
        return self.start(discounts) * (k + total) / (k + votes)

    def lift(self, discount: float, category=None, skip=None) -> float:
        """Sales multiplier at this discount. A deeper discount never gets less than a smaller one,
        judged at the discounts seen before."""
        if not discount >= self.cfg["smallest_discount"] - 1e-9:
            return 1.0
        category, points = str(category).lower(), self._points
        level = np.maximum.accumulate(self._average(points, category, skip)) if len(points) else points
        out = max([self._average(np.array([discount]), category, skip)[0], *level[points < discount][-1:]])
        return float(min([out, *level[points > discount][:1]]))

    def overview(self) -> pd.DataFrame:
        """Per category and discount band: what was seen and what is used now."""
        bands, rows = self.cfg["bands"], []
        for category, g in self.seen.groupby(self.seen["category"].fillna("(no category)"), sort=True):
            for lo, hi in zip(bands[:-1], bands[1:]):
                mine = g[(g["discount"] >= lo - 1e-9) & (g["discount"] < hi - 1e-9)]
                if len(mine):
                    d = mine["discount"].mean()
                    rows.append({"category": category, "low": lo, "high": hi, "weeks": len(mine), "discount": d,
                                 "seen": float(np.average(mine["lift"], weights=self._vote[mine.index])), "used": self.lift(d, category)})
        return pd.DataFrame(rows, columns=["category", "low", "high", "weeks", "discount", "seen", "used"])

    def miss(self) -> tuple[float, float]:
        """Average miss on past discounts, as a multiple of normal sales: each guessed from the others,
        and with the starting effect alone."""
        if self.seen.empty:
            return np.nan, np.nan
        latest = range(max(len(self.seen) - 200, 0), len(self.seen))
        real, vote = self._lift[latest], self._vote[latest]
        guess = np.array([self.lift(self._off[i], self._category[i], i) for i in latest])
        off = lambda x: float(np.average(abs(x - real), weights=vote))
        return off(guess), off(self.start(self._off[latest]))


def learn(weeks: list[pd.DataFrame], log: pd.DataFrame, start: dict, settings: dict | None = None) -> PriceEffect:
    """weeks: results of `discount_weeks`. start: {campaign ID: first day}."""
    cfg = settings or load_yaml("plan.yaml")["price_effect"]
    parts = [x for x in (*weeks, promotions(log, start)) if len(x)]
    seen = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=SEEN)
    return PriceEffect(seen.sort_values("week", kind="stable", na_position="first", ignore_index=True), cfg)
