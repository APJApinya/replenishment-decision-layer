"""Settings: the business rules the engine uses, in one place. A change counts on every page."""
from __future__ import annotations

import streamlit as st

from alligator import rules, storage
from alligator.overview import long_day, plural


def show() -> None:
    version = st.session_state.setdefault("rules_version", 0)
    changed = len(rules.typed())
    title, count, button = st.columns([5, 1.6, 1.2], vertical_alignment="bottom")
    title.title("Settings")
    count.markdown(f"**{changed} rule{'' if changed == 1 else 's'} changed**" if changed else "All rules are at their defaults")
    button.button("Reset all", width="stretch", disabled=not changed, on_click=reset_all)
    st.caption("The business rules the engine uses, in one place. A change is saved right away and counts on every page.")
    if text := st.session_state.pop("rule_note", None):
        st.warning(text)
    with st.container(key="card_shops"):
        shops()
    cfg, start = rules.config(), rules.defaults()
    for n, (name, color, about, group) in enumerate(rules.GROUPS):
        with st.container(key=f"card_rules_{n}"):
            st.html(f'<div><span class="chip big" style="background:{color}">{name}</span><div class="sub">{about}</div></div>')
            for r in group:
                rule(r, rules.value(r.id, cfg), rules.value(r.id, start), version)
    with st.container(key="card_count"):
        first_count()
    st.caption("The fine technical settings, such as how similar campaigns are weighed, stay in config/plan.yaml.")


def rule(r: rules.Rule, now, start, version: int) -> None:
    text, box, unit, back = st.columns([6, 1.4, 1.3, 1.5], vertical_alignment="center")
    show = lambda x: None if x is None else round(x * r.scale, 4)
    text.markdown(f"**{r.label}**" + (f"  \n:gray[{r.help}]" if r.help else ""))
    key, whole = f"rule_{r.id}_{version}", r.step == 1 and all(x is None or float(show(x)).is_integer() for x in (now, start)) and r.id != "trust"
    cast = int if whole else float
    box.number_input(r.label, cast(r.low), cast(r.high), None if now is None else cast(show(now)), step=cast(r.step),
                     format="%d" if whole else "%g", key=key, label_visibility="collapsed", placeholder="–",
                     on_change=typed, args=[r.id, key])
    unit.markdown(r.unit)
    if now != start:
        back.button(f"Reset to {show(start):g}" if start is not None else "Clear", key=f"back_{r.id}", on_click=go_back, args=[r.id], width="stretch")


def typed(id: str, key: str) -> None:
    r, new = rules.RULES[id], st.session_state[key]
    rules.save(id, None if new is None else new / r.scale)
    if new is None:
        fresh()                             # an emptied box shows the default again


def go_back(id: str) -> None:
    rules.save(id, None)
    fresh()


def reset_all() -> None:
    rules.reset()
    fresh()


def fresh() -> None:
    """New boxes, so they show what is saved."""
    st.session_state["rules_version"] += 1


def shops() -> None:
    s = storage.settings()
    one = st.checkbox("**My business has one shop**", s["one_shop"],
                      help="Hides the Allocation Recommendation page and suggestions to move stock between stores")
    if one != s["one_shop"]:
        storage.save_settings(one_shop=one)
        st.rerun()                          # the menu changes too
    st.caption("Hides store allocation and suggestions to move stock between stores.")
    st.markdown("**Where each store sells**  \n:gray[Decides which channel fee counts.]")
    stores = sorted(storage.load("lines")["store"].unique())
    for start in range(0, len(stores), 4):
        for col, name in zip(st.columns(4), stores[start:start + 4]):
            new = col.selectbox(name, list(rules.CHANNELS), list(rules.CHANNELS).index(rules.channel(name)),
                                format_func=rules.CHANNELS.get, key=f"channel_{name}")
            if new != rules.channel(name):
                storage.save_settings(channels={**storage.settings()["channels"], name: new})


def first_count() -> None:
    """Cash Recovered counts from the first stock the app saw."""
    st.html('<div><span class="chip big" style="background:#cdf3ee">Cash Recovered</span><div class="sub">Counts the cash from items that were '
            "slow-moving on the first day, sold since then.</div></div>")
    found = storage.snapshots()
    if not found:
        st.markdown("It starts when you open the Overview with your own stock table.")
        return
    first = min(found)
    text, button = st.columns([6, 2], vertical_alignment="center")
    text.markdown(f"It counts from **{long_day(first)}**, when {plural(len(found[first]['items']), 'item')} were slow-moving.")
    sure = button.checkbox("Start again from today", key="count_sure", help="Forgets the earlier stock counts")
    if button.button("Start again", disabled=not sure, width="stretch"):
        storage.forget_snapshots()
        st.rerun()
