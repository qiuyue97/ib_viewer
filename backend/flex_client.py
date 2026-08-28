"""IB Flex Web Service 客户端 —— 取逐日 NAV（Equity Summary in Base）。

只用 stdlib（urllib + ElementTree），不引第三方依赖，符合本项目风格。
"""
import os
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime

_SEND_URL = ("https://gdcdyn.interactivebrokers.com/Universal/servlet/"
             "FlexStatementService.SendRequest")


class FlexError(RuntimeError):
    pass


def _http_get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 (trusted host)
        return resp.read().decode("utf-8")


def _parse_send_response(xml_text: str) -> tuple[str, str]:
    root = ET.fromstring(xml_text)
    status = (root.findtext("Status") or "").strip()
    if status != "Success":
        code = root.findtext("ErrorCode") or "?"
        msg = root.findtext("ErrorMessage") or xml_text[:200]
        raise FlexError(f"Flex SendRequest failed [{code}]: {msg}")
    ref = (root.findtext("ReferenceCode") or "").strip()
    url = (root.findtext("Url") or "").strip()
    if not ref or not url:
        raise FlexError(f"Flex SendRequest missing ReferenceCode/Url: {xml_text[:200]}")
    return ref, url


def _ymd(raw: str) -> date:
    return datetime.strptime(raw, "%Y%m%d").date()


def _parse_statement_xml(xml_text: str) -> list[tuple[date, float, float]]:
    """返回 `[(reportDate, nav_usd, usdcnh), ...]` 升序。

    - 按 `reportDate` 去重（`Breakout by Day` 会让每个日期出现多次，值相同）
    - 跳过 `total <= 0`（开户到首次入金之间的空账户日）
    - `usdcnh` 取自 Flex 自带的 CNH→USD 汇率：`usdcnh = 1 / rate`，与 NAV 同日期
    - 错误信封 / 未就绪 → `FlexError`
    """
    root = ET.fromstring(xml_text)
    if root.tag == "FlexStatementResponse":
        code = root.findtext("ErrorCode") or "?"
        msg = root.findtext("ErrorMessage") or "statement not ready"
        raise FlexError(f"Flex statement not ready [{code}]: {msg}")

    nav_by_date: dict[date, float] = {}
    for el in root.iter("EquitySummaryByReportDateInBase"):
        raw, total = el.get("reportDate", ""), el.get("total")
        if not raw or total is None:
            continue
        try:
            v = float(total)
        except ValueError:
            continue
        if v > 0:
            nav_by_date[_ymd(raw)] = v

    rate_by_date: dict[date, float] = {}
    for el in root.iter("ConversionRate"):
        if el.get("fromCurrency") != "CNH" or el.get("toCurrency") != "USD":
            continue
        raw, rate = el.get("reportDate", ""), el.get("rate")
        if not raw or not rate:
            continue
        try:
            f = float(rate)
        except ValueError:
            continue
        if f > 0:
            rate_by_date[_ymd(raw)] = 1.0 / f

    if nav_by_date and not rate_by_date:
        raise FlexError(
            "Flex 返回了 NAV 但没有 CNH 汇率——请在 Flex Query 里把 "
            "'Include Currency Rates?' 设为 Yes 后重新生成"
        )

    return [
        (d, nav, rate_by_date[d])
        for d, nav in sorted(nav_by_date.items())
        if d in rate_by_date
    ]


def _send_request(token: str, query_id: str,
                  attempts: int = 3, wait: float = 15.0) -> tuple[str, str]:
    """SendRequest。仅对 1001（生成中）少量退避重试——重试太频繁会触发 1025
    "Too many failed attempts" 临时封禁，那时只能等 ~15 分钟。"""
    last: FlexError | None = None
    for _ in range(attempts):
        try:
            return _parse_send_response(
                _http_get(f"{_SEND_URL}?t={token}&q={query_id}&v=3"))
        except FlexError as e:
            last = e
            if "1001" not in str(e):       # 其它错误直接抛（1025 封禁 / token 过期 / query 错）
                raise
            time.sleep(wait)
    raise last or FlexError("Flex SendRequest 一直未成功")


def fetch_nav_history(token: str | None = None, query_id: str | None = None,
                      poll_attempts: int = 6, poll_wait: float = 5.0
                      ) -> list[tuple[date, float, float]]:
    token = token or os.environ["FLEX_TOKEN"]
    query_id = query_id or os.environ["FLEX_QUERY_ID"]

    ref, url = _send_request(token, query_id)

    last_err: FlexError | None = None
    for _ in range(poll_attempts):
        try:
            return _parse_statement_xml(_http_get(f"{url}?t={token}&q={ref}&v=3"))
        except FlexError as e:
            last_err = e
            time.sleep(poll_wait)
    raise last_err or FlexError("Flex statement never became ready")
