# 原始资料归档

`plane-1-backlog-todo-2-3/` 是本次导入的原始目录快照，保留 `outputs/` 与 `work/` 的相对结构。20 个内容文件均按原字节保存；仅排除 macOS `.DS_Store`。原文件相对路径、大小和 SHA-256 见[导入清单](import-manifest.json)。

## 内容索引

| 资料 | 说明 |
| --- | --- |
| [源文本摘录](plane-1-backlog-todo-2-3/work/source-text.txt) | 模块关系与验证条件文本，含旧架构路径引用；并非完整逐轮对话 |
| [v0.3 Markdown](plane-1-backlog-todo-2-3/outputs/LLM-Gateway-服务方案-v0.3.md) / [HTML](plane-1-backlog-todo-2-3/outputs/LLM-Gateway-服务方案-v0.3.html) | 历史方案版本 |
| [v0.4 Markdown](plane-1-backlog-todo-2-3/outputs/LLM-Gateway-服务方案-v0.4.md) / [HTML](plane-1-backlog-todo-2-3/outputs/LLM-Gateway-服务方案-v0.4.html) | 导入时的最新主方案及阅览快照 |
| [D1 Markdown](plane-1-backlog-todo-2-3/outputs/D1-范围与契约/D1-范围与契约.md) / [HTML](plane-1-backlog-todo-2-3/outputs/D1-范围与契约/D1-范围与契约.html) / [JSON](plane-1-backlog-todo-2-3/outputs/D1-范围与契约/契约样本.json) | 契约 `d1-0.2-review` 的导入快照 |
| [扩展内容草稿](plane-1-backlog-todo-2-3/work/extensions.md) | 已合入 v0.4 的 EXT-01、EXT-02 内容 |
| [历史过程脚本](plane-1-backlog-todo-2-3/work/) | `revise.py`、`integrate.py`、`v03.py`、`v04.py`、`d1.py`、`finalize_d1.py`、`correct_d1_scope.py` |

## 使用边界

后续维护使用[当前工作文档](../README.md)指向的 `docs/` 与 `examples/`；本目录保留历史证据。HTML 不随工作文档自动更新。

历史脚本假设从原始目录运行，部分脚本通过字符串替换和 `exec` 复用其他脚本。`integrate.py` 依赖未导入的 v0.1，`v03.py` 依赖未导入的 v0.2 和 `gateway-v02-assets`，`revise.py` 使用不固定的首个 Markdown 输入。因此这组脚本不是完整、可靠的构建流水线，不能当作项目启动或文档重建命令直接执行。

源文本中的 Go 风格路径、Atlas 迁移等属于旧参考资料；当前后端选择以 D1 中的 Python / FastAPI 决定为准。保留这些历史文字用于溯源，不据此新增首版功能或依赖。
