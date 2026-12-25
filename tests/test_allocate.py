import numpy as np
import pytest

from rdl.allocate import allocate, fit_to_room
from rdl.constraints import apply_constraints
from rdl.demand import DemandDistribution


def _alloc(mean, position, pack, moq, capacity=None, level=0.9, display=0, **kw):
    mean = np.asarray(mean, dtype=float)
    n = len(mean)
    d = DemandDistribution(mean, 1.5 * mean)
    full = lambda v: np.full(n, v, dtype=float)
    return d, allocate(d, np.asarray(position, dtype=float), full(pack), full(moq), capacity,
                       level, np.ones(n, dtype=bool), full(display), **kw)


def test_demand_costs_match_simulation():
    d = DemandDistribution(np.array([4.0]), np.array([8.0]))
    x = np.random.default_rng(0).negative_binomial(4, 0.5, 1_000_000)
    for y in (0, 3, 7):
        assert d.expected_short(np.array([y]))[0] == pytest.approx(np.maximum(x - y, 0).mean(), rel=0.03)
        assert d.expected_over(np.array([y]))[0] == pytest.approx(np.maximum(y - x, 0).mean(), abs=0.02)
        assert d.prob_at_least(np.array([y]))[0] == pytest.approx((x >= y).mean(), abs=0.005)


def test_orders_are_whole_packs_at_or_above_moq():
    _, a = _alloc(np.linspace(0.1, 60, 50), np.zeros(50), pack=12, moq=24)
    assert (a.qty % 12 == 0).all()
    assert ((a.qty == 0) | (a.qty >= 24)).all()
    assert a.qty[-1] >= 60


def test_moq_is_skipped_when_not_worth_it():
    _, a = _alloc([1.0, 20.0], [1, 0], pack=12, moq=24)
    assert a.qty.tolist() == [0, 24]
    assert a.skipped_moq.tolist() == [True, False]


def test_display_minimum_overrides_a_skipped_moq():
    _, a = _alloc([1.0], [0], pack=12, moq=24, display=1)
    assert a.qty.tolist() == [24] and a.display_fill[0] and not a.skipped_moq[0]


@pytest.mark.parametrize("room", [0, 5, 24, 100, 333])
def test_capacity_is_respected(room):
    rng = np.random.default_rng(3)
    position = rng.integers(0, 5, 40)
    cap = position.sum() + room
    _, a = _alloc(rng.uniform(1, 30, 40), position, pack=6, moq=12, capacity=cap)
    assert a.capacity_bound and a.qty.sum() <= room
    assert (a.qty <= a.unconstrained).all()
    assert (a.qty % 6 == 0).all() and ((a.qty == 0) | (a.qty >= 12)).all()


def test_scarce_room_goes_where_it_saves_most():
    d = DemandDistribution(np.array([10.0, 10.0]), np.array([15.0, 15.0]))
    position = np.array([10.0, 0.0])  # the second item is empty
    wanted = np.array([6.0, 12.0])
    one = np.ones(2)
    out = fit_to_room(d, position, wanted, 6 * one, 6 * one, 12, 0.9)
    assert out.tolist() == [0, 12]


def test_best_first_loses_less_than_equal_cuts():
    rng = np.random.default_rng(4)
    mean, position = rng.uniform(1, 30, 80), rng.integers(0, 20, 80).astype(float)
    cap = position.sum() + 300
    d, best = _alloc(mean, position, pack=6, moq=6, capacity=cap)
    equal = apply_constraints(best.unconstrained, np.full(80, 6.0), np.full(80, 6.0), position, cap)
    assert d.expected_short(position + best.qty).sum() < d.expected_short(position + equal.qty).sum()
