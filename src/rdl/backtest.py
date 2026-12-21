"""Run policies over every store and collect metrics."""
from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from .config import StoreConfig
from .data import load_store_matrix
from .forecast import FORECASTERS, wape
from .metrics import summarize
from .simulate import simulate_store


def _store_inputs(con: sqlite3.Connection):
    stores = pd.read_sql_query("SELECT * FROM stores", con).set_index("store_id")
    items = pd.read_sql_query("SELECT item_id, case_pack, moq FROM items", con).set_index("item_id")
    return stores, items


def run_backtest(con: sqlite3.Connection, start: str, end: str, policies: list) -> pd.DataFrame:
    stores, items = _store_inputs(con)
    rows = []
    for store_id, s in stores.iterrows():
        cfg = StoreConfig(store_id, s["region"], int(s["review_period_days"]),
                          int(s["lead_time_days"]), int(s["review_weekday"]))
        matrix = load_store_matrix(con, store_id)
        it = items.loc[matrix.columns]
        pack = it["case_pack"].to_numpy(dtype=float)
        moq = it["moq"].to_numpy(dtype=float)
        cap = int(s["capacity_units"]) if pd.notna(s["capacity_units"]) else None
        for policy in policies:
            result = simulate_store(cfg, matrix, start, end, policy, pack, moq, cap)
            rows.append(summarize(result, cfg.region))
    return pd.DataFrame(rows)


def evaluate_forecasts(con: sqlite3.Connection, start: str, end: str,
                       horizon: int = 14) -> pd.DataFrame:
    """WAPE of each baseline forecaster from weekly origins in the window."""
    stores, _ = _store_inputs(con)
    rows = []
    for store_id in stores.index:
        matrix = load_store_matrix(con, store_id)
        values = matrix.to_numpy(dtype=float)
        origins = pd.date_range(start, end, freq="7D")
        for name, make in FORECASTERS.items():
            f = make()
            actual_all, pred_all = [], []
            for o in origins:
                t = matrix.index.searchsorted(o)
                if t + horizon > len(matrix):
                    break
                future = matrix.index[t:t + horizon]
                pred_all.append(f.predict(values[:t], future))
                actual_all.append(values[t:t + horizon])
            if actual_all:
                rows.append({"store_id": store_id, "forecaster": f.name,
                             "wape": wape(np.concatenate(actual_all), np.concatenate(pred_all))})
    return pd.DataFrame(rows)
