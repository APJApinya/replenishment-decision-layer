"""The look of the earlier replenishment app: grey page, white cards, black borders."""

LOGO = """<svg xmlns="http://www.w3.org/2000/svg" width="190" height="32" viewBox="0 0 190 32">
<text x="0" y="24" font-size="22">🐊</text>
<text x="32" y="22" font-family="Helvetica, Arial, sans-serif" font-size="17" font-weight="700"
 fill="#1a1a1a">Alligator project</text></svg>"""

TILES = {"ship": "#dbeafe", "units": "#dcfce7", "campaign": "#ede9fe", "short": "#fee2e2",
         "edited": "#fef3c7"}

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
.st-key-card {background: #fff; border-radius: 16px; padding: 1.2rem 1.4rem}
</style>"""
