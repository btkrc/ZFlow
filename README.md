# ZFlow 匿名行情采集器

采集进程、本机 CLI 和查询 API 共用 SQLite 数据库。仅使用 Coinbase Exchange 公开数据，无交易所密钥或下单功能。CLI 依靠操作系统权限，API 管理写入默认关闭。单个数据目录只运行一个采集进程。

## 本地运行

在项目根目录执行，Python 3.10 以上。Windows 可将下面的 python3 换成已安装的 Python，并把 .venv/bin/python 换成 .venv/Scripts/python.exe。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m unittest discover -s backend/tests -v
(cd frontend && npm ci)
bash dev.sh
```

安装 Node.js 和 npm 后可用 Bash 或 Git Bash 启动。打开 [本地终端](http://127.0.0.1:3000)，按 Ctrl+C 停止。首次打开默认临时查看 BTC-USD，使用匿名 REST 请求，不写入历史。采集进程在无监控时待命。默认库为 `data/local.sqlite`，已有库继续采集已启用的交易对，暂停和移除状态保持不变。

如需持续采集，在另一个终端使用相同的 `ZFLOW_DB`，明确添加需要的交易对。下面以 BTC-USD 为例。

```bash
.venv/bin/python -m backend list
.venv/bin/python -m backend add BTC-USD
.venv/bin/python -m backend status BTC-USD
.venv/bin/python -m backend stats BTC-USD --limit 20
.venv/bin/python -m backend pause BTC-USD
```

只启动采集进程时执行 `.venv/bin/python -m backend run`，可追加 `--seconds 60` 限制运行时长。products 支持传入搜索片段。add 接受交易对代码，宜先用 products 确认可用性，交易所拒绝会留下错误日志。pause、resume、remove 只更新监控状态，服务约每两秒检查，不删除历史。

## 展示资产与监控配置

- `ZFLOW_DEFAULT` 由 API 读取，仅指定展示资产。地址栏的 `?product=ETH-USD` 优先，切换资产不会创建监控。
- `ZFLOW_MONITORS` 是首次创建监控表时的初始列表，默认空。使用逗号分隔，自动去重，数量受 `ZFLOW_LIMIT` 限制。首次执行 list 等本机命令也可能建表。旧库即使为空也不会重新填充。升级时若旧配置仅指定了 ZFLOW_DEFAULT，新建数据库需要另设 ZFLOW_MONITORS 才会自动采集。
- 可以直接导出环境变量，或复制 [.env.example](.env.example) 为本机 `.env`，编辑后在根目录运行下列命令。只加载自己信任的文件，脚本不会自动读取根目录的 .env。独立启动时给采集进程和 API 传入相同配置。

```bash
set -a
source ./.env
set +a
bash dev.sh
```

以下为可选示例，表示默认查看 ETH，并在新库监控 ETH、BTC。实际参数应按对应市场单独设置。

```dotenv
ZFLOW_DEFAULT=ETH-USD
ZFLOW_MONITORS=ETH-USD,BTC-USD
ZFLOW_MINIMUM_ETH_USD=10
ZFLOW_LARGE_SIZE_ETH_USD=20
ZFLOW_LARGE_VALUE_BTC_USD=50000
ZFLOW_DEPTH_FRACTION_BTC_USD=0.05
```

交易对后缀将连字符换成下划线。MINIMUM 是最小成交报价金额，默认 0。LARGE_SIZE、LARGE_VALUE、DEPTH_FRACTION 分别为基础资产数量、报价金额、同侧深度比例，默认均未启用。查询参数优先，传入 minimum=0 可临时取消过滤。过滤影响临时查看的成交列表、订单流过滤结果和图表叠加，不改原始明细、盘口及未过滤的分钟汇总。

## Ubuntu 22.04

以下命令仅供经授权部署时执行。先上传源码及隐藏文件 .env.example。安装脚本可重复执行，保留现有配置和数据。程序位于 /opt/zflow，配置位于 /etc/zflow/collector.env，数据位于 /var/lib/zflow。使用独立的 zflow 用户，配置文件仅允许管理员修改，值使用简单的 KEY=value 格式。

```bash
sudo apt-get install python3-venv
sudo bash deploy/install.sh
sudo systemctl enable --now zflow
sudo systemctl status zflow
sudo journalctl -u zflow -n 100
sudo -u zflow /opt/zflow/manage.sh list
sudo -u zflow /opt/zflow/manage.sh products BTC
sudo -u zflow /opt/zflow/manage.sh add BTC-USD
sudo -u zflow /opt/zflow/manage.sh pause BTC-USD
sudo -u zflow /opt/zflow/manage.sh resume BTC-USD
sudo -u zflow /opt/zflow/manage.sh status BTC-USD
sudo -u zflow /opt/zflow/manage.sh stats BTC-USD --limit 100
sudo -u zflow /opt/zflow/manage.sh remove BTC-USD
```

以上命令使用本机 CLI，安装脚本只安装采集服务，API 需另行启动。系统日志由 journald 管理。更新前备份，执行 sudo systemctl stop zflow，替换源码后重新执行安装脚本并 sudo systemctl start zflow。停机区间记录为缺口。卸载时可以 sudo systemctl disable --now zflow，保留配置和数据。

### 备份、恢复与回滚

从源码根目录执行，目标必须是新的文件，先确认可用空间。

```bash
sudo -u zflow bash deploy/backup.sh /var/lib/zflow/backup-01.sqlite
```

脚本采用 SQLite 在线备份和完整性检查。恢复前停服务，先备份当前库。将已校验备份复制到新的、尚不存在的路径，保证 zflow 用户读写，修改配置中的 ZFLOW_DB 指向该副本后启动并检查 list 和 status。不要覆盖现有数据库或混用 WAL 文件。升级会自动增加新表、索引及成交关联字段，旧记录缺失的来源和关联保持未知。回滚时恢复之前的程序和升级前备份副本，保留新库以免丢失升级后的数据。

## 参数与数据语义

- ZFLOW_LIMIT 默认 3。ZFLOW_INTERVAL 是聚合深度采样间隔，默认 5 秒，按收到消息时的本地时间触发。ZFLOW_QUEUE 为每市场队列消息上限，另限原始消息约 32 MiB，不含解析对象。磁盘余量低于 ZFLOW_RESERVE_MB 或数据库文件组达到 ZFLOW_CAP_MB 时告警并暂停。
- 定时 L3 默认 1800 秒。ZFLOW_TRIGGER_QUOTE 默认 0，表示关闭事件触发。正值按报价资产金额匹配单笔新增成交或单次档位数量变化的绝对名义金额。按交易对覆盖见 .env.example。多个事件合并，预算不足的触发不会积压。
- 所有市场共用滚动一小时 L3 预算，默认 8、最大 12 次，跨市场至少间隔 30 秒，单市场冷却默认 600 秒、最低 300 秒。失败占用预算。403 或 429 至少暂停采集器 REST 一小时。不同数据库不共享预算，不要在同一出口重复运行实例。
- backend/coinbase.py 负责公开协议，models.py 定义精确模型，orderbook.py 独立维护聚合档位，原逐单模型仅留作扩展。collector.py 管理连接、心跳、退避、队列与采样。storage.py 管理 SQLite WAL、压缩原始消息、成交去重、缺失区间和统计。
- events 保存原始 WebSocket 消息，depth 为 L2 聚合深度，samples 为独立 L3 观察及失败记录。压缩字段用 zlib，解压后为 JSON。gaps 的恢复时间只代表 L2 新快照，holes 独立记录成交缺号。服务停止期间也保留开放缺口。没有序列的 L2 不保证检测所有丢包。
- trades 按市场和成交号去重。last_match 是最近成交基线，按交易所时间入库，不当作新到达成交反复计数。stats 统计最近 1 至 1000 笔，方向分别为主动方、挂单方、主动方。缺 ID 的成交只参与有证据的分组。统计可能截断订单，不能解释为完整生命周期。
- status 提供近一小时每市场消息量、压缩有效载荷增长、档位数、队列及盘口处理线程 CPU 时间，另列最近采样和缺口。共享索引、WAL、成交表、解析、写盘及网络开销不按市场比例估算。整进程评估应每市场独立建库运行。
- 本阶段没有自动删除历史。定期检查容量，留出备份空间。长期分段归档和清理策略仍待实施。

## 第二阶段本机查询

先用采集命令建立数据库。各终端设置相同的 ZFLOW_DB，以下命令在项目根目录执行。运行时依赖见 requirements.txt，测试另需 requirements-test.txt。服务不自动读取 .env 文件。

```bash
.venv/bin/python -m backend.rollup
.venv/bin/python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000 --workers 1
```

首行是可选的增量汇总，持续处理时在独立终端追加 --watch。Windows 使用 .venv/Scripts/python.exe。访问 [接口文档](http://127.0.0.1:8000/docs) 和 [OpenAPI 定义](http://127.0.0.1:8000/openapi.json)。仅绑定回环地址，读接口无认证，不直接暴露公网。默认不授权跨域，可用 ZFLOW_ORIGINS 指定逗号分隔的可信来源。全进程每分钟 120 次，一次处理一个查询，繁忙返回 503。

### 调用示例

```bash
curl "http://127.0.0.1:8000/api/v1/flow?product=BTC-USD&period=5m&minimum=10&large_value=50000"
curl "http://127.0.0.1:8000/api/v1/research?product=ETH-USD&period=4h&large_size=20&view=structures"
curl "http://127.0.0.1:8000/api/v1/simulate?product=BTC-USD&side=buy&unit=quote&amount=100"
curl "http://127.0.0.1:8000/api/v1/agent/market?exchange=coinbase&product=BTC-USD&period=1h&large_value=10000&minimum=10&limit=5"
```

历史分析需要先采集相应时段的数据。金额用交易对报价资产计，数量用基础资产计。精确小数返回字符串。start 和 end 为 UTC Unix 秒，包含起点、排除终点。period 支持 1m、5m、15m、1h、4h、24h、7d、30d，默认 1h。最长 30 天。bucket 为整分钟倍数的秒值，按 UTC 对齐。limit 默认 20、最大 100，offset 最大 50000。

| /api/v1 下的路径 | 用途 |
| --- | --- |
| /exchanges、/products、/monitors、/health、/integrity | 本地目录、监控、检查点与缺口。products 可选 remote=true 获取公开目录并缓存一小时 |
| /trades、/flow、/minutes | 逐笔、主动订单及累计量差、增量分钟汇总 |
| /book、/snapshots、/heatmap | 最近持久化帧叠加后续 L2 更新，历史返回每侧最近 100 档，每页最多 20 帧 |
| /liquidity、/liquidity/history、/simulate | 流动性、深度变化及本地模拟，支持 base 和 quote |
| /orders/{order_id}、/research | 按订单 ID 查观察和成交，或用 view 选择 orders、structures、candidates、disappearances、all |
| /agent/market | 汇总、最多五笔成交证据、各类最多三条研究样本、数据覆盖与局限 |

仅 POST /monitors/{product}/{action} 修改监控。action 为 add、pause、resume、remove。需在 API 进程设置至少 24 字符的随机 ZFLOW_ADMIN_TOKEN，并通过 Authorization 请求头传入 Bearer 凭据。凭据只用于本机管理，不传给交易所。

### 计算口径与边界

- large_size、large_value、depth_fraction 分别匹配数量、名义金额和同侧总数量占比，任一满足即可。仅盘口使用占比。无阈值时不擅自判定大单。按交易对配置的环境变量见 .env.example，查询参数优先。
- side 表示成交主动方向，CVD 为窗口内主动买量减卖量，net_quote 为主动买额减卖额。过滤先于主动订单归并，成交分布键 k 表示金额在 10 的 k 次方至 k+1 次方之间，左闭右开。mean_move_vs_previous 是相对前一笔可见成交的平均价格变动，不代表因果。频率分母为请求的总秒数。分桶不补空窗，所有统计只反映已观察样本，需结合 integrity 使用。
- 深度范围和相对价差均返回比例。历史相邻帧在 15 秒内且没有已知中断，同侧总量至少减半时记录 rapid_depth_loss。模拟按可见档位吃单，冲击相对对手方最优价。查看 ts 和中断情况，历史结果不能当作实时保证。
- 成交及 L3 按交易所时间，L2 和中断按本地接收时间。L3 只用于时点观察。每侧距离中间价最近 64 单中，筛选共同中心偏离中间价不超过 0.5%、数量接近 1 至 4 倍或倒数的双边报价，保留层数最多的一组。数量比较容差 5%。相邻结构层数、距离和数量相似才推断迁移。观察跨度不保证连续存在。
- 大单首次达到阈值后，在本窗口内持续跟踪同 ID。相邻采样相距超过一小时或跨已知连接缺口时不做跨帧推断。相近数量、同侧且有新 ID 才考虑迁移或补单。补单还要求原订单有实际关联成交且新价距离不超过 0.25%。候选可能重叠。撤销量和终态未知，候选统计不证明真实撤单、主体身份或操纵。
- 明细单次最多扫描五万笔，L3 最多 100 帧、压缩合计 16 MiB，计算设置十秒检查预算。超限缩短区间。长窗口用 /minutes 或为 Agent 预建汇总。降级结果注明限制，不把未计算的过滤、主动订单或候选值写成零。
- 可选汇总仅新增 zflow_minute 和 zflow_progress 两表，每批 5000 笔，按追加行号增量计算，边界和新尾部按逐笔合并。依赖第一阶段只追加成交、补偿只更新关联信息的约定。若外部操作重写历史或重排行号，须重建汇总。回退前先备份，停汇总及查询进程，旧采集器可以忽略这两张表。

## 第三阶段本机研究终端

先在项目根目录按前文启动采集与查询进程。API 和采集进程使用相同的 ZFLOW_DB。历史研究只需已有的 SQLite 数据和 API。前端不保存数据库，不连接交易所长连接。

在 frontend 目录使用 Node.js 22.18 以上及 npm 执行以下命令。

```bash
npm ci
npm run check
npm test
npm run dev
```

浏览器打开 [本地终端](http://127.0.0.1:3000)。生产构建可单独执行 npm run build 和 npm start。默认转发到 http://127.0.0.1:8000，若使用其他本地 API 地址，在启动开发服务或生产构建前设置 ZFLOW_API_ORIGIN，只填协议、主机及端口。开发和生产启动脚本只绑定回环地址。没有对外部署。未来部署至 Vercel 需独立可达且受保护的 HTTPS API，不应直接公开当前本机读接口。

### 使用说明

- 点击左上交易对或监控管理，按基础资产、报价资产、交易对筛选。默认采用本地列表，按需刷新 Coinbase 公开目录。临时查看通过公开 REST 获取成交及统计，不启动历史采集。监控操作需要在 API 进程配置 ZFLOW_ADMIN_TOKEN，凭据仅在弹窗内输入，不写入本地存储。移除监控不删除历史。
- 支持在地址栏指定 product 查询参数，例如 /?product=BTC-USD。最新模式约每 10 秒检查采集状态，启用监控且近期写入才视为活跃。历史库自动定位最后检查点。时钟菜单可选择本地历史截止时间并返回最新。当前市场统计不回填历史 24 小时指标。回放不会触发重新采集。
- 时间周期控制查询窗口。图表每页最多 24 帧，前后翻页，横轴表示实际帧时间。播放与拖动仅改变图表回放位置，统计和订单簿沿用查询窗口。回放不还原逐订单序列。热力图每侧最多 100 档，纵向分箱显示该像素区段的最大档位量，浅色线为中间价，成交圆点区分主动方向。强度按当前可视量分布缩放，买卖墙突出可视量前约 2% 的档位。橙色条纹表示已知中断或异常帧间隔。每页成交叠加限制为最近 1000 笔，受扫描上限影响，无法保证完整覆盖。
- 聚合订单簿支持数量单位、价格分组与档数。买价向下分组、卖价向上分组，金额按原价逐档相乘并累加。大额条件适用于当前窗口的单笔成交、聚合价档以及独立三级订单，各自单列。最小成交金额过滤作用于成交流与图表，不改变原始明细和盘口。
- 做市研究展示对称层、单个大额订单、不再可见的观察、疑似补单、迁移及撤单候选。选择订单 ID 查看原始公开成交与独立快照。原始消息按接收时间最多扫描最近一万条成交类消息，接口标注截断。订单 ID 不代表账户。
- 系统状态页显示近期心跳、事件速率、缺口、磁盘、数据库及进程指标。采集器每约 10 秒覆盖写入单行 collector_runtime 表，停止时报告最终状态。旧库无此表也能读取。旧采集器可忽略新表，回滚无需修改原数据。采集进程状态过期时显示未知。

新增查询路径均使用 /api/v1 前缀。system 提供本机状态，public 提供缓存的临时行情，terminal 提供窗口内的盘口、成交、档位变化及采样记录，replay 提供回放帧和成交叠加。orders 路径增加 raw_events。价格图使用 [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/)。

## 公开发布与许可证

ZFlow 自有代码按 [GNU AGPL 第 3 版](LICENSE)（`AGPL-3.0-only`）发布。修改后通过网络提供交互服务时，须向远程用户显著提供免费获取对应版本完整源代码的途径。依赖保留各自许可，详见[第三方许可说明](THIRD_PARTY_NOTICES.md)。

公开前核对 Git 候选文件与暂存内容。只发布源码、示例配置和锁文件，勿上传本地配置、密钥、数据库、日志、构建产物或整份工作目录压缩包。忽略规则无法移除已跟踪文件或历史记录。
