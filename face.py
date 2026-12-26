from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
root=Path(__file__).parent
states='idle blink listening thinking working speaking happy approval sleeping error'.split()
from PIL import ImageFilter,ImageOps

def frame(s):
 if isinstance(s,tuple):s,dx,dy,tilt,squash=s
 else:dx=dy=tilt=squash=0
 if s not in states:raise ValueError(s)
 m=Image.new('L',(640,512));d=ImageDraw.Draw(m)
 for side in (-1,1):
  x=80+31*side;y=64;w=44;h=44;r=11
  if s=='blink':h=6;r=3
  if s=='listening':h=56;w=46;y=60;r=15
  if s=='thinking':x+=10;y=52+side*4;h=32-side*9
  if s=='working':y=68;h=24;w=40
  if s=='approval':h=39+side*13;y-=side*6
  if s=='speaking':h=35;w=48;y=59
  x+=dx;y+=dy;h+=squash;w-=squash*.25
  def rect(a,b,c,e,r):d.rounded_rectangle(tuple(round(4*v) for v in (a,b,c,e)),radius=r*4,fill=255)
  if s in ('happy','sleeping'):
   for u in range(-20,21):
    v=y+(1 if s=='happy' else -1)*(.032*u*u-7);t=(6 if s=='happy' else 3)*(1-.45*(u/20)**2);rect(x+u-2,v-t,x+u+2,v+t,2)
  elif s=='error':
   for k in (-1,1):d.line(((x-15)*4,(y-15*k)*4,(x+15)*4,(y+15*k)*4),255,31)
  else:rect(x-w/2,y-h/2,x+w/2,y+h/2,r)
 if s=='speaking':
  for i,h in enumerate((2,5,8,4,2)):rect(66+6*i,95-h,69+6*i,95+h,1)
 if tilt:m=m.rotate(tilt,resample=Image.Resampling.BICUBIC)
 m=m.filter(ImageFilter.GaussianBlur(2.6)).resize((160,128),Image.Resampling.LANCZOS);glow=m.filter(ImageFilter.GaussianBlur(6))
 from PIL import ImageChops
 m=ImageChops.add(m,glow.point(lambda v:v*.07));return ImageOps.colorize(m,'black',{'sleeping':'#1574a8','error':'#ff705e','approval':'#ffbf55','listening':'#63ffff'}.get(s,'#13e5ef'))
if __name__=='__main__':
 frames=[frame(s) for s in states];assert len(set(x.tobytes() for x in frames))==len(states)
 for s,x in zip(states,frames):
  assert len(x.tobytes())==61440;x.save(root/(s+'.png'));(root/(s+'.rgb')).write_bytes(x.tobytes())
 a=[x.resize((480,384),Image.Resampling.NEAREST) for x in frames];a[0].save(root/'eyes.gif',save_all=True,append_images=a[1:],duration=[1600,140]+[1100]*8,loop=0);print(Image.open(root/'eyes.gif').n_frames,'states verified')