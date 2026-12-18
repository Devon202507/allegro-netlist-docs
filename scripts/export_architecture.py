"""Render a reviewed MCU architecture from the skill topology JSON."""
import argparse, json, sys, os, re
from pathlib import Path
from xml.sax.saxutils import escape
import fitz
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as pm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('project',type=Path)
parser.add_argument('--config',type=Path)
parser.add_argument('--output-dir',type=Path)
parser.add_argument('--font',default=os.environ.get('MCU_FONT','C:/Windows/Fonts/msyh.ttc'))
parser.add_argument('--bold-font')
args=parser.parse_args()
def read(path):
 return json.loads(path.read_text('utf-8-sig'))
cfg=read(args.config or args.project/'architecture.json')
out=args.output_dir or args.project/'output'
top=read(out/'mcu_topology.json')
connectors=read(out/'connector_topology.json')
ref=cfg['mcu']
if not re.fullmatch(r'[A-Za-z0-9_-]+',ref): raise ValueError(ref)
chip=top[ref]
pins={str(row['pin']):row for row in chip['pins']}
groups=cfg['groups']
if not groups: raise ValueError('缺少功能分组')
for g in groups:
 if g['direction'] not in ('in','out','both'): raise ValueError(g)
 if not g['pins'] or not 1<=len(g['lines'])<=3: raise ValueError(g)
 for number,net in g['pins'].items():
  if net in ('NC','【待确认】','') or pins[number]['net']!=net: raise ValueError((ref,number,net))
 for key,net in g.get('endpoints',{}).items():
  r,n=key.rsplit('.',1)
  if not any(str(a['pin'])==n and a['net']==net for a in connectors[r]['pins']): raise ValueError((key,net))
left=[g for g in groups if g['direction']!='out']
right=[g for g in groups if g['direction']=='out']
count=max(len(left),len(right),2)
layout=cfg.get('layout')
if layout:
 indices=[i for side in layout for category in side for i in category['items']]
 if len(layout)!=2 or sorted(indices)!=list(range(len(groups))):raise ValueError('每个功能组应恰好出现一次')
 left,right=[[i for cat in side for i in cat['items']] for side in layout]
 count=max(len(left),len(right))
extra=max(map(len,layout))*52 if layout else 0
notes=cfg.get('notes',[])
W,H=1600,300+extra+count*124+len(notes)*39
p=str(out/('MCU_Architecture'+('_'+ref if len(top)>1 else '')))
if sys.version_info < (3,9):
 import hashlib
 from reportlab.pdfbase import pdfdoc
 pdfdoc.md5=lambda *a,**kw:hashlib.md5(*a)
c=Canvas(p+'.pdf',pagesize=(W,H))
c.setTitle(cfg['title'])
for k,v in [('r',args.font),('b',args.bold_font or args.font)]:pm.registerFont(TTFont(k,v))
s=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, sans-serif">']
navy='#102D48';muted='#455F73';white='#FFFFFF';blue='#1463B8';green='#007968';violet='#6244AD';gold='#A75510'
def box(x,y,w,h,col,r=12):
 c.setFillColor(HexColor(col));c.roundRect(x,H-y-h,w,h,r,stroke=0,fill=1)
 s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{col}"/>')
def t(x,y,a,z=20,col=navy,b=0,mid=False,limit=9999):
 k='b' if b else 'r';l=pm.stringWidth(a,k,z)
 while l>limit and z>14:
  z-=1
  l=pm.stringWidth(a,k,z)
 if l>limit:raise ValueError("请缩短文字或拆分功能组 "+a)
 if mid:x-=l/2
 c.setFont(k,z);c.setFillColor(HexColor(col));c.drawString(x,H-y,a)
 s.append(f'<text x="{x}" y="{y}" font-size="{z}" font-weight="{700 if b else 400}" fill="{col}">{escape(a)}</text>')
def arrow(x,y,X,col,both=False,dash=False):
 c.setStrokeColor(HexColor(col));c.setLineWidth(3);c.setDash([7,5] if dash else []);c.line(x,H-y,X,H-y);c.setDash([])
 s.append(f'<path d="M{x} {y}H{X}" stroke="{col}" stroke-width="3" stroke-dasharray="{"7 5" if dash else "none"}"/>')
 sign=1 if X>x else -1
 for a,d in [(X,-sign)]+([(x,sign)] if both else []):
  q=c.beginPath();q.moveTo(a,H-y);q.lineTo(a+d*13,H-y+7);q.lineTo(a+d*13,H-y-7);q.close();c.setFillColor(HexColor(col));c.drawPath(q,fill=1,stroke=0)
  s.append(f'<path d="M{a} {y}l{d*13} -7v14Z" fill="{col}"/>')

box(0,0,W,H,'#F3F7FB',0)
t(40,47,cfg['project'],21,blue,1,limit=1500)
t(40,108,cfg['title'],41,navy,1,limit=850)
t(925,70,'箭头以 MCU 为准    ·    虚线表示待确认通路',21,muted)
t(925,105,'外设编号沿用原理图，固件配置需核对实装型号。',19,muted)
box(540,145,520,100+extra+count*124,navy,20)
t(800,186,ref+'   /   '+(chip['part'].get('value') or '型号待确认'),27,white,1,True,490)
t(800,219,cfg.get('subtitle',''),18,'#CBE2F8',0,True,490)
for side,items in enumerate([left,right]):
 x=1100 if side else 40
 mid=924 if side else 676
 if layout:
  items=[]
  offset=0
  for k,cat in enumerate(layout[side]):
   accent=['#1459A2','#007365','#6943A6','#8A415D'][k%4]
   box(x,245+offset,460,41,accent,8)
   t(x+16,273+offset,f'{side+1}.{k+1}    '+cat['name'],21,white,1,limit=430)
   offset+=52
   for idx in cat['items']:
    items.append((groups[idx],307+offset,accent))
    offset+=124
 else:
  t(x,198,'控制与输出' if side else '通信与输入',26,navy,1)
  items=[(g,245+int((i+.5)*count*124/len(items)),None) for i,g in enumerate(items)]
 for g,y,accent in items:
  dash=g.get('uncertain',False)
  both=g['direction']=='both'
  col=gold if dash else accent or (violet if side else blue if both else green)
  box(x,y-57,460,114,'#DCE6EF')
  box(x+1,y-56,458,112,white)
  box(x+15,y-42,5,22,col,2)
  t(x+32,y-22,g['device'],22,col,1,limit=414)
  for j,line in enumerate(g['lines']):t(x+22,y+2+23*j,line,18,muted,limit=416)
  box(mid-116,y-46,232,92,'#214360')
  t(mid,y-9,g['function'],21,white,1,True,216)
  ports=[pins[n]['default_pin_name'].split('/')[0] for n in g['pins']]
  t(mid,y+23,' / '.join(ports),18,'#CCE6FE',0,True,218)
  start,end=(1060,1100) if side else (500,540)
  if g['direction']==('in' if side else 'out'):start,end=end,start
  arrow(start,y,end,col,both,dash)
for i,note in enumerate(notes):t(42,288+extra+count*124+39*i,note,19,muted,limit=1510)
c.save()
Path(p+'.svg').write_text(''.join(s)+'</svg>','utf8')
with fitz.open(p+'.pdf') as doc:
 doc[0].get_pixmap(matrix=fitz.Matrix(2,2)).save(p+'.png')
print(p,len(groups))
