from pathlib import Path
import re,json
from html import escape
out=Path('outputs/D1-范围与契约');p=out/'D1-范围与契约.md';m=p.read_text()
m=m.replace('契约版本 d1-0.1-review','契约版本 d1-0.2-review')
m=m.replace('用户已确定 DeepSeek、Python / FastAPI，并给出 ZCode 官网。','用户已确定网关通用支持 OpenAI/Anthropic 协议，DeepSeek 用于兼容性验证，后端采用 Python / FastAPI，并给出 ZCode 官网。')
m=m.replace('| 第一供应商 | 用户确定 DeepSeek。D2 优先验证 Chat → Chat，网关别名建议 `coding-main`。适配器直接按供应商契约实现 |','| 网关定位 | 面向 OpenAI 和 Anthropic 两套协议的通用网关。应用入口覆盖 Chat Completions、Responses、Messages，上游按渠道声明其协议与能力 |\n| 验证供应商 | 用户选定 DeepSeek 验证两套兼容接口。D2 先用 OpenCode 跑最短闭环，并分别验证 OpenAI Chat 与 Anthropic Messages 的文本、SSE 和工具往返 |')
m=m.replace('| 上游地址 | 官方 Chat 基址 `https://api.deepseek.com`，请求路径 `/chat/completions`。供应商凭证引用 `DEEPSEEK_API_KEY`，应用端仍提交网关虚拟 Key |','| 验证渠道地址 | DeepSeek 的 OpenAI 兼容基址为 `https://api.deepseek.com`，Chat 路径为 `/chat/completions`。Anthropic 兼容基址为 `https://api.deepseek.com/anthropic`，Messages 路径为 `/v1/messages`。地址、模型和 `DEEPSEEK_API_KEY` 引用均存于验证渠道配置 |')
m=m.replace('| 后续路由 | 原定三入口、四路线仍是首版目标。DeepSeek 其他原生协议按文档和真实响应分别验证。Chat → Messages 的桥接仍需测试自身适配，不能只测上游原生接口 |','| 首版路由 | 三入口、四路线按通用协议实现。DeepSeek 的两种兼容方式分别作为测试渠道，Chat → Messages 桥接独立验证。Responses 契约与验证单列 |')
m=m.replace('以上 DeepSeek 配置与非思考工具用法','以上 DeepSeek 配置与非思考工具用法')
m=m.replace('[DeepSeek 接入](https://api-docs.deepseek.com/)、','[DeepSeek 接入](https://api-docs.deepseek.com/)、[Anthropic 兼容接口](https://api-docs.deepseek.com/guides/anthropic_api/)、',1)
anchor='## 3. 应用接口契约'
addition='''**实现约束**　协议适配层分别处理 OpenAI Chat、OpenAI Responses、Anthropic Messages 的请求、响应、工具和流事件。渠道配置提供供应方标识、base_url、endpoint、鉴权方式、真实模型、支持能力与参数白名单。共享模块负责租户、授权、路由、限流、用量和账本。供应方额外行为留在渠道适配配置或局部适配器中。

新增兼容供应商时先登记渠道和价目，再跑同一套协议及账务用例。DeepSeek 的模型名、非思考参数、特殊 usage 和分时价目只在 DeepSeek 验证渠道生效。核心模块通过协议和配置工作，首版实现至少以可替换的合成渠道验证模型与地址切换，D2 再用 DeepSeek 取得真实证据。

'''
m=m.replace(anchor,addition+anchor)
m=m.replace('| 文本与 SSE | 在同一路线分别验证普通返回和持续输出，另做取消与参数分片 |','| 双协议与 SSE | 分别经 OpenAI Chat、Anthropic Messages 验证普通返回、持续输出、工具结果回传及取消。OpenCode 的实际入口和独立协议用例分别记录 |')
p.write_text(m)
j=out/'契约样本.json';d=json.loads(j.read_text());d['contract_version']='d1-0.2-review'
d['implementation']['selected_by_user']=['language','framework','OpenAI_and_Anthropic_protocol_support']
d['implementation']['purpose']='provider_neutral_gateway'
d['implementation']['protocol_adapters']=['openai_chat','openai_responses','anthropic_messages']
d['implementation']['validation_provider']='DeepSeek'
route=d.pop('prototype_route')
route['purpose']='validation_only'
route['protocol']='openai_chat'
d['prototype_routes']=[route,{**route,'model_alias':'coding-messages','base_url':'https://api.deepseek.com/anthropic','path':'/v1/messages','protocol':'anthropic_messages'}]
d['validation_requirements']={'generic_contracts':['openai_chat','openai_responses','anthropic_messages'],'deepseek_live':['openai_chat','anthropic_messages'],'cross_protocol':['openai_chat_to_anthropic_messages'],'live_status':'not_run','provider_switch':'run synthetic replacement channel against same contract'}
j.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
src=Path('work/finalize_d1.py').read_text()
exec(src[src.index('def inline(s):'):])
assert m.count('## 3. 应用接口契约')==1 and len(d['prototype_routes'])==2
assert all(r['purpose']=='validation_only' for r in d['prototype_routes'])
assert d['implementation']['protocol_adapters']==['openai_chat','openai_responses','anthropic_messages']
print('D1 Markdown、HTML、JSON 已同步，DeepSeek 改为双协议验证渠道。')
