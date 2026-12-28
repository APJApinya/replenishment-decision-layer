"""Last year's shape: which day last year to compare each day with.

The plain match is 364 days back, so weekdays line up. That is wrong around
holidays that move, such as Easter or Songkran week, so days close to an
"anchor" holiday are matched to the same distance from that holiday last year.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

YEAR = 364


def last_year_dates(dates: pd.DatetimeIndex, events: pd.DataFrame | None = None,
                    anchors: dict[str, list[int]] | None = None) -> pd.DatetimeIndex:
    """The comparable day last year for each date.

    events: columns date, event. anchors: event name -> [days before, days after]
    that move with the holiday.
    """
    plain = dates - pd.Timedelta(days=YEAR)
    out = pd.Series(plain, index=range(len(dates)))
    if events is None or not anchors:
        return plain
    when = {name: sorted(pd.to_datetime(events.loc[events["event"] == name, "date"]))
            for name in anchors}
    in_holiday = np.zeros(len(dates), dtype=bool)
    for name, (before, after) in anchors.items():
        for this in when[name]:
            prior = [d for d in when[name] if 300 < (this - d).days < 430]
            if not prior:
                continue
            offset = (dates - this).days
            near = (offset >= -before) & (offset <= after)
            out[near] = prior[-1] + pd.to_timedelta(offset[near], unit="D")
            in_holiday |= near
    # An ordinary day must not be compared with last year's holiday: step whole
    # weeks away from it until it is clear.
    for name, (before, after) in anchors.items():
        for d in when[name]:
            lo, hi = d - pd.Timedelta(days=before), d + pd.Timedelta(days=after)
            for i in np.flatnonzero(~in_holiday & (plain >= lo) & (plain <= hi)):
                day = plain[i]
                step = -7 if (day - lo) <= (hi - day) else 7
                while lo <= day <= hi:
                    day += pd.Timedelta(days=step)
                out[i] = day
    return pd.DatetimeIndex(out)
