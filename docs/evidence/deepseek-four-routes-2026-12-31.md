# DeepSeek 四路线本地真实调用记录

2026-12-31 UTC 在一次性 SQLite 数据库中，以 `deepseek-flash` 和本机 DeepSeek 凭证调用网关的四条路线。凭证通过终端隐藏输入进入测试进程；仓库只保存检查脚本及以下摘要，不保存凭证、虚拟 Key 明文、请求正文或响应正文。

## 复现方式

先按[DeepSeek 中文价格页](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)核对当前 CNY 档位，再分别运行：

```sh
uv run python scripts/smoke_real_deepseek_routes.py --credential-stdin --tier offpeak --phase basic
uv run python scripts/smoke_real_deepseek_routes.py --credential-stdin --tier offpeak --phase stream
uv run python scripts/smoke_real_deepseek_routes.py --credential-stdin --tier offpeak --phase tools
```

执行时为北京时间 08 点多，处于文档所列的空闲时段。脚本给租户配置 CNY 日限额 ¥0.02，使用临时价格版本、`deepseek-flash`、关闭思考模式和短合成输入；普通与 SSE 请求的输出上限为 32 Token，工具两轮为 64 Token。每个阶段独立建库并销毁，金额不能当作同一个账户的连续账期；脚本输出仅包含状态、用量确认和网关计价汇总。

| 阶段 | 调用 | 结果 | 临时账本确认金额 |
| --- | --- | --- | ---: |
| basic | Chat 原生、Messages 原生、Chat→Messages、Responses 原生各 1 次 | 4 次 HTTP 200、尝试 completed、usage confirmed、账本已确认；pending 为 0 | ¥0.000048000000 |
| stream | 同四路线各 1 次 SSE | 4 次 HTTP 200、正常终态、尝试 completed、usage confirmed、账本已确认；pending 为 0 | ¥0.000048000000 |
| tools | 同四路线各 2 次，先调用客户端函数再回传结果 | 8 次 HTTP 200、函数调用与结果关联成功、第二轮返回合成校验值；全部 completed、usage confirmed、账本已确认；pending 为 0 | ¥0.001499680000 |

另运行 [`smoke_real_chat_billing.py`](../../scripts/smoke_real_chat_billing.py) 验证“账户登录 → 签发 Key → Chat 真实调用 → 查账”，返回 HTTP 200，单次事件金额与账户汇总一致。该脚本使用合成价，仅验证账务链路。

本次价格来自调用时的[官方 CNY 价目](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)；上表是网关按返回 usage 计算的金额，尚未与供应商扣费明细逐笔核对。验证覆盖真实渠道的基本文本、正常 SSE 与单函数两轮往返；取消、背压、复杂分片、多工具、完整参数矩阵和其他应用仍按未验收登记。临时价格版本不等于业务数据库的发布价格，服务器部署和 W6 应用验收也尚未执行。
