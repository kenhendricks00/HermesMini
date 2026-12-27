"""Publish local, short-lived MiniToo glance cards. No microphone access."""
import ctypes as c, time, json, os, subprocess, sys, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps
root=Path(__file__).resolve().parent
timer=root/'deadline.json'
cover=root/'playing.jpg'
def put(path,obj):
 tmp=path.with_suffix('.%s.tmp'%os.getpid());tmp.write_text(json.dumps(obj));tmp.replace(path)
def stats():
 k=c.windll.kernel32
 def sample():
  v=[c.c_ulonglong() for _ in range(3)]
  if not k.GetSystemTimes(*(c.byref(i) for i in v)):raise OSError()
  return v[0].value,v[1].value+v[2].value
 i,t=sample();time.sleep(.4);j,u=sample();cpu=round(100*(1-(j-i)/max(1,u-t)))
 mem=(c.c_uint32*16)();mem[0]=64
 if not k.GlobalMemoryStatusEx(c.byref(mem)):raise OSError()
 try:gpu=int(subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu','--format=csv,noheader,nounits'],timeout=3,creationflags=0x08000000).splitlines()[0])
 except Exception:gpu=None
 return dict(kind='system',title='PC usage',bars=[cpu,gpu,mem[1]])
def music():
 cover.unlink(missing_ok=True)
 song=json.loads(subprocess.check_output(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(root/'nowplaying.ps1'),'-Cover',str(cover)],timeout=10,creationflags=0x08000000).decode('utf-8-sig'))
 return dict(kind='music',title='Now playing',value=song.get('title') or 'No active track',detail=song.get('artist') or '',footer='Windows media')
def clock(n):
 m,s=divmod(n,60);return f'{m}:{s:02}' if m<60 else f'{m//60}:{m%60:02}:{s:02}'
def render(o):
 kind=o.get('kind','info');a={'music':'#c8a2ff','timer':'#65f3c0','reminder':'#ffc267','score':'#a8ed68'}.get(kind,'#62dfff')
 im=Image.new('RGB',(320,256),'#061121');d=ImageDraw.Draw(im)
 def text(x,y,s,size,width,color='white'):
  s=' '.join(str(s).split())[:70]
  while True:
   f=ImageFont.truetype('segoeuib.ttf',size)
   if size<=21 or d.textlength(s,font=f)<=width:break
   size-=1
  if d.textlength(s,font=f)>width:
   while s and d.textlength(s+'…',font=f)>width:s=s[:-1]
   s+='…'
  if s:d.text((x,y),s,font=f,fill=color,anchor='lt')
 d.rounded_rectangle((15,17,24,42),4,fill=a);text(36,16,o['title'].upper(),26,269,a)
 if kind=='system':
  for i,(label,n) in enumerate(zip(('CPU','GPU','RAM'),o['bars'])):
   y=72+60*i;text(15,y,label,26,63);text(233,y,str(n)+'%' if n!=None else 'N/A',26,80)
   d.rounded_rectangle((88,y+5,220,y+21),8,fill='#243954')
   if n:d.rounded_rectangle((88,y+5,88+int(n*1.32),y+21),7,fill=[a,'#ae9aff','#66ebba'][i])
 elif kind=='music':
  x=16
  if cover.exists():
   try:
    with Image.open(cover) as art:im.paste(ImageOps.fit(art,(112,112)),(14,67));x=140
   except OSError:pass
  text(x,76,o['value'],39,305-x);text(x,140,o['detail'],27,305-x,a);text(16,213,o['footer'],22,288,'#9fafcc')
 else:
  text(14,65,o['value'],86,292);text(16,166,o['detail'],31,288);d.line((16,205,304,205),fill='#314862',width=2);text(16,217,o['footer'],23,288,a)
 return im.resize((160,128),Image.Resampling.LANCZOS)
def deadline():
 try:
  v=json.loads(timer.read_text());end=v['end']
  if type(end) not in (float,int) or not 0<=end<32503680000:return None
  if not isinstance(v['name'],str):return None
  if 'id' in v and (not isinstance(v['id'],str) or not v['id']):return None
  return v
 except (OSError,ValueError,KeyError,TypeError):return None
def countdown(now):
 v=deadline()
 if not v or now>=v['end']:return None
 return dict(title='Timer',kind='timer',value=clock(math.ceil(v['end']-now)),detail=v['name'],footer='Ends '+time.strftime('%I:%M:%S %p',time.localtime(v['end'])))
def main(cmd,*args):
 if cmd=='timer':
  from uuid import uuid4
  seconds=int(args[0])
  if not 1<=seconds<=86400:raise ValueError('Timer must be 1–86400 seconds')
  put(timer,dict(id=uuid4().hex,end=time.time()+seconds,name=' '.join(args[1:]) or 'Counting down'));return
 if cmd in ('cancel','dismiss'):
  import alarm
  alarm.dismiss();return
 from panel import send
 if cmd=='system':o=stats()
 elif cmd=='music':o=music()
 elif cmd=='score':
  from scores import scores
  team=' '.join(args);o=scores(team) or dict(title=team,value='No game',detail='No current score',footer='ESPN');o['kind']='score'
 elif cmd=='reminder':o=dict(kind='reminder',title='Reminder',value=args[0],detail=args[1],footer=args[2] if len(args)>2 else 'Up next')
 else:raise ValueError(cmd)
 render(o);send(o);print('Card queued:',cmd)
if __name__=='__main__':main(*sys.argv[1:])
