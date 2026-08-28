# 入金展示与收益曲线 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 IB Viewer 页面加"入金记录只读展示 + 至今收益(¥) + 收益曲线（TWR 主 / 累计盈亏切换，CNY/USD 切换）"，历史每日 NAV 由 IB Flex 一次性回填、刷新循环每日续写。

**Architecture:** 新增 `nav_history` 表（同一个 SQLite）。回填脚本从 IB Flex 拉逐日 NAV（美元），配 IB 历史 USDCNH 折算存表；刷新循环每次快照后 upsert 当天行。纯函数 `compute_performance()` 读表 + 读 `capital_injections`，用"生效日"对齐入金、按每个现金流断开的链式 TWR 出曲线序列 + 汇总，经 `GET /api/performance` 给前端 Recharts 组件。现有 `Returns.tsx` / XIRR 计算不动。

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy 2 / Pydantic 2 / pytest 9；React 19 / TypeScript / Vite / Tailwind / Recharts 2；IB Flex Web Service（stdlib urllib + ElementTree）；ib_insync（仅回填脚本实际运行时用）。

**Spec:** `docs/superpowers/specs/2026-08-28-performance-tracking-design.md`

## Global Constraints

- 后端单元测试沿用 `backend/test_calculator.py` 约定：**裸导入**（`from performance import ...`），从 `backend/` 目录运行：`cd backend && python -m pytest <file> -v`。
- `performance.py` 与 `flex_client.py` **不得** import ib_insync 或 ib_client，**只用 stdlib + models**。纯函数、可离线测。
- Commit message **不加**任何 `Co-Authored-By: Claude` 或 AI 署名行（用户全局规则）。
- 币种字面量固定为 `"cny"` / `"usd"`（小写）。
- TWR 现金流按 **start-of-day**：`r[d] = nav[d] / (nav[d-1] + CF[d]) - 1`，等价 `index *= nav[d] / (nav[d-1] + CF[d])`。
- 入金"生效日" `effective_date = 首个 ≥ injected_on 的 nav_history 日期`；`injected_on` 晚于最后一个 nav 日期 → pending，不进曲线。
- 现金流一律用 `capital_injections` 里登记的**名义 CNY 金额**（换汇损耗因此自然落进生效日收益）。
- 不改 `AccountSnapshot` 模型；不改 `calculator.py` / `compute_returns`；`CapitalManager.tsx` 保持不挂载。
- 前端无测试框架 —— 前端任务的验收 = `cd frontend && npm run build` 通过（`tsc -b` 无类型错误）+ 人工目视。
- 本地环境已就绪：pytest 9.0.3 / sqlalchemy 2.0.34 / fastapi 0.115.6 / pydantic 2.13.4 / scipy+numpy / httpx / node v24 / npm 11。**ib_insync 未装**（只有 Task 6 实跑回填才需要，`pip install ib_insync`；其单测已 mock 掉）。

---

## File Structure

**后端（新增）**
- `backend/performance.py` — `NavRow` NamedTuple + `_resolve_cashflows()` + `compute_performance()`。纯计算。
- `backend/flex_client.py` — `fetch_nav_history()` + 两个纯解析函数 `_parse_send_response()` / `_parse_statement_xml()` + `FlexError`。
- `backend/routers/performance.py` — `GET /api/performance`，60s 进程内缓存。
- `backend/scripts/__init__.py` — 空。
- `backend/scripts/backfill_nav.py` — 一次性回填 orchestration（ib_insync 惰性导入）。
- `backend/test_performance.py` / `backend/test_flex_client.py` / `backend/test_database_nav.py` / `backend/test_perf_api.py` / `backend/test_backfill_nav.py` / `backend/test_persist_nav.py`

**后端（修改）**
- `backend/database.py` — `NavHistoryRow` 模型 + `upsert_nav()` + `get_nav_history()`。
- `backend/models.py` — `PerfPoint` / `PerfSummary` / `PerformanceResult`。
- `backend/cache.py` — `_persist_nav(snap)` helper + `refresh_loop` 内调用。
- `backend/main.py` — 挂载 performance router。
- `.env.example` — `FLEX_TOKEN` / `FLEX_QUERY_ID`。
- `README.md` — "收益曲线 / Flex 配置" 一节。

**前端（新增）**
- `frontend/src/components/PerformanceChart.tsx` — Recharts 曲线 + 币种/指标切换 + 指标条。
- `frontend/src/components/CapitalList.tsx` — 只读入金表。

**前端（修改）**
- `frontend/package.json` — `recharts` 依赖。
- `frontend/src/types.ts` — `PerfPoint` / `PerfSummary` / `PerformanceResponse`。
- `frontend/src/api.ts` — `getPerformance(currency)`。
- `frontend/src/App.tsx` — 渲染 `<PerformanceChart>` / `<CapitalList>`。
- `frontend/src/components/Returns.tsx` — 加一行"至今收益"。

---

## Task 1: `nav_history` 表 + DB helpers

**Files:**
- Modify: `backend/database.py`
- Test: `backend/test_database_nav.py`

**Interfaces:**
- Consumes: 既有 `database.py` 的 `Base` / `engine` / `Session` / `init_db()`。
- Produces:
  - `class NavHistoryRow(Base)` — 列 `d: date`(PK), `nav_usd: float`, `nav_cny: float`, `usdcnh: float`, `source: str`, `updated_at: datetime`
  - `upsert_nav(d: date, nav_usd: float, nav_cny: float, usdcnh: float, source: str) -> None` — 按 `d` upsert；已存在且 `row.source == "flex"` 而新 `source == "snapshot"` 时**跳过不覆盖**。
  - `get_nav_history() -> list[NavHistoryRow]` — 按 `d` 升序。

- [ ] **Step 1: 写失败测试** — `backend/test_database_nav.py`

```python
import importlib
from datetime import date

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    """database.py 在模块加载时读 DB_PATH 并建 engine，故 reload 即可换库。"""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    return database


def test_upsert_inserts_new_row(db):
    db.upsert_nav(date(2026, 4, 13), 14000.0, 99700.0, 7.121428, "flex")
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].d == date(2026, 4, 13)
    assert rows[0].nav_cny == 99700.0
    assert rows[0].source == "flex"


def test_upsert_updates_same_day(db):
    db.upsert_nav(date(2026, 4, 13), 1.0, 1.0, 7.0, "snapshot")
    db.upsert_nav(date(2026, 4, 13), 2.0, 2.0, 7.1, "snapshot")
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].nav_cny == 2.0
    assert rows[0].usdcnh == 7.1


def test_snapshot_does_not_overwrite_flex(db):
    db.upsert_nav(date(2026, 4, 13), 10.0, 70.0, 7.0, "flex")
    db.upsert_nav(date(2026, 4, 13), 999.0, 999.0, 9.9, "snapshot")
    row = db.get_nav_history()[0]
    assert row.nav_cny == 70.0
    assert row.source == "flex"


def test_flex_may_overwrite_snapshot(db):
    db.upsert_nav(date(2026, 4, 13), 1.0, 1.0, 7.0, "snapshot")
    db.upsert_nav(date(2026, 4, 13), 10.0, 70.0, 7.0, "flex")
    row = db.get_nav_history()[0]
    assert row.nav_cny == 70.0
    assert row.source == "flex"


def test_get_nav_history_sorted(db):
    for m_d in [(4, 15), (4, 13), (4, 14)]:
        db.upsert_nav(date(2026, *m_d), 1.0, 1.0, 7.0, "flex")
    assert [r.d for r in db.get_nav_history()] == [
        date(2026, 4, 13), date(2026, 4, 14), date(2026, 4, 15),
    ]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_database_nav.py -v`
Expected: FAIL — `AttributeError: module 'database' has no attribute 'upsert_nav'`

- [ ] **Step 3: 实现** — 编辑 `backend/database.py`

顶部 import 行改为（加 `DateTime`, `datetime`）：

```python
import os
from datetime import date, datetime

from sqlalchemy import Column, Date, DateTime, Float, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Session
```

在 `CapitalInjectionRow` 之后、`init_db` 之前加：

```python
class NavHistoryRow(Base):
    __tablename__ = "nav_history"
    d = Column(Date, primary_key=True)
    nav_usd = Column(Float, nullable=False)
    nav_cny = Column(Float, nullable=False)
    usdcnh = Column(Float, nullable=False)
    source = Column(String, nullable=False)      # 'flex' | 'snapshot'
    updated_at = Column(DateTime, default=datetime.utcnow)
```

在文件末尾加：

```python
def upsert_nav(d: date, nav_usd: float, nav_cny: float, usdcnh: float, source: str) -> None:
    with Session(engine) as s:
        row = s.get(NavHistoryRow, d)
        if row is None:
            s.add(NavHistoryRow(
                d=d, nav_usd=nav_usd, nav_cny=nav_cny, usdcnh=usdcnh,
                source=source, updated_at=datetime.utcnow(),
            ))
        else:
            if row.source == "flex" and source == "snapshot":
                return  # 实时快照不覆盖权威的 flex 行
            row.nav_usd = nav_usd
            row.nav_cny = nav_cny
            row.usdcnh = usdcnh
            row.source = source
            row.updated_at = datetime.utcnow()
        s.commit()


def get_nav_history() -> list[NavHistoryRow]:
    with Session(engine) as s:
        return s.query(NavHistoryRow).order_by(NavHistoryRow.d).all()
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_database_nav.py -v`
Expected: PASS ×5

- [ ] **Step 5: 提交**

```bash
git add backend/database.py backend/test_database_nav.py
git commit -m "feat(db): add nav_history table with upsert_nav / get_nav_history"
```

---

## Task 2: 入金 → 生效日映射 `_resolve_cashflows`

**Files:**
- Create: `backend/performance.py`
- Test: `backend/test_performance.py`

**Interfaces:**
- Produces:
  - `class NavRow(NamedTuple)` — `d: date`, `nav_usd: float`, `nav_cny: float`, `usdcnh: float`
  - `_resolve_cashflows(injections: list[tuple[date, float]], nav_dates: list[date]) -> tuple[dict[date, float], float]`
    返回 `(cf_by_effective_date_cny, pending_total_cny)`。`nav_dates` 须升序去重。

- [ ] **Step 1: 写失败测试** — 新建 `backend/test_performance.py`

```python
from datetime import date

from performance import _resolve_cashflows

NAV = [date(2026, 4, 13), date(2026, 4, 14), date(2026, 4, 30), date(2026, 5, 4)]


def test_exact_date_match():
    cf, pending = _resolve_cashflows([(date(2026, 4, 30), 200000.0)], NAV)
    assert cf == {date(2026, 4, 30): 200000.0}
    assert pending == 0.0


def test_shift_forward_to_next_nav_date():
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], NAV)
    assert cf == {date(2026, 4, 13): 100000.0}
    assert pending == 0.0


def test_injection_after_last_nav_is_pending():
    cf, pending = _resolve_cashflows([(date(2026, 6, 1), 50000.0)], NAV)
    assert cf == {}
    assert pending == 50000.0


def test_two_injections_same_effective_date():
    cf, _ = _resolve_cashflows(
        [(date(2026, 4, 11), 100000.0), (date(2026, 4, 12), 20000.0)], NAV
    )
    assert cf == {date(2026, 4, 13): 120000.0}


def test_withdrawal_negative_amount():
    cf, pending = _resolve_cashflows([(date(2026, 4, 14), -30000.0)], NAV)
    assert cf == {date(2026, 4, 14): -30000.0}
    assert pending == 0.0


def test_empty_nav_dates_all_pending():
    cf, pending = _resolve_cashflows([(date(2026, 4, 10), 100000.0)], [])
    assert cf == {}
    assert pending == 100000.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_performance.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'performance'`

- [ ] **Step 3: 实现** — 新建 `backend/performance.py`

```python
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
```

> 注：`compute_performance` 在 Task 3 追加到同文件；本步 import 的 `models` 符号在 Task 3 Step 3 才建，但本步只跑 `_resolve_cashflows` 的测试 —— import 失败的话，把 `from models import ...` 那行**先删掉**，Task 3 再加回。（推荐：Task 2、3 连做，则此注可忽略。）

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_performance.py -v`
Expected: PASS ×6

- [ ] **Step 5: 提交**

```bash
git add backend/performance.py backend/test_performance.py
git commit -m "feat(perf): map injections to effective nav date (_resolve_cashflows)"
```

---

## Task 3: `compute_performance` + Perf models

**Files:**
- Modify: `backend/models.py`
- Modify: `backend/performance.py`
- Test: `backend/test_performance.py` (追加)

**Interfaces:**
- Consumes: `NavRow`, `_resolve_cashflows` (Task 2)。
- Produces:
  - `models.PerfPoint(BaseModel)` — `d: date`, `twr_index: float`, `pnl: float`, `nav: float`, `net_contributed: float`
  - `models.PerfSummary(BaseModel)` — `first_injection_date: date | None`, `first_effective_date: date | None`, `net_contributed: float`, `pending_contributed: float`, `pnl: float`, `cumulative_twr_pct: float`, `as_of: date`
  - `models.PerformanceResult(BaseModel)` — `currency: str`, `series: list[PerfPoint]`, `summary: PerfSummary | None`
  - `performance.compute_performance(nav_rows: list[NavRow], injections: list[tuple[date, float]], currency: Literal["cny","usd"] = "cny") -> PerformanceResult`

- [ ] **Step 1: 追加失败测试** — 追加到 `backend/test_performance.py` 末尾

```python
from performance import compute_performance, NavRow


def _nr(y, m, d, nav_usd, nav_cny, rate):
    return NavRow(date(y, m, d), nav_usd, nav_cny, rate)


def test_empty_nav_returns_empty():
    r = compute_performance([], [(date(2026, 4, 10), 100000.0)], "cny")
    assert r.series == []
    assert r.summary is None


def test_flat_nav_index_stays_100():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 14, 14000, 100000, 7.142857)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 100.0
    assert r.series[-1].pnl == 0.0


def test_ten_percent_gain():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14),
            _nr(2026, 4, 20, 15400, 110000, 7.14)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 110.0
    assert r.series[-1].pnl == 10000.0
    assert r.summary.cumulative_twr_pct == 10.0


def test_fx_loss_shows_on_first_day():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "cny")
    assert r.series[-1].twr_index == 99.7
    assert r.series[-1].pnl == -300.0


def test_transfer_gap_flat_then_drop():
    rows = [_nr(2026, 4, 13, 14000, 99700, 7.121428)]
    r = compute_performance(rows, [(date(2026, 4, 10), 100000.0)], "cny")
    assert [p.d for p in r.series[:3]] == [
        date(2026, 4, 10), date(2026, 4, 11), date(2026, 4, 12),
    ]
    assert all(p.twr_index == 100.0 and p.net_contributed == 0.0 for p in r.series[:3])
    assert r.series[-1].d == date(2026, 4, 13)
    assert r.series[-1].twr_index == 99.7
    assert r.summary.first_injection_date == date(2026, 4, 10)
    assert r.summary.first_effective_date == date(2026, 4, 13)


def test_multi_injection_chain_unaffected_by_second_deposit():
    rows = [
        _nr(2026, 4, 13, 14000, 100000, 7.14),
        _nr(2026, 4, 20, 14700, 105000, 7.14),   # +5%
        _nr(2026, 4, 30, 44700, 305000, 7.14),   # 2nd deposit 200k lands -> r=0
        _nr(2026, 5, 5, 43359, 295850, 7.14),    # -3%
    ]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 30), 200000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].twr_index == round(100 * 1.05 * 0.97, 4)
    assert r.series[-1].net_contributed == 300000.0


def test_pending_injection_not_in_series():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14)]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 5, 1), 50000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].net_contributed == 100000.0
    assert r.summary.pending_contributed == 50000.0


def test_withdrawal_reduces_net_contributed():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.14),
            _nr(2026, 4, 20, 7000, 50000, 7.14)]
    inj = [(date(2026, 4, 13), 100000.0), (date(2026, 4, 20), -50000.0)]
    r = compute_performance(rows, inj, "cny")
    assert r.series[-1].net_contributed == 50000.0
    assert r.series[-1].twr_index == 100.0


def test_usd_currency_path():
    rows = [_nr(2026, 4, 13, 14000, 100000, 7.142857),
            _nr(2026, 4, 20, 15000, 108000, 7.2)]
    r = compute_performance(rows, [(date(2026, 4, 13), 100000.0)], "usd")
    assert r.series[0].twr_index == 100.0
    assert r.series[-1].twr_index == round(100 * 15000 / 14000, 4)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_performance.py -v`
Expected: FAIL — `ImportError: cannot import name 'compute_performance'` (及 models 相关)

- [ ] **Step 3a: 加 Perf models** — 编辑 `backend/models.py`，文件末尾追加

```python
class PerfPoint(BaseModel):
    d: date
    twr_index: float
    pnl: float
    nav: float
    net_contributed: float


class PerfSummary(BaseModel):
    first_injection_date: date | None
    first_effective_date: date | None
    net_contributed: float
    pending_contributed: float
    pnl: float
    cumulative_twr_pct: float
    as_of: date


class PerformanceResult(BaseModel):
    currency: str
    series: list[PerfPoint]
    summary: PerfSummary | None
```

（`from datetime import date` 已在 `models.py` 顶部，无需改 import。）

- [ ] **Step 3b: 实现 `compute_performance`** — 追加到 `backend/performance.py` 末尾

```python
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
```

- [ ] **Step 4: 跑全部 performance 测试确认通过**

Run: `cd backend && python -m pytest test_performance.py -v`
Expected: PASS ×15（6 from Task 2 + 9 here）

- [ ] **Step 5: 提交**

```bash
git add backend/models.py backend/performance.py backend/test_performance.py
git commit -m "feat(perf): compute_performance — chained TWR + pnl + summary"
```

---

## Task 4: `GET /api/performance` 端点

**Files:**
- Create: `backend/routers/performance.py`
- Modify: `backend/main.py`
- Test: `backend/test_perf_api.py`

**Interfaces:**
- Consumes: `database.get_nav_history` / `database.get_all_injections` (Task 1 + 既有)，`performance.compute_performance` / `performance.NavRow` (Task 3)，`models.PerformanceResult`。
- Produces: `routers.performance.router` (APIRouter)，函数 `performance(currency: Literal["cny","usd"] = "cny") -> PerformanceResult`。

- [ ] **Step 1: 写失败测试** — 新建 `backend/test_perf_api.py`

```python
import importlib
from datetime import date

import pytest


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    database.add_injection(100000.0, date(2026, 4, 13), "d1")
    database.upsert_nav(date(2026, 4, 13), 14000.0, 100000.0, 7.142857, "flex")
    database.upsert_nav(date(2026, 4, 20), 15400.0, 110000.0, 7.142857, "flex")
    import routers.performance as perf
    importlib.reload(perf)            # 让 perf 重新绑定到新 engine 的 DB 函数
    return perf


def test_performance_cny(seeded):
    r = seeded.performance("cny")
    assert r.currency == "cny"
    assert r.series[-1].twr_index == 110.0
    assert r.summary.net_contributed == 100000.0


def test_performance_usd(seeded):
    r = seeded.performance("usd")
    assert r.currency == "usd"
    assert r.series[0].twr_index == 100.0


def test_performance_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "e.db"))
    import database
    importlib.reload(database)
    database.init_db()
    import routers.performance as perf
    importlib.reload(perf)
    r = perf.performance("cny")
    assert r.series == []
    assert r.summary is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_perf_api.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'routers.performance'`

- [ ] **Step 3a: 实现 router** — 新建 `backend/routers/performance.py`

```python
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
```

- [ ] **Step 3b: 挂载** — 编辑 `backend/main.py`

第 23 行 `from routers import account, capital, ws` → `from routers import account, capital, ws, performance`
第 46 行 `app.include_router(ws.router)` 之后加一行：
```python
app.include_router(performance.router, prefix="/api")
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_perf_api.py -v`
Expected: PASS ×3

- [ ] **Step 5: 冒烟：确认 app 能加载**

Run: `cd backend && python -c "import main; print([r.path for r in main.app.routes if 'perf' in r.path])"`
Expected: 打印 `['/api/performance']`

- [ ] **Step 6: 提交**

```bash
git add backend/routers/performance.py backend/main.py backend/test_perf_api.py
git commit -m "feat(api): GET /api/performance with 60s in-process cache"
```

---

## Task 5: IB Flex 客户端 + `.env.example` + README

**Files:**
- Create: `backend/flex_client.py`
- Modify: `.env.example`
- Modify: `README.md`
- Test: `backend/test_flex_client.py`

**Interfaces:**
- Produces:
  - `flex_client.FlexError(RuntimeError)`
  - `flex_client._parse_send_response(xml_text: str) -> tuple[str, str]` — 返回 `(reference_code, statement_url)`，非 Success 抛 `FlexError`。
  - `flex_client._parse_statement_xml(xml_text: str) -> list[tuple[date, float]]` — 从 `EquitySummaryByReportDateInBase` 提 `(reportDate, total)`，升序；错误信封抛 `FlexError`。
  - `flex_client.fetch_nav_history(token=None, query_id=None, poll_attempts=6, poll_wait=5.0) -> list[tuple[date, float]]` — 缺参时读 `FLEX_TOKEN` / `FLEX_QUERY_ID` 环境变量。

- [ ] **Step 1: 写失败测试** — 新建 `backend/test_flex_client.py`

```python
from datetime import date

import pytest

from flex_client import FlexError, _parse_send_response, _parse_statement_xml

SEND_OK = """<FlexStatementResponse timestamp='x'>
<Status>Success</Status><ReferenceCode>1234567890</ReferenceCode>
<Url>https://gdcdyn.interactivebrokers.com/Universal/servlet/FlexStatementService.GetStatement</Url>
</FlexStatementResponse>"""

SEND_FAIL = """<FlexStatementResponse>
<Status>Fail</Status><ErrorCode>1012</ErrorCode>
<ErrorMessage>Token has expired.</ErrorMessage></FlexStatementResponse>"""

STATEMENT = """<FlexQueryResponse queryName='NAV' type='AF'>
<FlexStatements count='1'>
<FlexStatement accountId='U1' fromDate='20260413' toDate='20260420'>
<EquitySummaryInBase>
<EquitySummaryByReportDateInBase reportDate='20260413' cash='14000' stock='0' total='14000' />
<EquitySummaryByReportDateInBase reportDate='20260420' cash='0' stock='15400' total='15400' />
</EquitySummaryInBase>
</FlexStatement></FlexStatements></FlexQueryResponse>"""

STATEMENT_NOT_READY = """<FlexStatementResponse>
<Status>Warn</Status><ErrorCode>1019</ErrorCode>
<ErrorMessage>Statement generation in progress. Try again shortly.</ErrorMessage>
</FlexStatementResponse>"""


def test_parse_send_ok():
    ref, url = _parse_send_response(SEND_OK)
    assert ref == "1234567890"
    assert url.endswith("GetStatement")


def test_parse_send_fail_raises():
    with pytest.raises(FlexError, match="1012"):
        _parse_send_response(SEND_FAIL)


def test_parse_statement_rows():
    assert _parse_statement_xml(STATEMENT) == [
        (date(2026, 4, 13), 14000.0),
        (date(2026, 4, 20), 15400.0),
    ]


def test_parse_statement_not_ready_raises():
    with pytest.raises(FlexError, match="progress"):
        _parse_statement_xml(STATEMENT_NOT_READY)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_flex_client.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'flex_client'`

- [ ] **Step 3: 实现** — 新建 `backend/flex_client.py`

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_flex_client.py -v`
Expected: PASS ×4

- [ ] **Step 5: 更新 `.env.example`** — 末尾追加

```
FLEX_TOKEN=your_flex_web_service_token
FLEX_QUERY_ID=your_activity_flex_query_id
```

- [ ] **Step 6: 更新 `README.md`** — 在 "## 数据说明" 之后插入一节

```markdown
## 收益曲线 / Flex 配置

收益曲线的历史每日 NAV 来自 IB Flex Web Service，需一次性配置：

1. IB Client Portal → Performance & Reports → Flex Queries → 新建 **Activity Flex Query**
2. 勾选 **Equity Summary in Base** 段（逐日 NAV，`total` 列为本币美元净值）
3. Period 选 **Custom Date Range**，覆盖开户至今（单次上限 365 天）
4. Sections 里生成 **Flex Web Service token**
5. 把 token 和 Query ID 填进 `.env`：
   ```
   FLEX_TOKEN=xxxx
   FLEX_QUERY_ID=1234567
   ```
6. 部署后一次性回填（需 IB Gateway 在线）：
   ```
   docker compose exec ib-viewer python -m scripts.backfill_nav
   ```

之后刷新循环每天自动追加当天 NAV，无需再跑脚本。
```

- [ ] **Step 7: 提交**

```bash
git add backend/flex_client.py backend/test_flex_client.py .env.example README.md
git commit -m "feat(flex): Flex Web Service client for daily NAV (stdlib only)"
```

---

## Task 6: 一次性回填脚本

**Files:**
- Create: `backend/scripts/__init__.py`
- Create: `backend/scripts/backfill_nav.py`
- Test: `backend/test_backfill_nav.py`

**Interfaces:**
- Consumes: `flex_client.fetch_nav_history` (Task 5)，`database.init_db` / `database.upsert_nav` (Task 1)。
- Produces:
  - `scripts.backfill_nav._nearest_rate(rates: dict[date, float], d: date) -> float`
  - `scripts.backfill_nav._usdcnh_by_date(start: date, end: date) -> dict[date, float]` — **惰性** import ib_insync / ib_client。
  - `scripts.backfill_nav.main() -> None`（async）

- [ ] **Step 1: 写失败测试** — 新建 `backend/test_backfill_nav.py`

```python
import asyncio
import importlib
from datetime import date

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    return database


def test_nearest_rate_exact_and_fallback():
    import scripts.backfill_nav as bf
    importlib.reload(bf)
    rates = {date(2026, 4, 13): 7.10, date(2026, 4, 15): 7.20}
    assert bf._nearest_rate(rates, date(2026, 4, 13)) == 7.10
    assert bf._nearest_rate(rates, date(2026, 4, 14)) == 7.10   # 最近的更早交易日
    assert bf._nearest_rate(rates, date(2026, 4, 10)) == 7.10   # 比最早还早 -> 用最早
    assert bf._nearest_rate({}, date(2026, 4, 13)) == 0.0


def test_backfill_writes_rows(db, monkeypatch):
    import scripts.backfill_nav as bf
    importlib.reload(bf)

    monkeypatch.setattr(
        bf, "fetch_nav_history",
        lambda: [(date(2026, 4, 13), 14000.0), (date(2026, 4, 20), 15400.0)],
    )

    async def fake_rates(start, end):
        return {date(2026, 4, 13): 7.14, date(2026, 4, 20): 7.14}

    monkeypatch.setattr(bf, "_usdcnh_by_date", fake_rates)

    asyncio.run(bf.main())

    rows = db.get_nav_history()
    assert [r.d for r in rows] == [date(2026, 4, 13), date(2026, 4, 20)]
    assert rows[0].nav_cny == pytest.approx(14000.0 * 7.14)
    assert rows[0].source == "flex"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_backfill_nav.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts'`

- [ ] **Step 3a: 建包** — 新建空文件 `backend/scripts/__init__.py`

- [ ] **Step 3b: 实现** — 新建 `backend/scripts/backfill_nav.py`

```python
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
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_backfill_nav.py -v`
Expected: PASS ×2

- [ ] **Step 5: 提交**

```bash
git add backend/scripts/__init__.py backend/scripts/backfill_nav.py backend/test_backfill_nav.py
git commit -m "feat(backfill): one-time nav_history backfill from Flex + IB USDCNH"
```

---

## Task 7: 刷新循环每日写 NAV

**Files:**
- Modify: `backend/cache.py`
- Test: `backend/test_persist_nav.py`

**Interfaces:**
- Consumes: `database.upsert_nav` (Task 1)。
- Produces: `cache._persist_nav(snap) -> None` — 从快照对象（需有 `.total_value_cny` / `.usdcnh_rate`）upsert 当天（Asia/Shanghai）NAV 行，`source="snapshot"`，**任何异常只 warning 不抛**。

- [ ] **Step 1: 写失败测试** — 新建 `backend/test_persist_nav.py`

```python
import importlib
from types import SimpleNamespace

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    import database
    importlib.reload(database)
    database.init_db()
    return database


def test_persist_nav_writes_today_row(db):
    import cache
    snap = SimpleNamespace(total_value_cny=300000.0, usdcnh_rate=7.5)
    cache._persist_nav(snap)
    rows = db.get_nav_history()
    assert len(rows) == 1
    assert rows[0].nav_cny == 300000.0
    assert rows[0].nav_usd == pytest.approx(40000.0)
    assert rows[0].source == "snapshot"


def test_persist_nav_swallows_errors(db):
    import cache
    cache._persist_nav(None)   # 内部 AttributeError —— 必须不抛
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && python -m pytest test_persist_nav.py -v`
Expected: FAIL — `AttributeError: module 'cache' has no attribute '_persist_nav'`

- [ ] **Step 3: 实现** — 编辑 `backend/cache.py`

在 `_broadcast` 之后、`refresh_loop` 之前加：

```python
def _persist_nav(snap) -> None:
    """从快照 upsert 当天 NAV 行。任何失败只 warning，绝不影响主流程。"""
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from database import upsert_nav

        rate = snap.usdcnh_rate
        nav_cny = snap.total_value_cny
        nav_usd = nav_cny / rate if rate else 0.0
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        upsert_nav(today, nav_usd, nav_cny, rate, "snapshot")
    except Exception as exc:
        logger.warning("nav_history upsert failed: %s", exc)
```

在 `refresh_loop` 里，`logger.info("Snapshot refreshed ...")` 那行之后、`await _broadcast(_payload)` 之前加一行：

```python
            _persist_nav(snap)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && python -m pytest test_persist_nav.py -v`
Expected: PASS ×2

- [ ] **Step 5: 后端全量回归**

Run: `cd backend && python -m pytest -v`
Expected: 全 PASS（新增 6 个测试文件 + 既有 `test_calculator.py`）

- [ ] **Step 6: 提交**

```bash
git add backend/cache.py backend/test_persist_nav.py
git commit -m "feat(cache): persist daily NAV snapshot into nav_history"
```

---

## Task 8: 前端 —— 类型 / api / recharts / 曲线组件

**Files:**
- Modify: `frontend/package.json`
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/api.ts`
- Create: `frontend/src/components/PerformanceChart.tsx`

**Interfaces:**
- Produces:
  - `types.PerfPoint` / `types.PerfSummary` / `types.PerformanceResponse`
  - `api.getPerformance(currency: 'cny' | 'usd'): Promise<PerformanceResponse>`
  - `components/PerformanceChart.tsx` 默认导出 `PerformanceChart`，props `{ refreshKey?: unknown }`

- [ ] **Step 1: 装 recharts**

Run: `cd frontend && npm install recharts@^2.15.0`
Expected: `package.json` 的 `dependencies` 出现 `"recharts"`；`npm ls recharts` 显示 2.15.x。

- [ ] **Step 2: 加类型** — `frontend/src/types.ts` 末尾追加

```ts
export interface PerfPoint {
  d: string
  twr_index: number
  pnl: number
  nav: number
  net_contributed: number
}

export interface PerfSummary {
  first_injection_date: string | null
  first_effective_date: string | null
  net_contributed: number
  pending_contributed: number
  pnl: number
  cumulative_twr_pct: number
  as_of: string
}

export interface PerformanceResponse {
  currency: 'cny' | 'usd'
  series: PerfPoint[]
  summary: PerfSummary | null
}
```

- [ ] **Step 3: 加 api** — `frontend/src/api.ts`

第 1 行改为：
```ts
import type { CapitalInjection, PerformanceResponse } from './types'
```
文件末尾追加：
```ts
export async function getPerformance(currency: 'cny' | 'usd'): Promise<PerformanceResponse> {
  const r = await fetch(`${BASE}/performance?currency=${currency}`)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}
```

- [ ] **Step 4: 曲线组件** — 新建 `frontend/src/components/PerformanceChart.tsx`

```tsx
import { useEffect, useState } from 'react'
import {
  Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { getPerformance } from '../api'
import type { PerformanceResponse } from '../types'

type Ccy = 'cny' | 'usd'
type Metric = 'twr' | 'pnl'

const sym = (c: Ccy) => (c === 'cny' ? '¥' : '$')

function fmtMoney(n: number, c: Ccy) {
  return `${sym(c)} ${n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`
}

export function PerformanceChart({ refreshKey }: { refreshKey?: unknown }) {
  const [ccy, setCcy] = useState<Ccy>('cny')
  const [metric, setMetric] = useState<Metric>('twr')
  const [data, setData] = useState<PerformanceResponse | null>(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    getPerformance(ccy)
      .then((d) => { if (alive) { setData(d); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [ccy, refreshKey])

  const s = data?.summary
  const rows = data?.series ?? []

  return (
    <div className="bg-white rounded-2xl shadow p-5 space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="text-lg font-semibold text-gray-700">收益曲线</h2>
        <div className="flex gap-2 text-xs">
          <Seg value={ccy} onChange={setCcy} options={[['cny', 'CNY'], ['usd', 'USD']]} />
          <Seg value={metric} onChange={setMetric}
               options={[['twr', '归一化收益率'], ['pnl', '累计盈亏']]} />
        </div>
      </div>

      {s && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
          <Stat label="首次入金" value={s.first_injection_date ?? '—'} />
          <Stat label="净入金" value={fmtMoney(s.net_contributed, ccy)} />
          <Stat label="至今收益" value={fmtMoney(s.pnl, ccy)}
                color={s.pnl >= 0 ? 'text-green-600' : 'text-red-500'} />
          <Stat label="累计收益率"
                value={`${s.cumulative_twr_pct >= 0 ? '+' : ''}${s.cumulative_twr_pct.toFixed(2)}%`}
                color={s.cumulative_twr_pct >= 0 ? 'text-green-600' : 'text-red-500'} />
        </div>
      )}

      {s && s.pending_contributed > 0 && (
        <p className="text-xs text-amber-600">
          在途入金 {fmtMoney(s.pending_contributed, ccy)}（尚未到账 IB，未计入曲线）
        </p>
      )}

      {err && <p className="text-red-500 text-sm">{err}</p>}

      {rows.length === 0 ? (
        <p className="text-gray-400 text-sm">暂无历史数据（等待 Flex 回填 / 每日快照）</p>
      ) : (
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <XAxis dataKey="d" tick={{ fontSize: 11 }} minTickGap={40} />
            <YAxis tick={{ fontSize: 11 }} width={56} domain={['auto', 'auto']} />
            <Tooltip
              formatter={(v: number) => (metric === 'twr' ? v.toFixed(2) : fmtMoney(v, ccy))}
              labelFormatter={(l) => `日期 ${l}`}
            />
            {metric === 'twr'
              ? <ReferenceLine y={100} stroke="#cbd5e1" strokeDasharray="4 4" />
              : <ReferenceLine y={0} stroke="#cbd5e1" strokeDasharray="4 4" />}
            <Line type="monotone"
                  dataKey={metric === 'twr' ? 'twr_index' : 'pnl'}
                  stroke="#2563eb" strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}

function Seg<T extends string>({ value, onChange, options }: {
  value: T
  onChange: (v: T) => void
  options: [T, string][]
}) {
  return (
    <div className="inline-flex rounded-lg border overflow-hidden">
      {options.map(([v, label]) => (
        <button key={v} type="button" onClick={() => onChange(v)}
          className={value === v ? 'px-2.5 py-1 bg-blue-600 text-white'
                                 : 'px-2.5 py-1 bg-white text-gray-600'}>
          {label}
        </button>
      ))}
    </div>
  )
}

function Stat({ label, value, color = 'text-gray-700' }: {
  label: string
  value: string
  color?: string
}) {
  return (
    <div className="bg-gray-50 rounded-xl p-3">
      <p className="text-gray-400 text-xs mb-1">{label}</p>
      <p className={`text-sm font-bold ${color}`}>{value}</p>
    </div>
  )
}
```

- [ ] **Step 5: 类型检查通过**

Run: `cd frontend && npm run build`
Expected: `tsc -b` 无错误，`vite build` 产出 `dist/`。

- [ ] **Step 6: 提交**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/types.ts frontend/src/api.ts frontend/src/components/PerformanceChart.tsx
git commit -m "feat(ui): PerformanceChart component + getPerformance api + recharts"
```

---

## Task 9: 前端 —— 入金列表 + 页面接线 + 至今收益行

**Files:**
- Create: `frontend/src/components/CapitalList.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/components/Returns.tsx`

**Interfaces:**
- Consumes: `api.listCapital`（既有），`components/PerformanceChart`（Task 8）。
- Produces: `components/CapitalList.tsx` 默认导出 `CapitalList`（无 props）。

- [ ] **Step 1: 入金列表组件** — 新建 `frontend/src/components/CapitalList.tsx`

```tsx
import { useEffect, useState } from 'react'
import { listCapital } from '../api'
import type { CapitalInjection } from '../types'

function fmt(n: number) {
  return n.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export function CapitalList() {
  const [rows, setRows] = useState<CapitalInjection[]>([])
  const [err, setErr] = useState('')

  useEffect(() => {
    let alive = true
    listCapital()
      .then((r) => { if (alive) { setRows(r); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e)) })
    return () => { alive = false }
  }, [])

  return (
    <div className="bg-white rounded-2xl shadow p-5 space-y-3">
      <h2 className="text-lg font-semibold text-gray-700">入金记录</h2>
      {err && <p className="text-red-500 text-sm">{err}</p>}
      {rows.length === 0 ? (
        <p className="text-gray-400 text-sm">暂无记录</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-gray-400 border-b text-left">
              <th className="pb-2 pr-3">日期</th>
              <th className="pb-2 pr-3 text-right">金额 (CNY)</th>
              <th className="pb-2">备注</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-b last:border-0">
                <td className="py-2 pr-3">{r.injected_on}</td>
                <td className="py-2 pr-3 text-right font-medium">¥ {fmt(r.amount_cny)}</td>
                <td className="py-2 text-gray-500">{r.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
```

- [ ] **Step 2: 接线 App.tsx** — 编辑 `frontend/src/App.tsx`

import 区加：
```tsx
import { PerformanceChart } from './components/PerformanceChart'
import { CapitalList } from './components/CapitalList'
```
把 `{ret && <Returns metrics={ret} />}` 那行替换为：
```tsx
        {ret && <Returns metrics={ret} />}
        <PerformanceChart refreshKey={snap?.rate_timestamp} />
        <CapitalList />
```

- [ ] **Step 3: 至今收益行** — 编辑 `frontend/src/components/Returns.tsx`

在 `<span>累计投入</span> ... </div>` 这个 div 之后、`<span>当前总值</span>` 那个 div 之前，插入：

```tsx
      <div className="flex justify-between text-sm text-gray-500">
        <span>至今收益</span>
        <span className={`font-medium ${
          metrics.current_value_cny - metrics.total_invested_cny >= 0
            ? 'text-green-600' : 'text-red-500'
        }`}>
          ¥ {fmt(metrics.current_value_cny - metrics.total_invested_cny)}
        </span>
      </div>
```

- [ ] **Step 4: 类型检查 + 构建通过**

Run: `cd frontend && npm run build`
Expected: 无 TS 错误，产出 `dist/`。

- [ ] **Step 5: 人工目视（IB Gateway 在线时）**

- `docker compose up -d --build` 后开 `http://localhost:8100`
- 确认："收益分析"卡片多了"至今收益"行；"收益曲线"卡片渲染（回填前显示空状态文案）；"入金记录"表显示 2 行（10万 / 20万）
- 切 CNY/USD、切 归一化收益率/累计盈亏 —— 曲线与指标条随之变化
- 回填后（`docker compose exec ib-viewer python -m scripts.backfill_nav`）刷新页面，曲线出现历史段

- [ ] **Step 6: 提交**

```bash
git add frontend/src/components/CapitalList.tsx frontend/src/App.tsx frontend/src/components/Returns.tsx
git commit -m "feat(ui): mount PerformanceChart + read-only CapitalList + 至今收益 row"
```

---

## Self-Review

**1. Spec coverage**

| Spec 要点 | 对应 Task |
|---|---|
| `nav_history` 表 + `upsert_nav` / `get_nav_history`（snapshot 不覆盖 flex） | Task 1 |
| `flex_client.py`：SendRequest/GetStatement 两步 + XML 解析 + 错误信封 | Task 5 |
| `.env` `FLEX_TOKEN` / `FLEX_QUERY_ID` + README 段选说明 | Task 5 |
| `backfill_nav.py`：Flex NAV + IB 历史 USDCNH 折算、幂等 | Task 6 |
| USDCNH 走 IB 历史数据（非 Flex） | Task 6 `_usdcnh_by_date` |
| `_resolve_cashflows`：生效日对齐 + pending | Task 2 |
| `compute_performance`：币种归一 / CF / net_contributed / pnl / TWR 链 / synthetic 平点 / summary | Task 3 |
| 换汇损耗落生效日（用名义额做 CF） | Task 3（`index = 100 * nav/cf`；`denom = prev_nav + cf`） |
| 资金在途平点（登记日 < 首个 nav 日） | Task 3（synthetic prefix 循环） |
| `GET /api/performance?currency=` + 60s 缓存 + 空数据 200 | Task 4 |
| `refresh_loop` 每日 upsert（try/except 隔离） | Task 7 |
| 前端 recharts + `getPerformance` + 类型 | Task 8 |
| `PerformanceChart`：CNY/USD + TWR/¥ 切换 + y=100 参考线 + 指标条 + pending 提示 + 空状态 | Task 8 |
| `CapitalList` 只读表 | Task 9 |
| `App.tsx` 接线 + `Returns.tsx` 加"至今收益"行 | Task 9 |
| 现有 `Returns.tsx` 两个数字 / `compute_returns` / `AccountSnapshot` 不动 | 全程未触及 |
| 测试：多/单入金、出金、双币种、空数据、换汇损耗、日期差、pending、Flex 解析 | Task 2/3/5 测试步骤 |

无缺口。

**2. Placeholder scan**：Task 2 Step 3 有一处条件说明（"若 import 失败先删掉那行"），已给出明确动作且推荐 Task 2+3 连做规避 —— 非占位符。其余步骤均含可执行的真实代码/命令。

**3. Type consistency**：
- `NavRow(d, nav_usd, nav_cny, usdcnh)` —— Task 2 定义，Task 3 `_nr` helper、Task 4 router 构造、均按此顺序。✓
- `upsert_nav(d, nav_usd, nav_cny, usdcnh, source)` —— Task 1 定义，Task 6 / Task 7 调用签名一致。✓
- `compute_performance(nav_rows, injections, currency)` —— Task 3 定义，Task 4 调用一致。✓
- `PerfSummary` 字段名（`first_injection_date` / `first_effective_date` / `net_contributed` / `pending_contributed` / `pnl` / `cumulative_twr_pct` / `as_of`）—— Task 3 models 与 Task 8 `types.ts` / 组件逐字对应。✓
- `getPerformance(currency)` 返回 `PerformanceResponse`，字段与后端 `PerformanceResult` 对齐（`currency` / `series` / `summary`）。✓
- `fetch_nav_history` / `_usdcnh_by_date` / `_nearest_rate` —— Task 6 定义与其测试 monkeypatch 目标一致。✓

---

## Execution Notes

- **Task 依赖顺序**：1 → 2 → 3 → 4，5 → 6，7 依赖 1，8 → 9。可并行分支：{1,2,3,4,7} 与 {5,6} 独立；前端 {8,9} 依赖 4 的接口契约（非代码）。
- **每个后端 Task 结束**跑该 Task 的测试文件；Task 7 Step 5 跑一次后端全量回归。
- **前端无自动化测试**，验收靠 `npm run build` + Task 9 Step 5 的人工目视清单。
- ib_insync 未装不影响 Task 1–5、7–9 及 Task 6 的单测。
- **需要真实 IB 数据时**（Task 6 实跑、探索 Flex/USDCNH 返回结构、Task 9 目视）：
  不在本地起 IB Gateway，而是 SSH 到服务器再 `docker exec` 进 app 容器跑 Python
  —— 该容器已装 ib_insync、共享 ib-gateway 网络（`127.0.0.1:4001` 直连）：
  ```
  ssh -i D:\wlh\code\ali-main.pem root@47.116.45.108
  # 一次性探索：
  docker exec -it ib_viewer-ib-viewer-1 python -c "..."
  # 部署新代码后正式回填：
  cd /root/ib_viewer && docker compose up -d --build \
    && docker compose exec ib-viewer python -m scripts.backfill_nav
  ```
  注意容器代码是 build 时 `COPY` 进去的，新增的 `scripts/backfill_nav.py`
  要 `--build` 重新部署后才在容器里。Flex 的 `fetch_nav_history` 只是对 IB 公网
  Flex 端点的 HTTPS 调用，配好 `.env` 后本地也能直接跑，不依赖 Gateway。
