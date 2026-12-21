import pandas as pd

from rdl.config import load_stores


def test_store_cadence():
    stores, cap = load_stores()
    assert cap > 0
    days = pd.date_range("2016-01-04", periods=56, freq="D")
    bkk = [d for d in days if stores["CA_1"].is_review_day(d)]
    up = [d for d in days if stores["TX_1"].is_review_day(d)]
    assert len(bkk) == 8 and all(d.weekday() == 0 for d in bkk)
    assert len(up) == 4 and all((b - a).days == 14 for a, b in zip(up, up[1:]))
