"""Store and item constraint configuration."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


@dataclass(frozen=True)
class StoreConfig:
    store_id: str
    region: str
    review_period_days: int
    lead_time_days: int
    review_weekday: int  # 0 = Monday

    def is_review_day(self, date) -> bool:
        """Review days fall on review_weekday, every review_period_days.

        Fortnightly stores anchor on the ISO week parity so the schedule is
        stable no matter which date a backtest starts on.
        """
        if date.weekday() != self.review_weekday:
            return False
        weeks = self.review_period_days // 7
        return weeks <= 1 or date.isocalendar().week % weeks == 0


def load_yaml(name: str, config_dir: Path | None = None) -> dict:
    path = (config_dir or CONFIG_DIR) / name
    return copy.deepcopy(_read_yaml(path, path.stat().st_mtime_ns))


@lru_cache
def _read_yaml(path: Path, changed: int) -> dict:
    """Read once per version of the file: the interface asks for the same settings hundreds of times."""
    with open(path) as f:
        return yaml.safe_load(f)


def load_stores(config_dir: Path | None = None) -> tuple[dict[str, StoreConfig], float]:
    """Return store configs and the capacity setting (weeks of sales)."""
    cfg = load_yaml("stores.yaml", config_dir)
    stores = {}
    for store_id, region in cfg["stores"].items():
        d = cfg["defaults"][region]
        stores[store_id] = StoreConfig(store_id=store_id, region=region, **d)
    return stores, float(cfg["capacity_weeks_of_sales"])
