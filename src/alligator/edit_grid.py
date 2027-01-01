"""The weekly grid as a table the user can type in.

The table itself is HTML from alligator.outlook.grid. This adds clicking on a cell, typing and saving.
Each change comes back as {"id": n, "key": "field|item|week", "value": number or None}.
"""
from __future__ import annotations

import streamlit as st

JS = """
export default function (component) {
  const { data, setStateValue, parentElement } = component;
  const root = parentElement.querySelector(".hk-root");
  if (!root) return;
  root.send = setStateValue;
  if (!root.ready) start(root);
  if (root.open) root.next = data; else render(root, data);
  const go = data.go;
  if (go && go.id !== root.went) { root.went = go.id; if (go.fold) { root.folds.add(go.fold); fold(root); } visit(root, go); }
}

// Open or close the rows under a heading. What is open stays open when the numbers change.
function fold(root) {
  root.querySelectorAll("[data-in]").forEach((r) => r.classList.toggle("o", root.folds.has(r.dataset.in)));
  const all = [...root.querySelectorAll("[data-g]")];
  all.forEach((b) => b.setAttribute("aria-expanded", root.folds.has(b.dataset.g)));
  const button = root.querySelector("[data-all]");
  if (button) button.textContent = all.every((b) => root.folds.has(b.dataset.g)) ? "Close all" : "Open all";
}

// Bring an item, or another part of the page, into view. Twice, because the page may still be filling.
function visit(root, go) {
  const step = () => {
    const at = go.fold ? root.querySelector(".hk") : document.querySelector(go.to);
    if (!at) return;
    at.scrollIntoView({ block: "start" });
    const row = go.fold && [...root.querySelectorAll("[data-g]")].find((b) => b.dataset.g === go.fold);
    if (row) at.scrollTop += row.getBoundingClientRect().top - at.querySelector("thead").getBoundingClientRect().bottom - 4;
  };
  setTimeout(step, 150); setTimeout(step, 700);
}

function render(root, data) {
  if (root.shown === data.html && root.version === data.version) return;
  const old = root.querySelector(".hk");
  const at = old ? [old.scrollLeft, old.scrollTop] : [0, 0];
  root.innerHTML = data.html;                 // names in it are escaped in Python
  root.shown = data.html; root.version = data.version;
  const box = root.querySelector(".hk");
  fold(root);
  if (box) { box.scrollLeft = at[0]; box.scrollTop = at[1]; }
  const cell = root.last && find(root, root.last);
  if (cell && root.keyboard) cell.focus({ preventScroll: true });
  if (cell && root.top !== null) hold(root);
}

const find = (root, key) => [...root.querySelectorAll("[data-k]")].find((c) => c.dataset.k === key);

// Messages above the table can appear or go: keep the cell where it was on the screen.
function hold(root) {
  let left = 15;
  const step = () => {
    const cell = root.top !== null && find(root, root.last);
    if (!cell || left-- <= 0) { root.top = null; return; }
    const moved = cell.getBoundingClientRect().top - root.top;
    if (Math.abs(moved) > 1) {
      let p = root.parentElement;
      while (p && !(p.scrollHeight > p.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(p).overflowY))) p = p.parentElement;
      (p || document.scrollingElement).scrollTop += moved;
    }
    setTimeout(step, 100);
  };
  step();
}

function start(root) {
  root.ready = true; root.edits = []; root.open = null; root.top = null; root.folds = new Set();
  const release = () => { root.top = null; };
  root.addEventListener("wheel", release, { passive: true });
  root.addEventListener("touchmove", release, { passive: true });
  root.addEventListener("click", (e) => {
    const head = e.target.closest("[data-g]"), all = e.target.closest("[data-all]");
    if (head) { const g = head.dataset.g; root.folds.has(g) ? root.folds.delete(g) : root.folds.add(g); fold(root); return; }
    if (all) {
      const names = [...root.querySelectorAll("[data-g]")].map((b) => b.dataset.g);
      root.folds = names.every((g) => root.folds.has(g)) ? new Set() : new Set(names); fold(root); return;
    }
    const cell = e.target.closest("[data-k]");
    if (cell && !root.open) { root.keyboard = false; edit(root, cell); }
  });
  root.addEventListener("keydown", (e) => {
    if (!root.open && e.key === "Enter" && e.target.dataset && e.target.dataset.k) {
      e.preventDefault(); root.keyboard = true; edit(root, e.target);
    }
  });
}

function edit(root, cell) {
  const before = cell.innerHTML, value = cell.dataset.v;
  const input = document.createElement("input");
  input.type = "text"; input.inputMode = "decimal"; input.value = value;
  input.setAttribute("aria-label", cell.getAttribute("aria-label") || "");
  cell.textContent = ""; cell.appendChild(input); cell.classList.add("on");
  root.open = cell;
  input.focus({ preventScroll: true }); input.select();
  let done = false;
  const close = (save) => {
    if (done) return;
    done = true;
    const typed = input.value.replace(/[,%×x\\s]/g, "");
    const number = typed === "" ? null : Number(typed);
    const good = number === null || (Number.isFinite(number) && number >= 0);
    const same = typed === value || (number === null && !cell.dataset.own);
    root.open = null; cell.classList.remove("on");
    if (save && good && !same) {
      cell.textContent = number === null ? "…" : typed; cell.classList.add("wait");
      root.last = cell.dataset.k; root.top = cell.getBoundingClientRect().top; root.next = null;
      root.edits = [...root.edits, { id: Date.now() + Math.random(), key: root.last, value: number }].slice(-30);
      root.send("edits", root.edits);
    } else {
      cell.innerHTML = before;
      if (root.next) { const next = root.next; root.next = null; render(root, next); }
    }
  };
  input.addEventListener("blur", () => close(true));
  input.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { root.keyboard = true; close(true); }
    if (e.key === "Escape") { close(false); }
    if (e.key === "Tab") {
      const all = [...root.querySelectorAll("[data-k]")].filter((c) => c.offsetParent !== null);
      const next = all[all.indexOf(cell) + (e.shiftKey ? -1 : 1)];
      if (next) { e.preventDefault(); const key = next.dataset.k; close(true); const again = find(root, key); if (again) edit(root, again); }
    }
  });
}
"""

_grid = st.components.v2.component("alligator.weekly_grid", html='<div class="hk-root"></div>', js=JS, isolate_styles=False)


def show(html: str, version: int, key: str, on_edit, go: dict | None = None) -> None:
    """Draw the grid. `on_edit` gets the list of new changes, before the page runs again.
    `go`: {"id": anything new, "fold": heading to open and show} or {"id", "to": CSS selector to scroll to}."""
    def changed():
        state = st.session_state.get(key)
        edits = (state.get("edits") if state else None) or []
        seen = st.session_state.setdefault(f"{key}_seen", 0)
        new = [e for e in edits if e["id"] > seen]
        if new:
            st.session_state[f"{key}_seen"] = max(e["id"] for e in new)
            on_edit(new)
    _grid(key=key, data={"html": html, "version": version, "go": go}, default={"edits": []}, on_edits_change=changed)
