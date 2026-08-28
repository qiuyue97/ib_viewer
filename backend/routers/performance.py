import time
from typing import Literal

from fastapi import APIRouter

from database import get_all_injections, get_nav_history
from models import PerformanceResult
from performance import NavRow, compute_performance

router = APIRouter()

_CACHE: dict[tuple, tuple[PerformanceResult, float]] = {}
_TTL = 60.0


@router.get("/performance", response_model=PerformanceResult)
def performance(currency: Literal["cny", "usd"] = "cny"):
    nav_rows = get_nav_history()
    injections = [(r.injected_on, r.amount_cny) for r in get_all_injections()]

    if not nav_rows:
        return PerformanceResult(currency=currency, series=[], summary=None)

    key = (currency, nav_rows[-1].d, len(injections))
    now = time.monotonic()
    cached = _CACHE.get(key)
    if cached and now - cached[1] < _TTL:
        return cached[0]

    rows = [NavRow(r.d, r.nav_usd, r.nav_cny, r.usdcnh) for r in nav_rows]
    result = compute_performance(rows, injections, currency)

    _CACHE[key] = (result, now)
    for k in [k for k, v in _CACHE.items() if now - v[1] > 300]:
        del _CACHE[k]
    return result
