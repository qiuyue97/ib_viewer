"""Background snapshot cache.

One asyncio task refreshes the IB snapshot every REFRESH_INTERVAL seconds and
broadcasts the result to all connected WebSocket clients.  New clients receive
the latest cached payload immediately upon connection instead of waiting for
the next IB round-trip.
"""
import asyncio
import json
import logging
from typing import Optional

from fastapi import WebSocket

logger = logging.getLogger(__name__)

REFRESH_INTERVAL = 60        # seconds between IB data refreshes
SNAPSHOT_TIMEOUT = 90        # seconds before giving up on a single IB round-trip
RESET_AFTER_FAILURES = 3     # recreate IB object after this many consecutive timeouts

_payload: Optional[str] = None   # pre-serialised JSON string (None = not ready yet)
_clients: set[WebSocket] = set()
_consecutive_failures: int = 0


# ---------------------------------------------------------------------------
# Client registry (called by the WebSocket router)
# ---------------------------------------------------------------------------

def register(ws: WebSocket) -> None:
    _clients.add(ws)


def unregister(ws: WebSocket) -> None:
    _clients.discard(ws)


def get_cached() -> Optional[str]:
    """Return the latest serialised payload, or None if not yet ready."""
    return _payload


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _broadcast(msg: str) -> None:
    dead: set[WebSocket] = set()
    for ws in _clients:
        try:
            await ws.send_text(msg)
        except Exception:
            dead.add(ws)
    _clients.difference_update(dead)


NAV_CUTOFF_HOUR = 6   # 北京时间：美股收盘(约 04-05 点) + 缓冲，之后定格上一交易日


def _target_nav_date(now):
    """按 T-1 口径给出应写入的 nav_history 日期，或 None（未到 cutoff / 非交易日）。

    - 北京时间当天 < NAV_CUTOFF_HOUR：上一交易日尚未收盘定格，回退一天
    - 目标日不是 NYSE 交易日（周末或节假日）：往前找最近的交易日
    """
    from datetime import timedelta

    from us_market_calendar import is_trading_day

    target = now.date() - timedelta(days=1)
    if now.hour < NAV_CUTOFF_HOUR:
        target -= timedelta(days=1)
    for _ in range(10):            # 最多回退 10 天找交易日（覆盖长假）
        if is_trading_day(target):
            # 落后超过 5 天（长时间停机）就不再用当前快照值去补旧日期，交给 Flex 回填
            return target if (now.date() - target).days <= 5 else None
        target -= timedelta(days=1)
    return None


def _persist_nav(snap, now=None) -> None:
    """把"上一交易日"的净值定格进 nav_history（T-1 口径）。

    每次刷新都调用，但一个交易日只写一次：该日已存在行则跳过、不再改动，
    这样底部按天曲线不会被盘中实时值扰动。任何失败只 warning，不影响主流程。
    """
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from database import get_nav_history, upsert_nav

        now = now or datetime.now(ZoneInfo("Asia/Shanghai"))
        target = _target_nav_date(now)
        if target is None:
            return

        if any(r.d == target for r in get_nav_history()):
            return  # 已定格，不覆盖

        rate = snap.usdcnh_rate
        nav_cny = snap.total_value_cny
        if not rate or not nav_cny or nav_cny <= 0:
            return
        upsert_nav(target, nav_cny / rate, nav_cny, rate, "snapshot")
    except Exception as exc:
        logger.warning("nav_history upsert failed: %s", exc)


# ---------------------------------------------------------------------------
# Background refresh loop — start once via asyncio.create_task()
# ---------------------------------------------------------------------------

async def refresh_loop() -> None:
    global _payload, _consecutive_failures

    # Lazy imports to avoid circular deps at module load time
    from ib_client import get_snapshot, reset_ib_client
    from database import get_all_injections
    from calculator import compute_returns

    while True:
        try:
            # Await the snapshot directly on the event loop via ib_insync's
            # async API. wait_for can truly *cancel* a hung request — unlike a
            # to_thread worker, which would leak as an un-killable zombie thread
            # and starve every subsequent reconnect. The socket reader also stays
            # pumped continuously, so 1100/1102 callbacks fire promptly.
            snap = await asyncio.wait_for(
                get_snapshot(),
                timeout=SNAPSHOT_TIMEOUT,
            )
            rows = get_all_injections()
            injections = [(r.injected_on, r.amount_cny) for r in rows]
            ret = compute_returns(injections, snap.total_value_cny)

            data = {
                "snapshot": snap.model_dump(),
                "returns": ret.model_dump(),
            }
            _payload = json.dumps(data, default=str)
            _consecutive_failures = 0
            logger.info("Snapshot refreshed (usdcnh=%.4f)", snap.usdcnh_rate)
            _persist_nav(snap)
            await _broadcast(_payload)

        except asyncio.TimeoutError:
            _consecutive_failures += 1
            logger.error(
                "Snapshot timed out after %ds (failure %d/%d)",
                SNAPSHOT_TIMEOUT, _consecutive_failures, RESET_AFTER_FAILURES,
            )
            if _consecutive_failures >= RESET_AFTER_FAILURES:
                logger.warning("Recreating IB client after %d consecutive failures", _consecutive_failures)
                reset_ib_client()
                _consecutive_failures = 0
            else:
                try:
                    from ib_client import _ib
                    _ib.disconnect()
                except Exception:
                    pass

        except Exception as exc:
            _consecutive_failures += 1
            logger.error("Snapshot refresh failed: %s", exc)
            err = json.dumps({"error": str(exc)})
            await _broadcast(err)

        await asyncio.sleep(REFRESH_INTERVAL)
