"""收益曲线计算 —— 纯函数，只吃 DB 数据，不 import ib_insync / ib_client。"""
from __future__ import annotations

from datetime import date
from typing import NamedTuple


class NavRow(NamedTuple):
    d: date
    nav_usd: float
    nav_cny: float
    usdcnh: float


def _resolve_cashflows(
    injections: list[tuple[date, float]],
    nav_dates: list[date],
) -> tuple[dict[date, float], float]:
    """每笔入金落到"生效日 = 首个 ≥ injected_on 的 nav 日期"。

    injected_on 晚于最后一个 nav 日期 → 计入 pending，不进 dict。
    nav_dates 须升序。返回 (cf_by_effective_date_cny, pending_total_cny)。
    """
    cf: dict[date, float] = {}
    pending = 0.0
    last = nav_dates[-1] if nav_dates else None
    for inj_date, amount in injections:
        if last is None or inj_date > last:
            pending += amount
            continue
        eff = next(d for d in nav_dates if d >= inj_date)
        cf[eff] = cf.get(eff, 0.0) + amount
    return cf, pending
