# DeepSeek 价格核对与发布边界

本页记录 2026-12-30 UTC 查到、2026-12-31 UTC 再次核对的公开资料，供配置审核使用。价格可能变化，发布前应重新核对[中文价格页](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)及[英文价格页](https://api-docs.deepseek.com/quick_start/pricing/)。用户已确认该 DeepSeek 账户以 **CNY** 结算，首版账户售价按实际供应方成本价，不加价。本仓库尚未把下列公开价格发布到持久化业务库。

## 公开参考价

`deepseek-flash` 当前对应 DeepSeek-V4.1-Flash-1214。下表均为每百万 Token 的公开单价：

| 币种与时段 | 缓存命中输入 | 缓存未命中输入 | 输出 |
| --- | ---: | ---: | ---: |
| CNY 空闲 | 0.02 | 1 | 4 |
| CNY 高峰 | 0.04 | 2 | 8 |
| USD 空闲 | 0.003 | 0.15 | 0.6 |
| USD 高峰 | 0.006 | 0.3 | 1.2 |

官方规则：周一至周五、排除中国法定节假日后，北京时间 09:00–12:00 和 14:00–18:00 为高峰；对应 UTC 01:00–04:00 和 06:00–10:00。其余时段为低峰。供应商还列有 Search、Fetch 等按次收费项目，当前 Chat Token 账本没有处理这些项目。

[国务院办公厅 2027 年节假日通知](https://www.forestry.gov.cn/lyj/1/szxx/20261105/695102.html)确认元旦 1 月 1–3 日放假；[2026 年通知](https://www.beijing.gov.cn/cs/gncs/zcwj/202603/t20260327_4568275.html)未列 12 月 30–31 日假期。当前隔离验证使用 2026-12-30 至 2027-01-08 的已核对覆盖范围，将元旦三天作为空闲时段；周末调休上班也仍按 DeepSeek 的“周一至周五”规则处理。

## 当前实现

通用网关通过已发布的 `PriceSchedule` 时间窗选择价格。每条规则绑定别名、真实模型、供应方类型、币种、档位、账户价格版本、供应方成本版本与来源。时间窗采用 `[starts_at, ends_at)`；开始请求时必须恰好命中一条规则，随后将版本和档位固定到请求事实上。重叠发布被拒绝，空窗请求在出站前拒绝。

本机操作者可通过 [`create_price_version.py`](../scripts/create_price_version.py) 从本地 JSON 文件建立两个独立价格版本，再通过 [`publish_price_schedule.py`](../scripts/publish_price_schedule.py) 发布经审核的时间窗。设置 `GATEWAY_PRICE_SCHEDULE_MODE=1` 后，运行时改用时间窗选择；三个静态价格变量必须清空。规则来源应包含可核对的文档链接及核对时间。

[`deepseek_pricing.py`](../gateway/providers/deepseek_pricing.py)可将已核对日期范围和节假日清单展开为高低峰 UTC 窗口，越过核对范围时拒绝生成。已核对的短期清单保存在[2026-12-30 至 2027-01-08 日历](deepseek-holidays-2026-12-30.json)；[`publish_deepseek_calendar.py`](../scripts/publish_deepseek_calendar.py)接受该格式的本地文件及四个价格版本 ID，逐窗发布，完全相同的重试不会复制窗口。该工具不自动抓取日历，也不自动刷新公开价。

PostgreSQL 隔离检查用上述 CNY 公开价及合成 Token 样本复算通过，并用本地文件发布 33 个短期窗口，重复发布保持 33 个。尚未对真实供应方账单逐笔对账。发布到持久化业务库前仍需核对当时的价目、日期覆盖范围、额外工具费用及测试预算。

2026-12-31 UTC 的[四路线真实调用](evidence/deepseek-four-routes-2026-12-31.md)使用当前空闲时段 CNY 参考价和一次性数据库验证返回 usage 的网关计价；这不是持久化业务库发布，也不是供应方账单对账。
