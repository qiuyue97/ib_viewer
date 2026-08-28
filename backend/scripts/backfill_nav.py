"""一次性回填 nav_history —— 全部来自 IB Flex（NAV + CNH 汇率），不连 IB Gateway。

在 backend 目录运行：
    cd backend && python -m scripts.backfill_nav
"""
import logging

from database import init_db, upsert_nav
from flex_client import fetch_nav_history

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backfill_nav")


def main() -> None:
    init_db()
    rows = fetch_nav_history()
    if not rows:
        log.error("Flex 未返回任何 NAV 行 —— 检查 FLEX_QUERY_ID 段选（Net Asset Value in Base）")
        return

    for d, nav_usd, usdcnh in rows:
        upsert_nav(d, nav_usd, nav_usd * usdcnh, usdcnh, "flex")
    log.info("回填 %d 行：%s .. %s", len(rows), rows[0][0], rows[-1][0])


if __name__ == "__main__":
    main()
