import numpy as np
import pytest

from rdl.censoring import correct_stockouts, expected_demand_at_least


@pytest.mark.parametrize("sold,mean", [(0, 0.7), (1, 0.7), (3, 0.7), (5, 9.0)])
def test_expected_demand_matches_simulation(sold, mean):
    d = np.random.default_rng(0).poisson(mean, 2_000_000)
    got = expected_demand_at_least(np.array([sold]), np.array([mean]))[0]
    assert got == pytest.approx(d[d >= sold].mean(), rel=0.02)


def test_extreme_sales_do_not_break_the_estimate():
    got = expected_demand_at_least(np.array([500]), np.array([0.01]))[0]
    assert np.isfinite(got) and got >= 500


def _sell(stock_per_week, rate=2.0, days=91, n=300):
    demand = np.random.default_rng(1).poisson(rate, (days, n))
    sales, out = np.zeros_like(demand), np.zeros_like(demand, dtype=bool)
    left = np.zeros(n)
    for t in range(days):
        if t % 7 == 0:
            left[:] = stock_per_week
        sales[t] = np.minimum(left, demand[t])
        left -= sales[t]
        out[t] = left <= 0
    return demand, sales, out


def test_recovers_demand_hidden_by_stockouts():
    demand, sales, out = _sell(stock_per_week=9)  # need is 14 a week
    fixed = correct_stockouts(sales, out, np.ones_like(out), np.arange(91) % 7)
    assert sales.mean() < 0.7 * demand.mean()
    assert fixed.mean() == pytest.approx(demand.mean(), rel=0.05)
    # Simply dropping sold-out days is worse, because busy days sell out.
    assert abs(sales[~out].mean() - 2.0) > abs(fixed.mean() - 2.0)


def test_days_with_stock_left_are_never_changed():
    _, sales, out = _sell(stock_per_week=9)
    fixed = correct_stockouts(sales, out, np.ones_like(out), np.arange(91) % 7)
    assert (fixed[~out] == sales[~out]).all()
    assert (fixed >= sales).all()
