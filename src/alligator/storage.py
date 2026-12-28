"""Everything the interface keeps, as plain files in data/alligator/ (never committed).

Without files of its own it uses the invented numbers in examples/weekly_plan/.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from rdl.campaigns import parse_date, read_campaign_sheet, read_text

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "weekly_plan"
EXAMPLE_WEEK = "2027-03-01"

LINE = ["store", "style", "color"]                      # what makes a line unique
# Number columns, and what an empty cell means (None = must be filled in).
NUMBERS = {"last_week_sales": None, "sales_before_campaign": float("nan"), "sizes_in_stock": 1,
           "target_growth": 0, "price_factor": 1, "buffer_override": float("nan"),
           "full_facing": 0, "min_facing": 0, "warehouse_units": None, "stock_now": None,
           "on_order": 0}
LINE_COLUMNS = LINE + ["item_type", "last_week_sales", "sales_before_campaign", "sizes_in_stock",
                       "target_growth", "price_factor", "campaign_id", "buffer_override",
                       "full_facing", "min_facing", "warehouse_units", "stock_now", "on_order"]


def folder() -> Path:
    path = Path(os.environ.get("ALLIGATOR_DATA", ROOT / "data" / "alligator"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def key_path() -> Path:
    return folder() / "google-key.json"


def _write(path: Path, text: str) -> None:
    """Replace a file in one step, so a crash never leaves half of it."""
    new = path.with_suffix(".new")
    new.write_text(text, encoding="utf-8")
    new.replace(path)


def _read_json(name: str) -> dict:
    path = folder() / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def settings() -> dict:
    return {"week": EXAMPLE_WEEK, "sheet_link": "", "campaigns_from": "example", "read_at": "",
            **_read_json("settings.json")}


def save_settings(**changes) -> None:
    _write(folder() / "settings.json", json.dumps({**settings(), **changes}, indent=2))


def edits(week: str) -> dict:
    """The planner's own numbers for a week: {line key: {"target": n, "ship": n}}."""
    return _read_json("edits.json").get(week, {})


def save_edits(week: str, changes: dict) -> None:
    _write(folder() / "edits.json",
           json.dumps({**_read_json("edits.json"), week: changes}, indent=2, ensure_ascii=False))


# --- Lines and plan history -------------------------------------------------

def check_lines(raw: pd.DataFrame) -> pd.DataFrame:
    """Lines ready for the engine. Says which cell is wrong instead of guessing."""
    missing = [c for c in LINE_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"columns missing: {', '.join(missing)}")
    df = raw[LINE_COLUMNS].copy()
    for c in LINE + ["item_type", "campaign_id"]:
        df[c] = df[c].astype("string").str.strip().replace("", pd.NA)
    df = df.dropna(how="all").reset_index(drop=True)
    if df.empty:
        raise ValueError("there are no lines")
    for c in LINE + ["item_type"]:
        if df[c].isna().any():
            raise ValueError(f"row {df[c].isna().idxmax() + 1}: {c} is empty")
    name = df[LINE].agg(", ".join, axis=1)
    for c, empty in NUMBERS.items():
        value = pd.to_numeric(df[c], errors="coerce")
        bad = (value.isna() & df[c].notna()) | (value < (-1 if c == "target_growth" else 0))
        if empty is None:
            bad |= value.isna()
        if bad.any():
            raise ValueError(f"{name[bad.idxmax()]}: check {c}")
        df[c] = value.astype(float) if empty is None else value.astype(float).fillna(empty)
    if (df["sizes_in_stock"] > 1).any():
        raise ValueError(f"{name[(df['sizes_in_stock'] > 1).idxmax()]}: sizes_in_stock is a share, "
                         "from 0 to 1 (0.8 = 80%)")
    if df.duplicated(LINE).any():
        raise ValueError(f"{name[df.duplicated(LINE).idxmax()]}: this line is there twice")
    uneven = df.groupby(["style", "color"])["warehouse_units"].transform("nunique") > 1
    if uneven.any():
        raise ValueError(f"{name[uneven.idxmax()]}: warehouse_units is the DC total for the color, "
                         "so it must be the same on every store's row")
    return df


def check_history(raw: pd.DataFrame) -> pd.DataFrame:
    if not {"plan", "actual"} <= set(raw.columns):
        raise ValueError("the plan history needs the columns plan and actual")
    df = raw[["plan", "actual"]].dropna(how="all")
    out = df.apply(pd.to_numeric, errors="coerce")
    if out.isna().any(axis=None) or (out < 0).any(axis=None):
        raise ValueError("the plan history can only hold numbers of 0 or more")
    return out.astype(float).reset_index(drop=True)


CHECKS = {"lines": check_lines, "plan_history": check_history}


def is_example(name: str) -> bool:
    return not (folder() / f"{name}.csv").exists()


def load(name: str) -> pd.DataFrame:
    """`lines` or `plan_history`: the user's own, or the example."""
    path = (EXAMPLE if is_example(name) else folder()) / f"{name}.csv"
    return CHECKS[name](read_table(path))


def read_table(path) -> pd.DataFrame:
    text = {c: "string" for c in LINE + ["item_type", "campaign_id"]}
    return pd.read_csv(read_text(path), dtype=text).dropna(how="all")


def save(name: str, df: pd.DataFrame) -> None:
    _write(folder() / f"{name}.csv", CHECKS[name](df).to_csv(index=False))


def back_to_example(name: str) -> None:
    (folder() / f"{name}.csv").unlink(missing_ok=True)


# --- Campaigns --------------------------------------------------------------

def load_campaigns() -> tuple[pd.DataFrame, pd.DataFrame]:
    """(all campaigns, log of measured ones) from the last good copy of the sheet."""
    at = EXAMPLE if settings()["campaigns_from"] == "example" else folder()
    return read_campaign_sheet(at / "campaigns.csv", at / "results.csv")


def save_campaigns(campaigns_csv: bytes, results_csv: bytes, source: str) -> None:
    """Keep a new copy, but only once the engine can read it. A half-typed row
    in the sheet must not replace a copy that works."""
    names = ("campaigns", "results")
    trial = [folder() / f"{n}.trial.csv" for n in names]
    try:
        for path, data in zip(trial, (campaigns_csv, results_csv)):
            path.write_bytes(data)
        try:
            read_campaign_sheet(*trial)
        except KeyError as e:
            raise ValueError(f"column {e} is missing from the campaign sheet") from None
        for path, name in zip(trial, names):
            path.replace(folder() / f"{name}.csv")
    finally:
        for path in trial:
            path.unlink(missing_ok=True)
    save_settings(campaigns_from=source, read_at=f"{datetime.now():%Y-%m-%d %H:%M:%S}")


def week_start(text) -> str:
    return f"{parse_date(text):%Y-%m-%d}"
