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


_MATCH_TOL = 0.5      # 生效日检测的相对误差阈值


def _resolve_cashflows(
    injections: list[tuple[date, float]],   # (injected_on, amount_cny) 升序；负=出金
    nav_rows: list[NavRow],                  # 升序
) -> tuple[dict[date, float], float]:
    """每笔入金落到"资金实际到 IB 的那天"——从 NAV 跳变检测。

    对第 i 笔入金，在 `[injected_on_i, injected_on_{i+1})` 这段 nav 日期里，
    找单日 `nav_usd` 增幅最接近 `amount_cny_i / usdcnh` 的那天作生效日
    （出金则找对应的负跳变）。最接近的匹配相对误差仍 > `_MATCH_TOL`
    → 视为尚未到账，计入 pending。`injected_on` 晚于全部 nav 日期 → pending。

    返回 `(cf_by_effective_date_cny, pending_total_cny)`。
    """
    cf: dict[date, float] = {}
    if not nav_rows:
        return cf, sum(a for _, a in injections)

    dates = [r.d for r in nav_rows]
    idx = {d: i for i, d in enumerate(dates)}
    nav_usd = {r.d: r.nav_usd for r in nav_rows}
    rate = {r.d: r.usdcnh for r in nav_rows}
    last_nav = dates[-1]
    pending = 0.0

    for i, (inj_date, amount) in enumerate(injections):
        if inj_date > last_nav:
            pending += amount
            continue

        hi = injections[i + 1][0] if i + 1 < len(injections) else None
        cand = [d for d in dates if d >= inj_date and (hi is None or d < hi)]
        if not cand:
            cand = [d for d in dates if d >= inj_date]

        best_d, best_err = None, float("inf")
        for d in cand:
            j = idx[d]
            prev_nav = nav_usd[dates[j - 1]] if j > 0 else 0.0
            jump = nav_usd[d] - prev_nav
            expected = amount / rate[d]           # 带符号
            if expected == 0:
                continue
            err = abs(jump - expected) / abs(expected)
            if err < best_err:
                best_err, best_d = err, d

        if best_d is not None and best_err <= _MATCH_TOL:
            cf[best_d] = cf.get(best_d, 0.0) + amount
        else:
            pending += amount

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

    cf_by_eff_cny, pending_cny = _resolve_cashflows(injections, nav_rows)

    def nav_of(r: NavRow) -> float:
        return r.nav_cny if currency == "cny" else r.nav_usd

    def cf_of(eff: date, amount_cny: float) -> float:
        return amount_cny if currency == "cny" else amount_cny / rate_by_date[eff]

    cf_ccy = {eff: cf_of(eff, amt) for eff, amt in cf_by_eff_cny.items()}

    first_inj_date = injections[0][0] if injections else None
    first_eff_date = min(cf_by_eff_cny) if cf_by_eff_cny else None

    # 简单口径：收益率 = 盈亏 ÷ 累计投入。分母固定为"最终累计投入"，
    # 这样入金当天不会出现台阶，曲线终点 = 页面上的总收益。
    total_contributed = sum(cf_ccy.values())

    series: list[PerfPoint] = []

    # 资金在途：登记了但还没到 IB —— 补平点，曲线平着
    if first_inj_date is not None and first_inj_date < nav_dates[0]:
        dd = first_inj_date
        while dd < nav_dates[0]:
            series.append(PerfPoint(d=dd, ret_pct=0.0, pnl=0.0,
                                    nav=0.0, net_contributed=0.0))
            dd += timedelta(days=1)

    net_contributed = 0.0
    for r in nav_rows:
        nav = nav_of(r)
        net_contributed += cf_ccy.get(r.d, 0.0)
        pnl = nav - net_contributed
        ret_pct = (pnl / total_contributed * 100.0) if total_contributed > 0 else 0.0
        series.append(PerfPoint(
            d=r.d,
            ret_pct=round(ret_pct, 4),
            pnl=round(pnl, 2),
            nav=round(nav, 2),
            net_contributed=round(net_contributed, 2),
        ))

    pending_ccy = (pending_cny if currency == "cny"
                   else pending_cny / nav_rows[-1].usdcnh)
    last = series[-1]
    summary = PerfSummary(
        first_injection_date=first_inj_date,
        first_effective_date=first_eff_date,
        net_contributed=round(net_contributed, 2),
        pending_contributed=round(pending_ccy, 2),
        pnl=last.pnl,
        cumulative_return_pct=round(last.ret_pct, 4),
        as_of=nav_rows[-1].d,
    )
    return PerformanceResult(currency=currency, series=series, summary=summary)
