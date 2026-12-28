"""Load the M5 dataset into SQLite.

Tables (see docs/data_model.md):
  stores, items, sales_daily, events, recommendations
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from .config import load_stores, load_yaml

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    region TEXT NOT NULL,
    review_period_days INTEGER NOT NULL,
    lead_time_days INTEGER NOT NULL,
    review_weekday INTEGER NOT NULL,
    capacity_units INTEGER
);
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    dept TEXT NOT NULL,
    category TEXT NOT NULL,
    median_price REAL,
    price_tier TEXT NOT NULL,
    case_pack INTEGER NOT NULL,
    moq INTEGER NOT NULL,
    launch_date TEXT
);
CREATE TABLE IF NOT EXISTS sales_daily (
    store_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    date TEXT NOT NULL,
    units INTEGER NOT NULL,
    price REAL,
    PRIMARY KEY (store_id, item_id, date)
);
CREATE TABLE IF NOT EXISTS events (
    date TEXT NOT NULL,
    event TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recommendations (
    run_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    qty INTEGER NOT NULL,
    reason TEXT,
    rule_trace TEXT,
    status TEXT NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'accepted', 'edited', 'rejected')),
    override_qty INTEGER,
    override_reason TEXT,
    PRIMARY KEY (run_id, store_id, item_id, as_of_date)
);
"""


def read_m5(raw_dir: Path, categories: list[str], start_date: str):
    """Read the three M5 CSVs and return (sales_long, items) DataFrames."""
    cal = pd.read_csv(raw_dir / "calendar.csv", usecols=["d", "date", "wm_yr_wk"])
    cal["date"] = pd.to_datetime(cal["date"])
    sales = pd.read_csv(raw_dir / "sales_train_evaluation.csv")
    sales = sales[sales["cat_id"].isin(categories)]

    keep = cal.loc[cal["date"] >= pd.Timestamp(start_date), "d"]
    keep = [d for d in keep if d in sales.columns]
    long = sales.melt(
        id_vars=["item_id", "dept_id", "cat_id", "store_id"],
        value_vars=keep, var_name="d", value_name="units",
    ).merge(cal, on="d")

    prices = pd.read_csv(raw_dir / "sell_prices.csv")
    prices = prices[prices["item_id"].isin(sales["item_id"].unique())]
    long = long.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")
    long = long.rename(columns={"sell_price": "price"})

    items = _build_items(sales, prices, cal)
    return long[["store_id", "item_id", "date", "units", "price"]], items


def read_events(raw_dir: Path) -> pd.DataFrame:
    """Holidays and events from the M5 calendar, one row per date and event."""
    cal = pd.read_csv(raw_dir / "calendar.csv")
    names = [c for c in ("event_name_1", "event_name_2") if c in cal.columns]
    parts = [cal[["date", c]].set_axis(["date", "event"], axis=1) for c in names]
    empty = pd.DataFrame(columns=["date", "event"])
    return pd.concat(parts).dropna() if parts else empty


def _build_items(sales: pd.DataFrame, prices: pd.DataFrame, cal: pd.DataFrame) -> pd.DataFrame:
    item_cfg = load_yaml("items.yaml")
    tiers = item_cfg["price_tiers"]

    items = sales[["item_id", "dept_id", "cat_id"]].drop_duplicates("item_id")
    items = items.rename(columns={"dept_id": "dept", "cat_id": "category"})
    med = prices.groupby("item_id")["sell_price"].median().rename("median_price")
    items = items.merge(med, on="item_id", how="left")
    items["price_tier"] = pd.qcut(items["median_price"], 3, labels=["low", "mid", "high"]).astype(str)
    items["case_pack"] = items["price_tier"].map(lambda t: tiers[t]["case_pack"])
    items["moq"] = items["price_tier"].map(lambda t: tiers[t]["case_pack"] * tiers[t]["moq_packs"])

    # Launch date: first day with any sale in any store, over the full history.
    dcols = [c for c in sales.columns if c.startswith("d_")]
    by_item = sales.groupby("item_id")[dcols].sum()
    first_idx = (by_item.to_numpy() > 0).argmax(axis=1)
    d_to_date = dict(zip(cal["d"], cal["date"].dt.strftime("%Y-%m-%d")))
    items["launch_date"] = items["item_id"].map(
        dict(zip(by_item.index, [d_to_date[dcols[i]] for i in first_idx]))
    )
    return items


def build_database(raw_dir: Path, db_path: Path, backtest_start: str) -> None:
    """Load M5 into SQLite, with store capacity measured before backtest_start."""
    item_cfg = load_yaml("items.yaml")
    long, items = read_m5(raw_dir, item_cfg["categories"], item_cfg["start_date"])
    stores, cap_weeks = load_stores()

    pre = long[long["date"] < pd.Timestamp(backtest_start)]
    weekly = pre.groupby("store_id")["units"].sum() / (pre["date"].nunique() / 7)
    store_rows = pd.DataFrame(
        [
            {**s.__dict__, "capacity_units": int(np.ceil(cap_weeks * weekly.get(sid, 0)))}
            for sid, s in stores.items()
        ]
    )

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.executescript(SCHEMA)
        con.execute("DELETE FROM stores")
        con.execute("DELETE FROM items")
        con.execute("DELETE FROM sales_daily")
        con.execute("DELETE FROM events")
        read_events(raw_dir).to_sql("events", con, if_exists="append", index=False)
        store_rows.to_sql("stores", con, if_exists="append", index=False)
        items.to_sql("items", con, if_exists="append", index=False)
        out = long.assign(date=long["date"].dt.strftime("%Y-%m-%d"))
        out.to_sql("sales_daily", con, if_exists="append", index=False, chunksize=200_000)


def load_store_matrix(con: sqlite3.Connection, store_id: str) -> pd.DataFrame:
    """Daily units for one store as a date x item matrix."""
    df = pd.read_sql_query(
        "SELECT date, item_id, units FROM sales_daily WHERE store_id = ?",
        con, params=(store_id,), parse_dates=["date"],
    )
    return df.pivot(index="date", columns="item_id", values="units").sort_index().fillna(0)


def load_listed_matrix(con: sqlite3.Connection, store_id: str) -> pd.DataFrame:
    """Date x item matrix, True where the item had a shelf price that week."""
    df = pd.read_sql_query(
        "SELECT date, item_id, price IS NOT NULL AS listed FROM sales_daily WHERE store_id = ?",
        con, params=(store_id,), parse_dates=["date"],
    )
    return df.pivot(index="date", columns="item_id", values="listed").sort_index() == 1


def load_chain_sales(con: sqlite3.Connection) -> pd.Series:
    """Daily units over all stores and items."""
    df = pd.read_sql_query("SELECT date, SUM(units) AS units FROM sales_daily GROUP BY date",
                           con, parse_dates=["date"])
    return df.set_index("date")["units"].astype(float).sort_index()


def load_events(con: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query("SELECT date, event FROM events", con, parse_dates=["date"])
