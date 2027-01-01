"""A yearly sales target split into days, from what past sales and the holiday list say.

day weight = month × weekday × event. Events are holidays and, for the big ones, the days people shop ahead.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import load_yaml
from .targets import WEEK, _effects, split, week_kind

DAY = pd.Timedelta(days=1)
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
BEFORE = "before "
SEEN = "past sales"
MIN_DAYS = 56               # fewer days of sales than this say nothing about weekdays
MIN_IN_MONTH = 7            # ordinary days a month needs


@dataclass
class Pattern:
    """What past sales say. Weekdays and months are around 1. An event is a multiplier on the day it falls on."""
    weekday: list[float]
    month: dict[int, float] = field(default_factory=dict)       # only the months seen
    event: dict[str, float] = field(default_factory=dict)       # 1 = measured, no clear effect
    level: dict[str, float] = field(default_factory=dict)       # the same against an average day of any weekday
    source: str = "none"                                        # days, weeks or none
    first: pd.Timestamp | None = None
    last: pd.Timestamp | None = None


def learn(daily: pd.Series | None, weekly: pd.Series | None, holidays: pd.DataFrame, settings: dict | None = None) -> Pattern:
    """`daily`: sales by day. `weekly`: sales by week start, used only without enough days."""
    cfg = settings or load_yaml("plan.yaml")
    guess = [float(cfg["day_targets"]["weekday"][d]) for d in DAYS]
    guess = [x * 7 / sum(guess) for x in guess]
    shop_ahead = cfg["targets"]["shop_ahead"]
    if daily is not None and (daily > 0).sum() >= MIN_DAYS:
        return _from_days(daily, holidays, shop_ahead, guess, cfg["targets"]["ignore_effect"])
    if weekly is None or not len(weekly.dropna()):
        return Pattern(guess)
    weekly = weekly.dropna().sort_index()
    kind = week_kind(holidays, list(weekly.index), shop_ahead)
    # Only the big holidays move a whole week. In weekly sales the effect of a single day can't be seen.
    big = pd.Series([k if k and k.removeprefix(BEFORE) in shop_ahead else None for k in kind], index=weekly.index, dtype=object)
    effect = _effects(weekly, big, cfg["targets"]["ignore_effect"])
    plain = weekly[big.isna()]
    days = pd.Series(np.repeat(plain.to_numpy(dtype=float) / 7, 7),
                     index=[w + n * DAY for w in plain.index for n in range(7)], dtype=float)
    return Pattern(guess, _months(days), effect, {}, "weeks", weekly.index.min(), weekly.index.max() + 6 * DAY)


def _from_days(daily, holidays, shop_ahead, guess, ignore) -> Pattern:
    s = daily.groupby(level=0).sum().astype(float)
    s = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="D"))
    # A day without sales is a closed day. More than a week of them is a gap in the data.
    empty = s.isna()
    s = s.mask(empty & (empty.groupby((~empty).cumsum()).transform("sum") <= 7), 0.0)
    event = events(holidays, s.index, shop_ahead)
    plain = s[event.isna() & s.notna()]
    near = plain.reindex(s.index).rolling(28, center=True, min_periods=14).mean()
    ratio = (plain / near).clip(upper=3).dropna()
    weekday = ratio.groupby(ratio.index.weekday).mean().reindex(range(7))
    weekday = weekday.fillna(pd.Series(guess)) if weekday.isna().any() else weekday
    weekday = weekday * 7 / weekday.sum()
    usual = pd.Series(weekday.reindex(s.index.weekday).to_numpy(), index=s.index)
    base = (plain / usual.where(usual > 0)).reindex(s.index).rolling(29, center=True, min_periods=10).mean()
    against = s / (base * usual).where(base * usual > 0)
    normal = against[plain.index].dropna()
    noise = float(np.log(normal[normal > 0]).std()) if (normal > 0).sum() > 2 else 0.0
    found, level = {}, {}
    for name, days in against[event.notna() & against.notna()].groupby(event):
        x = float(days.mean())
        # Smaller than what any day can be off by chance: no clear effect.
        clear = abs(np.log(max(x, 0.05))) >= max(noise / np.sqrt(len(days)), np.log(1 + ignore))
        found[name] = float(np.clip(x, 0, 5)) if clear else 1.0
        level[name] = float(np.clip((s[days.index] / base[days.index]).mean(), 0, 7))
    return Pattern([float(x) for x in weekday], _months((plain / usual.where(usual > 0)).dropna()), found, level,
                   "days", s.index.min(), s.index.max())


def _months(days: pd.Series) -> dict[int, float]:
    """Each calendar month against the others, from the latest time it was seen. Where the same months were seen a year
    apart, the older ones are first raised by the growth between, so growth does not look like season."""
    g = days.groupby([days.index.year, days.index.month])
    level = g.mean()[g.size() >= MIN_IN_MONTH]
    if level.empty:
        return {}
    at = dict(level.items())
    pairs = [at[y, m] / at[y - 1, m] for y, m in at if at.get((y - 1, m), 0) > 0]
    growth = float(np.clip(np.median(pairs), 0.5, 2)) if pairs else 1.0
    last = max(y for y, _ in at)
    latest = {m: max(y for y, n in at if n == m) for m in {m for _, m in at}}
    out = {m: at[y, m] * growth ** (last - y) for m, y in sorted(latest.items())}
    middle = np.mean(list(out.values()))
    return {m: float(x / middle) for m, x in out.items()} if middle > 0 else {}


def events(holidays: pd.DataFrame, days, shop_ahead: list[str]) -> pd.Series:
    """The holiday on each day, or 'before X' in the 7 days before a big one. None for an ordinary day."""
    days = pd.DatetimeIndex(days)
    names = {}
    for d, h in zip(pd.to_datetime(holidays["date"]), holidays["holiday"]):
        names.setdefault(d, h)
    # New Year's Day is always the same day, and the list may end in December.
    end = days.max().year
    if "New Year's Day" in shop_ahead and pd.Timestamp(end, 1, 1) in names:
        names.setdefault(pd.Timestamp(end + 1, 1, 1), "New Year's Day")
    out = dict.fromkeys(days)
    for d, h in names.items():
        if h in shop_ahead:
            for n in range(1, 8):
                if d - n * DAY in out and out[d - n * DAY] is None:
                    out[d - n * DAY] = BEFORE + h
    for d, h in names.items():
        if d in out:
            out[d] = h
    return pd.Series(out, index=days, dtype=object)


def weights(year: int, pattern: Pattern, holidays: pd.DataFrame, typed: dict | None = None, settings: dict | None = None) -> pd.DataFrame:
    """One row per day of the year: month, weekday and event multipliers, and their product.

    `typed`: {"weekday": {"Mon": x}, "event": {name: x}}, the user's own numbers.
    """
    typed = typed or {}
    shop_ahead = (settings or load_yaml("plan.yaml"))["targets"]["shop_ahead"]
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    week = [float(typed.get("weekday", {}).get(d, pattern.weekday[n])) for n, d in enumerate(DAYS)]
    event = events(holidays, days, shop_ahead)
    kind = pd.Series(None, index=days, dtype=object)
    if pattern.source == "weeks":                                 # the effect was measured on whole weeks
        monday = pd.DatetimeIndex(days - pd.to_timedelta(days.weekday, unit="D"))
        k = week_kind(holidays, list(monday.unique()), shop_ahead)
        kind = pd.Series(k.reindex(monday).to_numpy(), index=days, dtype=object)
        single = event.where(~event.astype("string").str.startswith(BEFORE).fillna(False).astype(bool))
        big = kind.where([k is not None and k.removeprefix(BEFORE) in shop_ahead for k in kind])
        event = single.where(single.notna(), big)
        event = event.where(event.notna(), None)
    factor, source = [], []
    for d, name, whole in zip(days, event, kind):
        x, how = _event(name, whole, week[d.weekday()], week[6], pattern, typed.get("event", {}))
        factor.append(x), source.append(how)
    out = pd.DataFrame({"month": [pattern.month.get(d.month, 1.0) for d in days], "weekday": [week[d.weekday()] for d in days],
                        "event": event, "event_x": factor, "event_source": source}, index=days)
    out["weight"] = out["month"] * out["weekday"] * out["event_x"]
    return out


def _event(name, whole, weekday: float, sunday: float, p: Pattern, typed: dict) -> tuple[float, str]:
    if name is not None and name in typed:
        return float(typed[name]), "yours"
    if whole in p.event and p.source == "weeks":
        return p.event[whole], SEEN if p.event[whole] != 1 else SEEN + ", no clear effect"
    if name is None:
        return 1.0, ""
    if name in p.event and p.source == "days":
        x = p.event[name]
        if x > 1 and weekday > 0 and name in p.level and not name.startswith(BEFORE):
            # Measured on a weekday and now in a weekend: as busy as it was, not the weekend times that.
            x = max(p.level[name] / weekday, 1.0)
        return x, SEEN if p.event[name] != 1 else SEEN + ", no clear effect"
    if name.startswith(BEFORE) or weekday <= 0:
        return 1.0, "not seen yet"
    return max(sunday / weekday, 1.0), "not seen yet, so like a Sunday"


# --- The targets ---------------------------------------------------------------

# A table of targets: index = day, columns target (whole baht) and typed: "" suggested, "month" in a month whose total
# was typed, "day" typed itself, "file" uploaded. Uploaded days stay when the year is suggested again, but share the
# difference when another day or month is typed: after uploading a whole year nothing else could.
STAYS = ("day", "file")

def change_year(t: pd.DataFrame, total: float, weight: pd.Series) -> pd.DataFrame:
    """Another total for the year: what was typed stays, the other days keep their shape."""
    free = t["typed"].isin(["", "file"])
    return t.assign(target=spread(total, _by(t["target"], weight), t[~free]["target"]))


def change_stores(now: pd.Series, new: dict, locked: list, share: pd.Series, keep: bool) -> tuple[pd.Series, list]:
    """Typed year totals per store: {store: baht, or None for back to the suggestion}. `keep`: the stores that were not typed
    share the difference. Returns the totals, and the stores whose total is now typed."""
    out = now.astype("int64").copy()
    locked = [s for s in locked if s not in new] + [s for s, x in new.items() if x is not None]
    for s, x in new.items():
        if x is not None:
            out[s] = int(round(x))
    back = [s for s, x in new.items() if x is None]
    rest = [s for s in now.index if s not in locked and s not in back]
    usual = now.astype(float)
    if back:
        scale = now[rest].sum() / share[rest].sum() if rest and share[rest].sum() > 0 and now[rest].sum() > 0 else 0
        usual[back] = share[back] * scale if scale else share[back]
        if scale:
            out[back] = usual[back].round().astype("int64")
    if keep:
        out = spread(now.sum(), usual if usual.drop(locked, errors="ignore").sum() > 0 else share, out[[s for s in now.index if s in locked]])
    return out, [s for s in now.index if s in locked]


def borrow(own: Pattern, whole: Pattern) -> Pattern:
    """A store's own pattern, with what it has not shown yet from all stores together."""
    if own.source != whole.source or own.source == "none":
        return whole
    # Part of a year has no season: its months would be compared with each other only.
    month = own.month if len(own.month) == 12 or len(own.month) >= len(whole.month) else whole.month
    return Pattern(own.weekday, month, whole.event | own.event, whole.level | own.level, own.source, own.first, own.last)


def spread(total: float, weight: pd.Series, fixed: pd.Series) -> pd.Series:
    """`total` over the days of `weight`. Days in `fixed` keep their number, the others share the rest by weight."""
    free = weight.index.difference(fixed.index)
    rest = int(round(total)) - int(fixed.sum())
    if rest < 0:
        raise ValueError(f"the numbers you typed already add up to ฿{fixed.sum():,.0f}, more than ฿{total:,.0f}")
    if not len(free) and rest:
        raise ValueError(f"every number here is one you typed, so ฿{rest:,.0f} has nowhere to go")
    out = pd.Series(0, index=weight.index, dtype="int64")
    out[fixed.index] = fixed.astype("int64")
    if len(free):
        out[free] = split(rest, weight[free])
    return out


def suggest(total: float, weight: pd.Series, old: pd.DataFrame | None = None) -> pd.DataFrame:
    """The whole year. Typed days and the totals of typed months in `old` stay."""
    new = pd.DataFrame({"target": 0, "typed": ""}, index=weight.index)
    if old is not None:
        old = old.reindex(weight.index)
        new["typed"] = old["typed"].fillna("").where(old["target"].notna(), "")
    months = new.index.month
    mine = {m for m in new.index[new["typed"] == "month"].month}
    fixed = []
    for m in mine:
        at = new.index[months == m]
        keep = old.loc[at][new.loc[at, "typed"].isin(STAYS)]["target"]
        fixed.append(spread(old.loc[at, "target"].sum(), weight[at], keep))
    alone = new.index[new["typed"].isin(STAYS) & ~months.isin(list(mine))]
    if len(alone):
        fixed.append(old.loc[alone, "target"])
    fixed = pd.concat(fixed) if fixed else pd.Series(dtype="int64", index=new.index[:0])
    new["target"] = spread(total, weight, fixed)
    return new


def change_days(t: pd.DataFrame, new: dict, weight: pd.Series, keep: bool) -> pd.DataFrame:
    """Typed days: {day: baht, or None for back to the suggestion}. `keep`: the month's other days share the difference."""
    t = t.copy()
    for m in {d.month for d in new}:
        at = t.index[t.index.month == m]
        total, was = t.loc[at, "target"].sum(), t.loc[at]
        month = "month" if (was["typed"] == "month").any() else ""
        asked = {d: x for d, x in new.items() if d.month == m}
        for d, x in asked.items():
            t.loc[d, "typed"] = month if x is None else "day"
            if x is not None:
                t.loc[d, "target"] = int(round(x))
        back = [d for d, x in asked.items() if x is None]
        fixed = t.loc[at][t.loc[at, "typed"] == "day"]["target"]
        if keep:
            t.loc[at, "target"] = spread(total, _by(was["target"], weight[at], back), fixed)
        elif back:
            # A day goes back to what the days that were never typed suggest for it.
            plain = at[(was["typed"] != "day").to_numpy()]
            rate = was.loc[plain, "target"].sum() / weight[plain].sum() if len(plain) and weight[plain].sum() else 0
            for d in back:
                t.loc[d, "target"] = int(round(weight[d] * rate)) if rate else was.loc[d, "target"]
    return t


def change_months(t: pd.DataFrame, new: dict, weight: pd.Series, keep: bool) -> pd.DataFrame:
    """Typed month totals: {month: baht, or None for back to the suggestion}. `keep`: the months not typed share the difference."""
    year, out = t["target"].sum(), t.copy()
    for m, x in new.items():
        at = out.index[out.index.month == m]
        day = out.loc[at, "typed"] == "day"
        out.loc[at[~day], "typed"] = "" if x is None else "month"
        if x is not None:
            try:
                out.loc[at, "target"] = spread(x, _by(t.loc[at, "target"], weight[at]), out.loc[at][day]["target"])
            except ValueError as e:
                raise ValueError(f"{at[0]:%B}: {e}") from None
    back = [m for m, x in new.items() if x is None]
    free = out["typed"].isin(["", "file"])
    at = out.index[free]
    if keep:
        again = [d for d in at if d.month in back]
        fixed = out[~free]["target"]
        out["target"] = spread(year, _by(t["target"], weight, again), fixed)
    elif back:
        others = at[~at.month.isin(back)]
        rate = t.loc[others, "target"].sum() / weight[others].sum() if len(others) and weight[others].sum() else 0
        again = at[at.month.isin(back)]
        if rate:
            out.loc[again, "target"] = (weight[again] * rate).round().astype("int64")
    return out


def _by(now: pd.Series, weight: pd.Series, back=()) -> pd.Series:
    """What to share by: the numbers there are now, so earlier choices keep their shape. Days going `back` join
    with their suggested weight, at the scale of the rest."""
    out = now.astype(float).copy()
    rest = now.index.difference(pd.DatetimeIndex(back))
    if not len(rest) or now[rest].sum() <= 0 or weight[rest].sum() <= 0:
        return weight.astype(float)
    if len(back):
        out[list(back)] = weight[list(back)] * now[rest].sum() / weight[rest].sum()
    return out
