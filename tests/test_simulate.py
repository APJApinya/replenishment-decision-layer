import numpy as np
import pandas as pd

from rdl.config import StoreConfig
from rdl.policies import CoverWeeksPolicy
from rdl.simulate import simulate_store


def _matrix(values, start="2015-11-02"):
    idx = pd.date_range(start, periods=len(values))
    return pd.DataFrame(np.asarray(values, dtype=float), index=idx)


def test_stock_is_conserved_and_lead_time_respected():
    rng = np.random.default_rng(1)
    m = _matrix(rng.poisson(3, (140, 4)))
    store = StoreConfig("S", "upcountry", 14, 7, 2)
    r = simulate_store(store, m, "2016-01-04", "2016-03-20", CoverWeeksPolicy(2),
                       np.ones(4), np.ones(4), None)
    assert np.allclose(r.opening_stock + r.receipts.sum(0), r.sales.sum(0) + r.on_hand_end[-1])
    assert np.allclose(r.sales + r.lost, r.demand)
    for o in r.orders:
        t = r.dates.get_loc(o["date"]) + 7
        if t < len(r.dates):
            assert np.allclose(r.receipts[t], o["qty"])


def test_stockout_censors_policy_history():
    # Demand jumps 10x in the window: the policy only sees what it could sell.
    m = _matrix(np.r_[np.ones(63), np.full(77, 10.0)][:, None])
    store = StoreConfig("S", "bangkok", 7, 3, 0)
    r = simulate_store(store, m, "2016-01-04", "2016-03-20", CoverWeeksPolicy(1),
                       np.ones(1), np.ones(1), None)
    assert r.lost.sum() > 0
    assert (r.sales <= r.demand).all()


def test_capacity_is_never_exceeded():
    m = _matrix(np.full((140, 3), 5.0))
    store = StoreConfig("S", "bangkok", 7, 3, 0)
    r = simulate_store(store, m, "2016-01-04", "2016-03-20", CoverWeeksPolicy(4),
                       np.ones(3), np.ones(3), capacity_units=200)
    assert any(o["capacity_bound"] for o in r.orders)
    for o in r.orders:
        assert o["position"].sum() + o["qty"].sum() <= 200 or o["qty"].sum() == 0
