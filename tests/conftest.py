"""Test fixture: a tiny dataset in M5's exact file format.

This is random data for testing the code paths only. It is never used for
any reported result.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

STORES = ["CA_1", "CA_2", "CA_3", "CA_4", "TX_1", "TX_2", "TX_3", "WI_1", "WI_2", "WI_3"]


@pytest.fixture(scope="session")
def m5_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("m5")
    rng = np.random.default_rng(0)
    dates = pd.date_range("2015-06-01", "2016-05-22", freq="D")
    days = [f"d_{i + 1}" for i in range(len(dates))]
    wk = [f"1{(i // 7):04d}" for i in range(len(dates))]
    pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "wm_yr_wk": wk, "d": days}).to_csv(
        d / "calendar.csv", index=False)

    items = [("HOBBIES_1_%03d" % i, "HOBBIES_1", "HOBBIES") for i in range(4)]
    items += [("HOUSEHOLD_1_%03d" % i, "HOUSEHOLD_1", "HOUSEHOLD") for i in range(4)]
    items += [("FOODS_1_%03d" % i, "FOODS_1", "FOODS") for i in range(2)]
    rows, price_rows = [], []
    for store in STORES:
        for k, (item, dept, cat) in enumerate(items):
            rate = 0.5 + k * 0.4
            units = rng.poisson(rate, len(dates))
            if k == 7:  # a mid-series launch
                units[:200] = 0
            rows.append({"id": f"{item}_{store}_evaluation", "item_id": item, "dept_id": dept,
                         "cat_id": cat, "store_id": store, "state_id": store[:2],
                         **dict(zip(days, units))})
            for w in sorted(set(wk)):
                price_rows.append({"store_id": store, "item_id": item, "wm_yr_wk": int(w),
                                   "sell_price": 1.0 + k})
    pd.DataFrame(rows).to_csv(d / "sales_train_evaluation.csv", index=False)
    pd.DataFrame(price_rows).to_csv(d / "sell_prices.csv", index=False)
    return d


@pytest.fixture(scope="session")
def db_path(m5_dir, tmp_path_factory):
    from rdl.data import build_database
    path = tmp_path_factory.mktemp("db") / "rdl.sqlite"
    build_database(m5_dir, path, "2016-01-04")
    return path
