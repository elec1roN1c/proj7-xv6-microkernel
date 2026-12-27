# Local renderer for the team's edited Markdown. Write to a staging file only.
from pathlib import Path
import sys
pkg = Path(sys.argv[1]).resolve()
dest = Path(sys.argv[2]).resolve()
def rd(f):
    return f.read_text(encoding="utf-8-sig")
import re, hashlib
def hashof(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()

from markdown_it import MarkdownIt
from lxml import html as H
from xml.sax.saxutils import escape as esc
from urllib.parse import unquote
from reportlab.lib.colors import HexColor as color
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph,Table,TableStyle
from reportlab.lib.styles import ParagraphStyle
for key,name in [('cn','msyh.ttc'),('bd','msyhbd.ttc'),('mono','consola.ttf')]:
    pdfmetrics.registerFont(TTFont(key,'C:/Windows/Fonts/'+name,subfontIndex=0))
pdfmetrics.registerFontFamily('cn',normal='cn',bold='bd',italic='cn',boldItalic='bd')
path=pkg/'docs/contest/proj7-final-report.md'
sections=rd(path).split('\n## ')
md=MarkdownIt('commonmark',{'html':True}).enable('table')
docs=[H.fragment_fromstring(md.render(x if not i else '## '+x),create_parent='article') for i,x in enumerate(sections)]
refs={}
def rel(url):
    f=(path.parent/unquote(url).split('#')[0]).resolve()
    assert f.exists(),f
    return f.relative_to(pkg).as_posix()
for i,doc in enumerate(docs):
    for el in doc.xpath('.//a'):
        if el.get('href').startswith('https:'): continue
        target=rel(el.get('href'))
        if target not in refs: refs[target]=(len(refs)+1,i,el.text_content())
W,P=A4; pad=41; U=W-2*pad; navy='#141D35';teal='#00685F';purple='#5141B8';blue='#DCE5F1';slate='#43536C';light='#F1F5FA'
def markup(e):
    s=esc(e.text or '').replace('\n',' ')
    for x in e:
        body=markup(x)
        if x.tag=='code': body=f'<font color="{purple}">'+body+'</font>'
        if x.tag=='strong':body='<b>'+body+'</b>'
        if x.tag=='br':body='<br/>'
        if x.tag=='a':
            url=x.get('href')
            if url.startswith('https:'): u=url
            else:
                n=refs[rel(url)][0];u=f'#ref{n}';body+=f'<font size="7"> [{n:02d}]</font>'
            body=f'<a href="{esc(u)}" color="{teal}">'+body+'</a>'
        s+=body+esc(x.tail or '').replace('\n',' ')
    return s
def para(s,size,lead=1.53,ink=navy,font='cn',wrap='CJK'):
    return Paragraph(s,ParagraphStyle('t',fontName=font,fontSize=size,leading=size*lead,wordWrap=wrap,textColor=color(ink),splitLongWords=True))
def table(el,sz):
    rows=el.xpath('thead/tr|tbody/tr')
    k=len(rows[0]);w={2:[.255,.745],3:[.218,.384,.398],4:[.205,.26,.27,.265],5:[.16,.16,.27,.23,.18]}[k]
    if 'LoongArch' in rows[0].text_content() and k==3:w=[.49,.255,.255]
    if 'LoongArch' in rows[0].text_content() and k==4:w=[.305,.195,.235,.265]
    cells=[[para(markup(v),sz*.9,1.39,'#ffffff' if i==0 else (navy if j else '#27366C'),'bd' if i==0 else 'cn') for j,v in enumerate(r)] for i,r in enumerate(rows)]
    return Table(cells,[x*U for x in w],style=TableStyle([('BACKGROUND',(0,0),(-1,0),color('#27375D')),('ROWBACKGROUNDS',(0,1),(-1,-1),[color(light),color('#FBFCFE')]),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(0,1),(-1,-1),.4,color(blue)),('TOPPADDING',(0,0),(-1,-1),sz*.47),('BOTTOMPADDING',(0,0),(-1,-1),sz*.47),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7)]))
def layout(doc,sz):
    blocks=[]
    for e in list(doc)[1:]:
        if e.tag=='table':block=table(e,sz)
        elif e.tag=='p':block=para(markup(e),sz)
        elif e.tag=='h3':block=para(markup(e),sz*1.19,1.3,purple,'bd')
        elif e.tag in ['ul','ol']:
            for j,item in enumerate(e):
                prefix='•　' if e.tag=='ul' else str(j+1)+'. '
                blocks.append((para(prefix+markup(item),sz*.96,1.46),sz*.56))
            continue
        elif e.tag=='pre':
            text='<br/>'.join(esc(l) for l in e.text_content().strip().splitlines())
            block=Table([[para(text,sz*.86,1.23,navy,'mono')]], [U],style=[('BACKGROUND',(0,0),(-1,-1),color('#EEF2FC')),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),('LEFTPADDING',(0,0),(-1,-1),11)])
        else:raise ValueError(e.tag)
        blocks.append((block,sz*(.58 if e.tag=='h3' else .91)))
    return [(b,b.wrap(U,1000)[1],g) for b,g in blocks]
c=Canvas(str(dest),pagesize=A4,pageCompression=1)
c.setTitle('proj7 | AI 辅助的 xv6 微内核化重构');c.setAuthor('Dedsec');c.setSubject('2026 操作系统设计赛 · 技术报告 · 5795bdf')
def txt(x,y,t,size=10,f='cn',ink=navy,right=False):
    c.setFont(f,size);c.setFillColor(color(ink))
    (c.drawRightString if right else c.drawString)(x,y,t)
def bar(x,y,w,h,clr):
    c.setFillColor(color(clr));c.rect(x,y,w,h,stroke=0,fill=1)
def guide(number,t,tag):
    c.bookmarkPage(tag);c.addOutlineEntry(t,tag,level=0)
    bar(pad,P-48,U,.65,blue);bar(pad,P-49,46,2.7,purple);bar(pad,45,U,.65,blue)
    txt(pad,P-36,'DEDSEC    /    proj7     +     TECHNICAL REPORT',10,'mono',purple)
    txt(W-pad,P-36,'操作系统设计赛     /     功能挑战赛道',9,'cn',slate,True)
    txt(pad,25,'5795bdf   /   9ad1476b      •      RISC-V  +  LoongArch',9,'mono',slate)
    txt(W-pad,25,f'{number:02d}   /   {total:02d}',10,'mono',purple,True)
    if number!=2:c.linkRect('', 'index',(pad,16,pad+245,40),relative=0,thickness=0)
def rowlabel(no,title):
    sz=min(21.0, (U-50)/pdfmetrics.stringWidth(title,'bd',1))
    txt(pad,P-90,no,23,'mono',purple);txt(pad+45,P-90,title,sz,'bd')
def drawdoc(doc,i,top):
    for s in [11.65,11.4,11.15,10.9,10.65,10.4,10.15,9.9,9.65,9.4,9.15,8.9,8.65,8.4,8.15]:
        blocks=layout(doc,s)
        height=sum(h+g for b,h,g in blocks)-blocks[-1][-1]
        if height<=top-60: break
    assert height<=top-55,(i,height)
    y=top
    for b,h,g in blocks:
        y-=h;b.drawOn(c,pad,y);y-=g
    print(i,s,round(top-height),end=' | ')
refpages=(len(refs)+24)//25;total=22+refpages
guide(1,'概览','cover')
bar(pad,P-178,U,112,navy)
txt(pad+18,P-96,'SYSTEMS    /    xv6   •   2026    /    DEDSEC',11,'mono','#CFF297')
txt(pad+18,P-137,'AI 辅助的 xv6 微内核化重构',24,'bd','#FFFFFF')
txt(pad+18,P-160,'用户态服务   /   写入结果判定   /   双架构实测',10,'cn','#D2DBEA')
drawdoc(docs[0],0,P-202)
bar(pad,75,U,131,light)
txt(pad+15,181,'同一条 write，故障时点决定返回值',11,'bd',purple)
txt(pad+15,157,'写入 tail 后，让共享偏移的另一个描述符再写入 ! 。',10,'cn',slate)
for j,word in enumerate(['head!', 'headtail!']):
    y=124-j*30
    txt(pad+15,y,['提交前退出','提交后丢回复'][j],10,'bd')
    for k in range(9):
        x=pad+118+k*24
        v=word[k] if k<len(word) else ' '
        bar(x,y-6,21,21,'#BEE782' if v=='!' else blue if v==' ' else purple if k>=4 else navy)
        txt(x+7,y,v,12,'mono',navy if v=='!' else '#FFFFFF')
    txt(pad+355,y,['返回 −1    /    偏移 4','返回 4     /    偏移 8'][j],10,'cn',teal)
c.linkRect('', 'sec5',(pad,75,W-pad,206),relative=0,thickness=0)
c.showPage()
guide(2,'阅读导航','index');rowlabel('00','从一次写入读懂本项目')
txt(pad,P-119,'点击章节跳转。正文中的绿色编号链接指向文末工程路径表，页脚左侧返回本页。',10,'cn',slate)
for j,doc in enumerate(docs[1:]):
    y=P-154-j*27.72
    num,title=doc[0].text_content().strip().split('　',1)
    if j in [1,4,14,15,18]:bar(pad,y-7,U,25,'#EFEDFC')
    txt(pad+9,y,num,11,'mono',purple);txt(pad+47,y,title,10.7,'bd' if j in [1,4,14,15,18] else 'cn');txt(W-pad-10,y,f'{j+3:02d}',11,'mono',teal,True)
    c.linkRect('',f'sec{j+1}',(pad,y-6,W-pad,y+16),relative=0,thickness=0)
txt(pad,110,'附录    /    工程路径索引',12,'bd',teal);c.linkRect('','ref1',(pad,105,W-pad,125),thickness=0)
txt(pad,81,'默认单槽 · 对照版与可选实验按各节标识区分。独立 crash 入口的覆盖边界见第 15 节。',9.7,'cn',slate)
c.showPage()
for i,doc in enumerate(docs[1:],1):
    title=doc[0].text_content().strip()
    guide(i+2,title,'sec'+str(i));rowlabel(*title.split('　',1));drawdoc(doc,i,P-110);c.showPage()
for i in range(refpages):
    guide(i+23,f'工程路径 {i+1}','dir'+str(i));rowlabel('A'+str(i+1),'工程路径索引')
    txt(pad,P-114,'均从项目根目录查找。左侧为引用编号，点行即可返回首次引用的章节。',10,'cn',slate)
    for j,(target,(n,sec,desc)) in enumerate(list(refs.items())[i*25:(i+1)*25]):
        y=P-148-j*25.3
        c.bookmarkPage('ref'+str(n))
        if j%2==0:bar(pad,y-8,U,24,light)
        txt(pad+7,y,f'{n:02d}',9.8,'mono',teal)
        font='cn' if re.search('[^ -~]',target) else 'mono'
        txt(pad+35,y,target,min(9.8,(U-45)/pdfmetrics.stringWidth(target,font,1)),font)
        c.linkRect('',f'sec{sec}' if sec else 'cover',(pad,y-7,W-pad,y+15),thickness=0)
    c.showPage()
c.save()
print('\n',len(refs),total,hashof(dest))

