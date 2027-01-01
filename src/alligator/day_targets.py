"""The sales target per day and store on the Data page: past sales as the split needs them, and the tables shown."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from rdl.day_targets import (BEFORE, DAYS, Pattern, borrow, change_days, change_months, change_year, learn, spread, suggest,
                             weights)

from . import items, outlook, receipts, rules, storage

EMPTY = pd.DataFrame({"target": pd.Series(dtype="int64"), "typed": pd.Series(dtype=object)}, index=pd.DatetimeIndex([]))
OPEN_DAYS = 56                  # a store without a sale for longer than this is closed


# --- Past sales ------------------------------------------------------------------

def stores() -> list[str]:
    """The stores of the stock table. While that is the example, the stores of the imported receipts."""
    if storage.is_example("lines") and receipts.exists():
        last = receipts.load().groupby("store")["day"].max()
        return sorted(str(s) for s in last[last > last.max() - pd.Timedelta(days=OPEN_DAYS)].index)
    return sorted(str(s) for s in storage.load("lines")["store"].unique())


def _name(x) -> str:
    return " ".join(str(x).lower().split())


def history(names: list[str]) -> tuple[pd.DataFrame | None, pd.DataFrame | None, bool]:
    """(sales per day, sales per week, are they baht), a column per store. Receipts give days, the weekly sales table gives
    weeks. Sales of stores that are not in `names` are kept under their own name: they still show the pattern."""
    known = {_name(s): s for s in names}
    own = lambda s: s.map(lambda x: known.get(_name(x), str(x)))
    wide = lambda value, at, store: value.groupby([at, own(store).rename("store")]).sum(min_count=1).unstack("store")
    daily = None
    if receipts.exists():
        df = receipts.load()
        daily = wide(df["units"] * df["full_price"] * (1 - df["discount"]), df["day"], df["store"])
    table = outlook.past(storage.load("weekly_sales"), storage.settings()["week"])
    if table.empty:
        return daily, None, True
    table = items.add_money(items.with_items(table, storage.load("items")))
    money = bool(table.groupby("week")["value"].count().gt(0).all())     # no prices: units show the same pattern
    return daily, wide(table["value" if money else "sales"], table["week"], table["store"]), money


@dataclass
class Learned:
    stores: list[str]
    whole: Pattern                      # all stores together
    each: dict[str, Pattern]            # per store, with what it lacks from `whole`
    own: dict[str, bool]                # has the store sales of its own behind its pattern?
    year: dict[str, float | None]       # baht of the last 12 months, if they are all there. ALL = together
    share: pd.Series                    # how the year is split over the stores, adds up to 1
    daily: pd.DataFrame | None          # sales per day and store, for the last-year column


ALL = "All stores"


def learned() -> Learned:
    names = stores()
    holidays, cfg = storage.load("holidays"), rules.config()
    daily, weekly, money = history(names)
    total = lambda t: None if t is None else t.sum(axis=1, min_count=1).dropna()
    column = lambda t, s: None if t is None or s not in t else t[s].dropna()
    whole = learn(total(daily), total(weekly), holidays, cfg)
    each, own = {}, {}
    for s in names:
        # The same kind of sales as all stores together: a store's weeks don't mix with the others' days.
        p = learn(column(daily, s), None if whole.source == "days" else column(weekly, s), holidays, cfg)
        own[s] = p.source == whole.source != "none"
        each[s] = borrow(p, whole)
    used = {"days": daily, "weeks": weekly}.get(whole.source)
    known, full = whole.source == "days" or money, 365 if whole.source == "days" else 52
    year = {}
    for s in [ALL, *names]:
        sales = None if used is None or not known else total(used) if s == ALL else column(used, s)
        last = None if sales is None else sales[sales.index > used.index.max() - pd.Timedelta(days=364)]
        year[s] = float(last.sum()) if last is not None and len(last) >= full * 0.95 else None
    return Learned(names, whole, each, own, year, _share(names, used), daily if whole.source == "days" else None)


def _share(names: list[str], used: pd.DataFrame | None) -> pd.Series:
    """What each store sells, as a share. Over the time it was open, so a store that opened in the year counts in full."""
    size = pd.Series(np.nan, index=names, dtype=float)
    if used is not None:
        last = used[used.index > used.index.max() - pd.Timedelta(days=364)]
        for s in [s for s in names if s in last]:
            x = last[s].loc[last[s].first_valid_index():] if last[s].notna().any() else last[s].dropna()
            size[s] = x.fillna(0).mean()
    if size.isna().any() and not storage.is_example("lines"):       # a store without past sales: compare last week's for all
        lines = items.with_items(storage.load("lines"), storage.load("items"))
        price = lines["full_price"].fillna(lines["full_price"].mean()).fillna(1)
        size = (lines["last_week_sales"] * price).groupby(lines["store"]).sum().reindex(names).astype(float)
    size = size.fillna(0).clip(lower=0)
    return size / size.sum() if size.sum() > 0 else pd.Series(1 / len(names), index=names)


# --- The user's own pattern ---------------------------------------------------------

def typed(store: str = ALL) -> dict:
    """Weekday and holiday multipliers: those for all stores, with the store's own over them."""
    s = storage.settings()["day_targets"]
    mine = {} if store == ALL else s.get("stores", {}).get(store, {})
    return {g: {**s.get(g, {}), **mine.get(g, {})} for g in ("weekday", "event")}


def keep_typed(group: str, name: str, value: float | None, store: str = ALL) -> None:
    s = storage.settings()["day_targets"]
    change = lambda old: {k: v for k, v in old.items() if k != name} | ({} if value is None else {name: value})
    if store == ALL:
        new = {**s, group: change(s.get(group, {}))}
    else:
        mine = s.get("stores", {}).get(store, {})
        new = {**s, "stores": {**s.get("stores", {}), store: {**mine, group: change(mine.get(group, {}))}}}
    storage.save_settings(day_targets=new)


def locked(year: int) -> list[str]:
    """The stores whose year total was typed."""
    return storage.settings()["day_targets"].get("totals", {}).get(str(year), [])


def keep_locked(year: int, names: list[str]) -> None:
    s = storage.settings()["day_targets"]
    storage.save_settings(day_targets={**s, "totals": {**s.get("totals", {}), str(year): names}})


def day_weights(year: int, k: Learned, store: str = ALL) -> pd.DataFrame:
    return weights(year, k.whole if store == ALL else k.each[store], storage.load("holidays"), typed(store), rules.config())


# --- Changes, for one store or for all together ----------------------------------------

def _each(targets: dict, change) -> dict:
    """The same change for every store. If one can't, nothing changes and the message says which."""
    out = {}
    for s, t in targets.items():
        try:
            out[s] = change(s, t)
        except ValueError as e:
            raise ValueError(f"{s}: {e}" if len(targets) > 1 else str(e)) from None
    return out


def totals(targets: dict) -> pd.Series:
    return pd.Series({s: int(t["target"].sum()) for s, t in targets.items()}, dtype="int64")


def suggest_all(total: float, w: dict, share: pd.Series, old: dict, own: list[str]) -> dict:
    """`total` over the stores, then each store over its days. Typed numbers in `old` and the totals of stores in `own` stay."""
    now = totals(old)
    each = spread(total, share, now[[s for s in own if s in now.index]])
    return _each({s: old.get(s) for s in share.index}, lambda s, t: suggest(each[s], w[s]["weight"], t))


def change_all(targets: dict, w: dict, new: dict, keep: bool, months: bool) -> dict:
    """A day or month of all stores together: every store moves by its part of that day or month now."""
    change, parts = change_months if months else change_days, {s: {} for s in targets}
    for at, x in new.items():
        on = lambda t: t.index.month == at if months else t.index == at
        if x is None:
            for s in targets:
                parts[s][at] = None
            continue
        size = pd.Series({s: float(t.loc[on(t), "target"].sum()) for s, t in targets.items()})
        if size.sum() <= 0:
            size = pd.Series({s: float(w[s].loc[on(w[s]), "weight"].sum()) for s in targets})
        for s, n in spread(x, size, pd.Series(dtype="int64")).items():
            parts[s][at] = int(n)
    return _each(targets, lambda s, t: change(t, parts[s], w[s]["weight"], keep))


def resize(targets: dict, w: dict, new: pd.Series) -> dict:
    """Other year totals per store."""
    return _each(targets, lambda s, t: t if t["target"].sum() == new[s] else change_year(t, new[s], w[s]["weight"]))


def over_stores(t: pd.DataFrame) -> dict:
    """Targets for all stores together, each day split by what the stores have that day, or else by what they sell."""
    now = storage.daily_targets() if _has_stores() else {}
    names, usual = stores(), learned().share
    parts = {s: [] for s in names}
    for d, x in t["target"].items():
        size = pd.Series({s: float(now[s]["target"].get(d, np.nan)) if s in now else np.nan for s in names})
        size = usual if size.isna().any() or size.sum() <= 0 else size
        for s, n in spread(x, size, pd.Series(dtype="int64")).items():
            parts[s].append(int(n))
    return {s: pd.DataFrame({"target": pd.Series(v, index=t.index, dtype="int64"), "typed": t["typed"]}) for s, v in parts.items()}


def _has_stores() -> bool:
    path = storage.folder() / "daily_targets.csv"
    return path.exists() and "store" in pd.read_csv(path, nrows=0).columns


# --- For the other pages ---------------------------------------------------------------

def complete(targets: dict | None = None) -> pd.DataFrame:
    """One column per store of the stock table, only the days on which every one has a target: with one store missing, the
    total would look too easy."""
    targets = storage.daily_targets() if targets is None else targets
    names = sorted(str(s) for s in storage.load("lines")["store"].unique())
    if not targets or any(s not in targets for s in names):
        return pd.DataFrame(index=pd.DatetimeIndex([]), columns=names, dtype=float)
    return pd.DataFrame({s: targets[s]["target"] for s in names}).dropna().sort_index()


# --- Tables ----------------------------------------------------------------------------

def together(targets: dict) -> pd.DataFrame:
    """All stores added up. typed: the mark the stores share, or how many have one."""
    marks = pd.DataFrame({s: t["typed"] for s, t in targets.items()})
    same = marks.nunique(axis=1).eq(1)
    return pd.DataFrame({"target": sum(t["target"] for t in targets.values()), "typed": marks.iloc[:, 0].where(same, "some")})


def month_table(t: pd.DataFrame, w: pd.DataFrame) -> pd.DataFrame:
    """One row per month of the year."""
    g = t.groupby(t.index.month)["target"].sum()
    marks = t.groupby(t.index.month)["typed"]
    names = w["event"].where(~w["event"].astype("string").str.startswith(BEFORE).fillna(True).astype(bool)).dropna()

    def mark(x) -> str:
        days = int((x == "day").sum())
        return ("Month" if (x == "month").any() else f"{days} day{'' if days == 1 else 's'}" if days else
                "Some stores" if (x == "some").any() else "Uploaded" if (x == "file").any() else "")
    return pd.DataFrame({
        "month": [f"{pd.Timestamp(2000, m, 1):%B}" for m in g.index], "target": g.to_numpy(),
        "share": (g / g.sum() * 100 if g.sum() else g * 0.0).to_numpy(), "yours": [mark(x) for _, x in marks],
        "events": [", ".join(dict.fromkeys(names[names.index.month == m])) for m in g.index]}, index=g.index)


def day_table(t: pd.DataFrame, w: pd.DataFrame, month: int, daily: pd.Series | None) -> pd.DataFrame:
    """One row per day of a month."""
    t, w = t[t.index.month == month], w[w.index.month == month]
    mark = {"day": "✓", "file": "Uploaded", "some": "Some stores"}
    out = pd.DataFrame({"date": t.index, "day": [DAYS[d.weekday()] for d in t.index],
                        "event": w["event"].fillna("").to_numpy(), "target": t["target"].to_numpy(),
                        "yours": [mark.get(x, "") for x in t["typed"]]}, index=t.index)
    if daily is not None:
        before = daily.reindex(t.index - pd.Timedelta(days=364))
        if before.notna().any():
            out["last_year"] = before.to_numpy()
    return out


def store_table(targets: dict, k: Learned, own: list[str]) -> pd.DataFrame:
    """One row per store: its target for the year."""
    t = totals(targets)
    before = pd.Series({s: k.year[s] for s in t.index}, dtype=float)
    out = pd.DataFrame({"store": t.index, "target": t.to_numpy(), "share": (t / t.sum() * 100 if t.sum() else t * 0.0).to_numpy(),
                        "yours": ["✓" if s in own else "" for s in t.index]}, index=t.index)
    if before.notna().any():
        out["last_year"] = before
        out["growth"] = (t / before.where(before > 0) - 1) * 100
    return out


def csv(targets: dict, w: pd.DataFrame, store: str = ALL) -> bytes:
    """To edit in Excel and upload again: a column per store, or for one store the column target."""
    out = pd.DataFrame({"date": w.index.strftime("%Y-%m-%d"), "day": [DAYS[d.weekday()] for d in w.index],
                        "event": w["event"].fillna("").to_numpy()})
    for s, t in targets.items():
        out["target" if store != ALL or len(targets) == 1 else s] = "" if t is None else t["target"].reindex(w.index).to_numpy()
    return out.to_csv(index=False).encode("utf-8-sig")


def moved(shown: pd.DataFrame, edited: pd.DataFrame, column: str = "target") -> dict:
    """{row label: new number, or None where the cell was emptied}."""
    new = pd.to_numeric(edited[column], errors="coerce")
    return {k: None if pd.isna(new[k]) else float(new[k]) for k in shown.index if pd.isna(new[k]) or new[k] != shown.at[k, column]}
