# ZFlow

ZFlow 是一个开源的现货市场微观结构分析平台。它将实时订单簿、逐笔成交与低频逐单快照放在同一研究终端中，帮助你观察流动性如何变化、主动买卖如何影响价格，以及大额挂单在不同采样时刻的状态。应用程序和 AI Agent 也可以通过 REST API 查询分析结果与原始证据。

ZFlow 仅使用公开行情，**无需交易所账户、实名认证或 API Key**。平台不接入钱包，不发送交易指令。

## 核心特性

| 功能 | 可以研究的问题 |
| --- | --- |
| 实时订单簿 | 最优买卖价、价差和累计深度如何变化？可按价格分组，在基础资产数量与报价金额之间切换。 |
| 订单流分析 | 主动买卖各成交了多少？对比逐笔成交与主动订单聚合统计，查看累计成交量差（CVD）、成交净额和大额成交占比。 |
| 流动性可视化 | 哪些价位积累了流动性？在历史热力图上叠加成交、回放深度变化，并查看已知数据缺口。 |
| 大额订单追踪 | 同一订单 ID 在哪些快照中出现过？查看首次观察量、最近剩余量及可关联的成交记录，区分单笔挂单与聚合价档。 |
| 做市行为研究 | 多层报价是否围绕共同中心分布？检查数量比、距离比、观察跨度，以及疑似补单、迁移或撤单的匹配依据。 |
| 市价成交模拟 | 在当前或历史可见盘口上，指定方向和数量或金额，估算成交均价、价格冲击、消耗档数与未满足的需求。 |
| AI Agent 集成 | 用一次查询获取市场摘要、成交证据、研究候选和数据覆盖情况，再按订单 ID 追查细节。 |

## 支持的交易所

| 交易所 | 市场 | 实时频道 | REST 数据 |
| --- | --- | --- | --- |
| Coinbase Exchange | 现货 | `level2_batch`、`matches`、`heartbeat` | 交易对目录、市场统计、公开成交、Level 3 订单簿快照 |

Coinbase Exchange 是当前首个且唯一已接入的交易所。项目通过独立的[交易所适配层](backend/coinbase.py)将行情转换为[统一数据模型](backend/models.py)。新增交易所可复用分析逻辑，接入前仍需验证其成交方向、订单标识和订单簿同步规则。

## 快速开始

准备 Python 3.10 或更高版本、Node.js 22.18 或更高版本、npm 和 Bash。以下命令从项目根目录执行。Windows 用户可使用 Git Bash，将 `python3` 换为 `python`，将 `.venv/bin/python` 换为 `.venv/Scripts/python.exe`。

### 1. 安装并启动

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
(cd frontend && npm ci)
bash dev.sh
```

打开[研究终端](http://127.0.0.1:3000)或[交互式 API 文档](http://127.0.0.1:8000/docs)。`dev.sh` 同时启动采集器、API 和前端开发服务器，按 `Ctrl+C` 停止。

**首次启动默认临时查看 BTC-USD，监控列表为空。** 临时查看仅请求公开统计和近期成交，不写入历史。要使用实时深度、订单流和回放功能，请添加持续监控。

### 2. 开始记录一个市场

在另一个终端中进入项目根目录，使用相同的数据库配置。以下示例先查询交易对，再启用监控。

```bash
.venv/bin/python -m backend products BTC
.venv/bin/python -m backend add BTC-USD
.venv/bin/python -m backend list
.venv/bin/python -m backend status BTC-USD
```

采集器会自动读取监控变更。收到首个聚合快照后即可查看盘口，历史回放随采集时间逐步积累。重启后会恢复已启用的监控。

| 操作 | 命令 |
| --- | --- |
| 查看最近 20 笔成交的统计 | `.venv/bin/python -m backend stats BTC-USD --limit 20` |
| 暂停采集 | `.venv/bin/python -m backend pause BTC-USD` |
| 恢复采集 | `.venv/bin/python -m backend resume BTC-USD` |
| 移除监控并保留历史 | `.venv/bin/python -m backend remove BTC-USD` |

本机命令行依赖操作系统权限。通过网页管理监控需要单独启用 API 管理凭据。

## 如何解读数据

ZFlow 将不同来源的证据分开呈现。以一笔大额买单从盘口消失为例：

- **已验证事实**：公开成交消息记录了成交价格、数量及方向。有相同 `maker_order_id` 的成交可以归入该挂单，有相同 `taker_order_id` 的多笔成交可以归入同一主动订单。
- **快照观察**：某个订单 ID 在前一帧可见，后一帧未见。Level 2 的价档数量是该价格的聚合量，单个订单的可见数量来自 Level 3 快照。
- **确定性计算**：在指定窗口内对已观察成交求和。CVD 等于主动买入量减主动卖出量，成交金额净差不能解释为外部资金净流入。
- **算法推断**：结合相邻有效快照中的价格、数量、时间和关联成交，筛选疑似撤单、迁移或补单候选。
- **未知状态**：缺少逐单事件时，无法确认消失原因、完整生命周期或账户归属。相似报价也无法证明同一主体或操纵行为。

## 系统架构

| 组件 | 职责 |
| --- | --- |
| [适配器](backend/coinbase.py)与[采集器](backend/collector.py) | 订阅公开 WebSocket 行情，重建聚合盘口，处理心跳、重连、成交补偿与低频快照采样。 |
| [存储](backend/storage.py)与[分钟汇总](backend/rollup.py) | 使用 SQLite WAL 批量保存压缩消息、成交、深度、快照和缺口。可按新增成交增量汇总。 |
| [分析](backend/analytics.py)与[行为研究](backend/patterns.py) | 使用 Decimal 计算价格、数量及金额，按时间窗口分析订单流、流动性与候选行为。 |
| [查询 API](backend/api.py) | FastAPI 通过独立只读事务查询数据。监控管理写入需要认证。 |
| [研究终端](frontend/app) | Next.js、TypeScript、Canvas 和 Lightweight Charts 展示实时与历史数据，通过同源代理访问 API。 |

每个持续监控的市场由采集器维护行情连接。前端最新模式约每 10 秒刷新一次，多个访问者共享已采集数据。临时行情和交易对目录按需通过 API 请求公开 REST 接口。

## 配置

完整参数、单位及范围见 [.env.example](.env.example)。可以直接导出环境变量，也可以将模板复制为本机 `.env` 后编辑。根目录的 `.env` 需要手动加载，已有私有配置时请保留原文件。

```bash
# 仅首次创建，避免覆盖已有配置
test -f .env || cp .env.example .env
# 编辑后，仅加载自己信任的文件
set -a
source ./.env
set +a
bash dev.sh
```

### 展示与采集

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `ZFLOW_DB` | `data/local.sqlite` | 采集器、命令行、汇总进程和 API 共享的数据库路径。 |
| `ZFLOW_DEFAULT` | `BTC-USD` | 终端默认展示资产。地址栏 `?product=ETH-USD` 可覆盖，不会添加监控。 |
| `ZFLOW_MONITORS` | 空 | 首次创建监控表时启用的交易对，多个用英文逗号分隔。 |
| `ZFLOW_LIMIT` | `3` | 同时启用的监控数量上限。 |
| `ZFLOW_INTERVAL` | `5` | 聚合深度快照的最小间隔，单位为秒。 |
| `ZFLOW_L3_SECONDS` | `1800` | 单个市场的 Level 3 定时采样间隔，单位为秒。 |
| `ZFLOW_TRIGGER_QUOTE` | `0` | 按成交或价档变动金额触发采样，0 表示关闭事件触发。 |
| `ZFLOW_L3_BUDGET` | `8` | 同一数据库内各市场共享的滚动一小时采样请求上限。 |
| `ZFLOW_L3_COOLDOWN` | `600` | 同一市场两次 Level 3 请求的最短间隔，单位为秒。 |

首次执行 `list` 等本机命令也可能创建监控表。已有数据库始终使用持久化的监控状态，即使列表为空也不会重新初始化。

定时采样与事件采样共享预算，失败也计次。跨市场请求至少间隔 30 秒，触发事件不保证立即获得快照。

### 按交易对设置分析阈值

以下为可选示例。变量后缀使用大写交易对代码，并将连字符换成下划线。

```dotenv
ZFLOW_MINIMUM_ETH_USD=10
ZFLOW_LARGE_SIZE_ETH_USD=20
ZFLOW_LARGE_VALUE_BTC_USD=50000
ZFLOW_DEPTH_FRACTION_BTC_USD=0.05
```

示例对 ETH-USD 使用 10 美元的最小成交金额和 20 ETH 的大额数量阈值。对 BTC-USD，名义金额达到 50,000 美元或挂单量达到同侧深度的 5% 即满足相应大额条件。深度占比仅用于盘口分析。

默认不启用这些阈值。查询参数优先，`minimum=0` 可临时取消金额过滤。过滤不改变原始成交、订单簿或未过滤的分钟汇总。

### 访问控制

- `ZFLOW_ADMIN_TOKEN` 是本机管理凭据，独立于交易所。使用至少 24 个字符的随机值，通过安全环境变量传给 API。未配置或长度不足时禁止 HTTP 管理写入。
- `ZFLOW_ORIGINS` 指定允许跨域访问的来源，多个用英文逗号分隔。默认不开放跨域，同源代理无需配置。
- 读接口默认无认证。请将服务限制在可信网络内，远程访问时在入口配置 HTTPS 与访问控制。不要将管理凭据放进前端公开变量或提交到仓库。

## REST API 与 AI Agent

本机 API 前缀为 `http://127.0.0.1:8000/api/v1`。完整参数见 [Swagger UI](http://127.0.0.1:8000/docs) 和 [OpenAPI 定义](http://127.0.0.1:8000/openapi.json)。

```bash
API=http://127.0.0.1:8000/api/v1

# 查询最近 5 分钟的订单流，保留原始与过滤后统计
curl "$API/flow?product=BTC-USD&period=5m&minimum=10"

# 按可见卖盘模拟使用 100 USD 买入
curl "$API/simulate?product=BTC-USD&side=buy&unit=quote&amount=100"

# 查询最近 4 小时的对称报价候选
curl "$API/research?product=BTC-USD&period=4h&view=structures"

# 获取供 AI Agent 使用的结构化市场摘要
curl "$API/agent/market?exchange=coinbase&product=BTC-USD&period=1h&large_value=50000&limit=5"
```

Agent 可先检查 `integrity` 中的窗口中断、市场待补成交编号和快照覆盖情况，再读取 `data` 中的统计与候选依据。遇到降级结果时，应保留接口返回的限制说明，将未计算的字段视为未知。需要复核关联时，可调用 `GET /orders/{order_id}` 查看成交、快照观察和可用的原始消息。

| 用途 | 路径（默认 GET） |
| --- | --- |
| 交易所、市场与临时行情 | `/exchanges`、`/products`、`/public` |
| 监控管理 | `/monitors`、`POST /monitors/{product}/{action}` |
| 终端、盘口与历史回放 | `/terminal`、`/book`、`/snapshots`、`/heatmap`、`/replay` |
| 成交与订单流 | `/trades`、`/flow`、`/minutes` |
| 流动性与模拟 | `/liquidity`、`/liquidity/history`、`/simulate` |
| 订单研究与 Agent | `/orders/{order_id}`、`/research`、`/agent/market` |
| 健康、资源与数据覆盖 | `/health`、`/system`、`/integrity` |

监控写入支持 `add`、`pause`、`resume`、`remove`，请求头使用 `Authorization: Bearer <管理令牌>`。

时间窗口支持 `1m`、`5m`、`15m`、`1h`、`4h`、`24h`、`7d`、`30d`，也可用 UTC Unix 秒指定 `start` 和 `end`，包含起点、排除终点。精确小数以字符串返回。分页使用 `limit` 和 `offset`，不同接口有独立上限。

## 部署指南

### 分开运行各组件

同一数据库只运行一个采集进程。以下命令分别在独立终端执行，使用相同的 `ZFLOW_DB`。先启动采集器建立数据库。已运行 `dev.sh` 时无需重复启动。

```bash
.venv/bin/python -m backend run
.venv/bin/python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1
.venv/bin/python -m backend.rollup --watch
```

采集命令可追加 `--seconds 60` 限时运行。分钟汇总进程可选，去掉 `--watch` 只处理当前积累的成交。

### Ubuntu 22.04 与 systemd

在包含 `.env.example` 的源码根目录运行[安装脚本](deploy/install.sh)。脚本创建独立的 `zflow` 用户，安装采集服务并保留已有配置。API、前端和分钟汇总需要单独运行。

```bash
sudo apt-get install python3-venv
sudo bash deploy/install.sh
# 启动前核对 /etc/zflow/collector.env
sudo systemctl enable --now zflow
sudo systemctl status zflow
sudo journalctl -u zflow -n 100
sudo -u zflow /opt/zflow/manage.sh list
```

程序位于 `/opt/zflow`，默认数据目录为 `/var/lib/zflow`。独立启动 API 时应使用同一数据库的绝对路径。更新前先备份并停止服务，再用新版本运行安装脚本并启动服务。

### 前端

在 `frontend` 目录执行 `npm ci`、`npm run build` 和 `npm start`。独立启动开发服务器可使用 `npm run dev`。本地脚本绑定回环地址。

若将前端部署至 Vercel，将项目根目录设为 `frontend`，在 Production 环境配置以下服务端变量后重新构建。前端托管环境不运行持续采集任务。

| 变量 | 用途 |
|---|---|
| `ZFLOW_API_ORIGIN` | 受保护的 HTTPS 后端根地址，不附加 `/api/v1` |
| `ZFLOW_WEB_TOKEN` | 由后端认证层签发的独立只读令牌，仅填写原值，不含 `Bearer ` 前缀 |
| `ZFLOW_VIEW_PASSWORD` | 站点访问密码，至少 16 个字符，建议使用随机生成的独立密码 |

两个凭据均应设为敏感变量，不使用 `NEXT_PUBLIC_` 前缀。通过 HTTPS 打开站点，在登录页输入访问密码即可。签名 Cookie 有效期为 30 天，设置了 HttpOnly、Secure 和 SameSite=Lax。点击“退出登录”会清除当前浏览器的会话。修改访问密码或只读令牌并重新部署后，旧会话在新部署上失效。

单个服务实例在 10 分钟内对同一来源最多允许 5 次登录失败，所有来源合计最多 50 次。计数保存在内存中，冷启动会重置，多实例不共享。需要跨实例统一限频时，可在托管平台为 `POST /auth/login` 增加限频规则。

Next.js 仅代理页面所需的 GET 接口，浏览器不会获得后端令牌。后端入口需另行校验只读令牌并阻止管理路径，仓库自带的本地 API 默认不提供此生产认证层。请勿将管理凭据用于只读代理。`dev.sh` 使用本机回环 API，保留本机管理功能。

### 备份与恢复

Ubuntu 安装环境可从源码目录运行[在线备份脚本](deploy/backup.sh)。目标文件必须尚不存在，脚本会检查备份完整性。

```bash
sudo -u zflow bash deploy/backup.sh /var/lib/zflow/backup-01.sqlite
```

恢复时停止访问该库的服务，保留原库，将已校验备份复制到新路径，确认服务用户有读写权限。更新各进程的 `ZFLOW_DB`，再启动并核对监控列表与检查点。不要将旧库的 WAL 文件与恢复副本混用。

## 已知限制

- **数据覆盖**：Level 2 批量更新没有连续的逐单序列。断线后重新订阅并记录缺口，REST 可尝试补回缺失成交，无法补回中断期间的完整盘口。缺失订单 ID 的成交仅参与有证据支持的统计。
- **时间与采样**：成交与 Level 3 观察使用交易所时间，聚合深度使用本地接收时间。热力图回放聚合盘口，无法还原精确逐单事件。模拟只考虑可见深度，不含手续费和其他市场的流动性，不保证实际成交。
- **查询规模**：单次窗口最长 30 天，成交明细扫描上限 5 万笔。长窗口可使用分钟汇总。Level 3 研究单次最多处理 100 帧、16 MiB 压缩数据。回放每页最多 24 帧，每侧 100 档，成交叠加最多 1,000 笔。
- **资源与存储**：API 单进程每分钟最多 120 次请求，繁忙时可能返回 503。数据库文件组默认软上限为 30,000 MB，磁盘预留 2,048 MiB。触及限制时暂停采集，不自动删除历史。长期运行需自行规划备份和容量。

## 开发与测试

```bash
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m unittest discover -s backend/tests -v
(cd frontend && npm run check && npm test && npm run build)
```

## 版本更新

查看[更新日志](CHANGELOG.md)，了解已发布版本的功能和修复，以及尚未发布的变更。

## 开源协议

ZFlow 自有代码采用 [GNU AGPL 第 3 版](LICENSE)（`AGPL-3.0-only`）。修改后通过网络提供交互服务时，须向远程用户显著提供免费获取对应版本完整源代码的途径。第三方依赖保留各自许可，详见[第三方许可说明](THIRD_PARTY_NOTICES.md)。

图表使用 [TradingView Lightweight Charts™](https://www.tradingview.com/)。
