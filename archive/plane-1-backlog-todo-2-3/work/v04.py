from pathlib import Path
from html import escape
import re
out=Path('outputs')
stem='LLM-Gateway-服务方案-v0.4'
old=(out/'LLM-Gateway-服务方案-v0.3.md').read_text()
md=old.replace('服务方案 v0.3','服务方案 v0.4',1).replace('**维护记录**　v0.3','**维护记录**　v0.4')
md=md.replace('首批真实应用至少含','**已登记的后续扩展**　EXT-01 指定租户不限额与多成员使用；EXT-02 独立供应商的 TTS、ASR 等垂类 API 接入。两项需求的范围、验收和后续子 Issue 见第 9 节。\n\n首批真实应用至少含')
md=md.rstrip()+'\n\n'+Path('work/extensions.md').read_text()
src=Path('work/revise.py').read_text()
render=src[src.index('def inline(s):'):src.index("assert all(f'id=")]
ini=render.index(" if s in ('@@ARCH@@'");end=render.index(' if s.startswith',ini)
render=render[:ini]+''' if s.startswith('!['):
  name,path=re.fullmatch(r'!\\[(.*?)\\]\\((.*?)\\)',s).groups()
  parts.append('<figure><figcaption>'+escape(name)+'</figcaption><div class="canvas">'+(out/path).read_text()+'</div></figure>');continue
'''+render[end:]
render=render.replace('LLM Gateway 服务方案 · 图解修订版','LLM Gateway 服务方案 v0.4').replace('<a href="#modules">模块说明</a>','<a href="#s5-1">WBS 词典</a><a href="#s5-2">子 Issue</a><a href="#s5-3">紧前关系</a><a href="#s5-4">进度计划</a><a href="#s6">验收</a><a href="#s9">后续扩展</a>').replace('position:sticky;top:0;background:#fff','white-space:nowrap;overflow-x:auto;position:sticky;top:0;background:#fff')
exec(render)
assert md.split('## 5.')[1].split('## 6.')[0]==old.split('## 5.')[1].split('## 6.')[0]
assert html.count('<figure>')==4 and len(re.findall(r'^\| EXT-0[12]\.\d',md,re.M))==8
assert all('id="'+x+'"' in html for x in re.findall('href="#([^"]+)',html))
(out/(stem+'.md')).write_text(md);(out/(stem+'.html')).write_text(html)
print('Verified baseline, navigation, figures and eight extension issues.')
