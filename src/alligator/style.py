"""The look of the earlier replenishment app: grey page, white cards, black borders."""

import base64
from pathlib import Path

# The browser tab and the logo both use this picture. To change the icon, replace the file with another square PNG.
ICON = Path(__file__).with_name("icon.png")

LOGO = f"""<svg xmlns="http://www.w3.org/2000/svg" width="194" height="32" viewBox="0 0 194 32">
<image x="0" y="2" width="28" height="28" href="data:image/png;base64,{base64.b64encode(ICON.read_bytes()).decode()}"/>
<text x="36" y="22" font-family="Helvetica, Arial, sans-serif" font-size="17" font-weight="700"
 fill="#1a1a1a">Alligator project</text></svg>"""

TILES = {"ship": "#dbeafe", "units": "#dcfce7", "campaign": "#ede9fe", "short": "#fee2e2",
         "edited": "#fef3c7", "out": "#fee2e2", "low": "#fef3c7", "over": "#ede9fe", "enough": "#dcfce7"}

CSS = """<style>
.stApp, header[data-testid="stHeader"] {background: #f2f2f2 !important}
.block-container {padding: 3.5rem 1.5rem 3rem; max-width: 1700px}
div[data-testid="stExpander"] details {background: #fff}
/* Tabs as pills. */
div[data-testid="stTab"] {border-radius: 8px !important; padding: .4rem 1rem !important}
[role="tab"][aria-selected="true"] {background: #1a1a1a !important; color: #fff !important}
[role="tab"][aria-selected="true"] p {color: #fff !important}
.react-aria-SelectionIndicator, [role="tablist"]::after, [role="tablist"]::before {display: none !important}
[role="tablist"] {border: 0 !important; box-shadow: none !important}
h1 {font-size: 2rem !important}
/* Boxes to type or pick in: white with a black border. */
div[data-baseweb="select"] > div, div[data-baseweb="input"], div[data-baseweb="base-input"],
div[data-testid="stDateInputField"], div[data-testid="stMultiSelect"] [role="group"], div[data-testid="stTextInputRootElement"]
  {background: #fff !important; border-color: #1a1a1a !important}
/* The five boxes stay in view while the table scrolls. */
div[data-testid="stLayoutWrapper"]:has(> .st-key-tiles), .st-key-tiles_wrap
  {position: sticky; top: 3.2rem; z-index: 90}
.st-key-tiles {background: #f2f2f2; padding: .4rem 0}
.st-key-tiles button {width: 100%; justify-content: flex-start; text-align: left;
  border-radius: 12px; padding: .6rem 1rem; color: #1a1a1a}
.st-key-tiles button > div {justify-content: flex-start; width: 100%}
.st-key-tiles button p {font-size: .85rem; line-height: 1.35}
.st-key-tiles button strong {font-size: 1.5rem}
""" + "\n".join(
    f".st-key-tile_{k} button {{background: {c} !important; border: 1px solid {c}}}\n"
    f".st-key-tile_{k}_on button {{background: {c} !important; border: 2px solid #1a1a1a}}"
    for k, c in TILES.items()) + """
.st-key-reset button {background: #e5e5e5}
/* Weekly sales plan: weeks across, coming weeks shaded, first column stays in view. */
.hk {overflow: auto; max-height: 85vh; background: #fff; border: 1px solid #1a1a1a; border-radius: 8px}
.hk table {border-collapse: separate; border-spacing: 0; font-size: .82rem; width: 100%; margin: 0;
  font-variant-numeric: tabular-nums}
.hk th, .hk td {padding: .3rem .6rem; text-align: right; white-space: nowrap; border: 0;
  border-bottom: 1px solid #e7e7e7; color: #1a1a1a; font-weight: 400}
.hk th:first-child {position: sticky; left: 0; background: #fff; text-align: left; z-index: 1;
  border-right: 1px solid #c2c2c2}
.hk thead th {font-weight: 700; position: sticky; top: 0; z-index: 2; background: #fff}
.hk thead th.f {background: #eef5fd}
.hk thead th:first-child {z-index: 3}
.hk small {color: #666; font-weight: 400}
.hk .f {background: #eef5fd}
.hk .b th, .hk .b td {font-weight: 700}
.hk .s th, .hk .s td {background: #f2f2f2; font-weight: 700}
.hk .e {cursor: pointer; text-decoration: underline dotted #8aa4c4; text-underline-offset: 3px}
.hk .e:hover, .hk .e:focus {box-shadow: inset 0 0 0 1px #257de0; outline: 0}
.hk .e[data-own] {color: #1d5fb8; font-weight: 700; text-decoration-style: solid}
.hk .s td {text-align: left}
.hk .e.on {padding: 0}
.hk .e.wait {opacity: .5}
.hk .e input {width: 4.2rem; font: inherit; text-align: right; border: 0; outline: 0; box-shadow: inset 0 0 0 2px #d92d20; background: #fff; padding: .25rem .4rem}
.hk .lv {position: sticky; left: 13rem; display: inline-flex; gap: .9rem; font-weight: 400; color: #555}
.hk .lv .e {padding: .1rem .2rem; font-weight: 600}
.hk td.bad {background: #fee2e2; font-weight: 700}
/* Headings that open and close. */
.hk .d {display: none}
.hk tr.d.o {display: table-row}
.hk div.d.o {display: inline-flex}
.hk tr.d th {padding-left: 1.6rem; color: #555}
.hk button.g {all: unset; cursor: pointer; font-weight: 700}
.hk button.g::before {content: "▸"; display: inline-block; width: 1.1rem; font-size: 1.15em; line-height: 1; color: #257de0}
.hk button.g[aria-expanded="true"]::before {content: "▾"}
.hk button.g:hover {color: #1d5fb8}
.hk button.g:focus-visible, .hk button.ga:focus-visible {outline: 2px solid #257de0; border-radius: 3px}
.hk button.ga {all: unset; cursor: pointer; margin-left: .8rem; font-size: .75rem; font-weight: 400; color: #1d5fb8; text-decoration: underline}
.hk .nt {position: sticky; left: 13rem; display: inline-block; font-weight: 400; margin-right: 1.2rem}
.hk td.t {white-space: normal; min-width: 5.5rem; font-size: .72rem; line-height: 1.2}
/* The money boxes, and before and after. */
.kpi {display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: .8rem; color: #1a1a1a}
.kpi > div {border: 1px solid #d9d9d9; border-radius: 12px; padding: .7rem 1rem; background: #fff}
.kpi .n {font-size: .85rem; color: #555}
.kpi .v {font-size: 1.7rem; font-weight: 700; line-height: 1.3; font-variant-numeric: tabular-nums}
.kpi .r {font-size: .82rem; line-height: 1.5}
/* Before and after stays at the bottom of the window, so it is in view while typing in the grid. */
div[data-testid="stLayoutWrapper"]:has(> .st-key-card_change) {position: sticky; bottom: .5rem; z-index: 95}
.st-key-card_change {background: #eef5fd; border: 1px solid #257de0; border-radius: 12px; padding: .5rem 1rem; gap: .3rem;
  box-shadow: 0 2px 12px rgba(0, 0, 0, .15)}
.ba {display: flex; flex-wrap: wrap; gap: .2rem 2rem; font-size: .85rem; color: #1a1a1a; font-variant-numeric: tabular-nums}
.ba b {font-size: 1rem}
.ba small {color: #555}
/* Overview and Settings. */
.ovh {font-size: 1.35rem; font-weight: 700; margin: .2rem 0; padding: 0; color: #1a1a1a}
.ovh small {font-size: .85rem; font-weight: 400; color: #555; margin-left: .6rem}
.sum {color: #1a1a1a}
.sum h4 {font-size: 1rem; margin: 1rem 0 .3rem; padding: 0}
.sum .row {display: grid; grid-template-columns: 9rem 1fr; gap: .9rem; margin: .5rem 0; align-items: start; line-height: 1.5}
.chip {display: inline-block; border-radius: 6px; padding: .15rem .6rem; font-size: .88rem; font-weight: 700; color: #1a1a1a}
.chip.big {font-size: 1.05rem; padding: .2rem .7rem}
.sub {color: #555; font-size: .88rem; margin-top: .4rem}
.ov {display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: .8rem; color: #1a1a1a}
.ov > div {border-radius: 12px; padding: .8rem .9rem; display: flex; flex-direction: column}
.ov .n {font-weight: 700; font-size: .92rem}
.ov .v {font-size: 1.55rem; font-weight: 700; line-height: 1.35; font-variant-numeric: tabular-nums; white-space: nowrap}
.ov .t {font-size: .78rem; color: #444; line-height: 1.35; margin-bottom: .5rem}
.ov .rs {margin-top: auto}
.ov .r {display: flex; justify-content: space-between; gap: .5rem; font-size: .84rem; line-height: 1.6; font-variant-numeric: tabular-nums}
.ov .bar {height: 7px; background: #fff; border-radius: 4px; margin-top: .4rem; overflow: hidden}
.ov .bar i {display: block; height: 100%; background: #d92d20}
.wide {overflow-x: auto}
.ovt {border-collapse: collapse; width: 100%; font-size: .86rem; color: #1a1a1a; font-variant-numeric: tabular-nums; margin: 0}
.ovt th, .ovt td {border: 0; border-bottom: 1px solid #e7e7e7; padding: .42rem .6rem; text-align: left; font-weight: 400; vertical-align: top}
.ovt tr:first-child th {font-weight: 700}
.ovt small {display: block; color: #555; font-weight: 400; font-size: .74rem}
.ovt small.red {color: #b42318; font-weight: 700}
.ovt.ahead th, .ovt.ahead td {white-space: nowrap; text-align: right}
.ovt.ahead th:first-child {text-align: left}
.ovt.ahead td.c {white-space: normal; min-width: 7rem}
.ovt.ahead .b th, .ovt.ahead .b td, .ovt.ahead td.sum {font-weight: 700}
.ovt .sa {background: #eaf3ff} .ovt .gp {background: #e6f9ec} .ovt .di {background: #fdebf4} .ovt .ca {background: #dff7f3} .ovt .st {background: #fef6dc}
.ovt.pick th:not(:first-child), .ovt.pick td:not(:first-child) {text-align: right}
.ovt.pick tr.on td {background: #eaf3ff; font-weight: 700}
.three {display: grid; grid-template-columns: repeat(3, 1fr); gap: 1.2rem; font-size: .9rem; line-height: 1.5; color: #1a1a1a}
.three.four {grid-template-columns: repeat(auto-fit, minmax(210px, 1fr))}
.three b, .three span {display: block}
.three span {color: #555; font-size: .84rem}
.tip {background: #f5f5f5; border-radius: 8px; padding: .7rem 1rem; font-size: .9rem; line-height: 1.5; color: #1a1a1a}
.tip b {display: block}
.tally {display: flex; gap: 1.4rem; background: #eef5fd; border-radius: 10px; padding: .6rem 1rem; font-size: .8rem; color: #444}
.tally b {display: block; font-size: 1.1rem; color: #1a1a1a}
@media (max-width: 700px) {.three {grid-template-columns: 1fr} .sum .row {grid-template-columns: 1fr; gap: .2rem}}
[class*="st-key-card_rules"], .st-key-card_summary, .st-key-card_ahead, .st-key-card_items, .st-key-card_shops, .st-key-card_count
  {background: #fff; border-radius: 16px; padding: 1.2rem 1.4rem}
.hk, .st-key-card_more {scroll-margin-top: 4.5rem}
.st-key-card, .st-key-card_money, .st-key-card_decide, .st-key-card_more, .st-key-card_plan {background: #fff; border-radius: 16px; padding: 1.2rem 1.4rem}
</style>"""
