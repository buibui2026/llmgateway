from pathlib import Path
from html import escape
import re,shutil,xml.etree.ElementTree as ET
out=Path('outputs'); asset=out/'gateway-v03-assets';asset.mkdir(exist_ok=True)
for p in (out/'gateway-v02-assets').glob('*.svg'):shutil.copyfile(p,asset/p.name)
md=(out/'LLM-Gateway-服务方案-v0.2.md').read_text().replace('v0.2','v0.3').replace('gateway-v02','gateway-v03')
def replace(a,b,v):
 global md
 md=md[:md.index(a)]+v.strip()+'\n\n'+md[md.index(b):]
def tbl(cols,rows):
 return '\n'.join('| '+' | '.join(map(str,r))+' |' for r in [cols,['---']*len(cols),*rows])
replace('**评审稿','## 1.', '''**开发与交付基准草案 · D1–D11**　人工负责排期、复核、排版与交付签收，后端、前端、测试和运维按职责使用 AI 辅助。D 表示项目日，实际开始日期由项目负责人填写。

**成功标准**

1. 使用者用网关地址、虚拟 Key、模型别名和接口格式接入编程应用。初期由 OpenCode 完成工具闭环，交付前所有列入清单的应用都能完成约定工作流。
2. 每个账户可以从自己的账单追到每把 Key、每次请求的用量和费用。平台可以解释一次重试或中断对上游成本和用户账单的影响。
3. 平台可以在应用配置稳定的情况下管理真实模型和凭证，发现故障并恢复服务。用户只需最小接入说明即可复现验收样例。

**验收标准**

| 编号 | 如何判定通过 | 验收记录 |
|---|---|---|
| AC1 接入与工具 | 四条发布路线分别通过文本、流式、工具用例。OpenCode、Zcode 及已登记的其他应用逐一验证其全部承诺组合，最终回答包含本地测试文件的实际值 | 应用版本、入口、模型、两轮请求 ID、预期与实测 |
| AC2 隔离与计费 | 两租户交叉查询与导出均拒绝。3.4 的账单按 Key 和账户复算一致，重放不重扣，未知用量可追查 | 隔离用例、用量样本、账本差异与复核记录 |
| AC3 运行与交接 | 第 6 节确认的运行指标通过，完成恢复演练和连续 1 天灰度，阻断项清零，由人复核签收 | 压测、恢复、灰度报告及签收记录 |

**可交付成果**

| 编号 | 交付物 | 对应工作包 |
|---|---|---|
| DLV1 | 可维护的范围基准、进度网络、版本化应用兼容清单、原型证据 | W0 |
| DLV2 | 可部署的网关服务、租户与凭证管理、协议适配和运行配置 | W1、W2、W5 |
| DLV3 | 计费账本、控制台、授权限内的查询与导出、应用接入指南 | W3、W4 |
| DLV4 | 全量验证报告、发布包、恢复与运维手册、灰度及签收记录 | W6、W7 |
''')
md=md.replace('授权限内','授权范围内').replace('验收时选取一个真实编程应用','初验时选取 OpenCode').replace('## 2. 范围与边界','## 2. 范围基准 · 范围说明')
replace('首发应用暂取','Responses 首版','''首批真实应用至少含 OpenCode、Zcode（按你前稿中的名称拼写）。D1 由项目负责人登记其他首发应用、准确产品名、版本、适用路由与能力。D2 先在 OpenCode 做最短端到端验证。交付前按整份清单复验，应用可以走不同协议。缺凭证、缺版本或失败的用例保留为未通过。

**范围基准组成**　此节界定产品边界，第 5.1 节定义 WBS 和工作包词典，第 5.2 节给出叶项。技术模块 A–Q 是架构视角，同一功能在 WBS 中只归属一次。基础组件沿用 PostgreSQL 和 Redis，优先单一网关服务加后台计量任务。优先交付接入、工具往返、租户隔离和可复算账单。复杂组织审批、严格余额预扣、支付开票及扩展媒体能力列入后续范围。

**维护记录**　v0.3 由项目负责人维护，D1 复核后登记生效日期。变更记录填写版本、日期、提出者、原因、受影响 WBS/Issue、验收用例、工期与批准人。获批后同步更新范围说明、词典、应用矩阵和进度图。项目负责人每天复核阻塞与剩余时差，并保存发布时的基准与实际完成记录。''')
replace('LiteLLM 【参考】','## 5.', '''LiteLLM 和《LLM网关模块结构图.html》仅作设计参考。首版按已承诺的入口、路由及工具契约选择最少的实现组件，沿用一个授权来源和一份计费账本。D1 留下实现决定和适用边界，D2 用一条真实 OpenCode 路线检验。增加组件应能解决已登记的验收缺口，并记录维护代价。

P0 共两天。D1 确定轻量实现、测试账户、价格与接口契约。D2 用 1 天完成最小原型和 OpenCode 工具闭环，保存两轮请求证据。其余路由、多应用及容量在集成阶段和交付前验证。''')
wp=[
('范围与原型','项目负责人','用户修订稿、测试账号、应用安装包','基准与兼容清单、OpenCode 两轮请求证据','A、B'),
('身份与授权','后端 A','身份与管理契约','租户隔离、模型授权、虚拟 Key 生命周期','C'),
('推理接口与协议适配','后端 B','原型已验证、供应方凭证','三入口、四路由及流式工具记录','D'),
('用量与账本','计费后端','事件样例、价格口径','计价、预算、查询 API 与幂等账本','E'),
('控制台与接入说明','前端','访问角色、接口样例','页面、导出入口、配置说明','F'),
('运行控制与集成','平台后端','已验证的协议契约、配置与运行环境','限流、配置、故障处理、可观测的集成版本','G、H'),
('综合验收','测试','可部署集成版本、冻结的应用清单','逐应用报告、压测与回归证据','I'),
('发布与交接','运维','集成包、灰度账户与备份环境','演练记录、灰度报告、运维手册与签收','J、K、L')]
issues=[
 [('A','基准管理','登记范围、WBS、资源与排期','基准签入版本记录，全部叶项可定位'),('A','应用与接口契约','冻结首发应用矩阵、模型、验收样例与价格口径','至少列 OpenCode、Zcode 版本，接口及事件样本经双方复核'),('B','轻量原型','用 OpenCode 跑真实文本、流式与工具往返','本地执行一次工具，最终回答与测试文件一致，保留请求记录')],
 [('C','身份','建立租户、账户、角色及管理端登录','两租户身份解析正确，管理端操作受角色限制'),('C','凭证','签发、轮换、过期与撤销虚拟 Key','仅首次显示明文，撤销后按时拒绝新请求'),('C','授权','约束模型列表与对象属主，记录管理审计','列表只含授权模型，越权详情、修改均拒绝并可追查')],
 [('D','入口','实现三入口解析、校验与协议错误体','各入口合法样本可解析，错误样本零上游调用'),('D','模型路由','解析别名、能力与候选渠道','选中合法渠道，能力缺失返回明确错误'),('D','适配器','实现三条原生调用与 Chat → Messages 桥接','按真实模型和渠道凭证出站，四路线非流式结构正确'),('D','SSE','转换增量与终态，处理取消','客户端可复原文本、识别结束及中断'),('D','函数工具','保持工具 ID、参数、顺序和结果关联','多工具、空参、分片和连续两轮样例往返通过')],
 [('E','事实记录','持久化请求、尝试与原始 usage','出站前有尝试 ID，事件可重放，缺 usage 可检索'),('E','计价与对账','固定价格版本，归一化类别、入账和冲正','标准账单复算一致，重试成本可区分，重放不重扣'),('E','预算准入','按租户、账户、Key 检查已知消费并登记在途','到阈值拒绝新请求，终态清理在途并发出阈值提醒'),('E','消费查询','实现按 Key、账户的明细、汇总及导出接口','在授权范围内，汇总等于明细之和，未决笔数可见')],
 [('F','管理台','实现账户、Key、授权、渠道与价格配置页面','按角色完成配置、轮换、启停并看到生效状态'),('F','消费与接入','实现账单下钻、导出和各应用配置说明','按 Key 找到请求并导出，接入说明给出地址、格式、别名与凭证位置')],
 [('G','配置管理','保存渠道与密钥引用、版本化校验发布和回退','部署加载完整快照，错误变更保留有效版本'),('G','限流与故障','实现 RPM、并发、超时、健康冷却和安全切换','达限拒绝，部分输出后不切换，释放占用'),('G','隐私与观测','屏蔽凭证、记录实际模型耗时和账务积压告警','日志无正文和明文 Key，可凭请求 ID 查渠道和告警'),('H','系统集成','对接真实身份、四路由、预算、账本及控制台','签发 Key → 请求 → 记录尝试 → 查账导出在集成环境通过')],
 [('I','真实应用验收','执行冻结矩阵内全部应用与能力组合','逐格附版本、路由及请求证据，OpenCode 和 Zcode 均完成真实工具闭环'),('I','隔离与账务回归','复验跨租户读写、重放、缺失用量与待核对补记','零越权和零重扣，异常对账样本闭合'),('I','性能与缺陷复验','验证并发、开销、吊销、可见延迟并复验缺陷','第 6 节指标有测量记录，阻断缺陷清零')],
 [('J','发布与恢复','准备发布包、迁移、探针，演练备份恢复与回滚','从备份恢复并核账，配置可回退，在途流可排空'),('K','灰度','受邀租户连续运行 1 天并逐日对账','关键指标、异常请求与账务差异有记录和处理结论'),('L','交付','归档接入文档、验收证据、运行手册及版本','人工复核排版，登记交付版本、接收人和签收结果')]]
# activity DAG: duration, prerequisites, gate
acts={
'A':('范围与契约',1,'','人确认范围、真实应用版本和调用契约'),
'B':('OpenCode 原型',1,'A','OpenCode 工具结果实际回传'),
'C':('身份与权限',3,'A','隔离与吊销用例通过'),
'D':('协议与工具',3,'B','四条路线的流式与工具契约通过'),
'E':('计量与账本',3,'A','标准样本可复算、可重放'),
'F':('控制台与指南',3,'A','使用样本 API 的页面走查通过'),
'G':('运行控制',2,'B','配置、限流、追踪与故障样本通过'),
'H':('系统联调',2,'CDEFG','真实授权、推理及账单串通，产出候选包'),
'I':('全量应用验收',2,'H','全部发布矩阵与回归通过'),
'J':('发布恢复演练',1,'H','同版候选包恢复、回滚通过'),
'K':('受邀灰度',1,'IJ','连续 1 天灰度与对账完成'),
'L':('交付签收',1,'K','项目负责人复核并签收')}
es={};ef={};lf={};ls={}
for k,(_,d,p,_) in acts.items(): es[k]=max((ef[q] for q in p),default=0);ef[k]=es[k]+d
for k,(_,d,p,_) in reversed(acts.items()): lf[k]=min((ls[q] for q in acts if k in acts[q][2]),default=ef['L']);ls[k]=lf[k]-d
crit={k for k in acts if es[k]==ls[k]}
assert ef['L']==11 and crit==set('ABDHIKL')
def win(k):return f'D{es[k]+1}'+(f'–D{ef[k]}' if ef[k]>es[k]+1 else '')
def issueid(w,i):return f'W{w}.{i+1:02}'
section='''## 5. 范围基准与进度计划

### 5.1 WBS 与工作包词典

WBS 根节点为“LLM Gateway 首版交付”。下表每行对应一个工作包，第 5.2 节为其完整子 Issue。一个叶项只计入一个父包，单元验证随实现交付，W6 负责跨模块与真实应用验收。项目管理、原型、验收、发布和交接也计入范围。表中负责人为唯一责任角色，具体承接人由项目负责人排定。AI 辅助实现、写测试和整理证据，人工负责复核、协调和最终签收。

'''+tbl(['WBS / 工作包','唯一负责人','输入 / 边界起点','交付边界与完成证据','进度活动','子 Issue'],[(f'W{w} {n}',r,inp,deliv,act,f'{issueid(w,0)}–{issueid(w,len(issues[w])-1)}') for w,(n,r,inp,deliv,act) in enumerate(wp)])+'''

### 5.2 Plane 模块与完整子 Issue

每个 W 包作为一个 Plane 模块。子 Issue 继承该包负责人和范围，其输入与启动条件见对应活动。包内需要多角色协作时，由唯一负责人合并结果。Todo 填齐负责人、活动窗口与验收条件，Done 附可复现的证据。缺陷修复回到原实现 Issue，测试负责复验。

'''
for w,group in enumerate(issues):
 section+=f'**W{w} {wp[w][0]} · {wp[w][1]}**\n\n'+tbl(['Issue','模块','交付动作','验收条件','活动'],[(issueid(w,i),m,t,a,k) for i,(k,m,t,a) in enumerate(group)])+'\n\n'
section+='''### 5.3 活动顺序与紧前关系

![开发活动紧前关系图](gateway-v03-assets/dependencies.svg)

箭头表示前项完成且通过表中验证后，后项才能启动。同一活动内可以用约定样本先行开发。C、E、F 在 A 确认契约后并行，分别使用身份、用量和界面样本。D、G 等 B 的真实 OpenCode 闭环通过后启动。H 是五条开发线的汇合点。I 与 J 共用同版候选包，可以并行；若修复影响该包，需要在新版本复验受影响项后再灰度。

'''+tbl(['活动','紧前活动（全部通过）','计划窗口','持续天数','总时差（天）','解除依赖所需证据'],[(k+' '+n,'、'.join(p) or '开始',win(k),d,ls[k]-es[k],g) for k,(n,d,p,g) in acts.items()])+'''

### 5.4 11 天进度计划与关键路径

![11 天进度与关键路径](gateway-v03-assets/schedule.svg)

**关键路径为 A → B → D → H → I → K → L，共 11 天。** 按紧前关系正推得到最早完成日，再从 D11 反推最晚开始日。表中总时差为两次开始时点之差。C、E、F、G、J 各有 1 天机动时间。机动时间按分支理解，多个并行活动的时差不能累加到总工期。

里程碑沿用压缩后的 2 + 2 + 3 + 2 + 2 天。D1–D2 定范围并完成 1 天原型，D3–D4 实现调用主线，D5–D7 补齐路由并贯通真实账务，D8–D9 完成全量验收和演练，D10 连续灰度 1 天，D11 人工复核、排版与交付。

并行假设为身份后端、协议后端、计费后端、平台后端、前端可以各自使用独立分支和测试样本，D8 测试与运维分别使用验收和演练环境。角色可由同一人借助 AI 统筹，但人工评审、真实账号和环境是共享资源。每日由人排定审核时段；关键活动未通过时，保留实际阻塞，重算下游日期。D1 前需备好供应方权限、应用安装包和测试预算。'''
replace('## 5. 阶段','## 6.',section)
md=md.replace('## 6. 评测与验收','''## 6. 评测与验收

### 6.1 发布矩阵与验收记录

D1 建立矩阵，每行登记应用准确名称/版本、入口、模型别名、真实渠道、承诺能力、负责人。至少纳入 OpenCode、Zcode，其他首发应用按同一规则登记。D2 在 OpenCode 记录初验。D8–D9 对所有已登记应用的每个承诺组合复验文本、SSE、工具往返，并独立跑完四条协议路线的契约测试。逐格填写通过/失败/阻塞、请求 ID 与证据链接。未经批准的空白、阻塞或失败项均阻止签收。''').replace('灰度至少连续 7 天','灰度连续 1 天').replace('以 OpenCode 作验证候选，后续补充其他平台','OpenCode 初验，交付前全验 OpenCode、Zcode 和登记的其他应用').replace('资源不足或全自研时需重新估算','共享资源冲突或关键活动延期时更新进度网络')
md=md.replace('以下为 P0 后需冻结','以下为 D2 原型结束时需冻结')
def tx(x,y,s,size=16,c='#173653',where='start',weight=500):
 return f'<text x="{x}" y="{y}" fill="{c}" font-size="{size}" font-weight="{weight}" text-anchor="{where}">{escape(str(s))}</text>'
def box(x,y,w,h,c,r=7):return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" rx="{r}"/>'
def save_svg(name,title,w,h,s):
 obj=f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}" width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="font-family:system-ui,PingFang SC,sans-serif"><title>{title}</title>'+box(0,0,w,h,'#f6f9fb')+s+'</svg>'
 ET.fromstring(obj);(asset/name).write_text(obj)
red='#a13c29';blue='#235e7a'
s=tx(18,31,'紧前关系 · 每个箭头都要求前项验证通过',20,weight=650)
# Logical network uses vertical orientation and separate horizontal buses for fork/join.
positions={'A':(360,56),'B':(620,144),'C':(24,238),'E':(194,238),'F':(364,238),'D':(534,238),'G':(704,238),'H':(364,335),'I':(250,425),'J':(476,425),'K':(364,519),'L':(364,609)}
edges=[]
for dst in acts:
 for src in acts[dst][2]:edges.append((src,dst))
def edge(src,dst):
 x,y=positions[src];x+=77;y+=55;u,v=positions[dst];u+=77
 color=red if src in crit and dst in crit else blue
 bus={'A':125,'B':218,'H':406,'I':503,'J':503,'K':594}.get(src,314)
 # allocate A branch to left of B to avoid overlapping A->B route
 return f'<path d="M{x} {y}V{bus}H{u}V{v-4}" fill="none" stroke="{color}" stroke-width="2"/><path d="M{u-4} {v-7}l4 7 4-7" fill="{color}"/>'
for a,b in sorted(edges,key=lambda t:t[0] in crit and t[1] in crit):s+=edge(a,b)
for k,(x,y) in positions.items():
 c=red if k in crit else blue
 s+=box(x,y,154,55,c)+tx(x+77,y+23,k+' '+acts[k][0],15,'white','middle',650)+tx(x+77,y+44,win(k),14,'white','middle')
s+=tx(18,697,'砖红色为关键活动，蓝色为可并行分支。D1–D11 为项目日。',15)
save_svg('dependencies.svg','紧前关系图',890,715,s)
s=tx(18,32,'11 天进度基准',22,weight=650)+tx(650,32,'砖红：关键路径　蓝：并行活动',15)
for day in range(1,12):
 x=201+58*(day-1);s+=box(x,51,54,410,'#ecf2f5',3)+tx(x+27,72,'D'+str(day),14,where='middle')
for i,k in enumerate(acts):
 y=88+i*31;c=red if k in crit else blue
 s+=tx(18,y+17,k+'  '+acts[k][0],15)+box(201+58*es[k],y,58*(ef[k]-es[k])-4,24,c,4)
save_svg('schedule.svg','进度计划和关键路径',872,476,s)
base='LLM-Gateway-服务方案-v0.3'
(out/(base+'.md')).write_text(md)
src=Path('work/revise.py').read_text()
render=src[src.index('def inline(s):'):src.index("assert all(f'id=")]
ini=render.index(" if s in ('@@ARCH@@'");end=render.index(' if s.startswith',ini)
render=render[:ini]+''' if s.startswith('!['):
  name,path=re.fullmatch(r'!\\[(.*?)\\]\\((.*?)\\)',s).groups()
  parts.append('<figure><figcaption>'+escape(name)+'</figcaption><div class="canvas">'+(out/path).read_text()+'</div></figure>');continue
'''+render[end:]
render=render.replace('LLM Gateway 服务方案 · 图解修订版','LLM Gateway 服务方案 v0.3').replace('<a href="#modules">模块说明</a>','<a href="#s5-1">WBS 词典</a><a href="#s5-2">子 Issue</a><a href="#s5-3">紧前关系</a><a href="#s5-4">进度计划</a><a href="#s6">验收</a>').replace('position:sticky;top:0;background:#fff','white-space:nowrap;overflow-x:auto;position:sticky;top:0;background:#fff')
exec(render)
(out/(base+'.html')).write_text(html)
from html.parser import HTMLParser
class Audit(HTMLParser):
 def __init__(self):super().__init__();self.ids=[];self.links=[];self.fig=0
 def handle_starttag(self,t,a):
  d=dict(a)
  if 'id'in d:self.ids.append(d['id'])
  if t=='a' and d['href'].startswith('#'):self.links.append(d['href'][1:])
  if t=='figure':self.fig+=1
audit=Audit();audit.feed(html);assert set(audit.links)<=set(audit.ids) and audit.fig==4
assert not re.search('人日|103–136|连续 7 天|第一周|v0.2',md)
assert set(act for g in issues for act,_,_,_ in g)==set(acts)
assert all(len(re.findall(r'^\| '+re.escape(issueid(w,i))+r' \|',md,re.M))==1 for w,g in enumerate(issues) for i in range(len(g)))
print('issues',sum(map(len,issues)), 'days',ef['L'], 'critical',sorted(crit),'slack',{k:ls[k]-es[k] for k in acts}, 'verified figures',audit.fig)
