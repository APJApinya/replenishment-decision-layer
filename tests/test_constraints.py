import numpy as np

from rdl.constraints import apply_constraints, round_to_pack


def test_round_up_to_pack_and_moq():
    raw = np.array([0, 1, 7, 13, 0.4])
    pack = np.array([6, 6, 6, 12, 1])
    moq = np.array([6, 12, 6, 24, 1])
    assert round_to_pack(raw, pack, moq).tolist() == [0, 12, 12, 24, 1]


def test_capacity_scales_down_in_whole_packs():
    raw = np.array([60.0, 30.0])
    pack = np.array([6.0, 6.0])
    moq = np.array([6.0, 6.0])
    out = apply_constraints(raw, pack, moq, position=np.array([10.0, 10.0]), capacity_units=65)
    assert out.capacity_bound
    assert out.qty.sum() <= 45
    assert all(q % 6 == 0 for q in out.qty)


def test_capacity_drops_lines_below_moq():
    out = apply_constraints(np.array([12.0, 2.0]), np.array([12.0, 1.0]), np.array([24.0, 1.0]),
                            position=np.zeros(2), capacity_units=12)
    assert out.qty[0] == 0  # 24 MOQ can't fit in 12 units of room


def test_no_capacity_limit():
    out = apply_constraints(np.array([5.0]), np.array([1.0]), np.array([1.0]), np.zeros(1), None)
    assert out.qty.tolist() == [5] and not out.capacity_bound
