"""Choose order quantities under case pack, MOQ and store capacity.

One cost drives every choice: a unit short costs `service_level`, a unit left
over costs `1 - service_level`. The MOQ and pack are then not just rounding
rules. The engine asks whether the extra units are worth it.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .constraints import apply_constraints, round_to_pack
from .demand import DemandDistribution


@dataclass
class Allocation:
    qty: np.ndarray
    ideal_qty: np.ndarray      # before pack, MOQ and capacity
    unconstrained: np.ndarray  # after pack and MOQ, before capacity
    skipped_moq: np.ndarray    # needed some, but the MOQ was too much
    display_fill: np.ndarray   # ordered only to keep the item on display
    capacity_bound: bool


def _cost(d: DemandDistribution, y: np.ndarray, level: float) -> np.ndarray:
    return level * d.expected_short(y) + (1 - level) * d.expected_over(y)


def allocate(
    demand: DemandDistribution,
    position: np.ndarray,
    case_pack: np.ndarray,
    moq: np.ndarray,
    capacity_units: float | None,
    service_level: float,
    orderable: np.ndarray,
    display_minimum: np.ndarray,
    capacity_rule: str = "best_first",
) -> Allocation:
    """Pick the cheapest feasible quantity per item, then fit store capacity."""
    ideal = np.where(orderable, np.maximum(demand.quantile(service_level) - position, 0), 0)

    # Cost is convex in stock, so only the feasible sizes either side of the
    # ideal can be best: round up, one pack less, or nothing.
    up = round_to_pack(ideal, case_pack, moq)
    down = np.where(up - case_pack >= moq, up - case_pack, 0).astype(int)
    qty = np.where(_cost(demand, position + down, service_level)
                   <= _cost(demand, position + up, service_level), down, up)
    skipped = (up > 0) & (qty == 0)

    display = orderable & (qty == 0) & (position < display_minimum)
    qty = np.where(display, round_to_pack(np.ones_like(position), case_pack, moq), qty)
    skipped &= ~display

    wanted = qty.copy()
    bound = False
    if capacity_units is not None:
        room = max(0.0, capacity_units - float(position.sum()))
        if qty.sum() > room:
            bound = True
            if capacity_rule == "proportional":
                qty = apply_constraints(qty, case_pack, moq, position, capacity_units).qty
            else:
                qty = fit_to_room(demand, position, qty, case_pack, moq, room, service_level)
    return Allocation(qty.astype(int), ideal, wanted.astype(int), skipped, display, bound)


def fit_to_room(demand, position, wanted, case_pack, moq, room, service_level) -> np.ndarray:
    """Give limited room to the packs that save the most lost sales per unit.

    Each line is cut into steps (its MOQ first, then single packs). Steps are
    taken best first until the store is full. A line whose next step doesn't
    fit is closed, so quantities stay feasible.
    """
    lines, steps, sizes, starts = [], [], [], []
    for i in np.flatnonzero(wanted > 0):
        first = int(max(moq[i], case_pack[i]))
        n_more = int((wanted[i] - first) // case_pack[i])
        size = np.r_[first, np.full(n_more, case_pack[i])]
        lines.append(np.full(len(size), i))
        steps.append(np.arange(len(size)))
        sizes.append(size)
        starts.append(position[i] + np.r_[0, np.cumsum(size)[:-1]])
    out = np.zeros(len(wanted))
    if not lines:
        return out
    line, step = np.concatenate(lines), np.concatenate(steps)
    size, start = np.concatenate(sizes), np.concatenate(starts)

    d = DemandDistribution(demand.mean[line], demand.var[line])
    gain = (_cost(d, start, service_level) - _cost(d, start + size, service_level)) / size
    closed = np.zeros(len(wanted), dtype=bool)
    for j in np.lexsort((step, line, -np.round(gain, 12))):
        i = line[j]
        if closed[i]:
            continue
        if size[j] <= room:
            out[i] += size[j]
            room -= size[j]
        else:
            closed[i] = True
    return out
