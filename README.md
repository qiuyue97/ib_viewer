# IB Viewer

一个实时监控 Interactive Brokers (IB) 账户资产的 Web 应用，支持多币种资产展示和收益率计算。

## 功能特性

- 📊 **实时资产监控**：自动获取 IB 账户余额和持仓信息
- 💱 **多币种支持**：支持 USD、CNH 现金余额分别显示
- 📈 **收益率计算**：基于资金注入记录计算总收益率、年化收益率
- 📉 **收益曲线**：每日净值序列（IB Flex 回填 + 每日快照续写），展示累计收益率 / 累计盈亏走势，支持 CNY/USD 切换
- 🧾 **入金记录**：只读展示历次入金金额、时间
- 🔄 **自动刷新**：后台定时刷新数据，减少 API 调用
- 🌐 **Web 界面**：简洁的 Web UI，支持实时数据推送

## 技术栈

**后端**
- FastAPI - 现代 Python Web 框架
- ib_insync - Interactive Brokers API 客户端
- SQLAlchemy - 数据库 ORM
- WebSocket - 实时数据推送

**前端**
- React 19 - UI 框架
- TypeScript - 类型安全
- Vite - 构建工具
- Tailwind CSS - 样式框架

**部署**
- Docker & Docker Compose
- IB Gateway - 官方交易网关

## 快速开始

### 环境要求

- Docker & Docker Compose
- Interactive Brokers 账户
- Node.js 18+ (仅开发时需要)

### 部署步骤

1. **克隆项目**
   ```bash
   git clone https://github.com/qiuyue97/ib_viewer.git
   cd ib_viewer
   ```

2. **配置环境变量**
   ```bash
   cp .env.example .env
   ```
   
   编辑 `.env` 文件，填入您的 IB 账户信息：
   ```env
   IB_ACCOUNT_ID=your_account_id     # 子账户号（可选）
   IB_USERNAME=your_ib_username      # IB 用户名
   IB_PASSWORD=your_ib_password      # IB 密码
   VNC_PASSWORD=your_vnc_password    # VNC 访问密码
   ```

3. **启动服务**
   ```bash
   docker-compose up -d
   ```

4. **访问应用**
   - Web 界面：http://localhost:8100
   - VNC (手动登录)：vnc://localhost:5900

### 前端开发构建

如需单独构建前端：

```bash
# 进入前端目录
cd frontend

# 安装依赖
npm install

# 开发模式
npm run dev

# 构建生产版本
npm run build

# 构建产物在 dist/ 目录
```

## 服务说明

### 容器服务

- **ib-gateway**: IB 官方网关容器，处理 TWS 连接
- **ib-viewer**: 主应用容器（后端 + 前端）
- **watchdog**: 监控容器，在 ib-gateway 重启时自动重启应用
- **autoheal**: 监控容器，ib-gateway 的 healthcheck（探测 :4001）持续失败时自动重启它
  （例如夜间自动重启后卡在登录对话框的情况）

### 端口映射

- `8100`: Web 应用主端口
- `4001`: IB Gateway API 端口
- `5900`: VNC 端口（用于手动登录）

## API 接口

### 资金注入管理

基础地址：`http://localhost:8100/api`

**查询记录**
```bash
curl http://localhost:8100/api/capital
```

**新增记录**
```bash
curl -X POST http://localhost:8100/api/capital \
  -H "Content-Type: application/json" \
  -d '{
    "amount_cny": 100000.00,
    "injected_on": "2024-01-15", 
    "note": "初始入金"
  }'
```

**删除记录**
```bash
curl -X DELETE http://localhost:8100/api/capital/{id}
```

### 收益曲线数据

```bash
# currency 可选 cny（默认）/ usd
curl "http://localhost:8100/api/performance?currency=cny"
```

返回每日 `series`（`d` / `ret_pct` / `pnl` / `nav` / `net_contributed`）与 `summary`
（首次入金日、净入金、累计盈亏、累计收益率、数据截止日 `as_of`）。

## 数据说明

- **现金余额**：分别显示 USD 和 CNH (离岸人民币) 持有量
- **汇率**：自动获取 USDCNH 实时汇率，支持历史数据回退
- **持仓**：显示所有证券持仓，自动转换为人民币估值
- **收益率（上方卡片，实时）**：`(当前总值 − 累计投入) / 累计投入`，另给 XIRR 年化
- **收益曲线（下方卡片，每日）**：`累计收益率 = 累计盈亏 / 累计投入`（分母固定，入金当天不跳台阶），
  口径与上方"总收益"一致；数据为 **T-1**（见下）

## 收益曲线 / Flex 配置

收益曲线的历史每日 NAV 来自 IB Flex Web Service，需一次性配置：

1. IB Client Portal → Performance & Reports → Flex Queries → 新建 **Activity Flex Query**
2. Sections 勾 **Net Asset Value (NAV) in Base**（逐日净值，XML 里是
   `<EquitySummaryByReportDateInBase reportDate total>`，`total` = 本币美元净值）
3. **Breakout by Day? = No**（选 Yes 会把报表撑大 ~15 倍，IB 生成时容易返回
   "1001 请稍后再试"；解析器两种都能吃）
4. **Include Currency Rates? = Yes**（脚本从里面取每日 CNH→USD 汇率）
5. Period 选 **Year to Date** 或 Custom Date Range 覆盖开户至今（单次上限 365 天）
6. Date Format 保持 `yyyyMMdd`；Format = `XML`
7. Settings → Flex Web Service 生成 **token**（有效期约 1 年）
8. 把 token 和 Query ID 填进 `.env`：
   ```
   FLEX_TOKEN=xxxx
   FLEX_QUERY_ID=1234567
   ```
9. 部署后一次性回填（**只需能访问 `gdcdyn.interactivebrokers.com`，不需要 IB Gateway**）：
   ```
   docker compose exec ib-viewer python -m scripts.backfill_nav
   ```

**若服务器访问不了 IB Flex 域名**（部分境内云主机会超时，IB Gateway 本身不受影响）：
在能访问的机器上拉到 Flex XML，再喂给脚本 ——

```bash
# 有 Flex 访问的机器（如本地）：
TOKEN=xxx; QID=1234567
REF=$(curl -s "https://gdcdyn.interactivebrokers.com/Universal/servlet/FlexStatementService.SendRequest?t=$TOKEN&q=$QID&v=3" | grep -oE '<ReferenceCode>[0-9]+' | grep -oE '[0-9]+')
curl -s "https://gdcdyn.interactivebrokers.com/Universal/servlet/FlexStatementService.GetStatement?t=$TOKEN&q=$REF&v=3" -o flex.xml
scp flex.xml root@SERVER:/root/ib_viewer/data/flex.xml
# 服务器（data/ 是挂载卷，容器里能看到）：
docker compose exec ib-viewer python -m scripts.backfill_nav /app/backend/data/flex.xml
```

回填数据全部来自 Flex（NAV + CNH 汇率一起）。之后刷新循环按 T-1 口径自动续写，无需再跑。
`backfill_nav` 幂等，可反复运行（`flex` 行覆盖同日 `snapshot` 行）。

### 每日采集口径（T-1）

上方卡片是实时数据，下方收益曲线是**每日一个点**。为避免频率不一致造成来回抖动，
曲线只统计到**上一交易日**：

- 北京时间每天 **06:00**（美股收盘 ≈ 04–05 点 + 缓冲）之后，把"上一交易日"的净值
  定格写入 `nav_history`，该行之后不再改动。
- 交易日判断见 `backend/us_market_calendar.py`（硬编码 NYSE 全休市日，含 Good Friday、
  感恩节、独立日逢周末顺延等）。**节假日表按年硬编码，覆盖到 2030 年，每年年底补下一年**。
- 因此曲线卡片显示"截至 X 月 X 日"，与上方实时数字相差约一天的盈亏属正常。
- `nav_history` 行 `source` 字段：`flex`（回填，权威）/ `snapshot`（每日快照，`flex` 不被其覆盖）。

## IB Gateway 走代理（可选）

IB Gateway 连 IB 用的是裸 socket（`*.ibllc.com` 的 4000/4001 端口）。部分网络
（如家庭宽带 / 部分境内云主机）会封这些端口，表现为 2FA 能过、但卡在
"Requesting startup parameters"。IB 官方**只支持 SOCKS 代理，不支持 HTTP 代理**。

在 `.env` 里设 `IBGW_SOCKS_PROXY_HOST`：填 `auto` 用 docker 宿主机 IP（代理跟着
宿主机走，不怕网关 IP 变），或填具体 SOCKS 代理地址；留空则直连、行为不变。
原理见 `ib-gateway/startscripts/10-socks-proxy.sh`（gnzsnz `START_SCRIPTS` 钩子，
把 `-DsocksProxyHost` 注入 IBC 的 `java_vm_options`）。

## 登录 / 2FA / 磁盘占用

- **每晚** `AUTO_RESTART_TIME` 到点，IB Gateway soft restart，用 `ibg.xml` 里缓存的
  session token 重连，**不弹 2FA**。
- **每周一次**（IBKR 周末维护后作废 session）下一次重启退化成完整登录，**弹一次 2FA**，
  这是 IB 策略、去不掉。卡在登录弹窗时由 `autoheal`（探测 `:4001`，连续失败自动重启
  ib-gateway）兜底。
- `SAVE_TWS_SETTINGS` 设成 `23:45`——auto-restart 前把 `ibg.xml` 落盘一次即够，
  冷重启（宿主机重启 / autoheal）也能免 2FA 重连。
- `ib-gateway/startscripts/20-tidy.sh` 每次启动清理 `~/Jts` 下 14 天前的
  `launcher.*.log` 与 `ibgateway.*.ibgzenc`（IB Gateway 只进不出的日志/会话快照）。
  镜像升小版本后 `~/Jts/ibgateway/<旧版本>/`（约 240 MB）需手动删。

## 注意事项

1. **账户权限**：确保 IB 账户已开通 API 访问权限
2. **网络连接**：容器需要访问 IB 服务器，确保网络连通
3. **数据安全**：`.env` 文件包含敏感信息，已在 `.gitignore` 中排除
4. **交易模式**：默认连接实盘账户，如需纸上交易请修改 `TRADING_MODE`

## 故障排除

**连接问题**
- 检查 IB 账户状态和 API 权限
- 通过 VNC 端口 5900 访问 TWS 界面进行手动登录

**数据异常**
- 查看容器日志：`docker-compose logs ib-viewer`
- 重启服务：`docker-compose restart`

**构建失败**
- 确保网络连接正常（使用阿里云 PyPI 镜像）
- 清理并重新构建：`docker-compose build --no-cache`

## 许可证

MIT License