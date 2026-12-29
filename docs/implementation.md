# 首版实现进展

D1 的范围和契约已获确认，D2 的 OpenCode 本地工具闭环已通过。本页记录首版服务代码的实际覆盖范围，不把原型视为交付验收。

## 已实现的基础

| 工作项 | 已落地 | 尚缺 |
| --- | --- | --- |
| W1.01 身份 | 数据库中的 Tenant、Account 与启停状态，可从 Key 解析归属 | 管理端登录、角色和管理 API |
| W1.02 虚拟 Key | 只保存带 pepper 的 HMAC 摘要与显示前缀；到期、吊销、轮换；明文只在创建时返回 | 管理 API、并发幂等与跨实例吊销时效验证 |
| W1.03 模型授权 | Key 与模型别名的显式授权，`/v1/models` 按 Key 过滤，未授权模型调用出站前拒绝 | 租户层授权、控制台、完整权限审计 |
| W3.01 请求事实 | 出站前在数据库保存请求和尝试，完成后记录状态、原始 usage 或 pending | 异常恢复、持久缓冲、跨进程账务任务 |
| W3.02 计价与账本 | 独立价格版本、互斥 Token 类别计价、12 位半偶数舍入；用量事件按版本幂等入账，高版本追加差额；供应方成本与账户金额分别保存 | 真实供应商价格生效规则、运行时自动投递用量事件、对账与冲正管理流程 |
| W3.04 消费汇总 | 内部函数按账户、币种和 Key 汇总账本，待核对次数另列 | 授权管理 API、时间筛选、导出与前端 |
| W2 Chat 路线 | D2 代码可在数据库模式鉴权并保存请求事实，保留 Chat 文本、SSE 和工具往返 | Responses、Messages、Chat → Messages 桥接及完整协议回归 |

数据库模型见 [`gateway/store.py`](../gateway/store.py)，账本规则见 [`gateway/billing.py`](../gateway/billing.py)，迁移见 [`0001 身份与事实`](../migrations/versions/0001_identity_facts.py)和[`0002 账本`](../migrations/versions/0002_billing.py)。PostgreSQL 使用 `postgresql+psycopg://...` 连接，密码通过本地环境或密钥管理提供。当前自动化测试使用临时 SQLite 文件验证同一套 ORM 和迁移；尚未在 PostgreSQL 实例上联调。

账本由内部 `apply_usage_event` 接收服务端可信的请求与尝试 ID，核对其租户、账户、Key、别名和真实模型。事件 ID 绑定唯一上游尝试，同一版本相同内容可重放，冲突内容会拒绝；高版本以新旧金额差额写入不可变账本行。缺用量事件保留 `pending`，确认后再入账。账户汇总直接加总账本差额。当前推理入口只保存原始 usage；正式价格与渠道时间规则未确定前，不自动把真实调用金额计入用户账单。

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

## 验证与下一段工作

运行 `uv run python -m unittest discover -s tests -v`。测试用假上游验证未授权 Key 无上游请求、租户隔离、Key 生命周期、数据库迁移、请求与尝试记录以及用量状态。[D1 合成样本](../examples/contracts/d1.json)另外验证开发机 Key ¥0.0074、CI Key ¥0.0018、账户合计 ¥0.0092、1 次待核对，以及重放、补记和负差额修正。下一段按 W1 补管理登录与权限，按 W3 完成价格配置、账务投递与预算，再扩展 W2 的其余协议路线。
