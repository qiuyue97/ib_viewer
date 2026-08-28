"""NYSE 交易日判断（无第三方依赖）。

只用于快照路径决定"上一交易日"是哪天。Flex 回填不依赖它——Flex 的
EquitySummaryByReportDateInBase 天然只给真实交易日。

节假日表按年硬编码，每年年底往 _HOLIDAYS 里补下一年即可（NYSE 提前数年公布，
且规则固定）。超出 MAX_YEAR 时 is_trading_day 只按周末判断并打 warning。
"""
import logging
from datetime import date

logger = logging.getLogger(__name__)

MAX_YEAR = 2030

# NYSE 全休市日（含逢周末顺延的观察日）。半日市（感恩节次日等）仍算交易日。
_HOLIDAYS: frozenset[date] = frozenset({
    # 2026
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
    date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
    date(2026, 11, 26), date(2026, 12, 25),
    # 2027
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
    date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
    date(2027, 11, 25), date(2027, 12, 24),
    # 2028  (元旦逢周六，NYSE 不顺延)
    date(2028, 1, 17), date(2028, 2, 21), date(2028, 4, 14), date(2028, 5, 29),
    date(2028, 6, 19), date(2028, 7, 4), date(2028, 9, 4), date(2028, 11, 23),
    date(2028, 12, 25),
    # 2029
    date(2029, 1, 1), date(2029, 1, 15), date(2029, 2, 19), date(2029, 3, 30),
    date(2029, 5, 28), date(2029, 6, 19), date(2029, 7, 4), date(2029, 9, 3),
    date(2029, 11, 22), date(2029, 12, 25),
    # 2030
    date(2030, 1, 1), date(2030, 1, 21), date(2030, 2, 18), date(2030, 4, 19),
    date(2030, 5, 27), date(2030, 6, 19), date(2030, 7, 4), date(2030, 9, 2),
    date(2030, 11, 28), date(2030, 12, 25),
})


def is_trading_day(d: date) -> bool:
    """周一至周五且非 NYSE 全休市日。"""
    if d.weekday() >= 5:            # 5=Sat 6=Sun
        return False
    if d.year > MAX_YEAR:
        logger.warning(
            "us_market_calendar: %s 超出硬编码节假日表(至 %d)，仅按周末判断，请补表",
            d, MAX_YEAR,
        )
    return d not in _HOLIDAYS
