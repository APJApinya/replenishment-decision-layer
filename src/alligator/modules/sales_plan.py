"""Weekly Sales Plan: the sales trend and the stock situation over the weeks picked.

A first version in the style of Uniqlo's Hanbai Keikaku (sales plan).
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from alligator import outlook, planning, storage
from alligator.modules.replenishment import campaign_status, refresh_sheet, the_plan, tiles

BACK, AHEAD, MAX_AHEAD = 8, 8, 26              # weeks shown at first, and the furthest forecast
STATUS = {"out": outlook.RUNNING_OUT, "low": outlook.LOW, "enough": outlook.ENOUGH}
ICON = {outlook.RUNNING_OUT: "🔴", outlook.LOW: "🟡", outlook.ENOUGH: "🟢"}
BLUE, ORANGE, AQUA, GRAY, INK = "#257de0", "#f47230", "#00b894", "#9c9c9c", "#666666"


def show() -> None:
    s = storage.settings()
    week = pd.Timestamp(s["week"])
    try:
        weekly, arrivals, targets = (storage.load(n) for n in storage.OUTLOOK)
    except ValueError as e:
        st.error(f"Can't read the weekly tables: {e}")
        st.stop()
    done = outlook.past(weekly, week)

    title, a, b = st.columns([5, 1.6, 1.6], vertical_alignment="bottom")
    title.title("Weekly Sales Plan")
    label = lambda w: f"{w.day} {w:%b %Y}" + (" (this week)" if w == week else "")
    recent = done.loc[done["week"] >= week - 51 * outlook.WEEK, "week"]
    first = recent.min() if len(recent) else week
    begin = list(pd.date_range(first, week, freq=outlook.WEEK))
    until = list(pd.date_range(week, periods=MAX_AHEAD, freq=outlook.WEEK))
    start = a.selectbox("From week", begin, index=max(len(begin) - 1 - BACK, 0), format_func=label)
    end = b.selectbox("To week", until, index=AHEAD - 1, format_func=label)
    refresh_sheet()
    campaign_status()

    plan, campaigns, log, _ = the_plan()
    plan, _ = planning.apply_edits(plan, storage.edits(s["week"]))      # the Allocation page shows its warnings
    lines = storage.load("lines")
    if not done["week"].eq(week - outlook.WEEK).any():
        st.warning("The weekly sales table has no sales for the week before the one you are planning, so the "
                   "trend has a gap. Add it on the Data page, tab Weekly sales.")
    # One week more than shown, because week cover looks at the week after.
    ahead = outlook.forecast(lines, plan, campaigns, log, storage.load("plan_history"), week,
                             (end - week).days // 7 + 2, targets, arrivals)
    state = outlook.situation(done, ahead, start, end)

    count = state["status"].value_counts()
    tiles({k: (name, count.get(name, 0)) for k, name in STATUS.items()}, "outlook_tile")
    state = filters(state)
    if state.empty:
        st.info("No lines match.")
        return

    st.subheader("Stock situation")
    picked = situation_table(state, end)
    keep = [picked["key"]] if picked is not None else list(state["key"])
    name = (f"{picked['store']}, {picked['style']} {picked['color']}" if picked is not None else
            f"{len(state)} lines added up" if len(state) > 1 else state["key"].iloc[0])
    done, mine = done[done["key"].isin(keep)], ahead[ahead["key"].isin(keep)]
    table = outlook.by_week(done, mine, ahead, start, end)
    used = lines[outlook.keys(lines).isin(keep)]
    table["campaigns"] = pd.Series(outlook.campaigns_by_week(used, campaigns, table.index))

    with st.container(key="card"):
        st.subheader(f"Sales trend and stock: {name}")
        charts(table)
    st.subheader(f"Weekly sales plan: {name}")
    st.html(outlook.grid(table))
    left, right = st.columns([5, 1.2])
    left.caption("Blue columns are forecast. Point at a row name to see what it means. "
                 "DC stock and its week cover are for every store together.")
    right.download_button("Download CSV", outlook.csv(table), f"sales_plan_{start:%Y-%m-%d}_{end:%Y-%m-%d}.csv",
                          "text/csv", width="stretch")
    how(picked, mine, end)


def filters(state: pd.DataFrame) -> pd.DataFrame:
    for col, (label, field) in zip(st.columns(3), {"Store": "store", "Product": "style", "Color": "color"}.items()):
        chosen = col.multiselect(label, sorted(state[field].unique()), key=f"outlook_{field}", placeholder="All")
        if chosen:
            state = state[state[field].isin(chosen)]
    tile = st.session_state.get("outlook_tile")
    return state[state["status"] == STATUS[tile]] if tile in STATUS else state


def situation_table(state: pd.DataFrame, end):
    """The lines, worst first. Returns the one that was clicked, or None."""
    until = f"{end.day} {end:%b}"
    view = state.assign(status=state["status"].map(lambda x: f"{ICON[x]} {x}"),
                        runs_out=[f"{d.day} {d:%b}" if pd.notna(d) else "" for d in state["runs_out"]])
    n = lambda label, tip, f="%.0f": st.column_config.NumberColumn(label, help=tip, format=f)
    fields = {
        "status": st.column_config.TextColumn("stock situation", help="Running out: sales are lost before the period "
                                              "ends. Getting low: no lost sales, but the DC can't fill the store to "
                                              "target stock. Enough: neither"),
        "store": "store", "style": "product", "color": "color",
        "runs_out": st.column_config.TextColumn("runs out week of", help="First week the store can't sell its full plan"),
        "lost": n("lost sales", "Sales plan the store can't sell because it has no stock"),
        "trend": st.column_config.LineChartColumn("sales trend", help="Actual then forecast sales, over the "
                                                  "weeks you picked", y_min=0, color="blue"),
        "last_week": n("last week sale", "Actual sales last week"),
        "forecast_sales": n("forecast sale", f"Expected sales from this week to the week of {until}"),
        "stock_now": n("store stock", "In the store now"), "dc_now": n("DC stock", "Shared by all stores"),
        "dc_arrivals": n("arriving at DC", "In the period, shared by all stores"),
        "closing": n(f"stock end of {until}", "Store stock left at the end of the last week"),
        "cover": n("wkcover then", "That stock ÷ the next week's sales plan", "%.1f")}
    event = st.dataframe(view[list(fields)], hide_index=True, width="stretch", column_config=fields,
                         height=min(38 + 35 * len(view), 400), on_select="rerun", selection_mode="single-row",
                         key="outlook_" + "|".join(map(str, [len(state), hash(tuple(state["key"]))])))
    st.caption("Tick a row to see its own trend and weekly plan below. Without a tick, all rows shown are added up.")
    rows = event.selection.rows
    return state.iloc[rows[0]] if rows else None


def charts(table: pd.DataFrame) -> None:
    df = table.reset_index(names="week")
    # The forecast line starts at the last actual point, so the two parts join.
    last = df.index[~df["forecast"]].max() if (~df["forecast"]).any() else None
    ahead = df[df["forecast"] | (df.index == last)]
    parts = [df[~df["forecast"]].assign(series="Sales", part="Actual", value=lambda d: d["sales"]),
             ahead.assign(series="Sales", part="Forecast", value=ahead["sales"]),
             df.assign(series="Sales plan", part="Plan", value=df["plan"]),
             df.assign(series="Last year", part="Last year", value=df["last_year"])]
    long = pd.concat([p[["week", "series", "part", "value"]] for p in parts]).dropna(subset="value")
    x = alt.X("week:T", title=None, scale=alt.Scale(padding=16),
              axis=alt.Axis(format="%-d %b", values=[int(w.timestamp() * 1000) for w in df["week"]],
                            grid=False, labelOverlap=True))
    axis = alt.Axis(gridColor="#e7e7e7", domain=False, ticks=False, labelColor=INK, tickCount=5, format=",.0f")
    names, tones = ["Sales", "Sales plan", "Last year"], [BLUE, ORANGE, GRAY]
    room = lambda top: alt.Scale(domainMin=0, domainMax=max(float(top), 1) * 1.15)     # for the word Forecast
    lines = alt.Chart(long).mark_line(strokeWidth=2, strokeCap="round", strokeJoin="round").encode(
        x=x, y=alt.Y("value:Q", title=None, axis=axis, scale=room(long["value"].max())),
        color=alt.Color("series:N", scale=alt.Scale(domain=names, range=tones),
                        legend=alt.Legend(title=None, orient="top", labelColor=INK, symbolStrokeWidth=3)),
        strokeDash=alt.condition("datum.part == 'Forecast'", alt.value([5, 4]), alt.value([1, 0])),
        detail="part:N")
    tips = [alt.Tooltip("week:T", title="Week starting", format="%-d %b %Y")] + [
        alt.Tooltip(f"{f}:Q", title=t, format=",.0f") for f, t in [
            ("sales", "Sales"), ("plan", "Sales plan"), ("last_year", "Last year"), ("lost", "Lost sales"),
            ("delivered", "Delivered to stores"), ("closing", "Store stock at end"), ("dc_closing", "DC stock at end")]]
    near = alt.selection_point(nearest=True, on="pointerover", fields=["week"], empty=False, clear="pointerout")
    cross = alt.Chart(df).mark_rule(color=INK, strokeWidth=1).encode(
        x=x, opacity=alt.condition(near, alt.value(.6), alt.value(0)), tooltip=tips).add_params(near)
    layers = [lines, cross]
    first = df.loc[df["forecast"], "week"].min()
    band = alt.Chart(pd.DataFrame({"a": [first - pd.Timedelta(days=3.5)], "b": [df["week"].max() + pd.Timedelta(days=3.5)],
                                   "t": ["Forecast"]}))
    shade = band.mark_rect(color="#eef5fd").encode(x="a:T", x2="b:T")
    word = band.mark_text(align="left", dx=6, dy=10, color=INK, fontSize=12).encode(
        x="a:T", y=alt.value(0), text="t")
    st.markdown("**Weekly sales** (units)")
    st.altair_chart(alt.layer(shade, *layers, word).properties(height=260), width="stretch")
    st.markdown("**Store stock at the end of each week** (units)")
    width = min(24, 520 / len(df))
    bars = alt.Chart(df.dropna(subset="closing")).mark_bar(
        color=AQUA, size=width, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=x, y=alt.Y("closing:Q", title=None, axis=axis, scale=room(df["closing"].max())), tooltip=tips)
    st.altair_chart(alt.layer(shade, bars, word).properties(height=180), width="stretch")
    lost = df["lost"].sum()
    if lost:
        w = df.loc[df["lost"] > 0, "week"].min()
        st.markdown(f"🔴 **{lost:,.0f} units of planned sales are lost** because stores run out, starting in the "
                    f"week of {w.day} {w:%b}. It is the gap between the sales plan and forecast sales.")


def how(picked, mine: pd.DataFrame, end) -> None:
    with st.expander("How the forecast is calculated", expanded=picked is not None):
        st.markdown(
            "1. **Sales plan** = normal sales × weekly target × price × campaign. The first week is the plan on the "
            "Allocation Recommendation page. Each later week starts from the normal sales of the week before.\n"
            "2. **Delivered** = what the engine would send that week: target stock (sales plan + buffer + facing) − "
            "store stock, as long as the DC has units. The first week uses your ship QTY.\n"
            "3. **Forecast sales** = the sales plan, but never more than the store holds.\n"
            "4. **Stock at end** = stock at start + delivered − sales. The next week starts with it.")
        if picked is None:
            st.caption("Tick a row in the stock situation table to see these numbers for that line.")
            return
        table = outlook.working(mine, end)
        digits = {"Normal sales": 1, "× target": 2, "× price": 2, "× campaign": 2}
        st.dataframe(table, hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(c, format=f"%.{digits.get(c, 0)}f") for c in table.columns[1:]})
