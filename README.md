# LLM Gateway

面向 OpenAI / Anthropic 协议的通用 LLM 网关，计划提供统一推理入口、多租户授权、虚拟 Key、模型路由和可追溯账单。后端已选 Python / FastAPI，DeepSeek 用于兼容性验证。

**当前阶段：M2 本地最小产品演示已通过。页面登录与签发 Key、OpenCode 经该 Key 真实读取文件、同库 CNY 账本查询、预算拒绝与告警已串通；见[证据](docs/evidence/m2-local-demo-2027-01-01.md)。四条计划路线的基本文本、正常 SSE 与单函数两轮往返也已通过 DeepSeek 本地真实调用。完整协议与应用验收、供应方账单对账和服务器部署仍待完成。**

## 从这里开始

| 文档 | 用途 |
| --- | --- |
| [项目状态与下一步](docs/project-status.md) | 已确认决定、实际进展、待确认项和启动顺序 |
| [演示与交付里程碑](docs/milestones.md) | 技术原型、本地产品演示、系统联调与交付门槛及当前缺口 |
| [服务方案 v0.4](docs/plan.md) | 首版范围、架构、WBS、11 个项目日计划与验收标准 |
| [D1 范围与契约](docs/contracts/d1.md) | 三入口、四路线、管理 API、计量与账本约定；版本 `d1-0.2-review` |
| [契约样本](examples/contracts/d1.json) | 三种协议工具往返、用量事件 Schema 与合成账单预期 |
| [任务清单](docs/backlog.md) | 原有 27 个首版 Issue 和 8 个扩展 Issue，保留编号与启动条件 |
| [兼容性登记](docs/compatibility.md) | 路由与应用的验证状态和证据要求 |
| [D2 本地联调](docs/d2-local.md) | 最小网关、OpenCode 配置、实测结果与复现方式 |
| [首版实现进展](docs/implementation.md) | 数据库身份、迁移、启动方式与当前覆盖范围 |
| [本地网关控制台](gateway/web/admin.html) | 登录、签发虚拟 Key、查看本账户 CNY 消费与请求明细及预算告警；本地服务路径为 `/admin/` |
| [DeepSeek 价格核对](docs/pricing-deepseek.md) | 当前公开参考价、时段规则和发布边界 |
| [DeepSeek 四路线真实调用](docs/evidence/deepseek-four-routes-2026-12-31.md) | 基本文本、SSE、工具两轮与账本的本地证据 |
| [原始资料归档](archive/README.md) | 导入文件、旧版本、HTML 阅览稿、过程脚本与完整性清单 |

## 目录

```text
llmgateway/
├── README.md
├── AGENTS.md                  # 后续协作与资料维护约定
├── docs/
│   ├── plan.md                # 当前主方案 v0.4
│   ├── project-status.md      # 状态、决定与下一步
│   ├── backlog.md             # 按原编号整理的任务入口
│   ├── compatibility.md       # 待验证的协议与应用组合
│   ├── contracts/d1.md        # 当前契约草案
│   └── assets/                # 架构、数据流、依赖和排期 SVG
├── examples/contracts/d1.json # 合成输入与预期输出
├── gateway/                  # FastAPI 网关、预算管理与轻量管理页
├── migrations/               # 首版数据库迁移
├── d2/opencode.jsonc         # OpenCode 本地项目配置，无凭证
├── tests/                    # D2 假上游联调检查
├── scripts/check_project.py  # 本地链接、数据格式与归档完整性检查
└── archive/                   # 原始导入快照，保留原目录结构
```

## 开发与维护

资料校验从仓库根目录运行，需 Python 3.9 或更新版本，无第三方依赖：

```sh
python3 scripts/check_project.py
```

资料校验仅检查本地文件、链接、JSON/SVG 格式和归档哈希。D2 原型的启动见[本地联调说明](docs/d2-local.md)，数据库模式见[实现进展](docs/implementation.md)。两种模式均不代表服务器部署或首版验收通过。本机 DeepSeek 凭证使用标准 `DEEPSEEK_API_KEY` 环境变量；可复制 [`.env.example`](.env.example) 为被 Git 忽略的 `.env`，仅在本机填入实际值并限制文件权限。

维护以 `docs/` 与 `examples/` 为工作入口。D1 中明确的后续实施决定补充 v0.4；未确认的约定继续保留草案标记。范围、任务或兼容状态有变化时，同步相关清单并附证据。原始导入内容保留在 `archive/`，历史 HTML 作为导入时的阅览快照。

原文的“今天”、本机应用版本、模型与供应商地址是导入时的记录；当前实测信息以[D2 本地联调](docs/d2-local.md)为准。真实价格、服务器环境及其余协议路线仍需核实。D1–D11 表示相对项目日，不能直接当作当前日历承诺。
