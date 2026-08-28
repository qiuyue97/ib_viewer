# 入金展示与收益曲线设计

**日期**: 2026-08-28
**状态**: 📝 设计已确认，待实现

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
├── performance.py           # 新增：TWR / 盈亏 / 净入金 纯函数计算
├── cache.py                 # 修改：refresh_loop 内每日 upsert 当天 NAV
├── main.py                  # 修改：挂载 performance router
├── routers/
│   └── performance.py       # 新增：GET /api/performance
├── scripts/
│   └── backfill_nav.py      # 新增：一次性 Flex 回填脚本
└── test_performance.py      # 新增：TWR 计算单元测试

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
  - 打款日与生效日之间那段（资金在途）：曲线**平着**——`twr_index = 100`、`pnl = 0`、
    `net_contributed = 0`。若这段没有任何 `nav_history` 行（账户此前为空），
    则从最早登记入金日到首个 `nav_history` 日之间补合成的平点。
- **币种归一**：
  - `cny`：`nav = nav_cny`；入金金额按登记的名义 CNY 值。
  - `usd`：`nav = nav_usd`；每笔入金按其 **`effective_date`** 当日的 `usdcnh` 折成名义 USD 值。
- **每日外部现金流** `CF[d]`：`effective_date == d` 的入金名义额之和（出金为负），无则 0。
  **一律用登记的名义额**，不用"换汇后实际到账值"——换汇损耗因此自然落进当日收益（见下）。
- **净入金序列** `net_contributed[d]`：`CF` 的逐日累计（只含已生效的）。
- **盈亏序列** `pnl[d] = nav[d] − net_contributed[d]`。首个生效日即为负（= 该笔换汇损耗），
  之后每个生效日再各自下一个台阶。
- **TWR 指数序列**（入金按 start-of-day、当日开盘可投入处理）：
  - 首个生效日 `t0`（`nav[t0-1]` 视为 0）：
    ```
    r[t0]     = nav[t0] / CF[t0] - 1        // CF[t0] = 名义入金额；nav[t0] = 换汇后真实 NAV
    index[t0] = 100 * (1 + r[t0])            // 换汇损耗 → 首日 index < 100
    ```
  - 其后每日：
    ```
    denom = nav[d-1] + CF[d]
    r[d]  = nav[d] / denom - 1               若 denom > 0
    index[d] = index[d-1] * (1 + r[d])       // 有 CF[d] 时，该笔换汇损耗落在当日
    ```
  - 资金在途的平点：`CF[d] = 0` 且 `nav` 无变化 → `r[d] = 0`，`index` 持平。
  - 边界：`denom <= 0`（理论上不会出现）→ `index[d] = index[d-1]`，并把 `nav[d]` 作为新分段起点。
- **输出**：
  ```json
  {
    "currency": "cny",
    "series": [
      {"d": "2026-04-10", "twr_index": 100.0, "pnl": 0.0, "nav": 0.0, "net_contributed": 0.0},
      {"d": "2026-04-13", "twr_index": 99.7,  "pnl": -300.0, "nav": 99700.0, "net_contributed": 100000.0},
      ...
    ],
    "summary": {
      "first_injection_date": "2026-04-10",      // 登记日
      "first_effective_date": "2026-04-13",      // 资金实际到 IB
      "net_contributed": 300000.0,               // 已生效的名义入金
      "pending_contributed": 0.0,                // 登记了但尚未到 IB
      "pnl": 12345.67,
      "cumulative_twr_pct": 4.11,                // index[-1] / 100 - 1
      "as_of": "2026-08-28"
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

#### 6. 刷新循环挂钩（`backend/cache.py:refresh_loop`）

`snap` 成功后（`_payload` 更新那段之后）：

```python
try:
    from database import upsert_nav
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    nav_cny = snap.total_value_cny
    nav_usd = nav_cny / snap.usdcnh_rate if snap.usdcnh_rate else 0.0
    upsert_nav(today, nav_usd, nav_cny, snap.usdcnh_rate, source="snapshot")
except Exception as exc:
    logger.warning("nav_history upsert failed: %s", exc)
```

- 每次刷新都 upsert 当天行，**当天最后一次写入 ≈ 收盘值**，一天一行。
- try/except 包裹，落库失败绝不影响 WebSocket 广播。
- 不改 `AccountSnapshot` 模型，USD 值在循环里现算。

#### 7. 前端

- `frontend/package.json` 增依赖 `recharts`。
- `api.ts`：`getPerformance(currency: 'cny'|'usd'): Promise<PerformanceResponse>`。
- `types.ts`：`PerfPoint`、`PerfSummary`、`PerformanceResponse`。
- **`components/PerformanceChart.tsx`**（新增）：
  - 挂载时 + 币种切换时 `fetch`（该数据一天才变一次，不走 WS）；收到 WS 新快照时顺带重拉一次。
  - 控件：`[CNY | USD]` 段选、`[归一化收益率 | 累计盈亏]` 段选。
  - Recharts `<LineChart>`：X 轴 = 日期，Y = `twr_index`（默认）或 `pnl`。
    指数视图画一条 `y=100` 参考线。Tooltip 显示日期 + 当前值（+ nav + 净入金）。
  - 图上方指标条：首次入金日 · 净入金 · 至今收益(¥/$) · 累计收益率；
    `summary.pending_contributed > 0` 时加一行"在途入金 ¥X（尚未到 IB）"提示。
- **`components/CapitalList.tsx`**（新增）：只读表（日期 / 金额 / 备注），拉现有 `GET /api/capital`，挂载时取一次。
- `App.tsx`：在现有 `<Returns/>` 下依次渲染 `<PerformanceChart/>`、`<CapitalList/>`。
- **至今收益(¥)**：给 `Returns.tsx` 加一行 `当前总值 − 累计投入`（数据已在 `metrics`）。
  若不想动 `Returns.tsx`，则该数字仅出现在 `PerformanceChart` 的指标条里。

### 关键特性

#### TWR 现金流时点约定

统一采用 **start-of-day**：入金视为其 `effective_date` 当天开盘即可投入，
分段收益 `r[d] = nav[d] / (nav[d-1] + CF[d]) - 1`。
Flex 的 `endingValue` 是含当日入金的 EOD NAV，与该约定一致。

#### 换汇损耗与入金日期差（方案 A）

用户在 `capital_injections` 登记的是**名义 CNH 金额**和**打款日**。两处与现实有差：

1. **换汇损耗**：CNH 到 IB 换成 USD 后，实际到账价值略低于名义额。
   计算里现金流**一律用登记的名义额**，`nav` 用 Flex 的真实 `endingValue`，
   差额自然表现为**生效日当天的一笔负收益**（`r = 真实nav / 名义额 - 1 < 0`），
   按**生效日当日汇率**体现。每笔入金的换汇损耗落在各自的生效日。
   这与现有 naïve/XIRR 口径一致（都把这块算进亏损），用户已确认接受。
2. **日期差**：打款日 ≠ 资金到 IB 日。以 `effective_date = 首个 ≥ 登记日的 nav_history 日期`
   为准；资金在途那几天曲线**平着**（`index=100`、`pnl=0`、`net_contributed=0`），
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

### 测试策略

#### 单元测试（`backend/test_performance.py`，pytest，仿 `test_calculator.py` 风格）
- 单笔入金 + NAV 持平 → `twr_index` 恒 100，`pnl` 恒 0
- 单笔入金 + NAV +10% → `twr_index` 末值 110，`pnl` = 入金 × 10%
- **多笔入金链式**：入金 100k → +5% → 二次入金 200k → −3%
  → `twr_index` 末值 = 100 × 1.05 × 0.97，**不受二次入金金额/时点影响**；
  `pnl` 反映两笔资金的综合结果
- **换汇损耗**：登记名义额 100k，生效日真实 `nav` = 99.7k
  → `twr_index` 首日 = 99.7，`pnl` 首日 = −300；后续市场收益在此基础上连乘
- **入金日期差 / 资金在途**：登记日 4-10，`nav_history` 首行 4-13
  → 4-10~4-12 为平点（`index=100`、`pnl=0`、`net_contributed=0`），
  4-13 才计入 `CF` 和换汇损耗
- **pending 入金**：登记日晚于 `nav_history` 最后一行
  → 不进 `series`，计入 `summary.pending_contributed`，`net_contributed` 不含它
- 出金（负入金）正确处理
- CNY vs USD 两条路径，且区间内 `usdcnh` 有变动 → 两条曲线不同且各自自洽；
  USD 口径下入金按 `effective_date` 当日 `usdcnh` 折算
- 空 `nav_history` → 空序列、`summary=None`

#### 解析测试
- `flex_client.py`：用一份保存的样例 Flex XML fixture 做解析断言，**不联网**

#### 前端
- 目前无前端测试设施；本次**不引入**测试框架
- 手动验证：`npm run build` 通过 + 页面目视（曲线渲染、两个切换、tooltip、空状态）

#### 集成验证点
- `python -m scripts.backfill_nav` 后 `nav_history` 行数 = 交易日数量级，
  日期范围 `首个有 NAV 的日期（≈ 资金实际到账）→ 今天`
- `GET /api/performance?currency=cny` 与 `?currency=usd` 返回结构正确、`series` 单调按日期
- 刷新循环运行一轮后，`nav_history` 出现当天 `source='snapshot'` 行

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
   - 页面展示：入金金额/时间只读列表、至今收益(¥)、收益曲线（TWR 主 / 盈亏切换、CNY/USD 切换）
   - TWR 曲线不因入金时点/金额跳台阶；多笔入金链式连乘正确
   - 换汇损耗体现为生效日当天的负收益（方案 A）；打款日到到账日之间曲线平着
   - 现有"年化收益率""总收益率"行为完全不变
2. **数据链路**
   - 一次性 Flex 回填得到 `首个到账日 → 今天` 的每日 NAV
   - 刷新循环每日自动追加当天 NAV，一天一行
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
