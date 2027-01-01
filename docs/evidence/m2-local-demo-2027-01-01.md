# M2 本地产品演示记录（2027-01-01 UTC）

## 范围与配置

同一 FastAPI 进程（本机 PID `46599`，`127.0.0.1:8765`）和同一 SQLite 演示库完成页面签 Key、真实 OpenCode 调用、页面查账及预算拒绝。演示库、管理员密码、虚拟 Key、动态测试文件和浏览器截图仅保存在 Git 忽略的本地路径；本记录不含凭证和请求正文。OpenCode CLI 为 v2.7.0，`d2/opencode.jsonc` 使用 `gateway/coding-main`，渠道为 DeepSeek `deepseek-flash`，关闭上游思考模式。

本次使用经核对的 [DeepSeek 中文 CNY 价目](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)和[2027 年元旦假期通知](https://www.forestry.gov.cn/lyj/1/szxx/20261105/695102.html)，在本地库发布 `offpeak` 时间窗及独立账户价、供应方成本价版本。账户价格与供应方成本价格相同：每百万 Token 缓存未命中输入 ¥1、缓存命中输入 ¥0.02、输出 ¥4；使用时段为元旦假期。`GATEWAY_PRICE_SCHEDULE_MODE=1`、`GATEWAY_BUDGET_MODE=1`。这是网关按上游 usage 的成本价计算，尚未与供应方扣费明细逐笔核对。

## 五步结果

1. 浏览器登录 `/admin/` 后看到演示账户 `acc_bf0f855c2f2a45298ce43bd185a1ffa0`。页面选择 `coding-main` 签发 Key `key_0fa11e4fc8c247acab7e0b51a59336e7`；仅首次响应显示明文，刷新后明文区域隐藏。
2. 将这把 Key 仅放入 OpenCode 进程的 `GATEWAY_VIRTUAL_KEY`，用 `opencode run --standalone --model gateway/coding-main` 读取随机生成的 `d2/fixture.txt`。命令退出码为 0，最终回答与文件值匹配。OpenCode 会话 `ses_d2fc7fe25ffeq3ilPNvwvwmwtS` 中 `read` 工具 `call_00_QGBiyaY3WhRcuZodY2yB6623` 状态为 `completed`。使用 `--standalone` 可避免已有 OpenCode 后台服务缓存旧的网关认证配置。
3. 同一 Key 产生两笔已完成的真实 Chat 请求：`req_64284075a1e84f578021b486e6177c04` / `att_6289bf89eca34d6d9356f20a9345af8c` 计 ¥0.000808520000；`req_9cc181dd99664cfdb3a8668ed889df10` / `att_d2c1bce1d31648868d0510a76d31f0dd` 计 ¥0.000480200000。两笔均为 `usage_status=confirmed`、价格档位 `offpeak`，Key 小计 ¥0.001288720000、待核对 0。
4. 浏览器回到本账户的控制台，按该 Key 筛选恰好出现上述两笔请求；打开详情可见 usage、尝试 ID、价格版本与 CNY 金额。页面账户已确认总额 ¥0.008136920000，与同库账本查询一致；该总额包含同账户此前的本地复测，不能当作仅这两笔的金额。
5. 同一进程中的受限账户 `acc_07989952901f4b9e96ce0836cd951f08` 设 CNY 日限额 0。带 `max_tokens=10` 的 Chat 请求返回 429、`budget_exceeded`；该账户新增请求事实数为 0，页面出现 1 条同库账户预算告警。`test_budget_blocks_chat_before_upstream` 使用假上游断言相同准入路径的上游调用数为 0。

页面浏览器检查未出现 JavaScript 异常；签发后刷新不再显示明文，按 Key 筛选、请求详情、金额和受限账户告警均已现场检查。截图和原始 OpenCode 输出只在 `.secrets/local-demo/` 中保留，公开仓库不保存它们。

## 复现要点与边界

按[数据库模式说明](../implementation.md)迁移本地库，建立租户、账户、活动别名和 DeepSeek Chat 路由；用[价格发布工具](../pricing-deepseek.md)在核对当前日期、节假日及价格后发布覆盖演示时刻的时间窗，为租户设 CNY 日限额，并为独立受限账户设 0 限额。根目录 `.env` 按 [`.env.example`](../../.env.example) 使用 `DEEPSEEK_API_KEY`，文件权限为 600，启动时通过 `scripts/run_local_gateway.py --credential-file .env` 加载；`GATEWAY_ADMIN_COOKIE_SECURE=0` 仅适用于本机 HTTP 回环地址。页面签发的 Key 只放本地环境变量，动态文件值不要写进提示词。运行 OpenCode 的上述命令后，在页面刷新账本并按 Key 筛选；用受限账户发送有正整数输出上限的请求验证告警。

执行 `uv run python -m unittest discover -s tests -q`、`node --check gateway/web/assets/admin.js` 和 `python3 scripts/check_project.py`。M2 只覆盖本地演示子集；完整协议矩阵、供应方账单对账、服务器部署及 W6 验收仍按后续里程碑推进。
