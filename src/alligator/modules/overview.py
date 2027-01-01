"""Overview: the first page, for the owner. How the business did, what is ahead, and the items that need a decision."""
from __future__ import annotations

import html
from datetime import date

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from alligator import day_targets, items, outlook, overview as ov, planning, rules, storage
from alligator.modules.replenishment import campaign_status, refresh_sheet, the_plan
from alligator.modules.sales_plan import go_to_item, plain
from alligator.overview import DAY, baht, day, long_day
from rdl.targets import WEEK

FIRST_SHOWN = 5
LIMIT = {"W": 26, "M": 12, "Q": 4, "Y": 1}           # how far ahead can be picked, in periods
SHOWN = {"W": 6, "M": 4, "Q": 2, "Y": 1}             # how many coming periods are shown at first
BLUE, GREEN = {"Target": "#7fb2f0", "Planned": "#257de0", "Actual": "#0f4a96"}, {"Target": "#7cc793", "Planned": "#1f8a43", "Actual": "#0d5226"}
RED, GOOD = "#b42318", "#157a3c"
safe = html.escape


def show() -> None:
    s = storage.settings()
    title, box = st.columns([5, 1.6], vertical_alignment="bottom")
    title.title("Overview")
    picked = box.date_input("Planning week starts", date.fromisoformat(s["week"]), format="YYYY-MM-DD",
                            help="The week you plan now. Everything before it is actual, everything from it on is planned. "
                            "The stock on the Data page must be from the start of this week")
    if picked and picked.isoformat() != s["week"]:
        storage.save_settings(week=picked.isoformat())
        st.rerun()
    refresh_sheet()
    week = pd.Timestamp(s["week"])
    try:
        weekly, arrivals, prices, holidays = (storage.load(n) for n in (*storage.OUTLOOK, "holidays"))
    except ValueError as e:
        st.error(f"Can't read the weekly tables: {e}")
        st.stop()
    if storage.is_example("lines"):
        st.info("These are invented example numbers. Put in your own stock, prices and weekly sales on the Data page.")
    done = items.add_money(items.with_items(outlook.past(weekly, week), prices))

    left, right, _ = st.columns([2.4, 1.4, 2.2], vertical_alignment="bottom")
    kind = ov.KINDS[remembered(left.segmented_control, "View by", "kind", list(ov.KINDS), "Monthly", required=True)]
    first = done["week"].min() if len(done) else week
    past = ov.periods(first, week - DAY, kind, week)[::-1] if len(done) else []
    weeks_known = set(done["week"])
    past = [p for p in past if any(w <= p.last and w + 6 * DAY >= p.first for w in weeks_known)]
    p = None
    if past:
        whole = next((n for n, x in enumerate(past) if x.last < week), 0)
        p = past[right.selectbox("Period", range(len(past)), whole, format_func=lambda n: named(past[n], week), key=f"ov_period_{kind}_{week:%Y%m%d}")]

    coming = coming_periods(week, kind, first)
    ahead_from = next(n for n, x in enumerate(coming) if x.last >= week)
    # Far enough for the last period picked, and for a strong seller to run out.
    until = st.session_state.get(f"ov_to_{kind}_{week:%Y%m%d}", min(ahead_from + SHOWN[kind], len(coming)) - 1)
    weeks = max((coming[until].last - week).days // 7 + 1, ov.HORIZON + ov.AFTER) + 1
    campaigns, ahead, days, stock, judged = worked_out(done, prices, arrivals, holidays, week, weeks)
    now = ov.snapshot(stock, ov.week_cost(done, week))
    storage.save_snapshot(s["week"], now)
    decided = storage.decided(s["week"])
    found = [i for i in judged if i["item"] not in decided]
    every = sorted([*found, *decided.values()], key=lambda i: -(i["value"] or 0))

    def parts(name: str, until):
        """One item's coming weeks, to work out the user's own number."""
        g = ahead[(ahead["item"] == name) & (ahead["week"] <= pd.Timestamp(until))]
        return ov.build(g, stock.loc[name], items.price_effect(), ov.offers(storage.actions(), g["week"].unique())), g

    with st.container(key="card_summary"):
        summary(p, days, found, stock, week)
    st.html(f'<h3 class="ovh">Business Health <small>{span(p, week) if p else ""}</small></h3>')
    health(p, days, now, done, week)
    with st.container(key="card_ahead"):
        whats_ahead(coming, kind, days, holidays, campaigns, week, ahead_from)
    with st.container(key="card_items"):
        decisions(every, decided, stock, s["week"], parts)
    with st.container(key="card_rules"):
        rules_now()
    campaign_status()


def worked_out(done, prices, arrivals, holidays, week, weeks: int) -> tuple:
    """(campaigns, forecast, money per day, stock, items to decide on). Kept until the data, a rule or the plan changes, so
    opening an item or picking a period doesn't run the plan again."""
    on = (storage.fingerprint(), week, weeks)
    kept = st.session_state.get("ov_worked_out")
    if kept and kept[0] == on:
        return kept[1]
    plan, campaigns, log, _ = the_plan()
    plan, _ = planning.apply_edits(plan, storage.edits(f"{week:%Y-%m-%d}"))
    lines, typed = storage.load("lines"), storage.revised("items")
    actions = items.decisions(typed)
    factor = outlook.factors(done, lines, campaigns, holidays, week, weeks, storage.revised("factors"), actions)
    ahead = outlook.expected(lines, plan, campaigns, log, storage.load("plan_history"), week, weeks, factor, arrivals, actions, typed)
    ahead = items.add_prices(ahead, prices, lines, campaigns, storage.actions(), typed)
    daily = day_targets.complete()
    ahead = outlook.fit_targets(ahead, daily)
    stock = ov.stock_now(lines, prices, ahead)
    out = campaigns, ahead, ov.by_day(done, ahead, daily), stock, ov.judge(done, ahead, stock, lines, week, holidays)
    st.session_state["ov_worked_out"] = (on, out)
    return out


# --- Small helpers ---------------------------------------------------------------

def remembered(widget, label: str, name: str, options: list, default, **more):
    """A choice that is still there after a visit to another page."""
    key, kept = f"ov_{name}", f"ov_{name}_kept"
    if key not in st.session_state:
        st.session_state[key] = st.session_state.get(kept, default)
    st.session_state[kept] = widget(label, options, key=key, **more)
    return st.session_state[kept]


def go(path: str) -> None:
    pages = st.session_state.get("pages", {})
    if path in pages:
        st.switch_page(pages[path])


def named(p: ov.Period, week) -> str:
    return p.name + (" so far" if p.last >= week else "")


def short_name(p: ov.Period) -> str:
    """A week by its first day, so that more of them fit."""
    return day(p.first) if p.name.startswith("Week") else p.name


def span(p: ov.Period, week) -> str:
    return f"{day(p.first)} to {long_day(min(p.last, week - DAY))}"


def coming_periods(week, kind: str, first) -> list[ov.Period]:
    """The period before this one, for a line to start from, then this one and the next."""
    now = ov.period_of(week, kind, week)
    out = [now]
    while len(out) < LIMIT[kind]:
        out.append(ov.period_of(out[-1].last + DAY, kind, week))
    for _ in range({"W": 8, "M": 6, "Q": 4, "Y": 2}[kind]):
        before = ov.period_of(out[0].first - DAY, kind, week)
        if before.last < first:
            break
        out.insert(0, before)
    return out


def share(x, digits=0) -> str:
    return "–" if x is None else f"{x:.{digits}%}"


def signed(x, unit="%") -> str:
    if x is None:
        return "–"
    n = round(x * 100)
    return f"{'+' if n > 0 else '−' if n < 0 else ''}{abs(n)}{unit}"


def tone(x, up_is_good=True) -> str:
    n = 0 if x is None else round(x * 100)
    return "" if n == 0 else GOOD if (n > 0) == up_is_good else RED


def money_diff(a, b) -> str:
    return "–" if a is None or b is None else f"{'+' if round(a - b) > 0 else ''}{baht(a - b)}"


def chip(text: str, color: str) -> str:
    return f'<span class="chip" style="background:{color}">{safe(text)}</span>'


# --- Summary and health ------------------------------------------------------------

def compare(now: float, then, name: str) -> str:
    d = ov.change(now, then)
    if d is None:
        return f"There is no {name} for this whole period"
    n = round(d * 100)
    return f"{abs(n)}% {'above' if n > 0 else 'below'} {name} ({baht(then)})" if n else f"on {name} ({baht(then)})"


def summary(p, days, found: list[dict], stock: pd.DataFrame, week) -> None:
    rows = []
    say = lambda label, color, text: rows.append(f'<div class="row">{chip(label, color)}<div>{text}</div></div>')
    if p:
        t = ov.total(days[~days["forecast"].fillna(False).astype(bool)], p.first, p.last)
        against = compare(t["sales"], t["target"], "target")
        say("Sales", "#dbeafe", f"Actual sales are <b>{baht(t['sales'])}</b>" + (f". {against}." if t["target"] is None else f", {against}."))
        goal = t["gp_share_target"]
        say("Gross Profit", "#d5f5df", f"Gross profit is <b>{baht(t['gp'])}</b>, or {share(t['gp_share'])} of sales. "
            + (f"The target is {share(goal)}." if goal is not None else "No GP % target is set yet: add it in Settings."))
    head = f'<h3 class="ovh">Summary: {named(p, week)} <small>{span(p, week)}</small></h3>' if p else '<h3 class="ovh">Summary</h3>'
    top = "".join(rows)
    rows.clear()
    slow, limit = stock[stock["slow"]], rules.config()["stock"]["too_much_weeks"]
    if len(slow):
        say("Slow-moving", "#fef0c3", f"<b>{ov.plural(len(slow), 'item')}, {baht(slow['value'].sum())} at cost</b>, "
            f"{'has' if len(slow) == 1 else 'have'} more than {limit:g} weeks of stock at today's sales speed.")
    names = lambda xs, f: " ".join(f"<b>{safe(i['name'])}:</b> {safe(f(i))}." for i in xs[:3]) + (f" And {len(xs) - 3} more." if len(xs) > 3 else "")
    orders = [i for i in found if i["side"] == "bad" and i["kind"] in ("order", "early")]
    if orders:
        say("Running out", "#fee2e2", names(orders, lambda i: f"{i['action'][0].lower()}{i['action'][1:]}, or lose up to {baht(i['value'])} of sales"))
    cuts = [i for i in found if i["side"] == "bad" and i.get("off")]
    if cuts:
        say(f"Mark down {len(cuts)}", "#fee2e2", names(cuts, lambda i: f"{i['off']} off"))
        gains = [ov.gain(i, i["choices"][i["pick"]]) for i in cuts]
        cash, profit = (sum(g[n] for g in gains) for n in (0, 1))
        word = lambda x, what: f"<b>{baht(abs(x))} {'more' if x >= 0 else 'less'} {what}</b>"
        say("Result", "#cdf3ee", f"Against doing nothing, by {day(week + ov.HORIZON * WEEK - DAY)}: {word(cash, 'cash')} and {word(profit, 'profit')}.")
    below = [i for i in cuts if i.get("below")]
    if below:
        say("Your decision", "#e2e2e2", f"<b>{' and '.join(safe(i['name']) for i in below[:3])}</b>: the suggested price goes below your "
            f"{share(rules.config()['overview']['margin_floor'])} margin floor. It changes only if you accept.")
    wins = [i for i in found if i["side"] == "good"]
    if wins:
        say("Quick wins", "#d5f5df", names(wins, lambda i: f"{i['action'][0].lower()}{i['action'][1:]}" + (f", {baht(i['value'])} {i['of']}" if i["value"] else "")))
    if not rows:
        say("All clear", "#d5f5df", "No item needs a decision now.")
    st.html(f'<div class="sum">{head}{top}<h4>To do now, {long_day(week)}</h4>{"".join(rows)}</div>')


def health(p, days, now: dict, done, week) -> None:
    """The five boxes. Stock is only known for the days it was counted, so an older period shows today's."""
    cfg = rules.config()["overview"]
    row = lambda name, value, color="": f'<div class="r"><span>{name}</span><b style="color:{color or "inherit"}">{value}</b></div>'
    box = lambda color, name, value, note, rows: (f'<div style="background:{color}"><div class="n">{name}</div><div class="v">{value}</div>'
                                                  f'<div class="t">{note}</div><div class="rs">{"".join(rows)}</div></div>')
    boxes, t, counted, at = [], None, now, week
    if p:
        t = ov.total(days[~days["forecast"].fillna(False).astype(bool)], p.first, p.last)
        vs, ly = ov.change(t["sales"], t["target"]), ov.change(t["sales"], t["last_year"])
        boxes.append(box("#dbeafe", "Actual Sales", baht(t["sales"]), "After discount, with VAT", [
            row("Target", baht(t["target"])), row("vs target", signed(vs), tone(vs)), row("vs last year", signed(ly), tone(ly)),
            row("Discount", share(t["discount"])), *([row("Discount target", share(t["discount_target"]))] if t["discount_target"] is not None else [])]))
        gap = None if t["gp_share_target"] is None or t["gp_share"] is None else t["gp_share"] - t["gp_share_target"]
        before = None if t["last_year_gp_share"] is None or t["gp_share"] is None else t["gp_share"] - t["last_year_gp_share"]
        boxes.append(box("#d5f5df", "Gross Profit", baht(t["gp"]), "Before channel fees", [
            row("GP%", share(t["gp_share"])), row("GP% target", share(t["gp_share_target"]) if t["gp_share_target"] is not None else "Not set"),
            row("vs target", signed(gap, " pts"), tone(gap)), row("vs last year", signed(before, " pts"), tone(before)),
            row("GP% after fees", share(t["gp_after_fees"]))]))
        later = [w for w in storage.snapshots() if p.last < pd.Timestamp(w) <= p.last + 7 * DAY]
        if p.last < week - DAY and later:
            counted, at = storage.snapshots()[later[0]], pd.Timestamp(later[0])
    when = f"At cost, {'today, ' if at == week else ''}{day(at)}"
    part = counted["slow"] / counted["stock"] if counted["stock"] else None
    bar = f'<div class="bar"><i style="width:{100 * (part or 0):.0f}%"></i></div>'
    boxes.append(box("#fef0c3", "Stock Value", baht(counted["stock"]), when + bar, [
        row("Slow-moving", baht(counted["slow"]), RED if counted["slow"] else ""), row("Share of stock", share(part), RED if part else "")]))
    hold, goal = counted["holding"], cfg["holding_weeks"]
    through = None
    if t and abs((at - DAY - min(p.last, week - DAY)).days) < 7 and t["cost"] + counted["stock"] > 0:
        through = t["cost"] / (t["cost"] + counted["stock"])
    boxes.append(box("#ede9fe", "Total Week Holding", "–" if hold is None else f"{hold:.1f} weeks", "How long the stock lasts at the sales of the last 4 weeks", [
        row("Target", f"{goal:g} weeks"), row("vs target", "–" if hold is None else f"{hold - goal:+.1f}".replace("-", "−"), "" if hold is None else RED if hold > goal else GOOD),
        row("Sell-through", share(through))]))
    back = ov.recovered(done, storage.snapshots(), min(p.last, week - DAY) if p else week)
    if back and back["since"] < week:
        boxes.append(box("#cdf3ee", "Cash Recovered", baht(back["cash"]), f"Since {long_day(back['since'])}, from items that were slow-moving then", [
            row(f"Slow {day(back['since'])}", baht(back["slow"])), row(f"Slow {day(at)}", baht(counted["slow"]), GOOD if counted["slow"] < back["slow"] else RED)]))
    else:
        boxes.append(box("#cdf3ee", "Cash Recovered", "Starts now" if back else "Not yet", "Cash from slow-moving items you sell from now on" if back else
                         "Starts when your own stock table is in", []))
    st.html(f'<div class="ov">{"".join(boxes)}</div>')
    if t:
        days_in = (min(p.last, week - DAY) - p.first).days + 1
        if t["days"] < days_in:
            st.caption(f"The weekly sales table has {t['days']} of the {days_in} days of this period, so its sales are not complete.")
    with st.expander("How these are calculated"):
        calculated(t, counted, now, done, week)


def calculated(t, counted: dict, now: dict, done, week) -> None:
    cfg, vat = rules.config(), ov.vat()
    rows = []
    if t:
        rows += [("Net sales", f"{baht(t['sales'])} ÷ {1 + vat:.2f}, to take out VAT", baht(t["net"])),
                 ("Gross Profit", f"{baht(t['net'])} − {baht(t['cost'])} cost of what was sold", f"{baht(t['gp'])}, {share(t['gp_share'])}"),
                 ("Channel fees", "Sales of each store × the fee of its channel", baht(t["fees"])),
                 ("GP after fees", f"({baht(t['gp'])} − {baht(t['fees'])}) ÷ {baht(t['net'])}", share(t["gp_after_fees"])),
                 ("Discount", f"1 − {baht(t['sales'])} ÷ {baht(t['full'])} at full price", share(t["discount"]))]
    cost = ov.week_cost(done, week)
    rows += [("Total Week Holding", f"{baht(now['stock'])} stock today ÷ {baht(cost)} cost of sales a week, last 4 weeks", "–" if now["holding"] is None else f"{now['holding']:.1f} weeks"),
             ("Sell-through", "Cost of what was sold ÷ (that + the stock left, at cost). Only for a period with a stock count at its end", ""),
             ("Slow-moving", f"Every item with more than {cfg['stock']['too_much_weeks']:g} weeks of stock at today's sales speed, without campaigns", baht(now["slow"]))]
    st.html('<table class="ovt"><tr><th>Number</th><th>How</th><th>Result</th></tr>' + "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows) + "</table>")
    st.caption("Sales are kept per week. A week that crosses two months counts in both, by its days. Last year is the same weeks, 52 weeks earlier. "
               "The target is your daily sales targets from the Data page. On days without one, a past week uses its `plan` in the weekly sales table, "
               "at the price it sold for or at your Discount % target, and a coming week the targets of the Weekly Sales Plan.")


# --- What's ahead --------------------------------------------------------------------

def whats_ahead(coming, kind: str, days, holidays, campaigns, week, ahead_from: int) -> None:
    title, a, b, c = st.columns([2.4, 2, 1.5, 1.5], vertical_alignment="bottom")
    title.subheader("What's ahead")
    look = remembered(a.segmented_control, "Show as", "chart", ["Line chart", "Bar chart"], "Line chart", required=True)
    stamp, label = f"{kind}_{week:%Y%m%d}", lambda n: coming[n].name
    # A year alone is one dot, so its line starts from the year before.
    first = b.selectbox("From", range(len(coming)), ahead_from - (kind == "Y" and ahead_from > 0), format_func=label, key=f"ov_from_{stamp}")
    last = c.selectbox("To", range(len(coming)), min(ahead_from + SHOWN[kind], len(coming)) - 1, format_func=label, key=f"ov_to_{stamp}")
    if last < first:
        st.info("The last period is before the first one. Pick a later one under To.")
        return
    shown = coming[first:last + 1]
    cols = [(x, ov.total(days, x.first, x.last)) for x in shown]
    everything = ov.total(days, shown[0].first, shown[-1].last)
    st.markdown(ahead_text(shown, days, week))
    left, right = st.columns(2)
    for side, name, colors, now, goal in ((left, "Sales", BLUE, "sales", "target"), (right, "Gross Profit", GREEN, "gp", "gp_target")):
        side.html(chip(name, "#dbeafe" if name == "Sales" else "#d5f5df"))
        side.altair_chart(chart(cols, colors, now, goal, look == "Line chart", week), width="stretch")
    if everything["gp_target"] is None:
        note, button = st.columns([5, 1.4], vertical_alignment="center")
        note.caption("No GP target line yet: " + ("these weeks have no sales target." if everything["gp_share_target"] is not None else "set a GP % target in Settings."))
        if everything["gp_share_target"] is None and button.button("Set GP % target", width="stretch", key="set_gp"):
            go("settings")
    events = [ov.event(x, holidays, campaigns) for x in shown]
    st.html(ahead_table(cols, everything, events if kind in "WM" else None, week))
    st.caption("**Target** is the baseline you set. **Planned** is the forecast: what you can expect to sell with today's stock, prices, campaigns and the "
               "deliveries you entered.")


def ahead_text(shown, days, week) -> str:
    start = max(shown[0].first, week) if shown[-1].last >= week else shown[0].first
    t = ov.total(days, start, shown[-1].last)
    word = "planned" if t["forecast"] else "actual"
    side = lambda a, b: "has no target yet" if not b else (lambda n: f"is {abs(n)}% {'above' if n > 0 else 'below'} target" if n else "is on target")(round((a / b - 1) * 100))
    text = f"From {day(start)} to {long_day(shown[-1].last)}, {word} sales {side(t['sales'], t['target']).replace('is ', 'are ').replace('has ', 'have ')}"
    text += f" and {word} gross profit {side(t['gp'], t['gp_target'])}." if t["gp_target"] else "."
    if t["lost"] >= 1:
        text += f" {baht(t['lost'])} of demand can't be sold, because stock that is not ordered yet is not counted."
    return plain(text)


def kind_of(t: dict) -> str:
    return "–" if not t["days"] else "actual + planned" if t["actual"] and t["forecast"] else "planned" if t["forecast"] else "actual"


def chart(cols, colors: dict, now: str, goal: str, line: bool, week) -> alt.LayerChart:
    rows, order = [], [short_name(p) for p, _ in cols]
    known = [(n, t) for n, (_, t) in zip(order, cols) if t["days"]]
    for n, (name, t) in enumerate(known):
        rows.append({"period": name, "what": "Target", "value": t[goal], "drawn": "Target"})
        rows.append({"period": name, "what": "Planned" if t["forecast"] else "Actual", "value": t[now], "drawn": "Planned" if t["forecast"] else "Actual"})
        # The planned line starts where the actual line ends.
        if line and not t["forecast"] and n + 1 < len(known) and known[n + 1][1]["forecast"]:
            rows.append({"period": name, "what": "Actual", "value": t[now], "drawn": "Planned"})
    df = pd.DataFrame(rows, columns=["period", "what", "value", "drawn"]).dropna(subset=["value"])
    df["text"] = df["value"].map(lambda v: f"{v / 1e6:.2f}M" if abs(v) >= 1e6 else f"{v / 1e3:,.0f}k")
    df["baht"] = df["value"].map(baht)
    names = ["Target", "Planned", "Actual"]
    color = alt.Color("drawn:N", title=None, scale=alt.Scale(domain=names, range=[colors[n] for n in names]), legend=alt.Legend(orient="top", **({"symbolType": "stroke", "symbolStrokeWidth": 3} if line else {})))
    x = alt.X("period:N", sort=order, title=None, axis=alt.Axis(labelAngle=0 if len(order) <= 7 else -45, domain=False, ticks=False))
    axis = alt.Axis(format="~s", tickCount=4, gridColor="#e7e7e7", domain=False, ticks=False)
    tip = [alt.Tooltip("period:N", title="Period"), alt.Tooltip("what:N", title=" "), alt.Tooltip("baht:N", title="Value")]
    base = alt.Chart(df).encode(x=x)
    if line:
        y = alt.Y("value:Q", title=None, axis=axis, scale=alt.Scale(zero=False, nice=True, padding=18))
        out = base.mark_line(strokeWidth=2.5).encode(y=y, color=color, detail="drawn:N", strokeDash=alt.StrokeDash(
            "drawn:N", scale=alt.Scale(domain=names, range=[[1, 0], [6, 4], [1, 0]]), legend=None))
        dots = alt.Chart(df[~((df["what"] == "Actual") & (df["drawn"] == "Planned"))]).encode(x=x, y=y)
        out += dots.mark_circle(size=70, opacity=1).encode(color=color, tooltip=tip)
        if len(order) <= 7:
            top = df.pivot_table(index="period", columns="drawn", values="value").reindex(columns=["Target", "Planned", "Actual"])
            mine = top["Actual"].fillna(top["Planned"])
            above = {p: not (t > m) for p, t, m in zip(top.index, top["Target"], mine)}
            labels = df[~((df["what"] == "Actual") & (df["drawn"] == "Planned"))]
            up = labels.apply(lambda r: above[r["period"]] != (r["what"] == "Target"), axis=1) if len(labels) else pd.Series(dtype=bool)
            for part, dy in ((labels[up], -13), (labels[~up], 15)):
                out += alt.Chart(part).mark_text(dy=dy, fontSize=11, color="#1a1a1a").encode(x=x, y=y, text="text:N")
    else:
        y = alt.Y("value:Q", title=None, axis=axis)
        offset = alt.XOffset("side:N", sort=["a", "b"])
        df["side"] = np.where(df["what"] == "Target", "a", "b")
        base = alt.Chart(df).encode(x=x, y=y, xOffset=offset)
        out = base.mark_bar(cornerRadiusEnd=4).encode(color=color, tooltip=tip)
        if len(order) <= 7:
            out += base.mark_text(dy=-7, fontSize=11, color="#1a1a1a").encode(text="text:N")
    return out.properties(height=250).configure_view(strokeWidth=0)


def ahead_table(cols, everything: dict, events, week) -> str:
    both = [*(t for _, t in cols), everything]
    line = lambda name, f, group, bold=False, color=None: (
        f'<tr class="{group}{" b" if bold else ""}"><th>{name}</th>' + "".join(
            f'<td{" class=sum" if n == len(cols) else ""} style="color:{(color(t) if color and t["days"] else "") or "inherit"}">{f(t) if t["days"] else "–"}</td>' for n, t in enumerate(both)) + "</tr>")
    vs = lambda now, goal: lambda t: ov.change(t[now], t[goal])
    body = [line("Sales target", lambda t: baht(t["target"]), "sa"), line("Sales planned", lambda t: baht(t["sales"]), "sa", True)]
    for now, goal, group, first in (("sales", "target", "sa", ""), ("gp", "gp_target", "gp", "GP")):
        if first:
            body += [line("GP target", lambda t: baht(t["gp_target"]), group), line("GP planned", lambda t: baht(t["gp"]), group, True)]
        body += [line("Planned vs target, ฿", lambda t, a=now, b=goal: money_diff(t[a], t[b]), group, color=lambda t, f=vs(now, goal): tone(f(t))),
                 line("Planned vs target, %", lambda t, f=vs(now, goal): signed(f(t)), group, color=lambda t, f=vs(now, goal): tone(f(t)))]
    body += [line("GP% target", lambda t: share(t["gp_share_target"]), "gp"), line("GP% planned", lambda t: share(t["gp_share"]), "gp", True),
             line("Discount % target", lambda t: share(t["discount_target"]), "di"), line("Discount % planned", lambda t: share(t["discount"]), "di", True)]
    if events:
        body.append("<tr><th>Calendar</th>" + "".join(f'<td class="c">{safe(e) or "–"}</td>' for e in events) + "<td class=sum>–</td></tr>")
    head = "".join(f"<th>{short_name(p)}<small>{kind_of(t)}</small></th>" for p, t in cols)
    return (f'<div class="wide"><table class="ovt ahead"><tr><th>Period</th>{head}<th>Total<small>{ov.plural(len(cols), "period")}</small></th></tr>'
            f'{"".join(body)}</table></div>')


# --- Items that need a decision ---------------------------------------------------------

def decisions(every: list[dict], decided: dict, stock: pd.DataFrame, week: str, parts) -> None:
    title, count = st.columns([3, 2], vertical_alignment="center")
    title.subheader("Items that need a decision")
    title.caption("Biggest baht first. Open an item to see why, compare the choices and decide. You can change any decision later.")
    gains = [ov.gain(i, i["choice"]) for i in decided.values()]
    diff = lambda x: f"{'+' if x >= 0.5 else ''}{baht(x)}"
    until = pd.Timestamp(week) + ov.HORIZON * WEEK - DAY
    count.html(f'<div class="tally"><div>Decided<b>{len(decided)} of {len(every)}</b></div><div>Extra cash by {day(until)}<b>{diff(sum(g[0] for g in gains))}</b></div>'
               f'<div>Change in profit<b>{diff(sum(g[1] for g in gains))}</b></div></div>')
    if text := st.session_state.pop("ov_note", None):
        st.success(text)
    for side, name, color, none in (("bad", "Obstacles", "#fee2e2", "No obstacle needs a decision now."),
                                    ("good", "Opportunities", "#d5f5df", "No quick win found now.")):
        mine = [i for i in every if i["side"] == side]
        st.html(f'<span class="chip big" style="background:{color}">{name}</span>')
        if not mine:
            st.caption(none)
        more = len(mine) > FIRST_SHOWN and st.session_state.get(f"ov_all_{side}", False)
        for i in mine if more else mine[:FIRST_SHOWN]:
            one_item(i, decided.get(i["item"]), week, parts)
        if len(mine) > FIRST_SHOWN:
            st.toggle(f"Show all {len(mine)}", key=f"ov_all_{side}")
        if side == "bad":
            slow_items(stock, every)


def slow_items(stock: pd.DataFrame, every: list[dict]) -> None:
    slow = stock[stock["slow"]].sort_values("value", ascending=False, na_position="last")
    if slow.empty:
        return
    action = {i["item"]: done_text(i) if "status" in i else i["action"] for i in every}
    with st.expander(f"See {'the' if len(slow) == 1 else 'all ' + str(len(slow))} slow-moving item{'' if len(slow) == 1 else 's'}"):
        st.dataframe(pd.DataFrame({
            "Item": [i.replace(" | ", ", ") for i in slow.index], "Pieces": slow["units"].to_numpy(), "Weeks of stock": slow["weeks"].replace(np.inf, np.nan).to_numpy(),
            "At cost": slow["value"].to_numpy(), "Action": [action.get(i, "") for i in slow.index]}), hide_index=True, width="stretch",
            column_config={"Pieces": st.column_config.NumberColumn(format="localized"), "At cost": st.column_config.NumberColumn(format="฿%,.0f"),
                           "Weeks of stock": st.column_config.NumberColumn(format="%.1f", help="Empty = it has no sales now")})


def done_text(i: dict) -> str:
    return f"Decided: {i['choice']['label']}" if i["choice"] else "Decided: promote it" if i["status"] == "accepted" else "Decided: keep as is"


def one_item(i: dict, mine: dict | None, week: str, parts) -> None:
    worth = f"{baht(i['value'])} {i['of']}" if i["value"] else "No price known"
    color = "red" if i["side"] == "bad" else "green"
    tags = " ".join(f":{color}-badge[{t}]" for t in i["tags"])
    label = f"**{plain(i['name'])}** {tags} {worth} · **{'✓ ' + plain(done_text(mine)) if mine else plain(i['action'])}**"
    with st.expander(label):
        st.html('<div class="three">' + "".join(f"<div><b>{a}</b>{safe(b)}</div>" for a, b in (
            ("What happened", i["what"]), ("Why", i["why"]), ("If we do nothing", i["nothing"]))) + "</div>")
        st.html(f'<div class="tip"><b>Suggested action</b>{safe(i["advice"])}</div>')
        if i.get("estimate"):
            st.caption("This item has no cost, so an estimate is used. Add it on the Data page.")
        choices, picked = i.get("choices", []), mine["choice"] if mine else None
        if mine:
            if picked and picked["kind"] == "own":
                choices = [*choices, picked]
            choice_table(i, choices, picked)
            outcome(i, picked)
            text, button, link = st.columns([4, 1, 1.4], vertical_alignment="center")
            text.markdown(f"**{plain(done_text(mine))}.** {next_step(mine)}")
            if button.button("Undo", key=f"undo_{i['item']}", width="stretch"):
                ov.undo(week, i["item"])
                next_grid()
                st.rerun()
            link_to(link, i)
            return
        if len(choices) > 1:
            own = "Your own price" if i["kind"] == "price" else "Your own number"
            names = [*(c["label"] + ("  (suggested)" if n == i["pick"] else "") for n, c in enumerate(choices)), own]
            n = st.radio("Your choice", range(len(names)), i["pick"], format_func=lambda k: names[k], horizontal=True, key=f"pick_{i['item']}_{i['pick']}_{len(names)}")
            picked = own_choice(i, parts) if n == len(choices) else choices[n]
            choice_table(i, [*choices, picked] if n == len(choices) and picked else choices, picked)
            outcome(i, picked)
        elif choices:
            picked = choices[0]
            choice_table(i, choices, picked)
        yes, no, link, _ = st.columns([2.2, 1.2, 1.6, 1.6], vertical_alignment="center")
        changes = picked and picked["value"] is not None
        if (changes or i["kind"] == "note") and yes.button(f"Accept: {picked['label'].split(', your margin')[0] if changes else i['action']}", type="primary",
                                                         key=f"yes_{i['item']}", width="stretch"):
            finish(week, i, picked if changes else None, "accepted")
        if no.button("Keep as is", key=f"no_{i['item']}", width="stretch"):
            finish(week, i, None, "kept")
        link_to(link, i)


def own_choice(i: dict, parts) -> dict:
    """What the user's own price or number would bring."""
    price = i["kind"] == "price"
    start = i["choices"][i["pick"]]["value"] or 0
    new = st.number_input("Your own price, with VAT" if price else "Your own number of pieces", 1.0 if price else 0.0, None, float(max(start, 1)), step=10.0, format="%.0f",
                          key=f"own_{i['item']}", help="The same price counts in every store" if price else None)
    return own_result(i, float(new), parts)


def own_result(i: dict, new: float, parts) -> dict:
    """Worked out from the same weeks as the choices above."""
    x, g = parts(i["item"], i["until"])
    if i["kind"] == "price":
        return ov.own_price(x, new)
    return {**ov.unit_choice(x, g, new, i["kind"], i["short"]), "kind": "own"}


def choice_table(i: dict, choices: list[dict], picked: dict | None) -> None:
    if not choices:
        return
    weeks = f"{day(week_of(i))} to {day(i['until'])}"
    flag = lambda c: '<small class="red">below cost</small>' if c.get("loss") else '<small class="red">below floor</small>' if c.get("below") else ""
    same = lambda c: picked is not None and c["label"] == picked["label"]
    rows = "".join(f'<tr class="{"on" if same(c) else ""}"><td>{safe(c["label"])}</td><td>{c["units"]:,}</td><td><b>{baht(c["cash"])}</b></td><td>{baht(c["profit"])}</td>'
                   f'<td>{share(c["margin"])}{flag(c)}</td><td>{baht(c["left"])}</td></tr>' for c in choices)
    st.html(f'<div class="wide"><table class="ovt pick"><tr><th>Choice, {weeks}</th><th class="sa">Pieces sold</th><th class="ca">Cash in</th><th class="gp">Profit</th>'
            f'<th class="gp">Margin</th><th class="st">Unsold, at cost</th></tr>{rows}</table></div>')
    st.caption("An estimate. Cash in and profit are after VAT and channel fees; cash in is also after paying a new order.")


def week_of(i: dict) -> pd.Timestamp:
    return pd.Timestamp(storage.settings()["week"])


def outcome(i: dict, picked: dict | None) -> None:
    if picked and picked["value"] is not None:
        cash, profit = ov.gain(i, picked)
        st.markdown(plain(f"Against doing nothing, by {day(i['until'])}: {money_diff(cash, 0)} cash and {money_diff(profit, 0)} profit."))


def next_step(i: dict) -> str:
    if i["status"] == "kept" or (i["kind"] != "note" and not i["choice"]):
        return "Nothing changes in the plan."
    return {"price": f"The new price is in the Weekly Sales Plan from {day(i['weeks'][0]) if i.get('weeks') else 'next week'}. Change it in your shops too.",
            "order": "Place the order with your supplier, then add it on the Data page, tab DC arrivals.",
            "early": "Ask your supplier, then change the date on the Data page, tab DC arrivals.",
            "cut": "Tell your supplier, then lower it on the Data page, tab DC arrivals.",
            "move": "Move the pieces, then change the stock on the Data page.",
            "send": "Raise the ship QTY or the stock target, as described above.",
            "note": "Add the campaign to your campaign sheet, or try it under Reach the target."}[i["kind"]]


def finish(week: str, i: dict, choice: dict | None, status: str) -> None:
    ov.decide(week, i, choice, status)
    next_grid()
    st.session_state["ov_note"] = f"{i['name']}: saved. {next_step({**i, 'choice': choice, 'status': status})}"
    st.rerun()


def next_grid() -> None:
    """The boxes of the Weekly Sales Plan show the new price."""
    st.session_state["target_version"] = st.session_state.get("target_version", 0) + 1


def link_to(where, i: dict) -> None:
    name = {"allocation": "Allocation Recommendation", "data": "Data"}.get(i["link"], "Weekly Sales Plan")
    if where.button(f"Check in {name}", key=f"link_{i['item']}", type="tertiary"):
        if i["link"] == "sales-plan":
            go_to_item(i["item"])
        go(i["link"])


# --- Rules ------------------------------------------------------------------------------

def rules_now() -> None:
    title, button = st.columns([5, 1.3], vertical_alignment="center")
    title.subheader("Rules behind this page")
    if button.button("Edit in Settings", width="stretch", key="edit_rules"):
        go("settings")
    cfg = rules.config()
    o, start, fee = cfg["overview"], cfg["price_effect"]["start"], cfg["money"]["fees"]
    weeks = o["alert_weeks"]
    shown = [("Behind-target alert", f"below {share(o['alert_below'])} of target, {ov.plural(weeks, 'week')}{' in a row' if weeks > 1 else ''}"),
             ("Margin floor after fees", share(o["margin_floor"])), ("Slow-moving stock", f"more than {cfg['stock']['too_much_weeks']:g} weeks of stock"),
             ("What a discount does to sales", ", ".join(f"{d:.0%} off ×{start[d]:g}" for d in (0.2, 0.5, 0.7))),
             ("Channel fees", ", ".join(f"{rules.CHANNELS[c]} {share(x, 0 if round(x * 100, 6) % 1 == 0 else 1)}" for c, x in fee.items())),
             ("A new order", f"reaches the stores in {ov.plural(cfg['stock']['order_weeks'], 'week')}"),
             ("Stores", "one shop, no moves between stores" if rules.one_shop() else "several, stock can move between them")]
    st.html('<div class="three four">' + "".join(f"<div><span>{a}</span><b>{safe(b)}</b></div>" for a, b in shown) + "</div>")
