"""一次性回填 nav_history：Flex 逐日 NAV(USD) + IB 历史 USDCNH → 折算入库。

在 backend 目录、IB Gateway 在线时运行：
    cd backend && python -m scripts.backfill_nav
"""
import asyncio
import logging
from datetime import date

from database import init_db, upsert_nav
from flex_client import fetch_nav_history

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backfill_nav")


def _nearest_rate(rates: dict[date, float], d: date) -> float:
    if d in rates:
        return rates[d]
    earlier = [k for k in rates if k <= d]
    if earlier:
        return rates[max(earlier)]
    return rates[min(rates)] if rates else 0.0


async def _usdcnh_by_date(start: date, end: date) -> dict[date, float]:
    # 惰性导入：ib_insync 只在真正回填时才需要，单测里本函数被 mock 掉
    from ib_insync import Forex

    from ib_client import _ensure_connected, _ib

    await _ensure_connected()
    span_days = max((end - start).days + 5, 30)
    bars = await _ib.reqHistoricalDataAsync(
        Forex("USDCNH"), endDateTime="", durationStr=f"{span_days} D",
        barSizeSetting="1 day", whatToShow="MIDPOINT", useRTH=False, keepUpToDate=False,
    )
    try:
        return {b.date: float(b.close) for b in bars}
    finally:
        _ib.disconnect()


async def main() -> None:
    init_db()
    nav = fetch_nav_history()
    if not nav:
        log.error("Flex 未返回任何 NAV 行 —— 检查 FLEX_QUERY_ID 的段选")
        return
    nav.sort()
    rates = await _usdcnh_by_date(nav[0][0], nav[-1][0])

    written = 0
    for d, nav_usd in nav:
        rate = _nearest_rate(rates, d)
        if rate <= 0:
            log.warning("无 USDCNH，跳过 %s", d)
            continue
        upsert_nav(d, nav_usd, nav_usd * rate, rate, "flex")
        written += 1
    log.info("回填 %d 行：%s .. %s", written, nav[0][0], nav[-1][0])


if __name__ == "__main__":
    asyncio.run(main())
