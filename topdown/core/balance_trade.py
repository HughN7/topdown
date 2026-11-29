"""The balance-trade warn line for the stop check (bands 3.4): B cut by raising F. Pure."""

from __future__ import annotations

from topdown.core.report.balance import F_CEILING, Balance

TRADE_LINE = "this change cut B from {b0}% to {b1}% by raising F from {f0}% to {f1}%."


# [L1] The Warn Line When B Dropped And F Rose Above The Ceiling Versus HEAD ("" Otherwise)
def trade_line(before: Balance, after: Balance) -> str:
    if after.b_share >= before.b_share:
        return ""
    if after.f_share <= F_CEILING or after.f_share <= before.f_share:
        return ""
    return TRADE_LINE.format(
        b0=_percent(before.b_share),
        b1=_percent(after.b_share),
        f0=_percent(before.f_share),
        f1=_percent(after.f_share),
    )


# [L3] A Share As A Whole Percent
def _percent(share: float) -> int:
    return round(share * 100)
