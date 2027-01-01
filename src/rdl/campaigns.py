"""Campaign log: measure what each campaign did, then find similar ones.

An uplift is always a multiplier on sales BEFORE the campaign: 2.0 means they
doubled. It is strongest in the first week and fades after that.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .config import load_yaml

MAX_WEEKS = 8
# Column names in the campaign sheet, as exported to CSV.
SHEET = {"Campaign ID": "campaign_id", "Type": "type", "Category": "category",
         "Discount": "discount", "Start date": "start", "End date": "end",
         "Week 1 impact": "planned_uplift"}


def weekly_impacts(first_week: float, weeks: int, fade: float, own=None) -> np.ndarray:
    """The multiplier for each campaign week, always against sales before it.

    The extra sales shrink by `fade` each week, so a campaign fades toward normal
    (x1) and never below it. `own` holds the planner's numbers for any week
    (NaN = none), and those always win.
    """
    out = 1 + (first_week - 1) * fade ** np.arange(weeks)
    if own is not None:
        own = np.asarray(own, dtype=float)[:weeks]
        out[:len(own)] = np.where(np.isnan(own), out[:len(own)], own)
    return out


def impact_in_week(start, end, impacts: np.ndarray, week_start) -> float:
    """Average multiplier over the 7 days from week_start. Days outside count as x1."""
    days = pd.date_range(week_start, periods=7)
    nth = (days - pd.Timestamp(start)).days // 7
    on = (days >= pd.Timestamp(start)) & (days <= pd.Timestamp(end))
    return float(np.mean([impacts[n] if live else 1.0 for n, live in zip(nth, on)]))


def _number(x: pd.Series) -> pd.Series:
    """Numbers as a sheet shows them: 10%, 1,200, blank."""
    text = x.astype("string").str.strip().str.replace(",", "")
    value = pd.to_numeric(text.str.rstrip("%"), errors="coerce").astype(float)
    return value.where(~text.str.endswith("%").fillna(False), value / 100)


def parse_date(text) -> pd.Timestamp:
    """YYYY-MM-DD, or day first as Excel saves it (1/3/27 is 1 March 2027).

    Never falls back to month first: a date that can't be day first is an error,
    because swapping day and month would move a campaign without anyone noticing.
    """
    text = "" if pd.isna(text) else str(text).strip()
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            date = pd.Timestamp(datetime.strptime(text, pattern))
        except ValueError:
            continue
        if 2015 <= date.year <= 2045:
            return date
    raise ValueError(f"can't read the date '{text}': use YYYY-MM-DD or day/month/year, "
                     "such as 2027-03-01 or 1/3/2027")


def read_text(path) -> io.StringIO:
    """A CSV as text. Excel saves Thai as UTF-8 or as the older Windows encoding."""
    data = Path(path).read_bytes()
    try:
        return io.StringIO(data.decode("utf-8-sig"), newline="")
    except UnicodeDecodeError:
        return io.StringIO(data.decode("cp874"), newline="")


def _read_tab(path, first_column: str) -> pd.DataFrame:
    """Read an exported tab. The header is the row that starts with first_column."""
    rows = [[cell.strip() for cell in row] for row in csv.reader(read_text(path))]
    at = next((i for i, r in enumerate(rows) if r and r[0] == first_column), None)
    if at is None:
        raise ValueError(f"{path}: no header row starting with '{first_column}'")
    width = len(rows[at])
    body = [(r + [""] * width)[:width] for r in rows[at + 1:] if r and r[0]]
    return pd.DataFrame(body, columns=rows[at], dtype="string")


def _campaign_date(campaign_id, text) -> pd.Timestamp:
    try:
        return parse_date(text)
    except ValueError as e:
        raise ValueError(f"campaign {campaign_id}: {e}") from None


def read_campaign_sheet(campaigns_csv, results_csv) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The campaign sheet's two tabs as (all campaigns, log of measured ones)."""
    tab = _read_tab(campaigns_csv, "Campaign ID")
    c = tab[list(SHEET)].rename(columns=SHEET)
    c["name"] = (tab["Name"].replace("", pd.NA) if "Name" in tab else c["campaign_id"]).fillna(c["campaign_id"])
    for col in ("discount", "planned_uplift"):
        c[col] = _number(c[col])
    c["discount"] = c["discount"].fillna(0)
    for col in ("start", "end"):
        c[col] = pd.to_datetime([_campaign_date(i, d) for i, d in zip(c["campaign_id"], c[col])])
    c["days"] = (c["end"] - c["start"]).dt.days + 1
    c["month"] = c["start"].dt.month
    if c["campaign_id"].duplicated().any():
        raise ValueError("campaign sheet: a Campaign ID is used twice")
    bad = c.loc[~(c["days"] > 0) | (c["days"] > 7 * MAX_WEEKS), "campaign_id"]
    if len(bad):
        raise ValueError(f"campaign sheet: check the dates of {', '.join(bad)} "
                         f"(end after start, at most {MAX_WEEKS} weeks)")
    # Weeks and Impact week 1 to 8 are formulas in the sheet but frozen numbers in a
    # CSV, so they are never read: they would override what was typed since.
    own = [_number(tab[f"Own week {n}"]) for n in range(2, MAX_WEEKS + 1)]
    c["own"] = np.array(own).T.tolist()
    c["fade"] = _number(tab["Extra sales kept"]) if "Extra sales kept" in tab else np.nan

    r = _read_tab(results_csv, "Campaign ID").rename(columns={"Campaign ID": "campaign_id"})
    others = _number(r["Change in other items"]).fillna(0)
    r["uplift"] = measure_uplift(_number(r["Weekly sales before"]), _number(r["Sales week 1"]),
                                 1, 1 + others)
    r["ran_out"] = r["Ran out of stock"].str.strip().str.lower() == "yes"
    log = c.merge(r.loc[r["uplift"] > 0, ["campaign_id", "uplift", "ran_out"]], on="campaign_id")
    return c, log[LOG_COLUMNS]


LOG_COLUMNS = ["campaign_id", "type", "category", "discount", "month", "days", "uplift", "ran_out"]


def measure_uplift(before: float, during: float, others_before: float, others_during: float) -> float:
    """Sales against what they would have been without the campaign.

    All four are average weekly sales. `others` are comparable lines that were
    not in the campaign. Their change removes the season and store traffic.
    """
    expected = before * others_during / others_before
    return during / expected


@dataclass
class UpliftEstimate:
    uplift: float
    low: float
    high: float
    source: str                       # "planner", "similar campaigns" or "none"
    matches: pd.DataFrame = field(default_factory=pd.DataFrame)


def similarity(plan: dict, log: pd.DataFrame, weights: dict) -> pd.Series:
    """0 to 1 per logged campaign. Months wrap around, so December is next to January."""
    gap = (log["month"] - plan["month"]).abs()
    near = {
        "type": (log["type"] == plan["type"]).astype(float),
        "category": (log["category"] == plan["category"]).astype(float),
        "discount": (1 - (log["discount"] - plan["discount"]).abs() / 0.3).clip(lower=0),
        "month": 1 - np.minimum(gap, 12 - gap) / 6,
        "days": np.minimum(log["days"], plan["days"]) / np.maximum(log["days"], plan["days"]),
    }
    return sum(w * near[k] for k, w in weights.items()) / sum(weights.values())


def estimate_uplift(plan: dict, log: pd.DataFrame, settings: dict | None = None) -> UpliftEstimate:
    """The planner's own number if given, else the average of similar campaigns.

    A campaign that ran out of stock only shows a minimum uplift, so it counts
    only when it did better than the campaigns that had enough stock.
    """
    own = plan.get("planned_uplift")
    if own is not None and not pd.isna(own):
        return UpliftEstimate(float(own), float(own), float(own), "planner")
    cfg = settings or load_yaml("plan.yaml")["campaigns"]
    m = log.assign(similarity=similarity(plan, log, cfg["weights"]))
    # A different kind of campaign says little, however alike the rest is.
    m = m[(m["similarity"] >= cfg["min_similarity"]) & (m["type"] == plan["type"])]
    m = m.sort_values("similarity", ascending=False, kind="stable")
    ran_out = m["ran_out"].astype(bool)
    clean = m[~ran_out].head(cfg["max_matches"])
    if len(clean):
        floor = _average(clean)
        m = pd.concat([clean, m[ran_out & (m["uplift"] > floor)].head(cfg["max_matches"])])
    else:
        m = m.head(cfg["max_matches"])
    if not len(m):
        return UpliftEstimate(1.0, 1.0, 1.0, "none")
    return UpliftEstimate(_average(m), m["uplift"].min(), m["uplift"].max(), "similar campaigns", m)


def _average(m: pd.DataFrame) -> float:
    # Average on a log scale: x2 and x0.5 cancel out.
    return float(np.exp(np.average(np.log(m["uplift"]), weights=m["similarity"] ** 2)))
