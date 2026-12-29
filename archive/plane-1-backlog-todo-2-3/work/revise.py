from pathlib import Path
from html import escape
import re, xml.etree.ElementTree as ET
out=Path('outputs')
orig=next(out.glob('*.md')).read_text()
def txt(x,y,s,sz=15,color='#19334b',bold=400,anchor='start'):
 return f'<text x="{x}" y="{y}" font-size="{sz}" fill="{color}" font-weight="{bold}" text-anchor="{anchor}">{escape(s)}</text>'
def rect(x,y,w,h,bg,edge='none',r=9):
 return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{bg}" stroke="{edge}"/>'
def arrow(path,k='main'):
 colors={'main':'#1a577d','cfg':'#70539b','fact':'#197768'}
 return f'<path d="{path}" fill="none" stroke="{colors[k]}" stroke-width="2" marker-end="url(#{prefix}{k})"/>'
def svg(h,title,body):
 colors={'main':'#1a577d','cfg':'#70539b','fact':'#197768'}
 defs=''.join(f'<marker id="{prefix}{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10Z" fill="{v}"/></marker>' for k,v in colors.items())
 return f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}" width="1100" height="{h}" viewBox="0 0 1100 {h}" style="font-family:system-ui,PingFang SC,sans-serif"><title>{title}</title><defs>{defs}</defs>'+rect(0,0,1100,h,'#fbfcfe')+body+'</svg>'
def box(x,y,w,title,sub,bg='#fff',edge='#94abbc'):
 return rect(x,y,w,66,bg,edge)+txt(x+w/2,y+27,title,16,bold=650,anchor='middle')+txt(x+w/2,y+51,sub,13,anchor='middle')
prefix='a'
a=rect(144,20,812,530,'#fff','#9eb2c0')+txt(163,47,'LLM Gateway 服务边界',17,bold=680)
for y,label,bg in [(64,'控制面', '#f4eff9'),(214,'数据面','#edf5fb'),(393,'计量面','#edf7f3')]:
 a+=rect(157,y,786,130,bg)+txt(172,y+24,label,16,bold=650)
a+=box(8,109,123,'管理员','配置与授权')+arrow('M131 142H171','cfg')
a+=box(173,109,190,'管理台 / 管理 API','账户、Key、渠道、价目')+arrow('M363 142H412','cfg')+box(414,109,210,'配置发布','校验并生成版本快照')+arrow('M624 142H690','cfg')+box(692,109,230,'运行配置','权限、路由、凭证引用、价格')
a+=arrow('M805 175V253','cfg')+txt(820,208,'加载快照',13,'#70539b')
a+=box(8,257,123,'调用应用','持有虚拟 Key')+box(173,257,150,'协议入口','识别入口与凭证')+box(346,257,160,'鉴权与准入','归属、授权、限额')+box(529,257,157,'模型路由','别名 → 渠道 / 模型')+box(709,257,213,'协议适配与上游传输','转换请求、注入供应方 Key')+box(975,257,119,'供应方','真实模型')
for x,z in [(131,173),(323,346),(506,529),(686,709),(922,975)]: a+=arrow(f'M{x} 278H{z-1}')
a+=arrow('M1034 323V360H860')+rect(541,343,319,34,'#e4f0fb','#86a5bd')+txt(700,365,'响应适配 · 文本 / SSE / 工具事件',15,bold=600,anchor='middle')+arrow('M541 360H66V324')
a+=arrow('M895 323V435','fact')+txt(910,380,'调用事实',13,'#197768')
a+=box(701,437,221,'请求、尝试与用量事实','持久化开始、完成和异常')+arrow('M701 470H637','fact')+box(414,437,222,'计价、账本与对账','按固定价格版本幂等入账')+arrow('M414 470H367','fact')+box(173,437,193,'消费查询','按租户、账户、Key 汇总')+arrow('M173 470H133','fact')+box(8,437,123,'账户持有人','查看授权账单')
a+=txt(167,577,'持久化建议使用 PostgreSQL 保存配置、调用事实和账本；Redis 维护共享限流与缓存状态。',15)
arch=svg(600,'网关框架架构图',a)
prefix='s'
xs=[100,406,726,1003]
def seq(y,i,j,label,k='main'):
 x,z=xs[i],xs[j]; return arrow(f'M{x} {y}H{z}',k)+txt((x+z)/2,y-8,label,14,anchor='middle')
def note(y,i,s):
 x=xs[i]; width=max(138,len(s)*15+12)
 return rect(x-width/2,y-17,width,26,'#edf3f8')+txt(x,y+1,s,14,bold=560,anchor='middle')
b=''
for x,t in zip(xs,['应用 / 本地工具','网关数据面','供应方模型','计量与账本']):
 b+=rect(x-88,8,176,35,'#213f58')+txt(x,31,t,16,'white',630,'middle')+f'<path d="M{x} 45V687" stroke="#b1c2ce" stroke-dasharray="4 4"/>'
b+=seq(84,0,1,'① 虚拟 Key、别名、消息、工具定义')+note(117,1,'验证归属、预算和能力，选定上游')+seq(159,1,3,'② 持久登记请求 R1 与上游尝试 A1','fact')+seq(201,1,2,'③ 真实模型名、上游鉴权、转换后的请求')+seq(245,2,1,'④ 文本或工具调用，JSON 或 SSE 增量')+seq(287,1,0,'⑤ 按入口协议返回内容、工具 ID 和参数')+seq(327,1,3,'⑥ R1 完成状态与已取得的 usage，按 Key 入账','fact')
b+=rect(8,350,1084,34,'#e4f0ee')+txt(24,373,'工具分支　普通文本在第 ⑥ 步结束。收到工具调用时，应用继续执行下列步骤。',16,bold=600)
b+=note(414,0,'执行本地工具一次')+seq(459,0,1,'⑦ 工具 ID、执行结果及必要上下文')+seq(502,1,3,'⑧ 再次鉴权、准入后，登记新请求 R2 与尝试 A2','fact')+seq(545,1,2,'⑨ 按上游协议提交关联的工具结果')+seq(588,2,1,'⑩ 模型基于工具结果继续回答')+seq(631,1,0,'⑪ 返回最终回答及协议结束状态')+seq(674,1,3,'⑫ R2 独立记账，按同一账户、Key 汇总','fact')
flow=svg(700,'从模型请求到工具回传和记账的数据流程图',b)
for s in [arch,flow]: ET.fromstring(s)
rows=[
('管理台与权限管理（L / M）','管理员提交账户、Key、模型授权、渠道与价格变更。','校验租户和操作权限，写配置、审计和凭证引用，交给配置发布。','租户管理员只能管理本租户资源。'),
('配置发布（J）','读取已批准的配置变更。','向数据面发布完整版本。鉴权、路由和计价分别读取所需字段。','无效配置发布失败，在途请求沿用已选版本。'),
('协议入口（A）','应用发送 Chat、Responses 或 Messages 请求。','提取入口类型、虚拟 Key、模型别名和协议对象，交给鉴权。','缺少必填字段时返回该入口的错误体。'),
('身份与模型授权（B）','虚拟 Key、请求别名、服务端绑定关系。','确定租户、账户、Key ID 和允许的模型，交给准入与路由。','撤销 Key 后在约定时限内拒绝新请求。'),
('限流与预算准入（G / H）','身份、并发和 RPM 状态、已入账金额与预算。','放行并登记在途占用，或拒绝请求。终止时释放占用。','已知额度耗尽时，上游调用数为零。'),
('模型路由（C）','授权别名、请求能力与渠道快照。','选择渠道、真实模型和出口协议，交给适配器。','带工具请求只选已验证支持该能力的渠道。'),
('协议适配（D）','入口对象、路由结果、凭证引用及上游响应。','出站替换模型和凭证，转换消息与工具结构。回程映射为应用协议。','跨协议后工具结果仍能关联原调用 ID。'),
('传输与流式处理（E / F）','上游请求、响应、SSE 字节流或取消信号。','传输层管理尝试、超时与取消。流处理按入口逐帧交付并报告终态。','客户端中断后释放连接，部分输出不会触发自动重放。'),
('用量事实与观测（K）','请求开始、上游尝试、终态、原始 usage。','按请求和尝试持久记录实际渠道、模型、耗时与用量，交给计价。','流中断且缺少 usage 时可按请求 ID 查到待核对记录。'),
('计价、账本与查询（H / K / P / M）','用量事实、价格版本、账户归属。','生成供应方成本及账户费用，按 Key、账户、租户提供授权账单查询。','同一事件重放一次，账户金额保持一致。'),
('隐私与运行保障（I / Q）','各服务的日志、健康状态、配置与在途请求。','过滤敏感头，向运维提供就绪状态、排空与回滚结果。','日志无明文 Key，实例下线前停止接收新请求。')]
table='| 模块（原图编号） | 接收什么 | 负责什么，交给谁 | 验收示例 |\n|---|---|---|---|\n'+'\n'.join('| '+' | '.join(r)+' |' for r in rows)
md=orig.replace('服务方案 v0.1','服务方案 v0.1 · 图解修订版',1)
start=md.index('```mermaid');end=md.index('```',start+3)+3
md=md[:start]+'''@@ARCH@@

图中紫色箭头表示配置发布，蓝色表示模型调用与回传，绿色表示计量和消费查询。应用只配置网关地址、入口协议、别名与虚拟 Key。供应方地址、真实模型与凭证由平台配置。架构图中的方框按职责划分，部署时可合并在同一进程。

#### 首版模块与接口

'''+table+'''

附件中的视频任务（N）和 Trace 正文归档（O）留到后续。H 同时出现在准入和计价两行，因为请求开始时要检查预算，请求结束后才能按实际用量入账。M 在管理和查询两处提供界面，费用由同一账本计算。
'''+md[end:]
md=md.replace('### 3.2 一次请求的完整过程','''### 3.2 一次请求的完整过程

@@FLOW@@

示例中，应用用同一把虚拟 Key 发起两次推理请求。R1 返回工具调用，R2 带着工具结果取得最终回答。两次请求分别记录输入、输出和费用。流式调用在第 ④、⑤ 步交替转发增量，直到入口协议给出终态。

**异常分支**　鉴权失败、超额或模型能力不匹配时，网关直接返回该入口的错误，不产生上游尝试。上游中断时记录该次尝试和已观察用量，缺少最终 usage 的进入待核对。已输出内容的流终止后，由应用决定下一步。

**消费查询**　用户登录管理台，选择账期与 Key。查询接口校验账户归属，从账本汇总该 Key 的 Token 数、费用与待核对笔数。点击明细可追到 R1、R2 及各自实际使用的模型。
''')
def inline(s):
 s=escape(s); s=re.sub(r'`([^`]+)`',r'<code>\1</code>',s);s=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',s)
 return re.sub(r'\[([^\]]+)\]\((https://[^)]+)\)',r'<a href="\2">\1</a>',s)
parts=[];lines=md.splitlines();i=0
while i<len(lines):
 s=lines[i];i+=1
 if not s.strip():continue
 if s in ('@@ARCH@@','@@FLOW@@'):
  name,fig=('框架架构图',arch) if s=='@@ARCH@@' else ('数据流程图',flow)
  parts.append('<figure><figcaption>'+name+'</figcaption><div class="canvas">'+fig+'</div></figure>');continue
 if s.startswith('#'):
  n=len(s)-len(s.lstrip('#'));t=s[n:].strip(); idv='s'+re.match(r'[0-9.]+',t).group().strip('.').replace('.','-') if t[0].isdigit() else ('modules' if n==4 else 'top')
  parts.append(f'<h{n} id="{idv}">{inline(t)}</h{n}>');continue
 if s.startswith('|'):
  rows0=[s]
  while i<len(lines) and lines[i].startswith('|'):rows0.append(lines[i]);i+=1
  def row(line,tag):return '<tr>'+''.join('<'+tag+'>'+inline(x.strip())+'</'+tag+'>' for x in line.strip('|').split('|'))+'</tr>'
  parts.append('<div class="scroll"><table><thead>'+row(rows0[0],'th')+'</thead><tbody>'+''.join(row(x,'td') for x in rows0[2:])+'</tbody></table></div>');continue
 if re.match(r'^(- |\d+\. )',s):
  pat=r'^- ' if s.startswith('- ') else r'^\d+\. ';tag='ul' if pat==r'^- ' else 'ol'; items=[s]
  while i<len(lines) and re.match(pat,lines[i]):items.append(lines[i]);i+=1
  parts.append('<'+tag+'>'+''.join('<li>'+inline(re.sub(pat,'',x))+'</li>' for x in items)+'</'+tag+'>');continue
 parts.append('<p>'+inline(s)+'</p>')
style='body{font:16px/1.75 system-ui,"PingFang SC",sans-serif;color:#1e3446;margin:0}main,nav{max-width:1150px;margin:auto;padding:0 24px}h1,h2,h3,h4{line-height:1.4;scroll-margin-top:4em}h2{margin-top:2.3em;border-top:1px solid #c5d6df;padding-top:22px}h3{margin-top:2em}nav{position:sticky;top:0;background:#fff;border-bottom:1px solid #cbd6da;display:flex;gap:20px;align-items:center;min-height:50px;z-index:2}a{color:#105879}p,li{max-width:94ch}table{border-collapse:collapse;width:100%}th,td{padding:9px 12px;border:1px solid #ccd9df;text-align:left;vertical-align:top}th{background:#edf4f7}figure{margin:18px 0}figcaption{font-size:1.15em;font-weight:650;padding:10px 0}.canvas,.scroll{overflow-x:auto}.canvas svg{width:100%;min-width:900px;height:auto;display:block}code{background:#eff4f7;border-radius:3px;padding:2px 4px}main{padding-bottom:60px}@media print{nav{display:none}.canvas svg{min-width:0}figure,tr{break-inside:avoid}}'
html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LLM Gateway 服务方案 · 图解修订版</title><style>'+style+'</style><nav><a href="#s3-1">框架架构图</a><a href="#s3-2">数据流程图</a><a href="#modules">模块说明</a></nav><main>'+''.join(parts)+'</main></html>'
assert all(f'id="{k}"' in html for k in ['modules','s3-1','s3-2'])
assert html.count('<svg ')==2 and '@@' not in html
(out/'LLM-Gateway-方案-图解修订版.html').write_text(html)
