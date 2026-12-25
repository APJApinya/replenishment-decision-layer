import sqlite3

import numpy as np
import pandas as pd

from rdl.cli import main
from rdl.coldstart import similar_item_prior
from rdl.config import StoreConfig
from rdl.engine import AllocationEngine
from rdl.policies import CoverWeeksPolicy, ReviewContext
from rdl.simulate import simulate_store


def _ctx(history, review=7, lead=3, listed=None, **kw):
    days, n = history.shape
    listed = np.ones((days, n), dtype=bool) if listed is None else listed
    args = dict(position=np.zeros(n), case_pack=np.ones(n), moq=np.ones(n), capacity_units=None,
                sold_out=np.zeros((days, n), dtype=bool), dept=np.zeros(n), price=np.ones(n))
    args.update(kw)
    return ReviewContext(date=pd.Timestamp("2016-01-04"), review_period_days=review,
                         lead_time_days=lead, history=history, listed=listed,
                         listed_now=np.ones(n, dtype=bool), **args)


def test_covers_review_cycle_plus_lead_time():
    history = np.random.default_rng(0).poisson(3, (91, 50)).astype(float)
    bkk = AllocationEngine().decide(_ctx(history, 7, 3))
    up = AllocationEngine().decide(_ctx(history, 14, 7))
    assert np.isclose(bkk.trace["expected_demand"].mean(), 30, rtol=0.1)
    assert np.isclose(up.trace["expected_demand"].mean(), 63, rtol=0.1)
    assert (bkk.qty >= bkk.trace["expected_demand"]).mean() > 0.95  # safety stock on top


def test_new_item_borrows_from_similar_items_then_trusts_itself():
    history = np.random.default_rng(0).poisson(2, (91, 21)).astype(float)
    listed = np.ones((91, 21), dtype=bool)
    history[:, 0], listed[:, 0] = 0, False
    day0 = AllocationEngine(launch_factor=1.0).decide(_ctx(history, listed=listed))
    assert day0.trace["new_item"][0]
    assert np.isclose(day0.trace["daily_rate"][0], 2, rtol=0.15)
    history[-28:, 0], listed[-28:, 0] = 6, True
    day28 = AllocationEngine(launch_factor=1.0).decide(_ctx(history, listed=listed))
    assert 3.5 < day28.trace["daily_rate"][0] <= 6


def test_similar_items_use_department_and_price():
    rates = np.array([0, 1, 1, 9, 9, 5.0])
    dept = np.array(["a", "a", "a", "a", "a", "b"])
    price = np.array([1, 1.1, 0.9, 20, 22, 1.0])
    a, b = similar_item_prior(rates, np.array([False] + [True] * 5), dept, price, k=2)
    assert np.isclose(a[0] / b[0], 1)


def test_items_not_in_range_are_not_ordered():
    ctx = _ctx(np.full((91, 3), 2.0))
    ctx.listed_now = np.array([True, False, True])
    assert AllocationEngine().decide(ctx).qty[1] == 0


def test_engine_sees_no_future_demand():
    idx = pd.date_range("2015-08-01", "2016-03-20")
    base = np.random.default_rng(2).poisson(3, (len(idx), 5)).astype(float)
    changed = base.copy()
    changed[idx >= "2016-02-15"] *= 5
    store = StoreConfig("S", "bangkok", 7, 3, 0)
    orders = [simulate_store(store, pd.DataFrame(m, index=idx), "2016-01-04", "2016-03-20",
                             AllocationEngine(), np.ones(5), np.ones(5), None).orders
              for m in (base, changed)]
    for a, b in zip(*orders):
        if a["date"] <= pd.Timestamp("2016-02-15"):
            assert (a["qty"] == b["qty"]).all()


def test_hidden_history_is_hidden_from_the_policy():
    idx = pd.date_range("2015-08-01", "2016-02-20")
    m = pd.DataFrame(np.full((len(idx), 3), 4.0), index=idx)
    r = simulate_store(StoreConfig("S", "bangkok", 7, 3, 0), m, "2016-01-04", "2016-02-20",
                       CoverWeeksPolicy(2), np.ones(3), np.ones(3), None,
                       known_history=np.array([True, False, True]))
    assert r.opening_stock[1] == 0 and r.opening_stock[0] > 0
    assert m.iloc[0, 1] == 4  # the caller's data is untouched


def test_recommend_saves_proposals(db_path, tmp_path):
    main(["recommend", "--db", str(db_path), "--date", "2016-03-01", "--out", str(tmp_path)])
    csv = pd.read_csv(tmp_path / "recommendations_2016-03-01.csv")
    with sqlite3.connect(db_path) as con:
        saved = pd.read_sql_query("SELECT * FROM recommendations", con)
    assert len(saved) == len(csv) > 0
    assert set(saved["status"]) == {"proposed"}
    assert (pd.to_datetime(csv["as_of_date"]) <= "2016-03-01").all()


def test_evaluate_writes_every_table(db_path, tmp_path):
    main(["evaluate", "--db", str(db_path), "--out", str(tmp_path), "--jobs", "2"])
    names = {p.stem for p in tmp_path.glob("week2_*.csv")}
    assert names == {"week2_" + n for n in ("policies", "policies_by_region", "ablation",
                                            "capacity", "stockouts", "launches", "new_items")}
