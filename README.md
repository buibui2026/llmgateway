# LLM Gateway

面向 OpenAI / Anthropic 协议的通用 LLM 网关，计划提供统一推理入口、多租户授权、虚拟 Key、模型路由和可追溯账单。后端已选 Python / FastAPI，DeepSeek 用于兼容性验证。

**当前阶段：方案与契约草案。仓库尚无网关服务、控制台或部署实现，真实上游与应用验证未执行。**

## 从这里开始

| 文档 | 用途 |
| --- | --- |
| [项目状态与下一步](docs/project-status.md) | 已确认决定、实际进展、待确认项和启动顺序 |
| [服务方案 v0.4](docs/plan.md) | 首版范围、架构、WBS、11 个项目日计划与验收标准 |
| [D1 范围与契约](docs/contracts/d1.md) | 三入口、四路线、管理 API、计量与账本约定；版本 `d1-0.2-review` |
| [契约样本](examples/contracts/d1.json) | 三种协议工具往返、用量事件 Schema 与合成账单预期 |
| [任务清单](docs/backlog.md) | 原有 27 个首版 Issue 和 8 个扩展 Issue，保留编号与启动条件 |
| [兼容性登记](docs/compatibility.md) | 路由与应用的验证状态和证据要求 |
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
├── scripts/check_project.py  # 本地链接、数据格式与归档完整性检查
└── archive/                   # 原始导入快照，保留原目录结构
```

## 开发与维护

当前可执行的是资料校验，从仓库根目录运行，需 Python 3.9 或更新版本，无第三方依赖：

```sh
python3 scripts/check_project.py
```

校验仅检查本地文件、链接、JSON/SVG 格式和归档哈希，不代表接口或真实应用验收通过。网关启动命令、依赖清单和部署配置在实现后补充。

维护以 `docs/` 与 `examples/` 为工作入口。D1 中明确的后续实施决定补充 v0.4；未确认的约定继续保留草案标记。范围、任务或兼容状态有变化时，同步相关清单并附证据。原始导入内容保留在 `archive/`，历史 HTML 作为导入时的阅览快照。

原文的“今天”、本机应用版本、模型与供应商地址是当时的记录。本次整理未重新核实外部接口、价格、安装环境或凭证；实际开发前按[待确认项](docs/project-status.md)核实。D1–D11 表示相对项目日，不能直接当作当前日历承诺。
