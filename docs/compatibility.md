# 兼容性登记

依据[主方案 §3.3、§6.1](plan.md)与[D1 契约](contracts/d1.md)。下表是计划与待验证状态；合成 JSON 不构成真实调用证据。

## 路由矩阵

| 路线 | 入口 | 上游协议 | 文本 | SSE | 函数工具 | 真实渠道与证据 |
| --- | --- | --- | --- | --- | --- | --- |
| Chat → Chat | `/v1/chat/completions` | OpenAI Chat | D2 本地通过 | D2 本地通过 | D2 OpenCode 本地通过 | DeepSeek `deepseek-flash`；[D2 记录](d2-local.md)；首版验收待执行 |
| Responses → Responses | `/v1/responses` | OpenAI Responses | 假上游通过 | 假上游通过 | 假上游两轮通过 | [`test_responses_gateway.py`](../tests/test_responses_gateway.py)；DeepSeek 真实渠道待验证 |
| Messages → Messages | `/v1/messages` | Anthropic Messages | 假上游通过 | 假上游通过 | 假上游两轮通过 | [`test_messages_gateway.py`](../tests/test_messages_gateway.py)；DeepSeek 兼容渠道待真实调用 |
| Chat → Messages | `/v1/chat/completions` | Anthropic Messages | 假上游通过 | 假上游通过 | 假上游两轮通过 | [`test_messages_gateway.py`](../tests/test_messages_gateway.py)；真实应用与渠道待验证 |

`GET /v1/models` 在数据库模式按 Key 授权和活动 Chat/Messages 路由列出别名；双假上游 Chat 路由测试见[`test_db_gateway.py`](../tests/test_db_gateway.py)。这些本地合成测试不构成真实供应商的 Messages 兼容性通过证据。

## 应用矩阵

| 应用 | 导入记录 | 阶段 | 入口/路由/模型别名 | 文本、SSE、工具状态 | 证据 |
| --- | --- | --- | --- | --- | --- |
| OpenCode | 本机 CLI v2.7.0 | D2 初验已跑通，W6 交付复验待执行 | OpenAI Chat → Chat；`gateway/coding-main` → `deepseek-flash` | SSE 与文件工具闭环本地通过；非流式文本另经同一网关验证 | 3 个 OpenCode 请求的用量及工具 ID 关联保存在本地 `d2/evidence.json`；见[D2 记录](d2-local.md) |
| ZCode | 历史记录为 4.2.1，`/Applications/ZCode.app`；当前环境待复核 | W6 交付验收 | 自定义网关配置能力待验证 | 均未执行 | 无真实请求记录 |

其他首发应用确定后新增行；同一应用承诺多个组合时，每个组合单独一行，不以其中一个成功代替全部通过。

## 证据字段与状态

每次验证登记应用版本、日期、环境、入口、别名、实际渠道与模型、配置版本、负责人、结果和证据路径。工具闭环记录两轮 `request_id`、各 `attempt_id`、匹配的工具调用 ID、真实工具执行记录和动态文件值。流式补充正常终态、取消及中断结果，用量缺失保留 `pending`。

状态使用“未执行 / 通过 / 失败 / 受阻”，失败与受阻附原因。仅在承诺组合逐项具备证据后发布对应能力，并同步[任务清单](backlog.md)与当前状态。证据不包含明文凭证和无关请求正文。
