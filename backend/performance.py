"""收益曲线计算 —— 纯函数，只吃 DB 数据，不 import ib_insync / ib_client。"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal, NamedTuple

from models import PerformanceResult, PerfPoint, PerfSummary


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


def compute_performance(
    nav_rows: list[NavRow],
    injections: list[tuple[date, float]],
    currency: Literal["cny", "usd"] = "cny",
) -> PerformanceResult:
    if not nav_rows:
        return PerformanceResult(currency=currency, series=[], summary=None)

    nav_rows = sorted(nav_rows, key=lambda r: r.d)
    nav_dates = [r.d for r in nav_rows]
    rate_by_date = {r.d: r.usdcnh for r in nav_rows}

    cf_by_eff_cny, pending_cny = _resolve_cashflows(injections, nav_dates)

    def nav_of(r: NavRow) -> float:
        return r.nav_cny if currency == "cny" else r.nav_usd

    def cf_of(eff: date, amount_cny: float) -> float:
        return amount_cny if currency == "cny" else amount_cny / rate_by_date[eff]

    cf_ccy = {eff: cf_of(eff, amt) for eff, amt in cf_by_eff_cny.items()}

    first_inj_date = injections[0][0] if injections else None
    first_eff_date = min(cf_by_eff_cny) if cf_by_eff_cny else None

    series: list[PerfPoint] = []

    # 资金在途：登记了但还没到 IB —— 补平点，曲线平着
    if first_inj_date is not None and first_inj_date < nav_dates[0]:
        dd = first_inj_date
        while dd < nav_dates[0]:
            series.append(PerfPoint(d=dd, twr_index=100.0, pnl=0.0,
                                    nav=0.0, net_contributed=0.0))
            dd += timedelta(days=1)

    index = 100.0
    net_contributed = 0.0
    prev_nav = 0.0
    started = False

    for r in nav_rows:
        nav = nav_of(r)
        cf = cf_ccy.get(r.d, 0.0)
        net_contributed += cf

        if not started:
            index = 100.0 * (nav / cf) if cf > 0 else 100.0
            started = True
        else:
            denom = prev_nav + cf
            if denom > 0:
                index *= nav / denom          # = index * (1 + r[d])

        series.append(PerfPoint(
            d=r.d,
            twr_index=round(index, 4),
            pnl=round(nav - net_contributed, 2),
            nav=round(nav, 2),
            net_contributed=round(net_contributed, 2),
        ))
        prev_nav = nav

    pending_ccy = (pending_cny if currency == "cny"
                   else pending_cny / nav_rows[-1].usdcnh)
    last = series[-1]
    summary = PerfSummary(
        first_injection_date=first_inj_date,
        first_effective_date=first_eff_date,
        net_contributed=round(net_contributed, 2),
        pending_contributed=round(pending_ccy, 2),
        pnl=last.pnl,
        cumulative_twr_pct=round((last.twr_index / 100.0 - 1.0) * 100.0, 4),
        as_of=nav_rows[-1].d,
    )
    return PerformanceResult(currency=currency, series=series, summary=summary)
