"""Demand over the days an order has to cover, as a negative binomial.

Everything the engine decides comes from two numbers per item: expected
demand and its variance until the *next* order can arrive.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.special import betainc
from scipy.stats import nbinom


@dataclass
class DemandDistribution:
    mean: np.ndarray
    var: np.ndarray

    def __post_init__(self):
        self.mean = np.maximum(self.mean, 1e-6)
        self.var = np.maximum(self.var, 1.02 * self.mean)
        self._r = self.mean ** 2 / (self.var - self.mean)
        self._p = self._r / (self._r + self.mean)

    def take(self, i) -> DemandDistribution:
        return DemandDistribution(self.mean[i], self.var[i])

    def quantile(self, q: float) -> np.ndarray:
        return nbinom.ppf(q, self._r, self._p)

    def prob_at_least(self, y: np.ndarray) -> np.ndarray:
        return self._tail(y, self._r)

    def expected_short(self, y: np.ndarray) -> np.ndarray:
        """Expected units of unmet demand when y units are available."""
        y = np.maximum(y, 0)
        return np.maximum(
            self.mean * self._tail(y, self._r + 1) - y * self._tail(y + 1, self._r), 0)

    def expected_over(self, y: np.ndarray) -> np.ndarray:
        """Expected units left when y units are available."""
        y = np.maximum(y, 0)
        return y - self.mean + self.expected_short(y)

    def _tail(self, y, r):
        # P(X >= y) for a negative binomial, 1 when y <= 0.
        return np.where(y <= 0, 1.0, betainc(np.maximum(y, 1), r, 1 - self._p))
