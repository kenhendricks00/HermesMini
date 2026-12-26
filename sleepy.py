import io,math,struct,time
from PIL import Image,ImageDraw
from functools import lru_cache

class Rest:
 def __init__(self):
  self.last=time.monotonic();self.peek_until=self.cooldown=0;self.quiet=False
 def choose(self,state,now,meter=None):
  if state[0]!='idle':
   self.last=now;self.peek_until=self.cooldown=0;self.quiet=False;return state
  if now-self.last<600:return state
  if meter and now>=self.cooldown:
   level=meter() or 0
   if level>.82 and self.quiet:self.peek_until=now+1.6;self.cooldown=now+25
   self.quiet=level<.24
  return ('peek' if now<self.peek_until else 'sleep',0)

def level():
 import voice_state as v
 v._com_init();enum=v._enumerator()
 if not enum:return 0
 try:
  mic=v._divoom_device(enum,v._FLOW_CAPTURE)
  if not mic:return 0
  try:return v._endpoint_peak(mic)
  finally:v._release(mic)
 finally:v._release(enum)

def draw(t,peek=False):
 im=Image.new('RGB',(480,384));d=ImageDraw.Draw(im);wave=math.sin(2*math.pi*t);y=71+2.7*wave
 ink=(0,int(97+13*wave),int(136+16*wave))
 for x in (50,110):
  if peek and x==50:d.rounded_rectangle(((x-15)*3,(y-12)*3,(x+15)*3,(y+5)*3),19,fill=(0,164,209));continue
  for i in range(-17,18):
   h=y+5-5*(i/17)**2;d.ellipse(((x+i)*3-7,h*3-7,(x+i)*3+7,h*3+7),fill=ink)
 if not peek:
  for offset in (0,.5):
   a=(t+offset)%1;x=108+23*a;y0=50-33*a;r=5+5*a;v=math.sin(math.pi*a)**2
   d.line([(3*(x+u*r),3*(y0+w*r)) for u,w in [(0,0),(1,0),(0,1),(1,1)]],(0,int(91*v),int(130*v)),5)
 return im.resize((160,128),Image.Resampling.LANCZOS)

@lru_cache(2)
def animation(peek=False):
 n=1 if peek else 36;out=bytearray(struct.pack('>BBHBB',35,n,120,8,10))
 for i in range(n):
  buf=io.BytesIO();draw(i/n,peek).save(buf,'JPEG',quality=88,optimize=True,subsampling=0);data=buf.getvalue();out.extend(struct.pack('>BI',1,len(data))+data)
 return bytes(out)
