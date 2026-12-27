# Local renderer for the team's edited Markdown. Write to a staging file only.
from pathlib import Path
import sys
pkg = Path(sys.argv[1]).resolve()
dest = Path(sys.argv[2]).resolve()
def rd(f):
    return f.read_text(encoding="utf-8-sig")
def put(f, s):
    f.write_bytes(s.encode())

from markdown_it import MarkdownIt
from lxml import html as H
from urllib.parse import unquote
from html import escape
md=MarkdownIt('commonmark',{'html':True}).enable('table')
sections=[('check','逐项验收','docs/contest/评审核对.md'),('questions','现场问答','docs/proj7-defense/qa-final.md'),('script','逐字讲稿','docs/contest/proj7-recording-script.md'),('tools','分工与 AI','docs/contest/ai_usage.md'),('prompts','关键交互','docs/contest/proj7-prompts.md'),('sources','上游来源','docs/contest/compliance.md')]
targets={pkg/p:anc for anc,title,p in sections}
out=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Dedsec · 评审与实录手册</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#eef2f5;color:#1e2943;font:16px/1.82 "Microsoft YaHei",sans-serif}main{max-width:1130px;margin:auto}article{background:white;margin:22px 0;border-radius:16px;padding:23px 4.5% 40px;scroll-margin-top:84px;overflow-wrap:anywhere}h1{font-size:30px;line-height:1.45;margin:12px 0;color:#151d36}h2{font-size:22px;line-height:1.4;margin-top:35px;padding-top:20px;border-top:1px solid #d5dced}h3{font-size:19px;margin:29px 0 10px;color:#5039ad}p{margin:10px 0}a{color:#007469;text-underline-offset:3px}code,pre{font:15px/1.62 Consolas,monospace;color:#4732a1;background:#f0edff;border-radius:4px;padding:1px 4px}pre{padding:18px 23px;background:#171e32;color:#d9e8ff;overflow:auto;border-radius:8px}pre code{background:none;color:inherit;padding:0}table{border-collapse:collapse;width:100%;font-size:15px;margin:20px 0}td,th{border-bottom:1px solid #dce1ec;padding:10px 13px;text-align:left}th{color:white;background:#29355c;white-space:nowrap}td:first-child{width:20%}tr:nth-child(even){background:#f4f7fb}
nav{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;background:#151d36;align-items:center;justify-content:center;padding:13px 12px;gap:6px 21px}nav a{color:white;text-decoration:none;font-weight:600}nav a:first-child,nav a:hover{color:#cefc88}
article>div:first-child{display:flex;justify-content:space-between;font-size:14px;color:#64728d}blockquote{border-left:4px solid #8b79ef;padding:9px 18px;margin:14px 0;background:#f6f5ff;font-size:18px}
@media(max-width:760px){nav{font-size:14px;gap:3px 12px}table{display:block;overflow:auto}td{min-width:134px}article{scroll-margin-top:110px}}
@media print{body{background:#fff;font-size:10pt}nav{display:none}article{break-before:page;padding:0;margin:0}h2,h3{break-after:avoid}tr,blockquote{break-inside:avoid}pre{white-space:pre-wrap;color:#182238}td,th{font-size:9pt}th{color:#182238}a{color:inherit}}
</style><nav><a href="index.html">← 演示</a>''']
for anc,title,f in sections:out.append(f'<a href="#{anc}">{title}</a>')
out.append('<a href="技术报告.pdf">报告 PDF</a></nav><main>')
for i,(anc,title,f) in enumerate(sections,1):
    body=H.fragment_fromstring(md.render(rd(pkg/f)),create_parent='section')
    for e in body.xpath('.//a[@href]'):
        u=e.get('href')
        if u.startswith(('https://','http://','#')):continue
        target=((pkg/f).parent/unquote(u.split('#')[0])).resolve()
        assert target.is_relative_to(pkg) and target.exists(),(u,f)
        route='#'+targets[target] if target in targets else '../../'+target.relative_to(pkg).as_posix()
        if target==pkg/'docs/contest/proj7-final-report.md':route='技术报告.pdf'
        e.set('href',route)
    out.append(f'<article id="{anc}"><div><span>DEDSEC　/　{str(i).zfill(2)}　{title}</span><a href="../../{f}">Markdown 原文</a></div>'+H.tostring(body,encoding='unicode')+'</article>')
put(dest,''.join(out)+'</main></html>')
print('Guide sections:',len(sections),dest.stat().st_size)

