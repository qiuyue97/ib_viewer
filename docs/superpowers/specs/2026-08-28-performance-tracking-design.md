# 入金展示与收益曲线设计

**日期**: 2026-08-28
**状态**: ✅ 已实现（feat/performance-tracking）

## v3 修订（真实 Flex 数据验证后，2026-08-28）

拿真实 Flex 数据跑通后又改了三处（**优先级高于 v2 和下文**）：

1. **生效日改为 NAV 跳变检测**。真实数据里第二笔 20 万登记 4-30、实际 5-1 才到账，
   旧的"首个 ≥ 登记日的 nav 日期"会在 4-30 砸出 −66% 假坑。改为：对第 i 笔入金，
   在 `[injected_on_i, injected_on_{i+1})` 的 nav 日期里，找单日 `nav_usd` 跳变最接近
   `amount_cny / usdcnh` 的那天（相对误差 ≤ `_MATCH_TOL`=0.5），否则 pending。
   `_resolve_cashflows` 签名由 `(injections, nav_dates)` 改为 `(injections, nav_rows)`。
2. **USDCNH 改从 Flex 自带的 CNH→USD 汇率取**（`usdcnh = 1 / rate`，与 NAV 同日期）。
   `backfill_nav.py` 因此**不再需要 IB Gateway**，变成纯 HTTP 同步脚本，删掉 `_usdcnh_by_date`。
3. **`_parse_statement_xml` 加固**：按 `reportDate` 去重（Breakout by Day 会重复）、
   跳过 `total<=0`（空账户日）、解析 `<ConversionRate fromCurrency="CNH">`。
   返回 `list[(date, nav_usd, usdcnh)]`。有 NAV 无 CNH 汇率 → FlexError 提示开
   "Include Currency Rates"。SendRequest 对 `1001`（生成中）退避重试。
   Flex Query 段选正式名是 **"Net Asset Value (NAV) in Base"**，建议 Breakout by Day = No。

## v2 修订（实现期间，2026-08-28）

预览后按用户反馈调整了三点，**下文中凡与本节冲突处以本节为准**：

1. **曲线口径：TWR → 简单口径**。收益率 = `累计盈亏 ÷ 累计投入`，
   分母**固定为最终累计投入**（入金当天不跳台阶），终点与页面"总收益"完全一致。
   删除 TWR 链式连乘。字段 `twr_index` → `ret_pct`（百分数，从 0 起），
   `cumulative_twr_pct` → `cumulative_return_pct`。
2. **每日采集改 T-1 口径**。`_persist_nav` 不再写"当天"，而是北京时间每天 `NAV_CUTOFF_HOUR`(=6)
   之后，把"上一交易日"的净值定格写入，之后该行不再被快照覆盖。曲线卡片标注"截至 X"。
3. **交易日判断**：新增 `backend/us_market_calendar.py`，硬编码 NYSE 全休市日（2026–2030，
   含 Good Friday / 感恩节 / 逢周末顺延等），`_target_nav_date` 跳过周末+节假日、回溯到最近交易日。

## 需求背景

页面需新增两块内容：

1. **入金信息展示**：入金金额、入金时间、至今收益（金额）、至今收益率
2. **收益曲线**：账户业绩随时间变化的曲线

其中"年化收益率"和"总收益率"两个数字**已在现有 `frontend/src/components/Returns.tsx` 展示**
（后端 `calculator.py:compute_returns` 提供 naïve 总收益 + XIRR 年化），本次**不重做、不改动**这两处。

因此本次实际交付范围：

- 入金记录**只读**展示（不做增删改 UI；`CapitalManager.tsx` 保持不挂载）
- "至今收益（金额）" = 当前总值 − 累计净入金
- 一条基于**时间加权收益率（TWR）**的收益曲线，可切换为"累计盈亏（金额）"曲线
- 币种以 **CNY 为主**，后台同时存 USD 与汇率，前端提供 CNY/USD 切换
- **不做**大盘基准线（低风险理财账户，无对标意义）

### 为什么曲线用 TWR

账户存在多笔不同时间的入金（当前 2 笔，未来可能更多）。若直接用
`(现值 − 净入金) / 净入金` 或画账户净值曲线，曲线会在每次入金当天跳台阶，无法反映真实业绩。
行业标准两套口径：

| 口径 | 含义 | 本项目用途 |
|---|---|---|
| MWR（资金加权 / XIRR） | 含入金时机影响的个人实际年化 | 已实现，用于"年化收益率"数字，本次不动 |
| **TWR（时间加权）** | 在每个现金流处断开、分段收益连乘，剔除入金时机影响 | **本次收益曲线采用** |

注：TWR 曲线右端的累计收益率与现有 `total_return_pct` 口径不同，可能略有出入；
按需求，两者都保留在页面上。

### 当前数据基线

`data/ib_viewer.db` 的 `capital_injections`（本地已与服务器同步）：

| id | amount_cny | injected_on | note |
|---|---|---|---|
| 1 | 100000.0 | 2026-04-10 | 第一笔10万元 |
| 2 | 200000.0 | 2026-04-30 | 第二笔20万元 |

净入金 300,000 CNY，账户本币为 USD，账户约 4.5 个月。

## 设计方案

### 架构概览

**文件结构变更：**

```
backend/
├── database.py              # 修改：新增 nav_history 表 + 2 个 helper
├── flex_client.py           # 新增：IB Flex Web Service 客户端（取历史每日 NAV）
├── performance.py           # 新增：收益率(简单口径) / 盈亏 / 净入金 纯函数计算
├── us_market_calendar.py    # 新增：NYSE 交易日判断（硬编码节假日，见 v2 修订）
├── cache.py                 # 修改：_persist_nav —— T-1 口径定格上一交易日
├── main.py                  # 修改：挂载 performance router
├── routers/
│   └── performance.py       # 新增：GET /api/performance
├── scripts/
│   └── backfill_nav.py      # 新增：一次性 Flex 回填脚本
└── test_*.py                # 新增：performance / flex_client / database_nav /
                             #       perf_api / backfill_nav / persist_nav / us_market_calendar

frontend/src/
├── api.ts                   # 修改：getPerformance()
├── types.ts                 # 修改：Perf* 类型
├── App.tsx                  # 修改：渲染新组件
├── components/Returns.tsx   # 可选修改：加一行"至今收益(¥)"
├── components/PerformanceChart.tsx  # 新增：Recharts 曲线 + 切换控件 + 指标条
└── components/CapitalList.tsx       # 新增：只读入金列表
```

**数据流：**

```
一次性回填：  IB Flex Web Service ──> flex_client.py ──> backfill_nav.py ──┐
                                    (缺汇率时) IB 历史数据 USDCNH ────────┤
                                                                          ▼
每日追加：    refresh_loop ── snapshot ──> upsert_nav(source='snapshot') ─> nav_history 表
                                                                          │
读取展示：    前端 ──GET /api/performance──> performance.py 现算 ──────────┘
                     (nav_history + capital_injections) ──> TWR序列 / 盈亏序列 / summary
```

### 核心组件

#### 1. 数据模型（`backend/database.py`）

同一个 SQLite（`data/ib_viewer.db`），新增表：

```python
class NavHistoryRow(Base):
    __tablename__ = "nav_history"
    d          = Column(Date, primary_key=True)   # 日历日，Asia/Shanghai
    nav_usd    = Column(Float, nullable=False)    # 账户 NAV，美元（本币）
    nav_cny    = Column(Float, nullable=False)    # nav_usd * usdcnh
    usdcnh     = Column(Float, nullable=False)    # 当日 USDCNH
    source     = Column(String, nullable=False)   # 'flex' | 'snapshot'
    updated_at = Column(DateTime)
```

新增 helper：

```python
def upsert_nav(d: date, nav_usd: float, nav_cny: float, usdcnh: float, source: str) -> None:
    """按主键 d upsert。source='snapshot' 不覆盖已存在的 source='flex' 行。"""

def get_nav_history() -> list[NavHistoryRow]:
    """按 d 升序返回全部行。"""
```

`init_db()` 已调用 `Base.metadata.create_all(engine)`，新表自动建。

#### 2. IB Flex 客户端（`backend/flex_client.py`）

配置（`.env` / `.env.example` 新增）：

```
FLEX_TOKEN=xxxxxxxxxxxxxxxxxxxx      # IB Client Portal 生成的 Flex Web Service token
FLEX_QUERY_ID=1234567                # Activity Flex Query 的 Query ID
```

前置人工操作（写入 README）：在 IB Client Portal → Performance & Reports → Flex Queries
新建一个 **Activity Flex Query**，勾选 **Equity Summary in Base** 段
（产出逐日 `<EquitySummaryByReportDateInBase reportDate="YYYYMMDD" total="...">` 行，
`total` = 当日账户 NAV，本币美元）。Period 选 "Custom Date Range" 覆盖开户至今
（单次上限 365 天，更久则分段建多个 Query 或按区间多次请求）。生成 token。

每日 USDCNH **不走 Flex**，统一由回填脚本用 IB 历史数据接口取（免费的 Forex MIDPOINT）。

```python
def fetch_nav_history() -> list[tuple[date, float]]:
    """
    Flex Web Service 两步协议：
      1. GET https://gdcdyn.interactivebrokers.com/Universal/servlet/
             FlexStatementService.SendRequest?t=<token>&q=<query_id>&v=3
         -> XML: <Status>Success</Status><ReferenceCode>NNN</ReferenceCode><Url>...</Url>
      2. GET <Url>?t=<token>&q=<ReferenceCode>&v=3   （首次可能返回 "generation in progress"，轮询几次）
    解析返回 XML 里的 <EquitySummaryByReportDateInBase>，逐条产出 (reportDate, total)。
    错误：<FlexStatementResponse Status="Warn|Fail"> 或 <Status>Fail</Status> 时抛异常，
    附 ErrorCode / ErrorMessage。
    实现用 stdlib：urllib.request + xml.etree.ElementTree，不引第三方依赖。
    解析逻辑独立成 _parse_send_response(xml) / _parse_statement_xml(xml) 两个纯函数，便于测试。
    """
```

#### 3. 回填脚本（`backend/scripts/backfill_nav.py`）

```
cd backend && python -m scripts.backfill_nav
```

流程：
1. `flex_client.fetch_nav_history()` 取 `[(date, nav_usd), ...]`。
2. 用 `ib_client` 起一个短连接，
   `reqHistoricalDataAsync(Forex("USDCNH"), endDateTime="", durationStr="<覆盖区间> D", barSizeSetting="1 day", whatToShow="MIDPOINT", useRTH=False)`
   一次拉够整个区间，得到 `{date: close}`。
3. 每个 NAV 日：`usdcnh = 该日或最近一个交易日的 close`；`nav_cny = nav_usd * usdcnh`；
   `upsert_nav(date, nav_usd, nav_cny, usdcnh, source='flex')`。
4. 幂等：可重复运行；逐行 upsert，部分失败不影响其余行。打印写入行数与日期范围。

#### 4. 收益计算（`backend/performance.py`）

纯函数，**不调用 IB**，只吃 DB 数据。

```python
def compute_performance(
    nav_rows: list[NavRow],              # 按 d 升序：d, nav_usd, nav_cny, usdcnh
    injections: list[tuple[date, float]],# (injected_on, amount_cny)，升序；负数=出金
    currency: str = "cny",               # "cny" | "usd"
) -> PerformanceResult
```

计算规则：

- **入金"生效日"= 资金实际到 IB 的日子**（不是登记日）。
  登记的 `injected_on` 只是打款日，资金周转到 IB 可能晚几天。取
  `effective_date = min{ d ∈ nav_history 的日期 : d ≥ injected_on }`
  作为该笔入金真正进入计算的日子。所有 `CF` / 净入金 / TWR 都以 `effective_date` 为准。
  - 登记了但 `nav_history` 还没覆盖到（资金在途 / Flex 未更新）的入金 → **pending**，
    在曲线上完全不出现，直到 `nav_history` 前进到它的日期之后才纳入。
  - 打款日与生效日之间那段（资金在途）：曲线**平着**——`ret_pct = 0`、`pnl = 0`、
    `net_contributed = 0`。若这段没有任何 `nav_history` 行（账户此前为空），
    则从最早登记入金日到首个 `nav_history` 日之间补合成的平点。
- **币种归一**：
  - `cny`：`nav = nav_cny`；入金金额按登记的名义 CNY 值。
  - `usd`：`nav = nav_usd`；每笔入金按其 **`effective_date`** 当日的 `usdcnh` 折成名义 USD 值。
- **每日外部现金流** `CF[d]`：`effective_date == d` 的入金名义额之和（出金为负），无则 0。
  **一律用登记的名义额**，不用"换汇后实际到账值"——换汇损耗因此自然落进当日盈亏。
- **净入金序列** `net_contributed[d]`：`CF` 的逐日累计（只含已生效的）。
- **盈亏序列** `pnl[d] = nav[d] − net_contributed[d]`。入金当天 `nav` 与 `net_contributed`
  同步跳同一个数 → `pnl` 连续、无台阶。首个生效日 `pnl` 通常为小负值（= 该笔换汇损耗）。
- **收益率序列（简单口径）** `ret_pct[d] = pnl[d] / total_contributed * 100`，
  其中 `total_contributed = Σ 所有已生效 CF`（**固定分母**）。
  - 固定分母 → 入金当天 `ret_pct` 不跳台阶。
  - 曲线终点 `ret_pct[-1] = pnl_final / net_contributed_final * 100` = 页面"总收益"口径。
  - `total_contributed <= 0`（尚无生效入金）→ `ret_pct` 恒 0。
- **输出**：
  ```json
  {
    "currency": "cny",
    "series": [
      {"d": "2026-04-10", "ret_pct": 0.0,  "pnl": 0.0,    "nav": 0.0,     "net_contributed": 0.0},
      {"d": "2026-04-13", "ret_pct": -0.3, "pnl": -300.0, "nav": 99700.0, "net_contributed": 100000.0},
      ...
    ],
    "summary": {
      "first_injection_date": "2026-04-10",       // 登记日
      "first_effective_date": "2026-04-13",       // 资金实际到 IB
      "net_contributed": 300000.0,                // 已生效的名义入金
      "pending_contributed": 0.0,                 // 登记了但尚未到 IB
      "pnl": 12345.67,
      "cumulative_return_pct": 4.11,              // = pnl / net_contributed * 100
      "as_of": "2026-08-27"                       // nav_history 最后一行日期（T-1）
    }
  }
  ```

#### 5. API（`backend/routers/performance.py`）

```python
@router.get("/performance", response_model=PerformanceResult)
def performance(currency: Literal["cny", "usd"] = "cny"):
    nav_rows = get_nav_history()
    injections = [(r.injected_on, r.amount_cny) for r in get_all_injections()]
    if not nav_rows:
        return PerformanceResult(currency=currency, series=[], summary=None)
    return _cached_compute(currency, nav_rows, injections)
```

- 只读 DB、不调 IB，响应快。
- 进程内缓存：key = `(currency, nav_rows[-1].d, len(injections))`，TTL 60s。
- 无数据（回填前）返回 `200` + `series: []` / `summary: null`，前端出空状态。
- `main.py` 增 `app.include_router(performance.router, prefix="/api")`。

#### 6. 刷新循环挂钩（`backend/cache.py`）——**T-1 口径（见 v2 修订）**

`snap` 成功后调用 `_persist_nav(snap)`：

```python
NAV_CUTOFF_HOUR = 6   # 北京时间：美股收盘(约 04-05) + 缓冲

def _target_nav_date(now):
    target = now.date() - timedelta(days=1)
    if now.hour < NAV_CUTOFF_HOUR:        # 上一交易日还没定格 -> 再回退一天
        target -= timedelta(days=1)
    for _ in range(10):                   # 跳过周末+节假日，回溯到最近交易日
        if us_market_calendar.is_trading_day(target):
            return target if (now.date() - target).days <= 5 else None  # 落后太多交给 Flex
        target -= timedelta(days=1)
    return None

def _persist_nav(snap, now=None):
    try:
        now = now or datetime.now(ZoneInfo("Asia/Shanghai"))
        target = _target_nav_date(now)
        if target is None:
            return
        if any(r.d == target for r in get_nav_history()):
            return                        # 已定格，不覆盖（一个交易日只写一次）
        rate, nav_cny = snap.usdcnh_rate, snap.total_value_cny
        if not rate or not nav_cny or nav_cny <= 0:
            return
        upsert_nav(target, nav_cny / rate, nav_cny, rate, "snapshot")
    except Exception as exc:
        logger.warning("nav_history upsert failed: %s", exc)
```

- 每天只把"上一交易日"的净值定格一次，之后不再改动 → 底部曲线不被盘中值扰动。
- `_persist_nav` 接受可选 `now` 便于测试。
- try/except 包裹，落库失败绝不影响 WebSocket 广播。
- 不改 `AccountSnapshot` 模型，USD 值 = `nav_cny / usdcnh_rate` 现算。

#### 6b. NYSE 交易日历（`backend/us_market_calendar.py`，新增）

- `is_trading_day(d) -> bool`：周一至周五且非 NYSE 全休市日。
- 全休市日**硬编码**（frozenset），覆盖 2026–2030，含 New Year / MLK / Presidents /
  **Good Friday** / Memorial / Juneteenth / Independence（逢周末顺延）/ Labor /
  Thanksgiving / Christmas。半日市（感恩节次日等）仍算交易日。
- 超出 `MAX_YEAR` 时只按周末判断并打 `warning`——**每年年底往表里补下一年**。
- Flex 回填**不依赖**它（`EquitySummaryByReportDateInBase` 天然只给真实交易日）。

#### 7. 前端

- `frontend/package.json` 增依赖 `recharts`。
- `api.ts`：`getPerformance(currency: 'cny'|'usd'): Promise<PerformanceResponse>`。
- `types.ts`：`PerfPoint`、`PerfSummary`、`PerformanceResponse`。
- **`components/PerformanceChart.tsx`**（新增）：
  - 挂载时 + 币种切换时 `fetch`（该数据一天才变一次，不走 WS）；收到 WS 新快照时顺带重拉一次。
  - 控件：`[CNY | USD]` 段选、`[收益率 | 盈亏金额]` 段选。
  - Recharts `<LineChart>`：X 轴 = 日期，Y = `ret_pct`(%，默认) 或 `pnl`。
    `y=0` 参考线。Tooltip / `<Line name>` 用中文"累计收益率" / "累计盈亏"（不暴露字段名）。
  - 标题下副文案：`截至 {as_of}（每日美股收盘后更新，与上方实时数据可能略有差异）`。
  - 指标条：首次入金 · 净入金 · **累计收益**(¥/$) · **累计收益率**；
    `summary.pending_contributed > 0` 时加一行"在途入金 ¥X（尚未到账 IB）"提示。
- **`components/CapitalList.tsx`**（新增）：只读表（日期 / 金额 / 备注），拉现有 `GET /api/capital`，挂载时取一次。
- `App.tsx`：在现有 `<Returns/>` 下依次渲染 `<PerformanceChart/>`、`<CapitalList/>`。
- **至今收益(¥)**：给 `Returns.tsx` 加一行 `当前总值 − 累计投入`（数据已在 `metrics`，实时）。
  这行与曲线卡片的"累计收益"是两个数据源：上方实时、下方 T-1，相差约一天盈亏属正常。

### 关键特性

#### 收益率口径（简单，见 v2 修订）

`ret_pct[d] = pnl[d] / total_contributed * 100`，`total_contributed` 为**固定分母**
（所有已生效入金之和）。入金当天 `pnl` 连续（`nav`、`net_contributed` 同步跳同一数），
配合固定分母 → 曲线无台阶。终点 = 页面"总收益"口径，两个"收益率"数字对得上。

#### 换汇损耗与入金日期差（方案 A）

用户在 `capital_injections` 登记的是**名义 CNH 金额**和**打款日**。两处与现实有差：

1. **换汇损耗**：CNH 到 IB 换成 USD 后，实际到账价值略低于名义额。
   计算里现金流**一律用登记的名义额**，`nav` 用真实净值，差额自然表现为
   **生效日当天 `pnl` 的一笔小负值**（`ret_pct` 随之略负）。
   这与现有 naïve/XIRR 口径一致（都把这块算进亏损），用户已确认接受。
2. **日期差**：打款日 ≠ 资金到 IB 日。以 `effective_date = 首个 ≥ 登记日的 nav_history 日期`
   为准；资金在途那几天曲线**平着**（`ret_pct=0`、`pnl=0`、`net_contributed=0`），
   到 IB 当天才计损耗。
3. **方案 A 的取舍**：不要求用户额外录入"实际到账值 / 实际到账日"，
   全部由 `nav_history` 推断。实现最简单，代价是损耗落点取决于 Flex 何时反映资金
   （通常即到账日；若 CNH 先趴几天再换汇，则落在换汇日）。

#### 币种

`nav_history` 三个数值字段（`nav_usd` / `nav_cny` / `usdcnh`）全存，
CNY/USD 只是 `compute_performance` 的入参与前端一个开关，不需要重算存储。

#### 数据完整性依赖

不从 Flex 拉出入金明细，`capital_injections` 是**唯一**现金流来源。
- 漏记 / 记错**金额**的转账 → TWR 曲线在生效日出现一个假的收益跳变。
- 记错**日期**：只要落在真实到账日附近，`effective_date` 对齐后影响很小；
  差得远（比如晚记一个月）会把这期间的市场波动错算成"入金前平点"。
v1 接受此风险；后续可加 Flex 现金流对账作为校验层（见"后续考虑"）。

#### 错误处理

- Flex / 回填失败：脚本记录日志、非零退出；已取到的行照常 upsert。
- `refresh_loop` 落库失败：吞掉异常，只 `logger.warning`，不影响主流程。
- API 无 `nav_history` 数据：返回空序列 + `summary=null`，前端空状态。
- `usdcnh` 为 0 / 缺失：USD 换算跳过该日或用最近值；`nav_usd` 兜底 0。

### 影响范围

#### 新增文件
- `backend/flex_client.py`
- `backend/performance.py`
- `backend/routers/performance.py`
- `backend/scripts/backfill_nav.py`（及 `backend/scripts/__init__.py`）
- `backend/test_performance.py`
- `frontend/src/components/PerformanceChart.tsx`
- `frontend/src/components/CapitalList.tsx`

#### 修改文件
- `backend/database.py`：`nav_history` 表 + `upsert_nav` / `get_nav_history`
- `backend/cache.py`：`refresh_loop` 内每日 upsert（约 8 行）
- `backend/main.py`：挂载 performance router（1 行）
- `frontend/src/api.ts` / `types.ts` / `App.tsx`
- `frontend/package.json`：+ `recharts`
- `frontend/src/components/Returns.tsx`：可选 +1 行"至今收益(¥)"
- `.env` / `.env.example`：+ `FLEX_TOKEN` / `FLEX_QUERY_ID`
- `README.md`：+"收益曲线 / Flex 配置"一节

#### 保持不变
- `backend/calculator.py`（`compute_returns` / XIRR）
- `backend/ib_client.py`（`AccountSnapshot` 结构）
- `backend/models.py` 的既有模型
- `frontend/src/components/CapitalManager.tsx`（仍不挂载）
- 现有 `Returns.tsx` 的"年化收益率""总收益率"两个数字

### 测试策略（实现版，49 个后端测试全绿）

#### `backend/test_performance.py`（简单口径）
- 单笔入金 + NAV 持平 → `ret_pct` 恒 0，`pnl` 恒 0
- 单笔入金 + NAV +10% → `ret_pct` 末值 10，`pnl` = 入金 × 10%，`cumulative_return_pct == 10`
- **终点 = 简单公式**：`cumulative_return_pct == pnl / net_contributed * 100`，与页面"总收益"一致
- **换汇损耗**：生效日真实 `nav` = 99.7k（名义 100k）→ `pnl` 首日 −300、`ret_pct` ≈ −0.3
- **入金日期差 / 资金在途**：登记日 4-10、`nav_history` 首行 4-13 → 4-10~4-12 平点（`ret_pct=0`）
- **二次入金无台阶**：入金当天 `pnl` 连续、`ret_pct` 用固定分母不跳
- **pending 入金**：登记日晚于 `nav_history` 最后一行 → 不进 `series`，计入 `summary.pending_contributed`
- 出金（负入金）正确；CNY vs USD 两条路径（USD 按 `effective_date` 汇率折算）；空 `nav_history` → 空序列 / `summary=None`
- `_resolve_cashflows` 单测：精确匹配 / 顺延到下一交易日 / pending / 同生效日合并 / 出金 / 空 nav

#### `backend/test_us_market_calendar.py`
- 普通工作日 True；周末 False；New Year / Good Friday(含 2027) / Thanksgiving / 独立日顺延 False；感恩节次日半日 True

#### `backend/test_persist_nav.py`（T-1 定格）
- `_target_nav_date`：过 cutoff → 昨天；未过 cutoff → 再退一天；周一 → 回溯到周五；Good Friday → 跳到周四
- `_persist_nav`：写目标行一次；已存在（尤其 `flex`）不覆盖；周一实跑写周五行；`nav<=0` 跳过；`snap=None` 不抛

#### `backend/test_flex_client.py` / `test_database_nav.py` / `test_perf_api.py`
- Flex XML 解析（SendRequest OK/Fail、statement 行、未就绪信封）——不联网
- `nav_history` upsert / 排序 / `snapshot` 不覆盖 `flex`
- `/api/performance` cny/usd 结构与字段（`ret_pct` / `cumulative_return_pct`）、空数据 200

#### 前端
- 无测试设施；验收 = `npm run build` 通过 + 目视

#### 集成验证点
- `cd backend && python -m scripts.backfill_nav` 后 `nav_history` 覆盖 `首个到账日 → 上一交易日`
- `GET /api/performance?currency=cny|usd` 结构正确、`series` 按日期升序
- 刷新循环运行一轮（北京时间过 06:00）后，`nav_history` 出现"上一交易日" `source='snapshot'` 行

### 实施风险

#### 低风险
- 后端新增均为独立模块；`compute_performance` 为纯函数，易测
- 读路径不碰 IB，不影响现有快照/推送
- `refresh_loop` 改动被 try/except 完整隔离

#### 中风险
- **Flex 配置依赖人工**：token / query 段选错会导致回填拿不到 NAV。
  缓解：README 写清段选清单；脚本对空结果明确报错
- **Flex 365 天限制 / 数据留存**：账户更久时需分段请求；超出 IB 留存的历史无法回填。
  当前账户仅 4.5 个月，一次查询即可，暂不受影响
- **回填依赖 IB 连接**：每日 USDCNH 走 IB 历史数据接口（Forex MIDPOINT，免费），
  故 `backfill_nav.py` 运行时 IB Gateway 必须在线。一次性脚本，可接受。

#### 缓解措施
- 回填脚本幂等、可反复运行
- 曲线口径差异在页面/文档中说明，避免与现有数字混淆

## 成功标准

1. **功能正确性**
   - 页面展示：入金只读列表、累计收益(¥)、收益曲线（收益率 / 盈亏切换、CNY/USD 切换）
   - 收益率简单口径、固定分母 → 入金当天不跳台阶；曲线终点 = 页面"总收益"，两个"收益率"对得上
   - 换汇损耗体现为生效日 `pnl` 小负值；打款日到到账日之间曲线平着
   - 现有"年化收益率""总收益率"行为完全不变
2. **数据链路**
   - 一次性 Flex 回填得到 `首个到账日 → 上一交易日` 的每日 NAV
   - 刷新循环按 T-1 口径自动定格"上一交易日"净值，一交易日一行，节假日不产生点
3. **系统稳定性**
   - NAV 落库失败不影响 WebSocket 推送
   - `/api/performance` 不触发 IB 调用
4. **可维护性**
   - `compute_performance` 纯函数 + 覆盖多/单入金、出金、双币种、空数据的单测

## 后续考虑

- **Flex 现金流对账**：拉 Flex 的 Deposits/Withdrawals 段与 `capital_injections` 比对，
  发现漏记/错记时在页面提示
- **大盘基准线**：若日后需要，主图叠加一条基准指数（需另一条历史序列 + 行情订阅）
- **Modified Dietz**：如需一个不依赖每日 NAV 的单期近似收益率，可补充
- **快照时点**：目前"当天最后一次写入"即收盘值；如需严格 EOD，可在特定时间窗只写一次
- **回撤 / 波动指标**：低风险账户价值有限，暂不做
