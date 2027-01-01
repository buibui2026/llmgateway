# 首版实现进展

D1 的方向已用于开发，部分条款与应用矩阵仍待正式复核；D2 的 OpenCode 本地工具闭环已通过。本页记录首版服务代码的实际覆盖范围，不把原型视为交付验收。

当前实现与“能演示”的不同层级见[里程碑登记](milestones.md)：D2 技术原型及[M2 同实例本地产品演示](evidence/m2-local-demo-2027-01-01.md)已具备证据，完整模块验收与服务器部署仍待进行。

## 已实现的基础

| 工作项 | 已落地 | 尚缺 |
| --- | --- | --- |
| W1.01 身份 | 数据库中的 Tenant、Account 与启停状态；用户、租户管理员、平台管理员角色；密码哈希、持久会话、HttpOnly Cookie、登出及预算修改 CSRF 校验 | 完整管理 API、登录限流与生产安全验证 |
| W1.02 虚拟 Key | 只保存带 pepper 的 HMAC 摘要与显示前缀；到期、吊销、轮换；账户会话可列出及创建 Key，创建使用持久幂等记录，明文只在首次创建响应返回 | 管理端轮换、撤销与修改接口，跨实例并发及吊销时效验证 |
| W1.03 模型授权 | Key 与模型别名的显式授权，`/v1/models` 按 Key 过滤，未授权模型调用出站前拒绝；账户新 Key 仅能继承本账户已有有效 Key 的模型范围 | 租户层授权、控制台、完整权限审计 |
| W3.01 请求事实 | 出站前在数据库保存请求和尝试、价格版本；完成后记录状态和原始 usage。缺失或不完整用量进入 pending；请求心跳保护活跃长请求，服务后台将超龄 started 尝试收敛为 incomplete/pending，迟到用量可补记 | 持久缓冲及待核对人工流程 |
| W3.02 计价与账本 | 独立价格版本、互斥 Token 类别计价、12 位半偶数舍入；价格时间窗按模型和请求开始时间选择并固定版本；DeepSeek CNY 成本价及元旦时段在隔离 PostgreSQL 复算，四路线真实 usage 在临时库按核对时档位入账 | 持久化业务库价格发布、供应方账单对账和冲正管理流程 |
| W3.03 预算准入 | 可选开启：租户显式日/月限额，账户及 Key 可继承或设独立限额；按账本已入账金额和在途输出预估金额准入，出站前返回 `budget_exceeded`；终态及后台异常恢复释放占用；拒绝告警事件按策略版本和账期去重并写日志；角色限定的预算修改、会话告警列表和轻量管理页告警读取已通过本地测试；PostgreSQL 并发准入及真实 DeepSeek 有限额调用通过 | 主动推送、服务器验收 |
| W4.01 管理台 | `/admin/` 可用账户登录、签发并列出本账户 Key、查看 CNY 消费和请求明细、按会话角色查看预算告警、分页、手动刷新和退出；告警首页可见时每 30 秒轮询一次 | 账户、Key 生命周期、授权、渠道与价格配置及完整管理视图 |
| W3.04 消费汇总 | 内部函数和账户会话 API 按币种、Key 汇总账本；账户范围内按 Key 查询请求列表和明细，页面可按 Key 下钻 | 时间及模型筛选、导出、管理员跨账户视图 |
| W2 Chat 路线 | 数据库模式由别名选择 OpenAI Chat 渠道、真实模型、地址及凭证环境变量；DeepSeek 基本文本、正常 SSE、单函数两轮往返已通过，D2 OpenCode 文件工具闭环通过 | 能力匹配、多候选优先级、完整参数矩阵及新增供应商验证 |
| W2 Messages 原生及 Chat 桥接 | `/v1/messages` 的 x-api-key/Bearer 虚拟 Key、渠道出站、文本、SSE、工具内容块往返及独立用量归一化；Chat → Messages 的文本、流式及单函数两轮映射均通过 DeepSeek 本地真实调用 | 完整参数矩阵、取消/背压、复杂分片及真实应用专项验证 |
| W2 Responses 原生路线 | `/v1/responses` 的 Key 授权、文本、函数调用结果回传、SSE 终态及独立用量归一化通过 DeepSeek 本地真实调用 | 完整参数矩阵、复杂流事件与真实应用专项验证 |

数据库模型见 [`gateway/store.py`](../gateway/store.py)，账本与预算规则见 [`gateway/billing.py`](../gateway/billing.py)、[`gateway/budget.py`](../gateway/budget.py)；迁移见 [`0001 身份与事实`](../migrations/versions/0001_identity_facts.py)、[`0002 账本`](../migrations/versions/0002_billing.py)、[`0003 请求价格快照`](../migrations/versions/0003_request_price_snapshot.py)、[`0004 管理会话`](../migrations/versions/0004_admin_sessions.py)、[`0005 Key 创建幂等`](../migrations/versions/0005_key_creation_requests.py)、[`0006 价格时间窗`](../migrations/versions/0006_price_schedules.py)、[`0007 渠道路由`](../migrations/versions/0007_channels_routes.py)、[`0008 Messages 协议`](../migrations/versions/0008_messages_protocol.py)、[`0009 预算准入`](../migrations/versions/0009_budget_admission.py)、[`0010 告警与恢复`](../migrations/versions/0010_budget_alerts_recovery.py)及[`0011 预算管理`](../migrations/versions/0011_budget_management.py)。PostgreSQL 使用 `postgresql+psycopg://...` 连接，密码通过本地环境或密钥管理提供。自动化测试使用临时 SQLite 文件；本机 PostgreSQL 16 临时容器已验证账务、预算并发及告警去重路径。

账本由内部 `apply_usage_event` 接收服务端可信的请求与尝试 ID，核对其租户、账户、Key、别名和真实模型。事件 ID 绑定唯一上游尝试，同一版本相同内容可重放，冲突内容会拒绝；高版本以新旧金额差额写入不可变账本行。缺用量事件保留 `pending`，确认后再入账。账户汇总直接加总账本差额。数据库模式设置三个价格变量后，Chat、Messages 和 Responses 调用按各自 usage 结构生成事件；Messages 的普通输入、缓存读、缓存写和输出计数独立，Responses 的普通输入从总输入扣除缓存读写。缺失数量、未支持的服务器工具或缓存写细分、所需价类缺失时不计金额，保留待核对。未设置价格变量时，仍只保存原始 usage，不生成账本事件。真实调用前需核对当时价格与渠道时间规则；临时库的价格快照不能替代业务库发布。

### 预算准入（W3.03 部分实现）

数据库迁移到最新版本后，受信任的数据库操作者先为每个要启用预算的租户设置明确限额；账户和 Key 未设置独立规则时继承上层。以下示例中的 ID 与金额均为占位值，真实启用前按本租户的价格和预算替换：

```sh
uv run python scripts/set_budget_policy.py --scope-type tenant --scope-id ten_... \
  --mode limited --currency CNY --limit 10 --period daily --timezone Asia/Shanghai
uv run python scripts/set_budget_policy.py --scope-type account --scope-id acc_... \
  --mode limited --currency CNY --limit 5 --period daily --timezone Asia/Shanghai
```

`GATEWAY_BUDGET_MODE=1` 启用准入，默认关闭。启用时必须有与预算币种一致的价格版本或有效价格时间窗；Chat 原生和 Responses 客户端需提交正整数输出上限，Messages 必须提交 `max_tokens`，Chat → Messages 可使用桥接默认的 1024 Token 上限。测试实现的最高上限为 1000 万 Token；无上限或超出范围会在出站前返回 400。限额为 `0`、已用额度达到限额，或本次预留将超额时返回 429 和 `budget_exceeded`，供应方调用数为零。日/月边界使用策略的 IANA 时区，已入账金额按账本写入时间归期。终态在同一事务中写账并释放占用。

数据库模式默认开启后台异常恢复：每 30 秒扫描一次，只有持续 300 秒没有心跳的 started 尝试才进入 incomplete/pending 并释放在途占用。活跃请求每 30 秒刷新心跳，回收时在同一行锁下再次检查时间。可用 `GATEWAY_RECOVERY_MODE=0` 关闭后台扫描，或手动运行 [`recover_attempts.py`](../scripts/recover_attempts.py)。进程停机后的未决尝试会在服务重启后回收；用量晚到仍按原事件补记。

预算拒绝后会在独立事务中写入一条 `budget_alerts` 事件，同一范围、策略版本和账期只保留首条，并向服务日志写一条告警。管理会话可用 `GET /admin/v1/budget-alerts?limit=20` 轮询持久告警，返回 `data[]` 与 `next_cursor`；普通用户仅见本账户/Key 及所在租户告警，租户告警的金额字段被遮蔽；租户管理员见本租户完整告警，平台管理员见全部。无会话返回 401，跨权限游标或非法 limit 返回 400；[本地证据](evidence/budget-alert-feed-2026-12-31.md)覆盖三种告警范围和角色。`/admin/` 轻量页消费此接口；该读取路径仍是 W3.03 的暂定实现，尚未列入 D1 端点清单，需随 Q5 复核。受信任的数据库操作者也可运行 `uv run python scripts/show_budget_alerts.py --scope-id ten_...` 查看。事件不含请求正文和密钥；邮件及主动推送尚未接入。

预算是阈值控制：输入费用、上游超出输出上限、迟到用量和账本修正可能使最终金额超过限额。生产启用前还需复核价格日历及异常恢复方案。预算管理 API 使用管理员会话：平台管理员可修改租户、账户和 Key；租户管理员可修改本租户账户和 Key；普通用户只能读取自己账户及 Key 的预算。跨租户修改返回 404，版本冲突返回 409，修改必须携带会话 CSRF token。租户预算必须为 `limited`；未配置预算的历史租户在列表中显示 `budget: null`，开启预算准入前必须补齐。示例请求：

```http
PATCH /admin/v1/tenants/ten_... HTTP/1.1
X-CSRF-Token: <session-csrf-token>
Content-Type: application/json

{"revision":1,"budget":{"mode":"limited","currency":"CNY","limit":"10","period":"daily","timezone":"Asia/Shanghai"}}
```

`GET /admin/v1/tenants` 只限平台管理员；`GET /admin/v1/accounts`、`GET /admin/v1/keys` 按会话角色限制范围，支持 `limit` 和 `cursor`。账户及 Key 可提交 `{"mode":"inherit"}`。资源 `revision` 随预算修改递增；操作者账户 ID 写入预算审计记录。角色由受信任的本机操作者创建，不能通过公开 API 自行提升。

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

数据库模式还会为初始别名创建 DeepSeek Chat 渠道和单条路由。旧数据库升级到 0007 后，需要用下述接入命令为已有别名补建路由；否则该别名不会出现在模型列表，也不能推理。运行中的数据库模式不再从 `GATEWAY_UPSTREAM_URL`、`GATEWAY_UPSTREAM_MODEL` 选择路由。

```sh
set -a; source .env.pepper; source .env.db
uv run python scripts/run_local_gateway.py --credential-file /path/to/local/deepseek.env
```

OpenCode 使用本机个人 JSON 配置 `~/.config/opencode/opencode.jsonc`；项目目录内的 `d2/opencode.jsonc` 也被 Git 忽略，防止私人覆盖配置误入仓库。OpenCode 的网关地址和虚拟 Key 不属于服务仓库交付物。切换到 PostgreSQL 时应先执行同一 Alembic 迁移，再初始化数据。当前启动脚本固定监听本机回环地址，服务器部署入口、TLS、配置发布、Redis 限流和运维探针尚未完成。

### 接入另一个 Chat 模型

先对照供应商文档确认它支持 OpenAI Chat Completions，准备上游 URL、真实模型 ID、凭证的**环境变量名**和该模型的价格版本。以下命令仅写渠道、别名和路由，不读取或保存凭证值；同一命令也可为升级前已有的无路由别名补路由：

```sh
uv run python scripts/add_chat_model.py --alias another-chat \
  --provider example --chat-url https://example.invalid/v1/chat/completions \
  --upstream-model provider-model --credential-env OTHER_PROVIDER_API_KEY
```

在网关服务进程环境中设置 `OTHER_PROVIDER_API_KEY`，再由受信任的数据库操作者运行 `uv run python scripts/grant_chat_model.py --key-id key_... --alias another-chat`，把别名授给目标 Key。`--key-id` 可从账户的 Key 列表取得；不要传虚拟 Key 明文。当前账户自助签发只能继承账户已有授权。启用真实计费前按渠道发布并核对该模型的价格版本；DeepSeek 的分时日历只用于 DeepSeek。每个别名目前只支持一条活动 Chat 路由，未实现跨协议适配、自动备用渠道或管理界面发布。新增供应商应跑文本、SSE、工具和账务用例，再登记兼容性证据。

只接入其他渠道时，可直接在服务进程环境中设置它的凭证变量，然后运行 `uv run python scripts/run_local_gateway.py`；数据库模式不要求 DeepSeek 凭证文件。多模型真实计价应使用 `GATEWAY_PRICE_SCHEDULE_MODE=1`，给每个别名、真实模型及供应方发布对应时间窗；静态的三个全局价格变量仅用于单价本地验证，不适合作为多模型售价。价格缺失会在出站前返回 503。

### 接入 Anthropic Messages 模型

升级数据库后，以受信任的数据库操作者身份登记 Messages 渠道和别名。下面地址是 DeepSeek 当前文档中的 Anthropic 兼容端点，使用的模型名和能力须在实际调用前核对；凭证值只放在服务进程环境中：

```sh
uv run alembic upgrade head
uv run python scripts/add_messages_model.py --alias coding-messages \
  --provider deepseek --messages-url https://api.deepseek.com/anthropic/v1/messages \
  --upstream-model deepseek-flash --credential-env DEEPSEEK_API_KEY
uv run python scripts/grant_chat_model.py --key-id key_... --alias coding-messages
```

Messages 客户端调用网关的 `POST /v1/messages`，以 `x-api-key` 或 `Authorization: Bearer` 提供虚拟 Key，并提交 `model`、`messages`、`max_tokens`。两种凭证头同时出现返回 400。渠道使用自身配置的 `x-api-key` 或 Bearer 方式出站，响应模型名仍为对外别名。相同别名也可供 Chat 客户端调用 `POST /v1/chat/completions`，网关将文本和客户端函数工具映射到 Messages 上游；无法无损转换的参数和内容会在出站前返回 400。当前每个别名只有一条活动上游路由；若 Chat 与 Messages 都需要独立原生路线，先登记不同别名。Messages SSE 用 `message_stop` 判断完成，缺最终用量标记待核对；桥接流缺少正常终态不会发送 Chat 的 `[DONE]`。出站协议和用量字段依据[Anthropic Messages 流式文档](https://platform.claude.com/docs/en/build-with-claude/streaming)、[缓存用量说明](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)与[DeepSeek Anthropic 兼容文档](https://api-docs.deepseek.com/guides/anthropic_api/)核对；真实供应商及应用尚未复验。

### 接入 OpenAI Responses 模型

Responses 使用独立的模型别名和渠道，已有 Chat/Messages 别名不能直接共用同一条路由。以下是本地操作者的配置示例，实际地址和模型能力需在真实联调前核对：

```sh
uv run python scripts/add_responses_model.py --alias coding-responses \
  --provider deepseek --responses-url https://api.deepseek.com/responses \
  --upstream-model deepseek-flash --credential-env DEEPSEEK_API_KEY
uv run python scripts/grant_chat_model.py --key-id key_... --alias coding-responses
```

客户端以 Bearer 虚拟 Key 调用 `POST /v1/responses`。当前处理文本、客户端函数工具及完整上下文回传，保留 `function_call.call_id` 与 `function_call_output.call_id`；`store` 固定为 `false`，服务端会话引用、内置工具和多模态输入在出站前拒绝。流式保留带类型的事件及 `sequence_number`，从终态事件中的 `response.usage` 入账；没有终态时记录不完整和待核对。依据[OpenAI Responses 流式文档](https://developers.openai.com/api/docs/guides/streaming-responses)与[DeepSeek Responses 文档](https://api-docs.deepseek.com/guides/responses_api/)实现；目前只有假上游证据。

账户登录由本机操作者创建。先在仓库外准备仅自己可读的密码文件，再用 `bootstrap_db.py` 输出的 account ID 运行：

```sh
uv run python scripts/create_admin_user.py --account-id acc_... --username local-user --password-file /path/to/local/password.txt
# 管理员由受信任的数据库操作者指定角色：--role tenant_admin 或 --role platform_admin
export GATEWAY_ADMIN_COOKIE_SECURE=0
uv run python scripts/run_local_gateway.py --credential-file /path/to/local/deepseek.env
```

`GATEWAY_ADMIN_COOKIE_SECURE=0` 只适用于本机 HTTP 回环地址；默认值为 `1`，要求 HTTPS 才发送管理 Cookie。登录接口为 `POST /admin/v1/session`，提交 JSON `username` 和 `password`，响应提供账户身份与 CSRF token；`GET /admin/v1/session` 可读取会话，`DELETE` 需 `X-CSRF-Token`。`GET /admin/v1/keys` 按角色列出授权范围内 Key；`POST /admin/v1/keys` 当前仍只给会话所属账户签发，提交 `name` 与 `allowed_models`，并携带 `X-CSRF-Token` 和 `Idempotency-Key`，仅首次创建响应包含 Key 明文。账户只能从已有有效 Key 的模型授权范围内签发新 Key，初始授权仍由本机初始化脚本提供。`GET /admin/v1/usage/summary?currency=CNY` 返回当前会话账户的金额、待核对次数及按 Key 分类的 Token/金额；`GET /admin/v1/requests` 支持 `key_id`、`limit` 和 `cursor`，`GET /admin/v1/requests/{id}` 查看明细，均仅查当前会话账户。推理 Key 不能作为管理会话。管理员跨账户消费视图与完整 Key 生命周期 API 尚未实现。

本地启动后打开 `http://127.0.0.1:8765/admin/`，使用上面的账户登录，可签发新 Key、查看本账户按 Key 的 CNY 汇总和请求明细及预算告警。页面不保存密码、CSRF token 或虚拟 Key 到浏览器存储；Key 明文只在首次创建响应显示，刷新后消失。页面资源加载、会话保护与安全响应头的测试见[管理页基础证据](evidence/admin-console-2026-12-31.md)；真实浏览器与 OpenCode 同库联动见[M2 证据](evidence/m2-local-demo-2027-01-01.md)。完整管理台仍待开发。

本地合成计费测试通过内部 `create_price_version` 建立账户价与供应方成本价，并设置 `GATEWAY_BILLING_PRICE_VERSION`、`GATEWAY_PROVIDER_PRICE_VERSION`、`GATEWAY_BILLING_CURRENCY`。这三个变量须同时设置，且引用数据库中同币种的版本；版本缺失时请求在上游调用前返回 503。新增的时间窗模式设置 `GATEWAY_PRICE_SCHEDULE_MODE=1`，清空上述三个静态变量，然后依据已发布的模型、币种、档位及生效区间选择价格；空窗或静态/时间窗混用均在出站前拒绝。用户确认 DeepSeek 账户以 CNY 按实际成本价计费；公开价格和日期依据见[DeepSeek 价格说明](pricing-deepseek.md)。隔离测试已复算，尚未发布到持久化业务库。`billing_summary` 是内部函数，调用方负责账户授权；本机命令以数据库操作者身份运行。

本机价格发布工具为 [`create_price_version.py`](../scripts/create_price_version.py) 与 [`publish_price_schedule.py`](../scripts/publish_price_schedule.py)。分别用 `--help` 查看参数；账户价格和供应方成本价格分别建立版本，JSON 费率文件保留在本机。时间窗使用带时区的 RFC3339 起止时间及核对来源，同一模型冲突窗口会被拒绝，完全相同的重试返回原窗口。DeepSeek 高低峰可用 [`publish_deepseek_calendar.py`](../scripts/publish_deepseek_calendar.py) 按审核日历批量生成，短期清单见[价格核对](pricing-deepseek.md)。用户已确认当前 DeepSeek 账户按成本价计费，其他渠道仍需单独定价。

进程在出站后异常退出时，超过 300 秒仍处于 started 的尝试可由本机操作者运行 `uv run python scripts/recover_attempts.py` 标记为 incomplete/pending；命令不会重发上游请求。之后获得经核对的用量可通过内部补记流程追加新事件版本。当前尚无自动后台任务或持续探针。

本机操作者可在加载数据库环境变量后读取账户汇总；租户与账户 ID 由 `bootstrap_db.py` 创建时输出。该命令直接访问数据库，仅用于受信任的本机运维环境：

```sh
uv run python scripts/show_billing.py --tenant-id ten_... --account-id acc_... --currency CNY
```

真实渠道的最小冒烟检查使用一次 DeepSeek Chat 调用和一次性 SQLite 数据库。脚本执行账户登录、签发 Key、推理和账户查账；凭证可从本地文件加载，也可在终端隐藏输入，结束时删除数据库。价格是合成测试价，结果不代表供应商账单。运行时将 `/path/to/local/...` 换成本机路径：

```sh
uv run python scripts/smoke_real_chat_billing.py --credential-file /path/to/local/deepseek.env < /path/to/local/prompt.txt
```

2026-12-30 UTC 在本机执行了上述脚本：HTTP 200、尝试 completed、usage confirmed、用量事件已保存、账本已确认，账户查询金额与该请求账本金额一致。调用正文与凭证均未写入仓库；该记录只验证当前 Chat 路线的本地完整路径，不代表 PostgreSQL、真实价格正确性或服务器部署验收。

2026-12-31 UTC 使用终端隐藏输入的 DeepSeek 凭证，按当时空闲时段 CNY 参考价运行 [`smoke_real_deepseek_routes.py`](../scripts/smoke_real_deepseek_routes.py) 的 `basic`、`stream`、`tools` 三阶段：四路线基本文本和正常 SSE 各通过 4 次，单函数工具调用及结果回传通过 8 次；16 次请求均 HTTP 200、尝试 completed、usage confirmed、账本已确认。详细范围、阶段金额与复现命令见[四路线真实调用记录](evidence/deepseek-four-routes-2026-12-31.md)。每阶段独立使用一次性数据库和 ¥0.02 日限额；该证据不代表业务库价格发布、供应方账单对账或完整应用验收。

同日使用 PostgreSQL 16 临时 Docker 容器及独立的 `llmgateway_test` 数据库运行 [`smoke_postgres.py`](../scripts/smoke_postgres.py)：Alembic 升级、账户会话、Key 签发、价格时间窗、异常恢复、迟到用量补记和重放均通过；按当前 DeepSeek CNY 公开价与元旦假期，用合成 Token 快照复算高峰 ¥10.04、空闲 ¥5.02，账户合计 ¥15.06。另通过本地审核文件发布 33 个短期窗口，重跑后仍为 33 个。0010 迁移及同租户两请求并发预算检查：限额只容一次输出预留时恰好放行一个，重复拒绝告警去重，心跳刷新后不回收活跃请求，终态释放占用。新增 0011 后又在临时 PostgreSQL 16 数据库重跑该脚本及 `alembic check`，均通过。该脚本要求 `GATEWAY_DATABASE_URL` 指向名称以 `_test` 结尾的 PostgreSQL 专用库；会插入测试数据，不能指向业务库。联调容器在验证后删除。预算管理验证范围见[本地证据](evidence/budget-management-2026-12-31.md)。

## 验证与下一段工作

运行 `uv run python -m unittest discover -s tests -v`。52 个本地测试用假上游验证未授权 Key 无上游请求、租户隔离、Key 生命周期、数据库迁移及旧尝试数据回填、请求与尝试记录、四路线基本文本/SSE/工具、预算拦截零上游调用，以及“登录 → 签发 Key → 推理 → 查账”的账户路径、CSRF、幂等和跨租户拒绝；新增用例验证预算管理角色、资源版本冲突、操作者审计、修改后的准入效果，以及告警列表的权限、分页、金额遮蔽与管理页静态入口。[D1 合成样本](../examples/contracts/d1.json)验证开发机 Key ¥0.0074、CI Key ¥0.0018、账户合计 ¥0.0092、1 次待核对，以及重放、补记和负差额修正。下一段补账户与 Key 的管理操作及消费视图，并在持久化业务库发布经复核的 CNY 成本价与完整日期窗口。
