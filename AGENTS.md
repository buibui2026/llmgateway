# 仓库协作约定

## 项目与资料

- 先读 `README.md`、`docs/project-status.md`，再按任务查看 `docs/plan.md` 与 `docs/contracts/d1.md`。
- 当前仓库已有 D2 本地 Chat 原型和首版数据库身份/事实基础；不要把它当成可部署的首版服务。其余文档、合成样本或历史脚本也不能当成已运行的实现。
- 主方案为 v0.4，契约为 `d1-0.2-review`。D1 中明确的后续决定补充主方案；歧义需记录，不能擅自扩大首版范围。
- 保留 W0–W7、W0.01–W7.03 及 EXT 子项的原编号。任务完成与兼容通过均需可复现证据。
- Python / FastAPI 是已确认的后端方向。网关通用支持 OpenAI / Anthropic 协议；DeepSeek 是验证渠道，供应商特定字段应留在渠道配置或适配器中。

## 文件维护

- 当前工作文档放在 `docs/`，合成样本放在 `examples/`。引用使用相对路径。
- `archive/plane-1-backlog-todo-2-3/` 是原始快照，不直接修改；历次生成脚本仅供溯源，不作为构建入口执行。
- `archive/import-manifest.json` 记录原始文件哈希。更新工作副本时保留归档与变更依据。
- `docs/backlog.md` 和 `docs/compatibility.md` 是状态索引，细节以主方案与契约为依据。变更涉及范围、契约或状态时同步索引。
- 历史安装版本、地址、模型、价格与“今天”等表述需在使用前核实，不能据此声称当前可用。
- D2 的本地运行方式与实测范围见 `docs/d2-local.md`；服务端部署前仍须完成首版身份、账本和运行控制。
- 数据库模式的覆盖范围与本地复现方式见 `docs/implementation.md`，变更数据模型时同步迁移文件。
- 不将供应方凭证、虚拟 Key 明文、真实请求正文或本地 `.env` 写入版本库。

## 验证

资料修改后运行 `python3 scripts/check_project.py`。该命令不验证上游可用性、完整 JSON Schema 语义或业务实现；涉及这些内容时补充相应验证与证据。
