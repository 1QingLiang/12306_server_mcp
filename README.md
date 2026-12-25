# 火车票助手 · Railway MCP + Web 控制台

一个开箱即用的 12306 余票查询 / 监控 / 抢票小工具：
对外是 **MCP（Streamable HTTP）服务**，同时自带一个 **单页 Web 控制台**（`/railway/`）——不用登录、不用配令牌，打开就能用。

> 仅用于个人学习与自用。数据来自铁路 12306 公开页面，不含候补下单、代付，也不保证抢到票。请遵守 12306 的用户协议，不要用于倒票、代抢等违规用途。

## 功能

- **查票**：按出发地 / 目的地 / 日期 / 席别 / 时段 / 车次筛选，看余票与参考价，支持同城站、按车站名加“站”限定。
- **监控**：每 15 分钟查一次，可设置 起止时间、车次（逗号分隔，或 高铁/动车/城际）、最高价；支持“定时开枪”（`fire_at`，到点才开始抢）。
- **自动抢票**：查到符合条件的余票就自动下单（每 2 分钟一轮），成功后任务变「已下单」并自动停止；遇到“未完成订单”/结果未知会立刻停并提示。
- **兜底（fallback）**：勾选「没座随机出票/候补」后，所选席别无票会自动改买同车次其它有票席别（不指定座位）；全部无票则停任务并提示去 12306 手动候补。
- **选座 / 选铺**：一等座/二等座/商务座 可选字母（A/B/C/D/F，可多选，上限=乘客数）；硬卧/二等卧 可选 下铺/中铺/上铺 数量；软卧/一等卧/动卧 可选下铺/上铺；还可以勾「优先分配静音车厢」。
- **12306 账号**：扫码绑定本人账号（Cookie 存本地），可查常用联系人、未完成订单，可直接下单（下单后需本人到 12306 支付）。
- **通知**：**下单成功**（已抢到，待支付）或 **无票需候补**（全部席别无票，提醒去 12306 提交候补并及时支付）时，推送钉钉 / 飞书群机器人（Webhook 在总览页“通知”卡片里填）。
- **MCP**：20+ 个工具，可直接接给支持 MCP 的 AI 助手。

## 存储：不需要数据库服务器

所有数据（任务、监控快照、账号 Cookie、通知去重记录等）都存在**本地一个 SQLite 文件**里，用的是 Python 自带的 `sqlite3`，**不用安装任何数据库**，也不用建库建表——首次启动自动创建。

```
DB_PATH=./tasks.db        # 默认就在当前目录；容器里一般是 /data/tasks.db
HOOK_FILE=./hooks.json    # 通知配置（可选；Web 页面上配置后会写这里）
```

备份 / 迁移 = 拷贝这个 `.db` 文件即可。

## 快速开始

### 方式 A：本机直接跑（Python 3.12+）

```bash
pip install -r requirements.txt
uvicorn service:app --host 0.0.0.0 --port 8000 --no-access-log
```

然后打开：`http://127.0.0.1:8000/railway/`（**无需令牌**）

### 方式 B：Docker

```bash
docker build -t railway-mcp .
docker run -d --name railway -p 8000:8000 -v railway-data:/data railway-mcp
```

### 方式 C：docker compose

```bash
docker compose up -d --build
```

### 放到公网（可选）

建议套一层 HTTPS 反代（Caddy / Nginx / Cloudflare），把 `/` 或 `/railway/` 转发到 `127.0.0.1:8000`。
**注意：这个版本是免登录的**，放公网等于所有人都能用你的实例（包括用你的 12306 绑定下单）。想要私用就把实例放在内网、加 Basic Auth，或在反代层加访问控制。

## Web 控制台

`/railway/` 单页，五个页签：

| 页签 | 干什么 |
|---|---|
| 总览 | 查票通道 / 12306 账号 / 监控节奏 / 通知状态；点“通知”卡片配置钉钉、飞书 Webhook |
| 账号 | 扫码绑定 12306、看登录状态、常用联系人、未完成订单、解绑 |
| 查票 | 查车次余票、看经停详情、一键“加入监控” |
| 监控 | 三栏：左=操作日志，中=搜索车次/结果/创建任务，右=候选池（选车次 → 选席别 → 选座/铺位）+ 抢票任务列表（点任务展开操作） |
| 下单 | 手动预览订单 → 确认下单（需先绑定账号） |

## MCP 接入

- 地址：`http://<host>:8000/mcp`（Streamable HTTP，**无需 Authorization 头**）
- 工具：`query_trains`、`train_details`、`sale_time`、`create_task`、`update_task`、`list_tasks`、`get_task`、`pause_task`、`start_task`、`cancel_task`、`service_status`、`account_login_start`、`account_login_poll`、`account_status`、`account_logout`、`account_passengers`、`account_pending_orders`、`order_prepare`、`order_confirm`、`official_login_guide`

## Web API（给前端 / 脚本用）

同样是免鉴权 JSON 接口（`/railway/api/...`）：

`status` · `trains/query` · `trains/details` · `trains/sale_time` · `tasks`(GET/POST) · `tasks/{id}` · `tasks/{id}/start|pause|cancel|update` · `account/status|passengers|pending_orders|login/start|login/poll|logout` · `orders/prepare|confirm` · `notify`(GET/POST) · `notify/test`

## 目录结构

```
service.py     MCP 工具 + Web API + 任务调度（FastMCP / Starlette）
rail.py        12306 余票查询（含缓存、限流退避）
details.py     车次经停、席别解析
account.py     12306 扫码登录、Cookie 存储
order.py       下单链路（submitOrderRequest → confirmSingleForQueue → 轮询结果）
notify.py      钉钉 / 飞书 Webhook 推送
webui.py       单页控制台（内联 HTML/CSS/JS）
test_*.py      单元测试（mock 12306，不会真的下单）
```

## 测试

```bash
python -m unittest -q
```

全部用 mock 的 HTTP 传输，不会访问真实 12306，也不会真的下单。

## 注意

- 12306 有风控与频控：查得太勤会被临时限制（程序里有退避）。**自动抢票要谨慎，失败/结果未知时先到 12306 核对“未完成订单”**。
- 抢到票只是「已提交订单」，**必须本人到 12306 完成支付**才算成功；未支付订单会挡住后续下单。
- 本项目不实现 12306 候补下单（需要人证核验与预付款）。
- 请自行评估合规风险，因使用本工具产生的任何后果由使用者自负。
