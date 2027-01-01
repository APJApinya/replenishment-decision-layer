"""Everything the interface keeps, as plain files in data/alligator/ (never committed).

Without files of its own it uses the invented numbers in examples/weekly_plan/.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime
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


def fingerprint() -> tuple:
    """Changes when anything that moves the plan changes, so a page can keep its numbers until then."""
    files = [p for p in folder().rglob("*") if p.is_file() and p.name not in ("decisions.json", "snapshots.json")]
    return tuple(sorted((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in [*files, ROOT / "config" / "plan.yaml"]))


def _read_json(name: str) -> dict:
    path = folder() / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def settings() -> dict:
    return {"week": EXAMPLE_WEEK, "sheet_link": "", "campaigns_from": "example", "read_at": "", "learn_from": "", "price_start": {},
            "gp_target": None, "too_much_weeks": None, "rules": {}, "channels": {}, "one_shop": False, "day_targets": {},
            **_read_json("settings.json")}


def save_settings(**changes) -> None:
    _write(folder() / "settings.json", json.dumps({**settings(), **changes}, indent=2))


def learn_from() -> pd.Timestamp | None:
    """Discounts from this day on teach the engine. It starts the day the user's own data comes in, so
    older sales are only for comparison. None while everything is an example."""
    s = settings()
    if not s["learn_from"]:
        if s["campaigns_from"] == "example" and not _own("weekly_sales") and not _own("past_sales"):
            return None
        first = min(pd.Timestamp(s["week"]), pd.Timestamp.now().normalize())
        save_settings(learn_from=f"{first:%Y-%m-%d}")
        return first
    return pd.Timestamp(s["learn_from"])


def edits(week: str) -> dict:
    """The planner's own numbers for a week: {line key: {"target": n, "ship": n}}."""
    return _read_json("edits.json").get(week, {})


def save_edits(week: str, changes: dict) -> None:
    _write(folder() / "edits.json",
           json.dumps({**_read_json("edits.json"), week: changes}, indent=2, ensure_ascii=False))


def revised(name: str) -> dict:
    """What the user typed over the suggestions, by week start:
    `items` (alligator.items), `product_effect` (by product, not week), `targets` {week: {line key: units}} or `factors` {week: {"trend": x, "holiday": x}}."""
    return _read_json(f"{name}.json")


def save_revised(name: str, changes: dict) -> None:
    _write(folder() / f"{name}.json",
           json.dumps({w: v for w, v in changes.items() if v}, indent=2, ensure_ascii=False))


REVISED = ("items", "targets", "factors", "product_effect")


def choices(week: str) -> dict:
    """Everything the user typed that moves the plan, to compare with and to go back to."""
    return {**{n: revised(n) for n in REVISED}, "actions": actions(), "edits": edits(week),
            "price_start": settings()["price_start"]}


def restore(week: str, old: dict) -> None:
    for n in REVISED:
        save_revised(n, old[n])
    save_actions(old["actions"])
    save_edits(week, old["edits"])
    save_settings(price_start=old["price_start"])


def actions() -> list[dict]:
    """What the user decided to do to sell more, oldest first (rdl.actions)."""
    return _read_json("actions.json").get("actions", [])


def save_actions(new: list[dict]) -> None:
    _write(folder() / "actions.json", json.dumps({"actions": new}, indent=2, ensure_ascii=False))


def decided(week: str) -> dict:
    """What the user decided on the Overview page for a week: {item: the item as it was shown, with the choice}."""
    return _read_json("decisions.json").get(week, {})


def save_decided(week: str, new: dict) -> None:
    _write(folder() / "decisions.json",
           json.dumps({**_read_json("decisions.json"), week: new}, indent=2, ensure_ascii=False))


def snapshots() -> dict:
    """The stock at the start of each planned week: {week: {"stock": baht, "slow": baht, "items": [slow-moving items]}}."""
    return _read_json("snapshots.json")


def save_snapshot(week: str, now: dict) -> None:
    """Keep this week's stock. Going back to an older week changes nothing: the stock table is today's."""
    old = snapshots()
    if is_example("lines") or old.get(week) == now or any(w > week for w in old):
        return
    _write(folder() / "snapshots.json", json.dumps({**old, week: now}, indent=2, ensure_ascii=False))


def forget_snapshots() -> None:
    (folder() / "snapshots.json").unlink(missing_ok=True)


# --- Lines and plan history -------------------------------------------------

def check_lines(raw: pd.DataFrame) -> pd.DataFrame:
    """Lines ready for the engine. Says which cell is wrong instead of guessing."""
    missing = [c for c in LINE_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"columns missing: {', '.join(missing)}")
    df = raw[LINE_COLUMNS].copy()
    df["later_campaigns"] = raw.get("later_campaigns", pd.Series(pd.NA, index=raw.index))    # added later: optional
    for c in LINE + ["item_type", "campaign_id", "later_campaigns"]:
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


def check_holidays(raw: pd.DataFrame) -> pd.DataFrame:
    if not {"date", "holiday"} <= set(raw.columns):
        raise ValueError("the holiday list needs the columns date and holiday")
    df = raw[["date", "holiday"]].astype("string").apply(lambda c: c.str.strip().replace("", pd.NA))
    df = df.dropna(how="all").reset_index(drop=True)
    if df.isna().any(axis=None):
        raise ValueError(f"row {df.isna().any(axis=1).idxmax() + 1}: a holiday needs a date and a name")
    df["date"] = df["date"].map(week_start).astype("string")
    return df.sort_values("date", kind="stable").reset_index(drop=True)


def check_items(raw: pd.DataFrame) -> pd.DataFrame:
    columns = ["style", "color", "category", "full_price", "cost"]
    missing = [c for c in columns if c not in raw.columns]
    if missing:
        raise ValueError(f"columns missing: {', '.join(missing)}")
    df = raw[columns].copy()
    for c in columns[:3]:
        df[c] = df[c].astype("string").str.strip().replace("", pd.NA)
    df = df.dropna(how="all").reset_index(drop=True)
    for c in columns[:2]:
        if df[c].isna().any():
            raise ValueError(f"row {df[c].isna().idxmax() + 1}: {c} is empty")
    for c in columns[3:]:
        value = pd.to_numeric(df[c], errors="coerce").astype(float)
        bad = (value.isna() & df[c].notna()) | (value < 0) | ((value == 0) & (c == "full_price"))
        if bad.any():
            raise ValueError(f"{df['style'][bad.idxmax()]}, {df['color'][bad.idxmax()]}: check {c}")
        df[c] = value
    twice = df.duplicated(["style", "color"])
    if twice.any():
        raise ValueError(f"{df['style'][twice.idxmax()]}, {df['color'][twice.idxmax()]}: this item is there twice")
    return df


def _dated(name: str, keys: list[str], numbers: dict, signed: tuple = (), optional: tuple = ()):
    """A check for a table with one row per week and `keys`. `numbers`: what an
    empty cell means, None = must be filled in. `signed`: may be below 0. `optional`: columns an older file may lack."""
    def check(raw: pd.DataFrame) -> pd.DataFrame:
        raw = raw.assign(**{c: float("nan") for c in optional if c not in raw.columns})
        missing = [c for c in ["week"] + keys + list(numbers) if c not in raw.columns]
        if missing:
            raise ValueError(f"columns missing: {', '.join(missing)}")
        df = raw[["week"] + keys + list(numbers)].copy()
        for c in ["week"] + keys:
            df[c] = df[c].astype("string").str.strip().replace("", pd.NA)
        df = df.dropna(how="all").reset_index(drop=True)
        for c in ["week"] + keys:
            if df[c].isna().any():
                raise ValueError(f"row {df[c].isna().idxmax() + 1}: {c} is empty")
        df["week"] = df["week"].map({w: week_start(w) for w in df["week"].unique()}).astype("string")
        label = df[["week"] + keys].agg(", ".join, axis=1) if len(df) else df["week"]
        for c, empty in numbers.items():
            value = pd.to_numeric(df[c], errors="coerce").astype(float)
            bad = value.isna() & (df[c].notna() | (empty is None))
            if c not in signed:
                bad |= value < 0
            if bad.any():
                raise ValueError(f"{label[bad.idxmax()]}: check {c}")
            df[c] = value if empty is None else value.fillna(empty)
        twice = df.duplicated(["week"] + keys)
        if twice.any():
            raise ValueError(f"{label[twice.idxmax()]}: this {name} is there twice")
        return df
    return check


NAN = float("nan")
CHECKS = {
    "lines": check_lines, "plan_history": check_history,
    # Net sales can be below 0 in a week with more returns than sales.
    "weekly_sales": _dated("line", LINE, {"sales": None, "plan": NAN, "received": NAN, "stock_end": NAN,
                                          "price": NAN},
                           signed=("sales",), optional=("price",)),
    "dc_arrivals": _dated("arrival", ["style", "color"], {"units": None}),
    "items": check_items, "holidays": check_holidays}
OUTLOOK = ("weekly_sales", "dc_arrivals", "items")       # may be empty
HOLIDAYS = ROOT / "config" / "thai_holidays.csv"        # real dates, not an example


def _own(name: str) -> bool:
    return (folder() / f"{name}.csv").exists()


def is_example(name: str) -> bool:
    """The invented history and deliveries belong to the invented lines. They are
    never mixed with a line list that has other items in it."""
    if _own(name):
        return False
    if name not in OUTLOOK or not _own("lines"):
        return True
    known = read_table(EXAMPLE / "lines.csv")[LINE].agg(" | ".join, axis=1)
    return bool(load("lines")[LINE].agg(" | ".join, axis=1).isin(known).all())


def load(name: str) -> pd.DataFrame:
    """The user's own table, the example, or an empty table (only for OUTLOOK)."""
    if not _own(name) and not is_example(name):
        return CHECKS[name](read_table(EXAMPLE / f"{name}.csv").head(0))
    if name == "holidays" and not _own(name):
        return CHECKS[name](read_table(HOLIDAYS))
    return CHECKS[name](read_table((folder() if _own(name) else EXAMPLE) / f"{name}.csv"))


def read_table(path) -> pd.DataFrame:
    text = {c: "string" for c in LINE + ["item_type", "campaign_id", "later_campaigns", "category", "week",
                                         "date", "holiday"]}
    return pd.read_csv(read_text(path), dtype=text).dropna(how="all")


def save(name: str, df: pd.DataFrame) -> None:
    _write(folder() / f"{name}.csv", CHECKS[name](df).to_csv(index=False))


def back_to_example(name: str) -> None:
    (folder() / f"{name}.csv").unlink(missing_ok=True)


# --- Sales target by day ------------------------------------------------------

TARGET_COLUMNS = {"date": ["date", "day", "วันที่"], "target": ["target", "sales target", "เป้า", "เป้าหมาย", "เป้าขาย", "ยอดขายเป้าหมาย"],
                  "store": ["store", "shop", "branch", "สาขา", "ร้าน"]}


def daily_targets() -> dict[str, pd.DataFrame]:
    """The sales target per day in baht: {store: index = day, columns target and typed (rdl.day_targets)}.
    Empty until the user makes or uploads one."""
    path = folder() / "daily_targets.csv"
    if not path.exists():
        return {}
    df = pd.read_csv(path, parse_dates=["date"], dtype={"typed": object, "store": object}, keep_default_na=False).set_index("date")
    if "store" not in df:                               # made before targets had stores
        from .day_targets import over_stores
        new = over_stores(df)
        _keep_daily(new)
        return new
    return {k: g[["target", "typed"]] for k, g in df.groupby("store", sort=False)}


def _keep_daily(targets: dict[str, pd.DataFrame]) -> None:
    targets = {k: t for k, t in targets.items() if len(t)}
    if not targets:
        (folder() / "daily_targets.csv").unlink(missing_ok=True)
        return
    rows = pd.concat([t.sort_index().assign(store=k) for k, t in targets.items()])
    _write(folder() / "daily_targets.csv", rows[["store", "target", "typed"]].to_csv(index_label="date", date_format="%Y-%m-%d"))


def save_daily_targets(new: dict[str, pd.DataFrame], year: int | None = None) -> None:
    """Keep these days of these stores. With `year`, they replace everything the stores had for that year."""
    out = daily_targets()
    for store, t in new.items():
        old = out.get(store)
        if old is not None:
            old = old[~old.index.isin(t.index) & ((old.index.year != year) if year else True)]
        out[store] = t if old is None or old.empty else pd.concat([old, t]) if len(t) else old
    _keep_daily(out)


def drop_daily_targets(stores: list[str]) -> None:
    _keep_daily({k: t for k, t in daily_targets().items() if k not in stores})


def read_daily_targets(file, name: str, stores: list[str]) -> tuple[dict[str | None, pd.DataFrame], list[str]]:
    """An uploaded Excel or CSV file with targets per day: one row per day and store, or a column for each store, or no
    stores at all (then the key is None). Says which row is wrong instead of guessing. Also returns the columns not used."""
    if name.lower().endswith(".xlsx"):
        raw = pd.read_excel(file, engine="calamine", dtype=object)
    else:
        trial = folder() / "daily_targets.upload.new"
        trial.write_bytes(file.read())
        try:
            raw = pd.read_csv(read_text(trial), dtype="string")
        finally:
            trial.unlink(missing_ok=True)
    low = lambda x: " ".join(str(x).lower().split())
    names, known = {low(c): c for c in raw.columns}, {low(x): x for x in stores}
    found = {ours: next((names[c] for c in theirs if c in names), None) for ours, theirs in TARGET_COLUMNS.items()}
    if found["date"] is None:
        raise ValueError("columns missing: date")
    used = [c for c in found.values() if c is not None]
    if found["target"] is not None:
        blocks = [(None, found["target"])]
    else:
        blocks = [(known[c], at) for c, at in names.items() if c in known]
        used = [found["date"], *(at for _, at in blocks)]
        if not blocks:
            raise ValueError("columns missing: target, or a column for each store with the store's name")
    rows, by_row = {}, found["target"] is not None and found["store"] is not None
    for store, column in blocks:
        for n, d, x, who in zip(raw.index + 2, raw[found["date"]], raw[column], raw[found["store"]] if by_row else [None] * len(raw)):
            if pd.isna(x) or not str(x).strip():                                          # a day left empty is not changed
                continue
            if by_row:
                if pd.isna(who) or low(who) not in known:
                    raise ValueError(f"row {n}: there is no store '{'' if pd.isna(who) else who}'. Your stores: {', '.join(stores)}")
                store = known[low(who)]
            try:
                at = _day(d)
                value = float(str(x).replace(",", "").replace("฿", "").strip())
            except ValueError as e:
                raise ValueError(f"row {n}: " + (str(e) if "date" in str(e) else f"can't read the target '{x}'")) from None
            if not 0 <= value < 1e12:                                                     # also catches "nan" and "inf"
                raise ValueError(f"row {n}: check the target")
            if at in rows.setdefault(store, {}):
                raise ValueError(f"row {n}: {at:%Y-%m-%d} is there twice" + (f" for {store}" if store else ". For targets per store, add a column store"))
            rows[store][at] = round(value)
    if not rows:
        raise ValueError("there are no targets in the file")
    return ({k: pd.DataFrame({"target": pd.Series(v, dtype="int64"), "typed": "file"}).sort_index() for k, v in rows.items()},
            [str(c) for c in raw.columns if c not in used])


def _day(x) -> pd.Timestamp:
    """A day from an Excel date or text, also in the Buddhist calendar."""
    if isinstance(x, (datetime, date)):
        x = f"{x:%Y-%m-%d}"
    text = re.sub(r"\b(2[45]\d\d)\b", lambda m: str(int(m[1]) - 543), str(x).strip().removesuffix(" 00:00:00"))
    return parse_date(text)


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
