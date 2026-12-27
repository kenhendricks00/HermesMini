import json,time,io,struct,socket,os,sys,threading
from pathlib import Path
from PIL import Image,ImageFont,ImageDraw
from mini import packet,upload
from expressions import build
import device, minigui, blocks, stored, sleepy, morning
root=Path(__file__).resolve().parent
card=root/'panel.json'
def picture(o):
 if o.get("kind") in blocks.colors:return blocks.render(o,time.time())
 if "day" not in o:return minigui.render(o)
 im=Image.new('RGB',(320,256),'#061123');d=ImageDraw.Draw(im)
 def label(x,y,text,size,color,width=288):
  while True:
   f=ImageFont.truetype('segoeuib.ttf',size)
   if d.textlength(text,font=f)<=width or size<=16:break
   size-=1
  d.text((x,y),text,font=f,fill=color,anchor='lt')
 label(16,15,o['title'][:25].upper(),25,'#63eaff');label(12,55,o['value'][:16],103,'white',185)
 if 'day' in o:
  d.ellipse((211,58,294,141),fill='#ffcc60' if o['day'] else '#c3eeff')
  if not o['day']:d.ellipse((235,45,305,115),fill='#061123')
  if o['cloud']:
   for x,y,r in [(220,128,22),(249,116,34),(279,128,22)]:d.ellipse((x-r,y-r,x+r,y+r),fill='#92badb')
   d.rectangle((220,124,279,150),fill='#92badb')
 label(16,161,o['detail'][:32],31,'#e0f3ff');d.line((16,204,304,204),'#264968',2);label(16,218,o['footer'][:32],23,'#7de8ff')
 return im.resize((160,128),Image.Resampling.LANCZOS)
def encode(im):
 buf=io.BytesIO();im.save(buf,'JPEG',quality=92,subsampling=0);j=buf.getvalue();return struct.pack('>BBHBBBI',35,1,100,8,10,1,len(j))+j
def send(o):
 tmp=card.with_suffix('.'+str(os.getpid())+'.tmp');tmp.write_text(json.dumps(dict(o,stamp=time.time())));tmp.replace(card)
def connect():
 b=socket.socket(socket.AF_BLUETOOTH,socket.SOCK_STREAM,socket.BTPROTO_RFCOMM);b.settimeout(8)
 try:
  b.connect((device.address(),1));time.sleep(.8);b.sendall(packet(b'\x01{"Command":"Device/GetStorageStatus"}'))
  if not b.recv(4096):raise ConnectionError()
  return b
 except Exception:b.close();raise
voice='idle'
def monitor():
 global voice
 import voice_state
 while True:
  voice=voice_state.state();time.sleep(.22)
def run(*, preview_sleep=False):
 import msvcrt, alarm
 lock=open(root/'panel.lock','a+b');msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
 if (root/'voice_state.py').exists():threading.Thread(target=monitor,daemon=True).start()
 use_slots=(root/'stored.enabled').exists()
 frames={} if use_slots else {k:build(k) for k in ('idle','listening','speaking')};b=None;last=None;until=0;stamp=0;delay=1;hold=0;talk=0
 rest=sleepy.Rest();wake=morning.Wake();auto=False
 if preview_sleep:rest.last-=600
 meter=sleepy.level if (root/'peek.enabled').exists() else None
 while not (root/'panel.stop').exists():
  now=time.time()
  wake.step(voice,now)
  if voice!='idle':hold=now+2
  if voice=='speaking':talk=now+1.5
  if card.exists() and card.stat().st_mtime>stamp:
   stamp=card.stat().st_mtime
   try:
    auto=False;o=json.loads(card.read_text());data=encode(picture(o));until=o['stamp']+blocks.duration(o)
   except Exception:until=0
  ringing=alarm.poll(now,speaking=voice=='speaking')
  if not ringing and now>=until:
   brief=wake.take(now)
   if brief:
    o=brief;auto=True;until=o['stamp']+blocks.duration(o);data=encode(picture(o))
  state=('card',stamp) if now<until else ('speaking' if now<talk else 'listening' if now<hold else 'idle',0)
  if now<until and o.get('kind') in ('today','next'):
   state=('card',stamp,blocks.page(o,now))
   if state!=last:data=encode(blocks.render(o,now))
  try:count=minigui.countdown(now)
  except (ValueError,KeyError,OSError):count=None
  if count and (now>=until or count['value']=='0:00'):
   state=('timer',count['value'],count['detail'])
  if ringing:state=('alarm',ringing)
  state=rest.choose(state,time.monotonic(),meter)
  if last!=state:
   try:
    if b is None:
     b=connect()
     if use_slots:uid=stored.identify(b)
    if state[0] =='alarm':
     print(state[0],flush=True);upload(b,'fluid',alarm.animation())
    elif state[0] in ('sleep','peek'):
     print(state[0],flush=True);upload(b,'fluid',sleepy.animation(state[0]=='peek'))
    elif use_slots and state[0] in stored.names:
     print('selected',state[0],stored.select(b,uid,state[0]),flush=True)
    else:
     print(state[0],flush=True);upload(b,'fluid',encode(picture(count)) if state[0]=='timer' else data if state[0]=='card' else frames[state[0]])
    if state[0]=='card' and auto:wake.mark()
    last=state;delay=1
   except OSError as ex:
    import traceback
    print(time.strftime("%H:%M:%S"),type(ex).__name__,[(f.name,f.lineno) for f in traceback.extract_tb(ex.__traceback__)],flush=True)
    if b:b.close()
    b=None;time.sleep(delay);delay=min(delay*2,15)
  time.sleep(.15)
if __name__=='__main__':
 if len(sys.argv)==5:send(dict(zip(('title','value','detail','footer'),sys.argv[1:])))
 else:run()