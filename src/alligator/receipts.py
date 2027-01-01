"""Past sales from the shop system: receipt lines with the price paid, to learn what discounts do.

Only store, day, item, category, units and price are read. Customer names, phone numbers and
staff are never loaded. The result stays in data/alligator/past_sales.csv, which is never committed.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from rdl.config import load_yaml
from rdl.price_effect import SEEN, discount_weeks as learn_weeks
from rdl.targets import WEEK, week_kind

from . import storage

# Our name: the file's column names, first match counts.
COLUMNS = {"day": ["Date"], "store": ["Store"], "receipt": ["Internal reference", "Number"], "code": ["Item Code"],
           "name": ["Item description"], "class": ["Class"], "brand": ["Brand"], "units": ["Qty"],
           "full": ["Base price"], "paid": ["Tax incl. total"], "canceled": ["Receipt canceled"],
           "reason": ["Line discount type"]}
OPTIONAL = {"class", "brand", "canceled", "reason"}
KEPT = ["day", "store", "item", "category", "units", "discount", "full_price"]
NOT_FOR_SALE = "shopping bag|delivery|sticker"


def read(file, name: str) -> pd.DataFrame:
    """The columns we need from an Excel or CSV file of receipt lines."""
    wanted = {c for names in COLUMNS.values() for c in names}
    pick = lambda c: str(c).strip() in wanted
    df = pd.read_csv(file, usecols=pick) if name.lower().endswith(".csv") else \
        pd.read_excel(file, usecols=pick, engine="calamine")
    df.columns = [str(c).strip() for c in df.columns]
    found = {ours: next((c for c in names if c in df), None) for ours, names in COLUMNS.items()}
    missing = [COLUMNS[k][0] for k, c in found.items() if c is None and k not in OPTIONAL]
    if missing:
        raise ValueError(f"{name}: columns missing: {', '.join(missing)}")
    return pd.DataFrame({k: df[c] if c else "" for k, c in found.items()})


def tidy(lines: pd.DataFrame) -> pd.DataFrame:
    """One row per store, day, item and discount."""
    df = lines.assign(**{c: pd.to_numeric(lines[c], errors="coerce") for c in ("units", "full", "paid")},
                      day=pd.to_datetime(lines["day"], errors="coerce").dt.normalize())
    text = (df["class"].astype(str) + " " + df["name"].astype(str)).str.lower()
    df = df[df["day"].notna() & (df["units"] > 0) & (df["full"] > 0) & (df["paid"] >= 0)
            & ~df["canceled"].astype(str).str.strip().str.upper().eq("X")            # returns are left out too
            & ~df["reason"].astype(str).str.contains("staff", case=False) & ~text.str.contains(NOT_FOR_SALE)].copy()
    if df.empty:
        raise ValueError("no sales with a price found")
    # Gifts: items that are mostly given away. They are not sales.
    given = df["units"].where(df["paid"] == 0, 0).groupby(df["code"]).sum() / df.groupby("code")["units"].sum()
    df = df[~df["code"].map(given).gt(0.5)].copy()
    value = df["full"] * df["units"]
    df["discount"] = (1 - df["paid"] / value).clip(0, 1)
    # Buy 1 get 1 free: the free item and the full-price items on its receipt share the discount.
    visit = df["store"].astype(str) + "|" + df["day"].astype(str) + "|" + df["receipt"].astype(str)
    free = df["discount"] > 0.99
    deal = visit.isin(visit[free]) & (free | (df["discount"] < 0.02))
    shared = 1 - df["paid"][deal].groupby(visit[deal]).sum() / value[deal].groupby(visit[deal]).sum()
    df["discount"] = df["discount"].mask(deal, visit.map(shared.to_dict()).astype(float))
    df = df[df["discount"] < 0.95]
    df["item"] = df["name"].astype(str).str.split(" - ").str[0].str.strip()          # all colors together
    df["category"] = categories(df["class"], df["name"])
    df["discount"] = df["discount"].round(2)
    df = df.rename(columns={"full": "full_price"})
    return df.groupby([c for c in KEPT if c != "units"], as_index=False)["units"].sum()[KEPT]


def categories(kinds, names) -> list[str]:
    """For each item the first category with a word in its class, or else in its name."""
    words = load_yaml("categories.yaml")

    @lru_cache(maxsize=None)
    def find(kind: str, name: str) -> str:
        return next((group for text in (kind.lower(), name.lower()) for group, has in words.items()
                     if any(w in text for w in has)), "other")
    return [find(str(k), str(n)) for k, n in zip(kinds, names)]


# --- Keep and use -------------------------------------------------------------

def _path():
    return storage.folder() / "past_sales.csv"


def load() -> pd.DataFrame:
    if not _path().exists():
        return pd.DataFrame(columns=KEPT)
    return pd.read_csv(_path(), parse_dates=["day"])


def exists() -> bool:
    return _path().exists()


def last_day():
    """The last day with imported sales, or None."""
    return _last_day(str(_path()), _path().stat().st_mtime_ns) if exists() else None


@lru_cache(maxsize=2)
def _last_day(path: str, changed: int):
    return load()["day"].max()


def add(new: pd.DataFrame) -> None:
    """Add sales. For days and stores that are there already, the new file counts."""
    old = load()
    taken = set(zip(new["day"], new["store"]))
    old = old[np.array([k not in taken for k in zip(old["day"], old["store"])], dtype=bool)]
    both = pd.concat([x for x in (old, new) if len(x)], ignore_index=True).sort_values(["day", "store"], kind="stable")
    storage._write(_path(), both.to_csv(index=False, date_format="%Y-%m-%d"))


def clear() -> None:
    _path().unlink(missing_ok=True)


def discount_weeks() -> pd.DataFrame:
    """What past discounts did (rdl.price_effect). Read again only when the sales change."""
    path = _path()
    if not path.exists():
        return pd.DataFrame(columns=SEEN)
    holidays = storage.load("holidays")
    return _discount_weeks(str(path), path.stat().st_mtime_ns, tuple(zip(holidays["date"], holidays["holiday"]))).copy()


@lru_cache(maxsize=4)
def _discount_weeks(path: str, changed: int, holidays: tuple) -> pd.DataFrame:
    df = weekly(load())
    weeks = sorted(df["week"].unique())
    busy = busy_weeks(pd.DataFrame(holidays, columns=["date", "holiday"]), weeks)
    out = learn_weeks(df[~df["week"].isin(busy)])
    return out.assign(source="past sales")


def weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Sales per item and week, at the discount in the middle of the units sold, so a few
    members' or coupons' discounts don't make it a discount week."""
    df = df.assign(week=df["day"] - pd.to_timedelta(df["day"].dt.weekday, unit="D"))
    # The first and last weeks are often not whole.
    df = df[df.groupby("week")["day"].transform("nunique") >= 7].sort_values(["item", "week", "discount"], kind="stable")
    if df.empty:
        return pd.DataFrame(columns=["item", "category", "week", "sales", "sell_price", "full_price"])
    g = df.groupby(["item", "week"], sort=False)
    middle = g["units"].cumsum() >= g["units"].transform("sum") / 2
    out = df[middle].groupby(["item", "week"]).agg(discount=("discount", "first"), category=("category", "first"),
                                                   full_price=("full_price", "max"))
    out["sales"] = g["units"].sum()
    # A week without sales counts as 0, at the price of the week before, for up to 2 weeks in a row.
    out = out.reset_index()
    ends = out.groupby("item")["week"].agg(["min", "max"])
    every = [(i, w) for i, a, b in ends.itertuples() for w in pd.date_range(a, b, freq=WEEK)]
    out = pd.DataFrame(every, columns=["item", "week"]).merge(out, on=["item", "week"], how="left")
    price = ["discount", "full_price", "category"]
    out[price] = out.groupby("item")[price].ffill(limit=2)
    out = out[out["discount"].notna()].assign(sales=lambda x: x["sales"].fillna(0))
    return out.assign(sell_price=out["full_price"] * (1 - out["discount"]))[
        ["item", "category", "week", "sales", "sell_price", "full_price"]].reset_index(drop=True)


def busy_weeks(holidays: pd.DataFrame, weeks) -> set:
    """Weeks of the big holidays and the shopping week before: other reasons for extra sales."""
    ahead = load_yaml("plan.yaml")["targets"]["shop_ahead"]
    return {w for w, k in week_kind(holidays, list(weeks), ahead).items() if k and k.removeprefix("before ") in ahead}


# --- Item master --------------------------------------------------------------

MASTER = {"code": "SKU", "name": "Product Name", "class": "Class", "color": "Color", "full_price": "RTP (THB)",
          "cost": "Cost"}


def read_master(file) -> pd.DataFrame:
    """One row per item code from the item master, wherever its header row is. A cost of 0 is unknown."""
    raw = pd.read_excel(file, header=None, dtype=object, engine="calamine")
    text = raw.head(20).map(lambda x: str(x).strip())
    at = next((i for i, r in text.iterrows() if set(MASTER.values()) <= set(r)), None)
    if at is None:
        raise ValueError(f"no row with the columns {', '.join(MASTER.values())}")
    where = {ours: list(text.loc[at]).index(theirs) for ours, theirs in MASTER.items()}
    df = pd.DataFrame({ours: raw.iloc[at + 1:, i] for ours, i in where.items()}).dropna(subset=["code", "name"])
    for c in ("full_price", "cost"):
        value = pd.to_numeric(df[c], errors="coerce").astype(float)
        df[c] = value.where(value > 0)
    df["category"] = categories(df["class"], df["name"])
    for c in ("code", "name", "color"):
        df[c] = df[c].astype(str).str.strip()
    return df.groupby("code", as_index=False, sort=False)[["name", "color", "category", "full_price", "cost"]].first()


def save_master(df: pd.DataFrame) -> None:
    storage._write(storage.folder() / "item_master.csv", df.to_csv(index=False))


def load_master() -> pd.DataFrame:
    path = storage.folder() / "item_master.csv"
    if not path.exists():
        return pd.DataFrame(columns=["code", "name", "color", "category", "full_price", "cost"])
    return pd.read_csv(path, dtype={c: "string" for c in ("code", "name", "color", "category")}, keep_default_na=False,
                       na_values={"full_price": [""], "cost": [""]})


def fill_items(items: pd.DataFrame, lines: pd.DataFrame, master: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Every item in the plan, with what is empty filled from the master, and how many were found there.
    An item is the same if its style is the item code, or its style and color are the name and color."""
    low = lambda x: " ".join(str(x).lower().split())
    known = {}
    for r in master.to_dict("records"):
        known.setdefault((low(r["name"]), low(r["color"])), r)
        known.setdefault(low(r["code"]), r)
    out = lines[["style", "color"]].drop_duplicates().merge(items, on=["style", "color"], how="outer")
    found, rows = 0, []
    for r in out.to_dict("records"):
        m = known.get(low(r["style"])) or known.get((low(r["style"]), low(r["color"])))
        found += m is not None
        rows.append({k: (m or {}).get(k) if pd.isna(v) else v for k, v in r.items()})
    return pd.DataFrame(rows, columns=out.columns), found
