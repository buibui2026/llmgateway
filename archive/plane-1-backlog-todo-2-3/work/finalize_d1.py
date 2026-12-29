from pathlib import Path
import json,re
from html import escape
out=Path('outputs/D1-范围与契约')
p=out/'D1-范围与契约.md';m=p.read_text()
m=m.replace('供应商、真实模型、应用版本和实现语言待确认，因此 W0.01、W0.02 保持 In Progress。','用户已确定 DeepSeek、Python / FastAPI，并给出 ZCode 官网。应用原型与真实调用环境尚待就绪，W0.01、W0.02 的最终签收仍待复核。')
m=m.replace('负责人确认实现栈、实际角色承接与测试环境','Python / FastAPI 已确认，实际角色承接与测试环境待登记')
m=m.replace('补齐供应商/真实模型/价格来源，确认 OpenCode 和 Zcode 的准确产品及版本','DeepSeek 已确认，ZCode 本机版本已登记，OpenCode 版本、实际凭证位置与可调用模型权限待验证')
idx=m.index('## 1.')
m=m[:idx]+'''**已确认的实施决定**

| 项目 | 决定与依据 |
|---|---|
| 实现栈 | 用户确定 Python / FastAPI。采用单服务加后台计量任务，使用 httpx 对接上游，PostgreSQL 保存事实与账本，Redis 承担共享限流和缓存。SQLAlchemy/Alembic 作为持久化与迁移建议 |
| 第一供应商 | 用户确定 DeepSeek。D2 优先验证 Chat → Chat，网关别名建议 `coding-main`。适配器直接按供应商契约实现 |
| 原型模型 | 本次暂选官方文档列出的 `deepseek-flash`，使用非思考模式 `thinking.type=disabled` 降低首轮适配复杂度。需用真实账户确认可调用，允许改为该账户实际可用的模型 |
| 上游地址 | 官方 Chat 基址 `https://api.deepseek.com`，请求路径 `/chat/completions`。供应商凭证引用 `DEEPSEEK_API_KEY`，应用端仍提交网关虚拟 Key |
| 应用 | OpenCode 为 D2 初验应用，本次 shell 未发现其 CLI。ZCode 已识别为 Z.ai 产品，本机 `/Applications/ZCode.app` 版本 **4.2.1**，官网给出的下载版本不替代本机记录 |
| 后续路由 | 原定三入口、四路线仍是首版目标。DeepSeek 其他原生协议按文档和真实响应分别验证。Chat → Messages 的桥接仍需测试自身适配，不能只测上游原生接口 |
| 价格 | 合成 CNY 示例仅作账务用例。DeepSeek 官方当前列出 USD 价目并区分缓存命中和调用时段，真实成本的价格版本须保留模型与适用时间规则，按账户结算记录复核 |

以上 DeepSeek 配置与非思考工具用法已对照官方资料，真实账户尚未调用。ZCode 官网确认产品身份，其自定义网关地址及协议配置能力仍需实际应用验证。[DeepSeek 接入](https://api-docs.deepseek.com/)、[工具调用](https://api-docs.deepseek.com/guides/tool_calls/)、[模型与价格](https://api-docs.deepseek.com/quick_start/pricing/)、[ZCode 官网](https://zcode.z.ai/cn)

'''+m[idx:]
m=m.replace('max_tokens 与 max_completion_tokens 兼容处理按真实模型验证后登记。','max_tokens 与 max_completion_tokens 兼容处理按真实模型验证后登记。DeepSeek 的出站参数按其原生接口白名单映射，先采用非思考工具调用，不能将不同模式所需字段静默丢弃。')
m=m.replace('price_version 固定账户计价版本，上游实际成本依据实际渠道价目记录','price_version 固定账户计价版本，上游实际成本依据 provider_price_version 记录，并保存 pricing_tier 与其时间规则')
m=m.replace('事件可重放。JSON 样本中','事件可重放。账户计价与供应方成本分别保留价格版本，避免同一供应方分时定价导致追溯错误。JSON 样本中')
m=m.replace('## 7. 待确定项与启动边界','## 7. 真实环境待办与启动边界')
a=m.index('| Q1 |');b=m.index('\n\nW0.01/W0.02',a)
m=m[:a]+'''| Q1 | DeepSeek 本地凭证引用/文件位置、账户可用模型、测试预算与实际结算币种 | 供应商已定，模型暂选 deepseek-flash，真实验证前核实权限及价目 |
| Q2 | OpenCode 的运行版本/路径，其他首发应用的准确清单 | ZCode 4.2.1 已登记，初验仍先用 OpenCode；完整支持清单由 W6 实测 |
| Q3 | 各责任角色实际承接、环境和审核时段 | Python / FastAPI 已确认，复核并行窗口与共享资源 |
'''+m[b:]
m=m.replace('计价小数位、管理 API 路径和会话方式是本次提出的开发约定','原型模型、计价小数位、管理 API 路径和会话方式是本次提出的开发约定')
p.write_text(m)
j=out/'契约样本.json';d=json.loads(j.read_text())
d['implementation']={"language":"Python","framework":"FastAPI","upstream_client":"httpx","persistence":"PostgreSQL","shared_state":"Redis","selected_by_user":["language","framework","DeepSeek"]}
d['prototype_route']={"model_alias":"coding-main","provider":"DeepSeek","base_url":"https://api.deepseek.com","path":"/chat/completions","upstream_model":"deepseek-flash","model_status":"proposed_pending_account_test","credential_ref":"DEEPSEEK_API_KEY","parameters":{"thinking":{"type":"disabled"}},"verification_status":"not_run"}
d['applications']=[{"name":"OpenCode","version":None,"stage":"D2_initial","verification":"not_run"},{"name":"ZCode","website":"https://zcode.z.ai/cn","path":"/Applications/ZCode.app","version":"4.2.1","stage":"pre_delivery","gateway_configuration":"pending_validation","verification":"not_run"}]
d['protocol_fixtures']['chat']['request']['model']='coding-main'
d['protocol_fixtures']['chat']['tool_response']['model']='coding-main'
d['protocol_fixtures']['chat']['next_request']['model']='coding-main'
for event in d['usage_events']:
 event['model_alias']='coding-main'
 event['provider_price_version']='fixture_provider_cny_v1'
 event['pricing_tier']='fixture_flat'
 d['usage_event_schema']['properties']['provider_price_version']={"type":"string","minLength":1}
 d['usage_event_schema']['properties']['pricing_tier']={"type":"string","minLength":1}
for field in ['provider_price_version','pricing_tier']:
 if field not in d['usage_event_schema']['required']:d['usage_event_schema']['required'].append(field)
j.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
# Render the execution note with local links and working section anchors.
def inline(s):
 tokens=[]
 def link(match):
  tokens.append('<a href="'+escape(match[2],quote=True)+'">'+escape(match[1])+'</a>')
  return '\x00'+str(len(tokens)-1)+'\x00'
 s=re.sub(r'\[([^\]]+)\]\(([^)]+)\)',link,s)
 s=escape(s)
 s=re.sub(r'`([^`]+)`',r'<code>\1</code>',s)
 s=re.sub(r'\*\*(.+?)\*\*',r'<strong>\1</strong>',s)
 return re.sub(r'\x00(\d+)\x00',lambda x:tokens[int(x[1])],s)
parts=[];lines=m.splitlines();i=0
while i<len(lines):
 s=lines[i];i+=1
 if not s:continue
 if s.startswith('#'):
  level=len(s)-len(s.lstrip('#'));title=s[level:].strip()
  num=re.match(r'\d+(?:\.\d+)*',title)
  anchor='s'+num[0].replace('.','-') if num else 'title'
  parts.append(f'<h{level} id="{anchor}">{inline(title)}</h{level}>')
 elif s.startswith('|'):
  rows=[s]
  while i<len(lines) and lines[i].startswith('|'):rows.append(lines[i]);i+=1
  def row(s,tag):return '<tr>'+''.join(f'<{tag}>{inline(cell.strip())}</{tag}>' for cell in s.strip('|').split('|'))+'</tr>'
  parts.append('<div class="table"><table><thead>'+row(rows[0],'th')+'</thead><tbody>'+''.join(row(x,'td') for x in rows[2:])+'</tbody></table></div>')
 else:parts.append('<p>'+inline(s)+'</p>')
css='body{margin:0;color:#203747;background:#fff;font:16px/1.75 system-ui,"PingFang SC",sans-serif}main,nav{max-width:1120px;margin:auto;padding:0 24px}main{padding-bottom:60px}nav{display:flex;gap:20px;position:sticky;top:0;background:white;border-bottom:1px solid #d2dde3;padding-top:12px;padding-bottom:12px;overflow:auto;white-space:nowrap}h1{font-size:28px}h2{padding-top:22px;margin-top:32px;border-top:1px solid #d2dde3}h2,h3{scroll-margin-top:70px}a{color:#075e82}code{background:#edf3f6;padding:2px 4px;border-radius:3px;overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #cfdae2;vertical-align:top;text-align:left;padding:10px}th{background:#edf4f7}.table{overflow:auto}p{max-width:100ch}@media print{nav{display:none}tr{break-inside:avoid}}'
nav='<nav><a href="#s2">范围</a><a href="#s3">应用接口</a><a href="#s4">前后端契约</a><a href="#s5">用量与账本</a><a href="#s6">D2 验证</a><a href="#s7">真实环境待办</a></nav>'
html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>D1 范围与契约</title><style>'+css+'</style></head><body>'+nav+'<main>'+''.join(parts)+'</main></body></html>'
(out/'D1-范围与契约.html').write_text(html)
