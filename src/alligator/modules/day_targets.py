"""Data page, tab Sales targets: a target for the year, split over stores and days, and every number can be changed."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from alligator import day_targets as dt, storage
from alligator.day_targets import ALL
from rdl.day_targets import BEFORE, DAYS, change_days, change_months, change_stores, suggest

BLUE, ORANGE = "#257de0", "#d97706"
SHARE, CHANGE = "Keep the total", "Change the total"


def show() -> None:
    st.caption("Your sales target per day and store, in baht after discount and with VAT. Type a target for the year and get a "
               "suggested split by store and day, or upload your own. The Overview and the Weekly Sales Plan compare with it. "
               "It is a goal: it does not change the forecast or what the DC ships.")
    if text := st.session_state.pop("day_note", None):
        st.success(text)
    if text := st.session_state.pop("day_error", None):
        st.error(f"Nothing was changed: {text}")
    try:
        k = learned()
        everything = storage.daily_targets()
    except ValueError as e:
        st.error(f"Can't read past sales: {e}")
        return
    now = pd.Timestamp(storage.settings()["week"]).year
    years = sorted({now, now + 1, *(y for t in everything.values() for y in t.index.year)})
    version = st.session_state.setdefault("day_version", 0)
    many = len(k.stores) > 1
    first, a, b, c, d = st.columns([1.3, 0.8, 1.5, 1.5, 1.4], vertical_alignment="bottom") if many else (
        None, *st.columns([1, 1.6, 1.6, 1.6], vertical_alignment="bottom"))
    store = first.selectbox("Store", [ALL, *k.stores], key="day_store") if many else ALL
    year = a.selectbox("Year", years, years.index(now), key="day_year")
    names = k.stores if store == ALL else [store]
    w = {s: dt.day_weights(year, k, s) for s in names}
    top = w[names[0]] if len(names) == 1 else dt.day_weights(year, k)
    saved = {s: t[t.index.year == year] for s, t in everything.items()}
    mine = {s: saved[s] for s in names if s in saved and len(saved[s])}
    have = len(mine) == len(names) and all(len(t) == len(top) for t in mine.values())
    sum_now = int(sum(t["target"].sum() for t in mine.values()))
    total = b.number_input("Sales target for the year (฿)", 0, 10**12, sum_now if have else None, step=10_000, format="%d",
                           key=f"day_total_{store}_{year}_{version}", placeholder="For example 12000000")
    own = [s for s in dt.locked(year) if s in k.stores]
    typed = any(t["typed"].ne("").any() for t in mine.values()) or (store == ALL and bool(own) and bool(mine))
    keep = c.checkbox("Keep the numbers I typed", True, key=f"day_keep_{store}_{year}_{version}", disabled=not typed,
                      help="Stores, months and days you typed or uploaded stay. Untick to replace them with the suggestion too")
    if d.button("Suggest again" if have else "Suggest daily targets", type="primary", width="stretch", disabled=not total, key="day_suggest"):
        def split():
            stay = typed and keep
            try:
                if store == ALL:
                    new = dt.suggest_all(total, w, k.share, mine if stay else {}, own if stay else [])
                else:
                    new = {store: suggest(total, w[store]["weight"], mine.get(store) if stay else None)}
            except ValueError as e:
                raise ValueError(f"{e}. " + ("Untick Keep the numbers I typed to replace them" if stay else "")) from None
            storage.save_daily_targets(new, year)
            if store != ALL:
                dt.keep_locked(year, [*[s for s in own if s != store], store])
            elif not stay:
                dt.keep_locked(year, [])
        act(split, f"The {year} target is split into days" + (f" for {store}." if store != ALL else " for every store." if many else "."))
    about(total, k, store, year, top)
    missing = [s for s in k.stores if len(saved.get(s, ())) < len(top)]
    if store == ALL and not have and mine:
        st.info(f"These stores don't have a target on every day of {year} yet: {', '.join(missing)}. Pick one under Store, or type the target "
                "for all stores and press **Suggest daily targets**.")
    elif store != ALL and mine and not have:
        st.info(f"{len(mine[store])} of the {len(top)} days of {year} have a target. Type the target for the year and press **Suggest daily "
                "targets** to fill the others, or upload the missing days.")
    elif many and have and missing:
        st.info(f"{', '.join(missing)} still need{'s' if len(missing) == 1 else ''} targets. The other pages use daily targets only on days on which "
                "every store has one.")
    if have:
        keep = how(many and store == ALL)
        if many and store == ALL:
            by_store(mine, w, k, own, year, version, keep)
        editor(mine, w, top, k, store, year, version, keep)
    factors(top, k, store, year, version)
    upload(mine if have else {s: None for s in names}, top, k, store, year, version)
    gone = [s for s in everything if s not in k.stores]
    if gone:
        text, button = st.columns([5, 1.4], vertical_alignment="center")
        text.warning(f"{', '.join(gone)}: these targets are for stores that are not in your stock table, so they don't count.")
        if button.button("Delete them", key="day_gone", width="stretch"):
            act(lambda: storage.drop_daily_targets(gone), "Deleted.")
    if mine:
        whose = f"{year}" if store == ALL else f"{store}, {year}"
        with st.expander(f"Delete the targets of {whose}"):
            sure = st.checkbox("Delete them all", key=f"day_sure_{store}_{year}_{version}")
            if st.button("Delete", key="day_delete", disabled=not sure):
                def delete():
                    storage.save_daily_targets({s: dt.EMPTY for s in mine}, year)
                    dt.keep_locked(year, [s for s in own if s not in mine])
                act(delete, f"The targets of {whose} are deleted.")


def learned():
    """Past sales are only read again when a file changes."""
    on = (storage.fingerprint(), storage.settings()["week"])
    kept = st.session_state.get("day_learned")
    if not kept or kept[0] != on:
        kept = st.session_state["day_learned"] = (on, dt.learned())
    return kept[1]


def act(change, note: str | None = None) -> None:
    """Make a change and draw the page again with fresh tables. If it can't be done, nothing is saved."""
    try:
        change()
    except ValueError as e:
        st.session_state["day_error"] = str(e)
    else:
        if note:
            st.session_state["day_note"] = note
    st.session_state["day_version"] += 1
    st.rerun()


def about(total, k, store: str, year: int, w: pd.DataFrame) -> None:
    """What the suggestion stands on."""
    p, last_year, parts = k.whole, k.year[store], []
    if last_year:
        parts.append(f"The last 12 months sold **฿{last_year:,.0f}**" + (f", so this target is {total / last_year - 1:+.0%}." if total else "."))
    span = f"{p.first:%b %Y} to {p.last:%b %Y}" if p.first is not None else ""
    if p.source == "days":
        parts.append(f"The split follows your receipts of {span}: month, weekday and holidays.")
    elif p.source == "weeks":
        parts.append(f"The split follows your weekly sales of {span} for months and big holidays. Weekly sales don't show which days are busy, so "
                     "weekends start from a guess. Import receipts in the tab Past sales to replace it with your own pattern.")
    else:
        parts.append("There are no past sales yet, so months are equal and weekends start from a guess.")
    if p.source == "weeks" and storage.is_example("weekly_sales"):
        parts.append("These are the invented example sales.")
    if len(k.stores) > 1 and p.source != "none":
        without = [s for s in k.stores if not k.own[s]]
        if store == ALL:
            parts.append("Each store follows its own sales." if not without else
                         f"{', '.join(without)}: not enough past sales under this name, so the pattern of all stores together is used.")
        elif store in without:
            parts.append(f"There are not enough past sales under the name {store}, so it follows all stores together.")
    missing = [m for m in range(1, 13) if m not in (p if store == ALL else k.each[store]).month]
    if p.source != "none" and missing:
        parts.append("No sales seen in " + ", ".join(f"{pd.Timestamp(2000, m, 1):%b}" for m in missing) + ": counted as average months.")
    st.caption(" ".join(parts))
    if store == ALL and (none := [s for s in k.stores if k.share[s] == 0]):
        st.warning(f"No sales found for {', '.join(none)}, so the suggestion is ฿0. Type a target for the year in the table By store.")
    if w["event"].isna().all():
        st.warning(f"The holiday list has no days in {year}. Add them in the tab Thai holidays, then suggest again.")


def how(stores: bool) -> bool:
    """Does the total stay when a number is typed?"""
    help = ("Keep the total: after a day, the other days of that month share the difference. After a month, the other months do"
            + (", and after a store, the other stores do" if stores else "") + ". Numbers you typed before stay. Change the total: nothing else "
            "moves, so the year goes up or down.")
    return st.segmented_control("When I type a number", [SHARE, CHANGE], default=SHARE, required=True, key="day_how", help=help) == SHARE


def money(name: str, **more):
    return st.column_config.NumberColumn(name, format="localized", **more)


TYPE = dict(min_value=0, step=1, help="Click to change. Empty it to go back to the suggestion")


def by_store(mine: dict, w: dict, k, own: list[str], year: int, version: int, keep: bool) -> None:
    st.markdown("**By store** · target for the year")
    table = dt.store_table(mine, k, own)
    new = st.data_editor(table, hide_index=True, width="stretch", height=min(36 + 35 * len(table), 353), key=f"day_stores_{year}_{version}",
                         disabled=[c for c in table if c != "target"], column_config={
        "store": "Store", "target": money("Target ฿", **TYPE), "share": st.column_config.NumberColumn("Share", format="%.1f%%"),
        "yours": st.column_config.TextColumn("Typed by you"), "last_year": money("Last 12 months ฿"),
        "growth": st.column_config.NumberColumn("Against last 12 months", format="%+.0f%%")})
    if change := dt.moved(table, new):
        def save():
            totals, typed = change_stores(dt.totals(mine), change, own, k.share, keep)
            storage.save_daily_targets(dt.resize(mine, w, totals), year)
            dt.keep_locked(year, typed)
        act(save)


def editor(mine: dict, w: dict, top: pd.DataFrame, k, store: str, year: int, version: int, keep: bool) -> None:
    one = len(mine) == 1
    t = next(iter(mine.values())) if one else dt.together(mine)
    daily = None if k.daily is None else k.daily.sum(axis=1, min_count=1) if store == ALL else k.daily.get(store)
    st.altair_chart(chart(t, top), width="stretch")

    def save(change, months: bool):
        new = dt.change_all(mine, w, change, keep, months) if not one else {
            s: (change_months if months else change_days)(x, change, w[s]["weight"], keep) for s, x in mine.items()}
        storage.save_daily_targets(new, year)

    left, right = st.columns([1, 1.25])
    with left:
        st.markdown(f"**By month** · {store if len(k.stores) > 1 else year} total ฿{t['target'].sum():,.0f}")
        months = dt.month_table(t, top)
        new = st.data_editor(months, hide_index=True, width="stretch", height=458, key=f"day_months_{store}_{year}_{version}",
                             disabled=["month", "share", "yours", "events"], column_config={
            "month": "Month", "target": money("Target ฿", **TYPE),
            "share": st.column_config.NumberColumn("Share", format="%.1f%%"),
            "yours": st.column_config.TextColumn("Typed by you"), "events": "Holidays"})
        if change := dt.moved(months, new):
            act(lambda: save(change, True))
    with right:
        week = pd.Timestamp(storage.settings()["week"])
        text, pick = st.columns([1, 1.6], vertical_alignment="center")
        month = pick.selectbox("Month", range(1, 13), week.month - 1 if week.year == year else 0, label_visibility="collapsed",
                               format_func=lambda m: f"{pd.Timestamp(year, m, 1):%B %Y}", key=f"day_month_{year}")
        text.markdown(f"**By day** · ฿{t.loc[t.index.month == month, 'target'].sum():,.0f}")
        days = dt.day_table(t, top, month, daily)
        new = st.data_editor(days, hide_index=True, width="stretch", height=420, key=f"day_days_{store}_{year}_{month}_{version}",
                             disabled=["date", "day", "event", "yours", "last_year"], column_config={
            "date": st.column_config.DateColumn("Date", format="D MMM YYYY"), "day": "Day", "event": "Holiday",
            "target": money("Target ฿", **TYPE), "yours": st.column_config.TextColumn("Typed by you"),
            "last_year": money("Last year ฿", help="The same weekday, 52 weeks earlier")})
        if change := dt.moved(days, new):
            act(lambda: save(change, False))
    st.caption("Changes are saved as you type. You can also paste a column from Excel into Target."
               + ("" if one else " A day or month typed here is shared by the stores as they share it now. Pick a store above to change only that one."))


def chart(t: pd.DataFrame, w: pd.DataFrame) -> alt.LayerChart:
    df = pd.DataFrame({"date": t.index, "target": t["target"].to_numpy(), "day": [DAYS[d.weekday()] for d in t.index],
                       "event": w["event"].fillna("").to_numpy()})
    df["kind"] = ["Ordinary day" if not e or e.startswith(BEFORE) else "Holiday" for e in df["event"]]
    tip = [alt.Tooltip("date:T", title="Date", format="%d %b %Y"), alt.Tooltip("day:N", title="Day"), alt.Tooltip("event:N", title="Holiday"),
           alt.Tooltip("target:Q", title="Target ฿", format=",")]
    base = alt.Chart(df).encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%b", tickCount="month", grid=False)),
                                y=alt.Y("target:Q", title="Target per day (฿)", axis=alt.Axis(format="~s")), tooltip=tip)
    bars = base.mark_bar(size=2.4).encode(color=alt.Color("kind:N", title=None, scale=alt.Scale(
        domain=["Ordinary day", "Holiday"], range=[BLUE, ORANGE]), legend=alt.Legend(orient="top")))
    return bars.properties(height=210)


def factors(w: pd.DataFrame, k, store: str, year: int, version: int) -> None:
    """The multipliers behind the suggestion. They count the next time the year is suggested."""
    with st.expander("How the suggestion is made, and change how busy days are"):
        st.markdown("Target of a day = year target × its share, and the share comes from **month × weekday × holiday**. "
                    "Change a number here, then press **Suggest again** above. Empty it to go back."
                    + ("" if len(k.stores) == 1 else " It counts for every store, except where a store has its own number. Pick a store above to give it one."
                       if store == ALL else f" It counts only for {store}."))
        own, p = dt.typed(store), k.whole
        week = pd.DataFrame({"name": DAYS, "x": [round(w.loc[w.index.weekday == n, "weekday"].iloc[0], 2) for n in range(7)],
                             "from": ["you" if d in own.get("weekday", {}) else "past sales" if p.source == "days" else "a guess" for d in DAYS]},
                            index=DAYS)
        # Each holiday once: the same one can count differently on a Tuesday and a Saturday.
        g = w[w["event"].notna()].groupby("event", sort=False)
        event = pd.DataFrame({"name": list(g.groups), "days": [", ".join(f"{d.day} {d:%b}" for d in x.index) if len(x) < 5 else
                                                               f"{x.index[0].day} {x.index[0]:%b} to {x.index[-1].day} {x.index[-1]:%b}" for _, x in g],
                              "x": g["event_x"].mean().round(2).to_numpy(), "from": g["event_source"].first().to_numpy()}, index=list(g.groups))
        number = st.column_config.NumberColumn("×", min_value=0.0, max_value=20.0, format="%.2f")
        left, right = st.columns([1, 2])
        for side, table, group, name in ((left, week, "weekday", "Weekday"), (right, event, "event", "Holiday")):
            new = side.data_editor(table, hide_index=True, width="stretch", key=f"day_{group}_{store}_{year}_{version}",
                                   disabled=["name", "days", "from"], column_config={
                "name": name, "x": number, "from": "From", "days": "Days"})
            if change := dt.moved(table, new, "x"):
                def save(change=change, group=group):
                    for name, x in change.items():
                        dt.keep_typed(group, name, x, store)
                act(save, "Saved. Press Suggest again to use it in the split.")
        st.caption("Weekday × compares with an average day, holiday × with the same weekday without the holiday. A holiday that past sales don't show "
                   "yet counts like a Sunday. Campaigns are not in the split: raise their days by hand.")


def upload(mine: dict, w: pd.DataFrame, k, store: str, year: int, version: int) -> None:
    with st.expander("Upload your own daily targets, or download these", expanded=False):
        many = len(k.stores) > 1
        text = "Excel or CSV with the columns `date` and `target`, one row per day."
        if many and store == ALL:
            text = ("Excel or CSV with the column `date` and a column for each store, named as the store. Or one row per day and store, with the columns "
                    "`date`, `store` and `target`. A file without stores is shared over the stores.")
        elif many:
            text += f" It counts for {store}."
        st.markdown(text + " Dates as 2027-03-01 or 1/3/2027 (day first). Days that are not in the file stay as they are, and other columns are ignored.")
        filled = all(t is not None for t in mine.values())
        end = "" if store == ALL else "_" + "".join(c if c.isalnum() else "_" for c in store)
        st.download_button("Download as CSV" if filled else f"Download an empty file for {year}", dt.csv(mine, w, store),
                           f"daily_targets_{year}{end}.csv", "text/csv", key="day_download", help="Edit it in Excel and upload it back")
        file = st.file_uploader("Daily targets", type=["csv", "xlsx"], key=f"day_file_{store}_{version}")
        if file is None:
            return
        try:
            file.seek(0)
            new, ignored = storage.read_daily_targets(file, file.name, k.stores)
            if store != ALL and set(new) != {None}:
                raise ValueError(f"it has targets per store. Pick {ALL} under Store to upload it")
        except Exception as e:                          # a broken or protected workbook can fail in many ways
            st.error(f"Can't use this file: {e}")
            return
        shared = many and None in new and store == ALL
        new = dt.over_stores(new[None]) if None in new and store == ALL else {store: new[None]} if None in new else new
        days = sorted({d for t in new.values() for d in t.index})
        st.markdown(f"**{len(days):,} days**, {days[0]:%d %b %Y} to {days[-1]:%d %b %Y}, ฿{dt.totals(new).sum():,.0f} in total"
                    + (": " + ", ".join(f"{s} ฿{n:,.0f}" for s, n in dt.totals(new).items()) if many else "") + "."
                    + (" The file has no stores, so each day is shared over them." if shared else ""))
        ignored = [c for c in ignored if c.strip().lower() not in ("day", "event", "weekday", "holiday")]
        if ignored:
            st.caption(f"Columns not used: {', '.join(ignored)}.")
        if st.button("Use these targets", type="primary", key="day_use"):
            act(lambda: storage.save_daily_targets(new), f"{len(days):,} days uploaded.")
