"""Run policies over every store and collect metrics."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import StoreConfig, load_stores
from .data import load_listed_matrix, load_store_matrix
from .forecast import FORECASTERS, wape
from .metrics import summarize
from .simulate import SimResult, simulate_store


def _store_inputs(con: sqlite3.Connection):
    stores = pd.read_sql_query("SELECT * FROM stores", con).set_index("store_id")
    items = pd.read_sql_query("SELECT * FROM items", con).set_index("item_id")
    return stores, items


@dataclass
class StoreData:
    """Everything the simulator needs for one store."""

    cfg: StoreConfig
    matrix: pd.DataFrame
    listed: np.ndarray
    case_pack: np.ndarray
    moq: np.ndarray
    capacity: int | None
    dept: np.ndarray
    price: np.ndarray

    def simulate(self, start, end, policy, known_history=None) -> SimResult:
        return simulate_store(self.cfg, self.matrix, start, end, policy, self.case_pack, self.moq,
                              self.capacity, self.listed, self.dept, self.price, known_history)


def load_store(con: sqlite3.Connection, store_id: str,
               capacity_weeks: float | None = None) -> StoreData:
    """Load one store. capacity_weeks overrides the configured store capacity."""
    stores, items = _store_inputs(con)
    s = stores.loc[store_id]
    cfg = StoreConfig(store_id, s["region"], int(s["review_period_days"]),
                      int(s["lead_time_days"]), int(s["review_weekday"]))
    matrix = load_store_matrix(con, store_id)
    it = items.loc[matrix.columns]
    cap = float(s["capacity_units"]) if pd.notna(s["capacity_units"]) else None
    if cap is not None and capacity_weeks is not None:
        cap *= capacity_weeks / load_stores()[1]
    return StoreData(cfg, matrix, load_listed_matrix(con, store_id).to_numpy(),
                     it["case_pack"].to_numpy(dtype=float), it["moq"].to_numpy(dtype=float),
                     None if cap is None else int(cap), it["dept"].to_numpy(),
                     it["median_price"].to_numpy(dtype=float))


def run_backtest(con: sqlite3.Connection, start: str, end: str, policies: list,
                 capacity_weeks: float | None = None) -> pd.DataFrame:
    stores, _ = _store_inputs(con)
    rows = []
    for store_id in stores.index:
        data = load_store(con, store_id, capacity_weeks)
        for policy in policies:
            rows.append(summarize(data.simulate(start, end, policy), data.cfg.region))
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
