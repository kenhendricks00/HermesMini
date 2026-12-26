from fluid import *
from mini import show
from PIL import ImageDraw,ImageFilter,Image
from math import cos
spec={'listening':(20,60),'thinking':(24,60),'speaking':(12,50),'sleeping':(40,85)}
def render(s,t):
 a=2*pi*t;v=sin(a)
 if s=='listening':return frame((s,2*v,2*cos(a),5*v,-3*cos(a)))
 if s=='thinking':return frame((s,-9+12*v,3*cos(2*a),-5*v,4*cos(a)))
 if s=='sleeping':return frame((s,0,4*v,1.4*cos(a),0)).point(lambda p:p*(.85+.15*v))
 im=frame((s,0,1.6*cos(2*a),0,3*v));im.paste('black',(0,85,160,128));mask=Image.new('L',(640,512));d=ImageDraw.Draw(mask)
 for i in range(7):
  x=320+24*(i-3);h=7+(39-10*abs(i-3))*(.5+.5*sin(2*a+i*1.5))*(.8+.2*v);d.rounded_rectangle((x-7,392-h,x+7,392+h),7,255)
 im.paste((28,233,245),(0,0,160,128),mask.filter(ImageFilter.GaussianBlur(2)).resize((160,128),1));return im
@lru_cache(6)
def build(s):
 if s=='idle':return animation()[0]
 n,ms=spec[s];p=bytearray(struct.pack('>BBHBB',35,n,ms,8,10))
 for i in range(n):
  b=io.BytesIO();render(s,i/n).save(b,'JPEG',quality=92,subsampling=0,optimize=True);data=b.getvalue();p.extend(struct.pack('>BI',1,len(data))+data)
 assert len(p)<600000;return bytes(p)
@lru_cache(1)
def conversation():
 n=32;p=bytearray(struct.pack('>BBHBB',35,n,75,8,10))
 for i in range(n):
  a=2*pi*i/n;v=sin(a);blink=max(0,1-abs(i-24)/1.6)
  im=frame(('idle',5*v,2*cos(2*a),4*v,5+2*v-42*blink))
  buf=io.BytesIO();im.save(buf,'JPEG',quality=90,optimize=True,subsampling=0);data=buf.getvalue();p.extend(struct.pack('>BI',1,len(data))+data)
 return bytes(p)
def display(b,s):
 if s=='conversation':return upload(b,'fluid',conversation())
 if s=='working':s='thinking'
 if s in spec or s=='idle':upload(b,'fluid',build(s))
 else:show(b,s)
if __name__=='__main__':
 frames=[];times=[]
 for s,(n,ms) in spec.items():
  p=build(s);pos=6;images=[]
  for i in range(n):
   size=struct.unpack_from('>I',p,pos+1)[0];pos+=5;im=Image.open(io.BytesIO(p[pos:pos+size])).convert('RGB');pos+=size;images.append(im.resize((320,256),3))
  assert pos==len(p) and len(set(im.tobytes() for im in images))>=n*.8
  frames+=images*(3 if s=='speaking' else 1);times+=[ms]*n*(3 if s=='speaking' else 1);print(s,n,len(p),flush=True)
 frames[0].save(root/'expressions.gif',save_all=True,append_images=frames[1:],duration=times,loop=0)
 build('idle')
 with socket.socket(socket.AF_BLUETOOTH,socket.SOCK_STREAM,socket.BTPROTO_RFCOMM) as b:
  b.settimeout(8);b.connect((__import__('device').address(),1))
  for s in [*spec,'idle']:
   print(s,flush=True);display(b,s);time.sleep(1.6)