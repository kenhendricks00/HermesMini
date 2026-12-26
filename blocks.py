"""Small, data-only MiniToo cards. No scripts or links in card values."""
import datetime as dt, time, math, json, sys, os
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from minigui import put,stats
root=Path(__file__).resolve().parent
colors=dict(progress='#5ce8ff',next='#bba4ff',chart='#59efb1',delivery='#ffbd62',home='#75daff',checklist='#99ee85',today='#f5cf76',agent='#70acff')
def make(kind,*args):
    if kind not in colors:raise ValueError('Unknown card')
    if not args or any(not str(a).strip() for a in args):raise ValueError('Missing card data')
    o=dict(kind=kind,args=list(args),stamp=time.time())
    if kind=='today':
        if len(args)>6:raise ValueError('At most six title|value|detail pages')
        if any(len(a.split('|'))!=3 for a in args):raise ValueError('Expected title|value|detail')
    elif kind=='next':
        o['due']=dt.datetime.fromisoformat(args[0]).timestamp()
        if o['due']<=time.time():raise ValueError('Expected a future local time')
    elif kind=='chart':
        xs=[float(v) for v in args[1].split(',')]
        if not 2<=len(xs)<=120 or not all(math.isfinite(i) and abs(i)<1e24 for i in xs):raise ValueError('Use 2 to 120 finite points')
        o['points']=xs
    elif kind=='progress' and not 0<=float(args[1])<=100:raise ValueError('Expected 0 to 100')
    elif kind=='delivery' and not 1<=int(args[1])<=4:raise ValueError('Delivery stage: 1 to 4')
    elif kind=='agent' and args[0] not in ('working','waiting','done','error'):raise ValueError('Bad agent state')
    elif kind=='checklist' and not 0<=int(args[0])<=len(args)-1:raise ValueError('Invalid completed count')
    render(o,o['stamp']);return o

def page(o,now):
    age=max(0,now-o['stamp']);k=o['kind']
    if k=='today':return int(age//6)%len(o['args'])
    if k=='next':return max(0,math.ceil((o['due']-now)/60))
    return 0

def duration(o):
    if o.get('kind')=='today':return 6*len(o['args'])
    if o.get('kind')=='next':return min(120,max(18,o['due']-o['stamp']+6))
    return 18

def render(o,now):
    k=o['kind'];args=o['args'];color=colors[k];p=page(o,now)
    im=Image.new('RGB',(320,256),'#071323');d=ImageDraw.Draw(im);dim='#afc8e3';rail='#21374f'
    def label(y,s,size=30,ink='white',x=16,width=288):
        s=' '.join(str(s).split())[:90]
        while True:
            f=ImageFont.truetype('segoeuib.ttf',size)
            if size<=22 or d.textlength(s,font=f)<=width:break
            size-=1
        if d.textlength(s,font=f)>width:
            while s and d.textlength(s+'…',font=f)>width:s=s[:-1]
            s+='…'
        if s:d.text((x,y),s,font=f,fill=ink,anchor='lt')
    def head(t):label(16,t.upper(),25,color);d.line((16,51,303,51),rail,2)
    def bars(n,total):
        for i in range(total):
            x=16+290*i/total;d.rounded_rectangle((x,218,x+290/total-5,230),5,color if i<n else rail)
    if k=='progress':
        title,num,*rest=args;head(title);v=float(num)
        d.ellipse((16,74,162,220),outline=rail,width=14)
        if v:d.arc((16,74,162,220),-90,-90+3.6*v,color,14)
        label(132,f'{v:g}%',34,'white',42,105);label(129,rest[0] if rest else 'Progress',28,dim,174,132)
    elif k=='next':
        head('Up next');label(71,'Now' if not p else f'In {p} min' if p<60 else f'{p//60}h {p%60}m',58);label(149,args[1],37,color);label(211,time.strftime('%a  %I:%M %p',time.localtime(o['due'])),25,dim)
    elif k=='chart':
        head(args[0]);v=o['points'];lo=min(v);hi=max(v);label(66,f'{v[-1]:g} '+(args[2] if len(args)>2 else ''),43)
        xy=[(17+284*i/(len(v)-1),198-75*(x-lo)/(hi-lo) if hi!=lo else 161) for i,x in enumerate(v)]
        d.line(xy,color,5,joint='curve');x,y=xy[-1];d.ellipse((x-6,y-6,x+6,y+6),fill='white');label(216,f'Low {lo:g}    High {hi:g}',23,dim)
    elif k=='delivery':
        head(args[0]);n=int(args[1]);label(78,['Ordered','Shipped','Out for delivery','Delivered'][n-1],47);label(159,args[2],30,dim);bars(n,4)
    elif k=='home':
        head('Home / '+args[0]);label(78,args[1],65);label(178,args[2],32,color)
    elif k=='checklist':
        n=int(args[0]);items=args[1:];head(f'Checklist    {n}/{len(items)}');start=min(n,max(0,len(items)-3))
        if not items:raise ValueError('Empty checklist')
        for i in range(start,min(len(items),start+3)):
            y=75+55*(i-start);d.rounded_rectangle((17,y,41,y+24),6,fill=color if i<n else rail,outline=color,width=2)
            if i<n:d.line([(21,y+12),(27,y+18),(37,y+6)],'#072128',4)
            label(y,items[i],29,dim if i<n else 'white',55,248)
    elif k=='today':
        title,value,detail=args[p].split('|');head('Today / '+title);label(72,value,63);label(158,detail,32,dim);bars(p+1,len(args))
    else:
        state,task,*note=args;head('Hermes');ink=dict(done='#62f2ad',error='#ff827a',working=color,waiting='#ffce77')[state];label(72,state.capitalize(),52,ink);label(150,task,34);label(210,note[0] if note else time.strftime('%H:%M',time.localtime(o['stamp'])),24,dim)
    return im.resize((160,128),Image.Resampling.LANCZOS)

def main(kind,*args):
    if kind=='tick':
        data=json.loads((root/'check.json').read_text());args=[str(min(len(data)-1,int(data[0])+1)),*data[1:]];kind='checklist'
    o=make(kind,*args)
    if kind=='checklist':put(root/'check.json',o['args'])
    put(root/'panel.json',o);print('Queued',kind)
if __name__=='__main__':main(*sys.argv[1:])
