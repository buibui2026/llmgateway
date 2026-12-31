# 预算告警列表本地验证（2026-12-31 UTC）

范围：W3.03 已持久化预算拒绝告警的管理会话读取出口。使用一次性 SQLite 测试库和假上游，不使用真实供应方凭证或请求正文。

运行：

```sh
uv run python -m unittest discover -s tests -q
python3 scripts/check_project.py
```

`test_budget_alert_feed_scopes_and_redacts_tenant_amounts` 分别触发 Key、账户、租户限额拒绝和另一租户拒绝，检查上游调用数为零，重复 Key 拒绝不产生重复告警。普通用户只能分页读取所属账户、Key 与所在租户的告警；租户告警不返回金额。租户管理员可读取本租户完整告警，平台管理员可读取全部告警；另一租户用户不可读取这些告警，也不能以其 ID 作为可见游标。无管理会话返回 401，非法 limit 返回 400，时间字段包含 UTC 偏移。

临时 PostgreSQL 16 容器中执行 `uv run python scripts/smoke_postgres.py` 和 `uv run alembic check`，均通过。前者在原有预算并发场景后读取告警列表，验证用户租户金额遮蔽、租户管理员金额可见和另一租户隔离；后者显示 `No new upgrade operations detected.` 容器随后删除。

本接口提供持久的会话轮询出口。尚未接入管理界面、邮件或主动推送；D1 端点清单没有此路径，作为 Q5 暂定实现待复核。此证据不代表服务器环境验收。
