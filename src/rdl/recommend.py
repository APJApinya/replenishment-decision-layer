"""Order proposals for one review, saved for a planner to accept or edit.

Stock comes from the simulation (M5 has none): the engine runs from `start`
and the proposals are the orders of each store's last review up to `date`.
"""
from __future__ import annotations

import json
import sqlite3

import pandas as pd

from .backtest import load_store
from .engine import AllocationEngine


def recommend(con: sqlite3.Connection, start: str, date: str, engine=None) -> pd.DataFrame:
    engine = engine or AllocationEngine()
    run_id = f"{engine.name}_{date}"
    rows = []
    for store_id in pd.read_sql_query("SELECT store_id FROM stores", con)["store_id"]:
        orders = load_store(con, store_id).simulate(start, date, engine)
        if not orders.orders:
            continue
        o = orders.orders[-1]
        for i, item in enumerate(orders.items):
            trace = {k: v[i].item() for k, v in o["trace"].items()}
            if o["qty"][i] == 0 and not trace["skipped_moq"] and trace["ideal_qty"] == 0:
                continue  # nothing needed, nothing to explain
            rows.append({"run_id": run_id, "store_id": store_id, "item_id": item,
                         "as_of_date": o["date"].strftime("%Y-%m-%d"), "qty": int(o["qty"][i]),
                         "on_hand": int(o["on_hand"][i]), "position": int(o["position"][i]),
                         "store_full": bool(o["capacity_bound"]), **trace})
    df = pd.DataFrame(rows)
    key = ["run_id", "store_id", "item_id", "as_of_date"]
    if len(df):
        extra = [c for c in df.columns if c not in key + ["qty"]]
        table = df[key + ["qty"]].assign(
            rule_trace=[json.dumps(r) for r in df[extra].to_dict("records")])
        con.execute("DELETE FROM recommendations WHERE run_id = ?", (run_id,))
        table.to_sql("recommendations", con, if_exists="append", index=False)
        con.commit()
    return df
