"""The sales target per day on the Data page: past sales as the split needs them, and the tables shown."""
from __future__ import annotations

import pandas as pd

from rdl.day_targets import BEFORE, DAYS, Pattern, learn, weights

from . import items, outlook, receipts, rules, storage


def history() -> tuple[pd.Series | None, pd.Series | None, bool]:
    """(sales per day, sales per week, are they baht). Receipts give days. The weekly sales table gives weeks."""
    daily = None
    if receipts.exists():
        df = receipts.load()
        daily = (df["units"] * df["full_price"] * (1 - df["discount"])).groupby(df["day"]).sum()
    table = outlook.past(storage.load("weekly_sales"), storage.settings()["week"])
    if table.empty:
        return daily, None, True
    table = items.add_money(items.with_items(table, storage.load("items")))
    weekly = table.groupby("week")["value"].sum(min_count=1)
    if weekly.notna().all():
        return daily, weekly, True
    return daily, table.groupby("week")["sales"].sum(), False            # no prices: units show the same pattern


def pattern() -> tuple[Pattern, float | None, pd.Series | None]:
    """(what past sales say, baht of the last 12 months if they are all there, sales per day)."""
    daily, weekly, money = history()
    p = learn(daily, weekly, storage.load("holidays"), rules.config())
    used, whole, known = (daily, 365, True) if p.source == "days" else (weekly, 52, money)
    year = None
    if p.source != "none" and known:
        last = used[used.index > used.index.max() - pd.Timedelta(days=364)]
        if len(last) >= whole * 0.95:
            year = float(last.sum())
    return p, year, daily if p.source == "days" else None


def typed() -> dict:
    return storage.settings()["day_targets"]


def keep_typed(group: str, name: str, value: float | None) -> None:
    now = typed()
    mine = {k: v for k, v in now.get(group, {}).items() if k != name}
    storage.save_settings(day_targets={**now, group: mine if value is None else {**mine, name: value}})


def day_weights(year: int, p: Pattern) -> pd.DataFrame:
    return weights(year, p, storage.load("holidays"), typed(), rules.config())


def month_table(t: pd.DataFrame, w: pd.DataFrame) -> pd.DataFrame:
    """One row per month of the year."""
    g = t.groupby(t.index.month)["target"].sum()
    marks = t.groupby(t.index.month)["typed"]
    names = w["event"].where(~w["event"].astype("string").str.startswith(BEFORE).fillna(True).astype(bool)).dropna()
    return pd.DataFrame({
        "month": [f"{pd.Timestamp(2000, m, 1):%B}" for m in g.index], "target": g.to_numpy(),
        "share": (g / g.sum() * 100 if g.sum() else g * 0.0).to_numpy(),
        "yours": ["Month" if (x == "month").any() else f"{n} day{'' if n == 1 else 's'}" if (n := (x == "day").sum()) else
                  "Uploaded" if (x == "file").any() else "" for _, x in marks],
        "events": [", ".join(dict.fromkeys(names[names.index.month == m])) for m in g.index]}, index=g.index)


def day_table(t: pd.DataFrame, w: pd.DataFrame, month: int, daily: pd.Series | None) -> pd.DataFrame:
    """One row per day of a month."""
    t, w = t[t.index.month == month], w[w.index.month == month]
    out = pd.DataFrame({"date": t.index, "day": [DAYS[d.weekday()] for d in t.index],
                        "event": w["event"].fillna("").to_numpy(), "target": t["target"].to_numpy(),
                        "yours": [{"day": "✓", "file": "Uploaded"}.get(x, "") for x in t["typed"]]}, index=t.index)
    if daily is not None:
        before = daily.reindex(t.index - pd.Timedelta(days=364))
        if before.notna().any():
            out["last_year"] = before.to_numpy()
    return out


def csv(t: pd.DataFrame, w: pd.DataFrame) -> bytes:
    """To edit in Excel and upload again. Only date and target are read back."""
    out = pd.DataFrame({"date": t.index.strftime("%Y-%m-%d"), "day": [DAYS[d.weekday()] for d in t.index],
                        "event": w["event"].fillna("").to_numpy(), "target": t["target"].to_numpy()})
    return out.to_csv(index=False).encode("utf-8-sig")


def moved(shown: pd.DataFrame, edited: pd.DataFrame, column: str = "target") -> dict:
    """{row label: new number, or None where the cell was emptied}."""
    new = pd.to_numeric(edited[column], errors="coerce")
    return {k: None if pd.isna(new[k]) else float(new[k]) for k in shown.index if pd.isna(new[k]) or new[k] != shown.at[k, column]}
