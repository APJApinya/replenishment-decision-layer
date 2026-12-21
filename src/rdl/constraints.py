"""Turn a raw order quantity into one that respects pack, MOQ and capacity."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class ConstrainedOrder:
    qty: np.ndarray
    raw_qty: np.ndarray
    capacity_bound: bool
    capacity_scale: float


def round_to_pack(raw: np.ndarray, case_pack: np.ndarray, moq: np.ndarray) -> np.ndarray:
    """Round up to whole case packs, then lift any non-zero order to the MOQ."""
    q = np.ceil(np.maximum(raw, 0) / case_pack) * case_pack
    q = np.where((q > 0) & (q < moq), moq, q)
    return q.astype(int)


def apply_constraints(
    raw: np.ndarray,
    case_pack: np.ndarray,
    moq: np.ndarray,
    position: np.ndarray,
    capacity_units: int | None,
) -> ConstrainedOrder:
    """Pack and MOQ rounding, then scale down to fit store capacity.

    Capacity caps on-hand plus on-order plus the new order. When the order does
    not fit, every line is scaled by the same share and rounded down to whole
    packs; lines that fall below their MOQ are dropped.
    """
    q = round_to_pack(raw, case_pack, moq)
    if capacity_units is None:
        return ConstrainedOrder(q, raw, False, 1.0)
    room = max(0.0, capacity_units - float(position.sum()))
    if q.sum() <= room:
        return ConstrainedOrder(q, raw, False, 1.0)
    scale = room / q.sum() if q.sum() else 0.0
    scaled = (np.floor(q * scale / case_pack) * case_pack).astype(int)
    scaled = np.where(scaled < moq, 0, scaled)
    return ConstrainedOrder(scaled, raw, True, scale)
