# 预算管理 API 本地验证（2026-12-31 UTC）

范围：W1.01、W1.03、W3.03 的管理角色、预算修改、资源版本和授权边界。使用一次性 SQLite 测试库与假上游；PostgreSQL 16 另用一次性 `llmgateway_test` 数据库验证 0011 迁移和既有预算并发路径。未使用真实供应方凭证或请求正文。

运行：

```sh
uv run python -m unittest discover -s tests -q
python3 scripts/check_project.py
```

结果：50 个测试通过。`test_budget_management_roles_revision_and_admission` 验证平台管理员设置租户限额、租户管理员设置本租户账户与 Key 预算、普通用户只能读取本人范围、跨租户修改返回 404、缺少 CSRF 返回 403、过期 revision 返回 409、预算审计记录操作者账户 ID，以及 Key 零限额在上游调用前返回 429。`test_existing_attempt_gets_heartbeat_on_upgrade` 从旧 0009 表结构准备数据，升级到 head 后检查历史请求心跳、资源初始 revision 和旧审计记录。

临时 PostgreSQL 16 容器中执行 `uv run python scripts/smoke_postgres.py` 与 `uv run alembic check`，分别通过、显示 `No new upgrade operations detected.` 容器随后删除。该脚本覆盖三入口账务、异常恢复、重放、CNY 合成价格快照、预算并发占用和告警去重；本次未在 PostgreSQL 重跑 HTTP 角色测试。以上验证不代表服务器部署验收或用户通知渠道完成。
