"""一次性回填 nav_history —— 数据全部来自 IB Flex（NAV + CNH 汇率），不连 IB Gateway。

在 backend 目录运行：
    cd backend && python -m scripts.backfill_nav

若运行环境访问不了 gdcdyn.interactivebrokers.com（如部分境内服务器），
先在能访问的机器上拉到 Flex XML，再喂给脚本：
    python -m scripts.backfill_nav /path/to/flex.xml
"""
import logging
import pathlib
import sys

from database import init_db, upsert_nav
from flex_client import fetch_nav_history, _parse_statement_xml

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backfill_nav")


def main(xml_path: str | None = None) -> None:
    init_db()
    if xml_path:
        log.info("从文件解析：%s", xml_path)
        rows = _parse_statement_xml(pathlib.Path(xml_path).read_text(encoding="utf-8"))
    else:
        rows = fetch_nav_history()

    if not rows:
        log.error("没有 NAV 行 —— 检查 FLEX_QUERY_ID 段选（Net Asset Value in Base）")
        return

    for d, nav_usd, usdcnh in rows:
        upsert_nav(d, nav_usd, nav_usd * usdcnh, usdcnh, "flex")
    log.info("回填 %d 行：%s .. %s", len(rows), rows[0][0], rows[-1][0])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
