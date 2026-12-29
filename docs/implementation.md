# 首版实现进展

D1 的范围和契约已获确认，D2 的 OpenCode 本地工具闭环已通过。本页记录首版服务代码的实际覆盖范围，不把原型视为交付验收。

## 已实现的基础

| 工作项 | 已落地 | 尚缺 |
| --- | --- | --- |
| W1.01 身份 | 数据库中的 Tenant、Account 与启停状态，可从 Key 解析归属 | 管理端登录、角色和管理 API |
| W1.02 虚拟 Key | 只保存带 pepper 的 HMAC 摘要与显示前缀；到期、吊销、轮换；明文只在创建时返回 | 管理 API、并发幂等与跨实例吊销时效验证 |
| W1.03 模型授权 | Key 与模型别名的显式授权，`/v1/models` 按 Key 过滤，未授权模型调用出站前拒绝 | 租户层授权、控制台、完整权限审计 |
| W3.01 请求事实 | 出站前在数据库保存请求和尝试、价格版本；完成后记录状态和原始 usage。缺失或不完整用量进入 pending | 异常恢复、持久缓冲、跨进程账务任务 |
| W3.02 计价与账本 | 独立价格版本、互斥 Token 类别计价、12 位半偶数舍入；配置价格版本后，Chat 终态与用量事件、账本在同一事务保存；事件按版本幂等入账，高版本追加差额 | 真实供应商价格生效规则、后台补记与对账、冲正管理流程 |
| W3.04 消费汇总 | 内部函数按账户、币种和 Key 汇总账本，待核对次数另列 | 授权管理 API、时间筛选、导出与前端 |
| W2 Chat 路线 | D2 代码可在数据库模式鉴权并保存请求事实，保留 Chat 文本、SSE 和工具往返 | Responses、Messages、Chat → Messages 桥接及完整协议回归 |

数据库模型见 [`gateway/store.py`](../gateway/store.py)，账本规则见 [`gateway/billing.py`](../gateway/billing.py)，迁移见 [`0001 身份与事实`](../migrations/versions/0001_identity_facts.py)、[`0002 账本`](../migrations/versions/0002_billing.py)和[`0003 请求价格快照`](../migrations/versions/0003_request_price_snapshot.py)。PostgreSQL 使用 `postgresql+psycopg://...` 连接，密码通过本地环境或密钥管理提供。当前自动化测试使用临时 SQLite 文件验证同一套 ORM 和迁移；尚未在 PostgreSQL 实例上联调。

账本由内部 `apply_usage_event` 接收服务端可信的请求与尝试 ID，核对其租户、账户、Key、别名和真实模型。事件 ID 绑定唯一上游尝试，同一版本相同内容可重放，冲突内容会拒绝；高版本以新旧金额差额写入不可变账本行。缺用量事件保留 `pending`，确认后再入账。账户汇总直接加总账本差额。数据库模式设置三个价格变量后，Chat 调用从上游 usage 自动生成事件；缺失数量或所需价类时不计金额，保留待核对。未设置价格变量时，仍只保存原始 usage，不生成账本事件。真实价格和渠道时间规则未核实前，不应启用真实调用计费。

## 本地数据库模式

以下命令从项目根目录执行。`GATEWAY_DATABASE_URL` 和 `GATEWAY_KEY_PEPPER` 仅放在本地环境或密钥服务，不写入仓库。先运行 `uv sync`，再准备变量，例如用本地忽略文件保存开发用 pepper：

```sh
python3 -c 'import secrets; print("GATEWAY_KEY_PEPPER=" + secrets.token_urlsafe(48))' > .env.pepper
chmod 600 .env.pepper
set -a; source .env.pepper
export GATEWAY_DATABASE_URL=sqlite:///./local.db
uv run alembic upgrade head
uv run python scripts/bootstrap_db.py --tenant demo --account developer --output .env.db
```

`bootstrap_db.py` 是一次性本地初始化工具，在数据库里创建一个租户、账户、别名和 Key，并将虚拟 Key 只写入权限为 0600 的 `.env.db`。它不覆盖已有文件。启动网关时再加载 `.env.db`，并按[D2 说明](d2-local.md)提供本机供应方凭证文件：

```sh
set -a; source .env.pepper; source .env.db
uv run python scripts/run_local_gateway.py --credential-file /path/to/local/deepseek.env
```

OpenCode 在 `d2/` 目录运行，可沿用 [`d2/opencode.jsonc`](../d2/opencode.jsonc)。切换到 PostgreSQL 时应先执行同一 Alembic 迁移，再初始化数据。当前启动脚本固定监听本机回环地址，服务器部署入口、TLS、配置发布、Redis 限流和运维探针尚未完成。

本地合成计费测试通过内部 `create_price_version` 建立账户价与供应方成本价，并设置 `GATEWAY_BILLING_PRICE_VERSION`、`GATEWAY_PROVIDER_PRICE_VERSION`、`GATEWAY_BILLING_CURRENCY`。这三个变量须同时设置，且引用数据库中同币种的版本；版本缺失时请求在上游调用前返回 503。当前版本仅有单个运行配置价格对，尚未按模型、渠道和调用时间选择真实价格，也没有对外账户账单 API。`billing_summary` 是内部函数，调用方负责账户授权；本机命令以数据库操作者身份运行。

本机操作者可在加载数据库环境变量后读取账户汇总；租户与账户 ID 由 `bootstrap_db.py` 创建时输出。该命令直接访问数据库，仅用于受信任的本机运维环境：

```sh
uv run python scripts/show_billing.py --tenant-id ten_... --account-id acc_... --currency CNY
```

真实渠道的最小冒烟检查使用一次 DeepSeek Chat 调用和一次性 SQLite 数据库。脚本仅从本地文件加载凭证、从标准输入加载提示词，结束时删除数据库；价格是合成测试价，结果不代表供应商账单。运行时将 `/path/to/local/...` 换成本机路径：

```sh
uv run python scripts/smoke_real_chat_billing.py --credential-file /path/to/local/deepseek.env < /path/to/local/prompt.txt
```

2026-12-29 UTC 在本机执行了同等隔离流程：HTTP 200、尝试 completed、usage confirmed、用量事件已保存、账本已确认。调用正文与凭证均未写入仓库；该记录只验证当前 Chat 路线的真实 usage 入账，不代表 PostgreSQL、价格正确性或服务器部署验收。

## 验证与下一段工作

运行 `uv run python -m unittest discover -s tests -v`。测试用假上游验证未授权 Key 无上游请求、租户隔离、Key 生命周期、数据库迁移、请求与尝试记录，以及非流式、流式 Chat 的自动入账、重放、待核对和本机账单查询。[D1 合成样本](../examples/contracts/d1.json)另外验证开发机 Key ¥0.0074、CI Key ¥0.0018、账户合计 ¥0.0092、1 次待核对，以及重放、补记和负差额修正。下一段先补管理登录与授权账单查询，让“签发 Key → 推理 → 查账”有对外闭环；再完成真实价格发布、异常恢复和预算，扩展 W2 其余协议路线。
