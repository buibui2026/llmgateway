# D2 本地联调记录

网关最终部署在服务器。本页记录本地原型与 OpenCode 接入方式；部署时更换网关地址，完善租户鉴权、持久账本和运行控制后再开放远程访问。

## 已跑通的范围

- OpenCode CLI v2.7.0 已安装；它的 JSON 配置由使用者在本机个人设置 `~/.config/opencode/opencode.jsonc` 中维护，不属于网关服务仓库。项目目录内的 `d2/opencode.jsonc` 也被 Git 忽略，防止私人覆盖配置误入仓库。OpenCode 使用网关虚拟 Key 和 `gateway/coding-main`；D2 本地演示请求发往 `http://127.0.0.1:8765/v1`。
- 网关由 [`gateway/app.py`](../gateway/app.py) 提供，接收 Chat Completions，验证本地虚拟 Key、映射模型别名，再将请求发往 DeepSeek。`GET /v1/models` 和 `/_prototype/requests` 供本地联调。
- OpenCode 实际执行文件读取工具，经网关取得模型回答；最终回答与当次 `d2/fixture.txt` 一致。一次完整复测产生 3 个 OpenCode 请求，均已完成且取得 usage；其中工具调用 ID 与后续工具结果 ID 匹配。另用同一网关执行一次非流式文本请求，返回 `OK` 且取得 usage。共 4 个请求的请求 ID、尝试 ID、工具关联和用量保存在本地忽略文件 `d2/evidence.json`；没有上传请求正文或凭证。
- 本地假上游测试覆盖错误 Key、错误模型在出站前拒绝、两轮工具 ID 关联、模型别名映射和 SSE 透传。执行 `uv run python -m unittest discover -s tests -v`。

这证明 D2 的 OpenCode 工具链路可用。**它不是首版上线验收**：当前只有一个本地虚拟 Key、一个 Chat 路由和进程内的临时请求记录。尚无租户隔离、持久账本、预算、Responses/Messages 路由、跨协议桥接或服务端部署。账单金额尚未按真实价目计算。

首次联调曾遇到一次上游连接失败，OpenCode 随后重试并完成回答；后续独立复测的 4 个请求均已完成。真实部署前仍需按 W5 处理超时、重试和断流时的用量事实。

## 在本机复现

需要 Python 3.9+、`uv`、OpenCode CLI v2，以及本机 DeepSeek 凭证文件。凭证文件包含 `DEEPSEEK_API_KEY=...`，不放入仓库。OpenCode CLI 的安装方式见[官方安装文档](https://opencode.ai/docs/)；自定义网关配置参考[官方 Providers 文档](https://opencode.ai/docs/providers/)。

```sh
uv sync
python3 -c 'import secrets; print("GATEWAY_VIRTUAL_KEY=" + secrets.token_urlsafe(32))' > .env.d2
chmod 600 .env.d2
set -a; source .env.d2
uv run python scripts/run_local_gateway.py --credential-file /path/to/local/deepseek.env
```

上面最后一条命令保持运行。使用者先在本机个人 OpenCode JSON 中配置兼容提供商、网关 `/v1` 地址、`coding-main` 模型别名，并填入与 `.env.d2` 相同的网关虚拟 Key。此 JSON 不上传仓库。另开终端，在仓库根目录执行：

```sh
set -a; source .env.d2
cd d2
opencode run --model gateway/coding-main 'Read fixture.txt using your file tool and report its exact value. Do not guess.'
```

测试文件的值应在每次测试前重新生成，并在提示词中只给路径，不给文件值。虚拟 Key 及 OpenCode 配置只留在使用者本机或部署时的密钥管理系统中。

## 后续服务端接入

服务端部署阶段将 OpenCode 配置中的 `settings.baseURL` 改为网关的 HTTPS 地址并保留 `/v1`。先完成 W1 的租户和 Key 生命周期、W2 的多协议适配、W3 的事实与账本、W5 的运行控制，再通过 W5.04 联调和 W6 验收。当前 `run_local_gateway.py` 固定监听 `127.0.0.1:8765`，仅适用于本地原型。真实应用的模型、工具、流式和账单能力应按[兼容性登记](compatibility.md)逐项复测。
