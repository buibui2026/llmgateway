# 兼容性登记

依据[主方案 §3.3、§6.1](plan.md)与[D1 契约](contracts/d1.md)。下表是计划与待验证状态；合成 JSON 不构成真实调用证据。

## 路由矩阵

| 路线 | 入口 | 上游协议 | 文本 | SSE | 函数工具 | 真实渠道与证据 |
| --- | --- | --- | --- | --- | --- | --- |
| Chat → Chat | `/v1/chat/completions` | OpenAI Chat | DeepSeek 本地通过 | DeepSeek 本地通过 | DeepSeek 单函数两轮通过；D2 OpenCode 文件工具通过 | [`DeepSeek 四路线记录`](evidence/deepseek-four-routes-2026-12-31.md)、[D2 记录](d2-local.md)；首版验收待执行 |
| Responses → Responses | `/v1/responses` | OpenAI Responses | DeepSeek 本地通过 | DeepSeek 本地通过 | DeepSeek 单函数两轮通过 | [`DeepSeek 四路线记录`](evidence/deepseek-four-routes-2026-12-31.md)、[`test_responses_gateway.py`](../tests/test_responses_gateway.py)；完整矩阵待验收 |
| Messages → Messages | `/v1/messages` | Anthropic Messages | DeepSeek 本地通过 | DeepSeek 本地通过 | DeepSeek 单函数两轮通过 | [`DeepSeek 四路线记录`](evidence/deepseek-four-routes-2026-12-31.md)、[`test_messages_gateway.py`](../tests/test_messages_gateway.py)；完整矩阵待验收 |
| Chat → Messages | `/v1/chat/completions` | Anthropic Messages | DeepSeek 本地通过 | DeepSeek 本地通过 | DeepSeek 单函数两轮通过 | [`DeepSeek 四路线记录`](evidence/deepseek-four-routes-2026-12-31.md)、[`test_messages_gateway.py`](../tests/test_messages_gateway.py)；真实应用和完整矩阵待验收 |

`GET /v1/models` 在数据库模式按 Key 授权和活动路由列出别名；双假上游 Chat 路由测试见[`test_db_gateway.py`](../tests/test_db_gateway.py)。四路线真实调用只证明已列出的基本文本、正常 SSE 和单函数两轮路径，不替代完整协议或应用矩阵验收。

OpenCode 的 D2 技术原型及同一实例“页面签发 Key → OpenCode 调用 → 页面查账”的[M2 本地产品演示](evidence/m2-local-demo-2027-01-01.md)均已通过；完整 W6 应用矩阵仍待验收。

## 应用矩阵

| 应用 | 导入记录 | 阶段 | 入口/路由/模型别名 | 文本、SSE、工具状态 | 证据 |
| --- | --- | --- | --- | --- | --- |
| OpenCode | 本机 CLI v2.7.0 | D2 初验与 M2 本地产品演示已跑通，W6 交付复验待执行 | OpenAI Chat → Chat；`gateway/coding-main` → `deepseek-flash` | SSE 与文件工具闭环本地通过；页面新签 Key 的两轮工具调用与同库账本已验证 | [M2 证据](evidence/m2-local-demo-2027-01-01.md)、[D2 记录](d2-local.md)；完整矩阵待验收 |
| ZCode | 历史记录为 4.2.1，`/Applications/ZCode.app`；当前环境待复核 | W6 交付验收 | 自定义网关配置能力待验证 | 均未执行 | 无真实请求记录 |

其他首发应用确定后新增行；同一应用承诺多个组合时，每个组合单独一行，不以其中一个成功代替全部通过。

## 证据字段与状态

每次验证登记应用版本、日期、环境、入口、别名、实际渠道与模型、配置版本、负责人、结果和证据路径。工具闭环记录两轮 `request_id`、各 `attempt_id`、匹配的工具调用 ID、真实工具执行记录和动态文件值。流式补充正常终态、取消及中断结果，用量缺失保留 `pending`。

状态使用“未执行 / 通过 / 失败 / 受阻”，失败与受阻附原因。仅在承诺组合逐项具备证据后发布对应能力，并同步[任务清单](backlog.md)与当前状态。证据不包含明文凭证和无关请求正文。
