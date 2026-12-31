# 预算告警管理页本地验证（2026-12-31 UTC）

范围：W4.01 的轻量登录与预算告警页，配合 W3.03 的会话告警列表。页面由同一 FastAPI 服务在 `/admin/` 提供，HTML、CSS、JavaScript 均为仓库内文件，不依赖外部前端服务。

运行：

```sh
uv run python -m unittest discover -s tests -q
node --check gateway/web/assets/admin.js
python3 scripts/check_project.py
```

`test_admin_console_serves_protected_alert_client` 检查 `/admin/` 页面及同源样式、脚本可加载，页面带 `no-store`、限制脚本和连接来源的 CSP、防嵌入与禁用 MIME 嗅探响应头；告警数据端点无管理会话时返回 401。原有预算告警测试覆盖登录后 API 的角色范围、分页、租户金额遮蔽及跨租户拒绝。脚本使用 DOM `textContent` 显示服务端字段，不写入浏览器存储；登录和退出复用既有会话与 CSRF 接口。

页面仅显示预算告警，首页可见时每 30 秒轮询，支持刷新、翻页和退出。未完成真实浏览器视觉验收；完整管理台、邮件和主动推送仍待开发。测试凭证、真实请求正文和本地环境文件未进入仓库。
