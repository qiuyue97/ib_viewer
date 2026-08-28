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


def _parse_statement_xml(xml_text: str) -> list[tuple[date, float]]:
    root = ET.fromstring(xml_text)
    if root.tag == "FlexStatementResponse":
        code = root.findtext("ErrorCode") or "?"
        msg = root.findtext("ErrorMessage") or "statement not ready"
        raise FlexError(f"Flex statement not ready [{code}]: {msg}")

    out: list[tuple[date, float]] = []
    for el in root.iter("EquitySummaryByReportDateInBase"):
        raw = el.get("reportDate", "")
        total = el.get("total")
        if not raw or total is None:
            continue
        out.append((datetime.strptime(raw, "%Y%m%d").date(), float(total)))
    out.sort()
    return out


def fetch_nav_history(token: str | None = None, query_id: str | None = None,
                      poll_attempts: int = 6, poll_wait: float = 5.0
                      ) -> list[tuple[date, float]]:
    token = token or os.environ["FLEX_TOKEN"]
    query_id = query_id or os.environ["FLEX_QUERY_ID"]

    ref, url = _parse_send_response(
        _http_get(f"{_SEND_URL}?t={token}&q={query_id}&v=3"))

    last_err: FlexError | None = None
    for _ in range(poll_attempts):
        try:
            return _parse_statement_xml(_http_get(f"{url}?t={token}&q={ref}&v=3"))
        except FlexError as e:
            last_err = e
            time.sleep(poll_wait)
    raise last_err or FlexError("Flex statement never became ready")
