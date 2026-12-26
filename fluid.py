from mini import upload,frame,struct,io,socket,time
from face import root
from math import sin,pi
from functools import lru_cache
keys=[(0,0,0,0,0),(13,0,0,0,0),(17,14,-4,0,-2),(23,12,-5,-9,3),(33,12,-5,-9,3),(38,10,-4,-7,1),(43,0,0,1,0),(47,0,0,0,0),(65,0,0,0,0),(69,-12,3,2,-3),(74,-11,2,5,1),(86,-11,2,5,1),(92,1,0,0,0),(96,0,0,0,0)]
def pose(i):
 a,b=next((a,b) for a,b in zip(keys,keys[1:]) if a[0]<=i<b[0]);u=(i-a[0])/(b[0]-a[0]);u=u*u*(3-2*u)
 x,y,r,h=[c+(d-c)*u for c,d in zip(a[1:],b[1:])];y+=1.5*sin(i*pi/24)
 close=max(0,1-min(abs(i-40),abs(i-62))/2.5);h=h*(1-close)-38*close
 return ('idle',x,y,r,h)
@lru_cache(1)
def animation():
 images=[];payload=bytearray(struct.pack('>BBHBB',35,96,50,8,10))
 for i in range(96):
  im=frame(pose(i));buf=io.BytesIO();im.save(buf,'JPEG',quality=95,subsampling=0,optimize=True);data=buf.getvalue();assert len(data)<600000//96
  payload.extend(struct.pack('>BI',1,len(data))+data);images.append(im.resize((320,256),0))
 return bytes(payload),images
if __name__=='__main__':
 payload,images=animation();images[0].save(root/'fluid.gif',save_all=True,append_images=images[1:],duration=50,loop=0)
 with socket.socket(socket.AF_BLUETOOTH,socket.SOCK_STREAM,socket.BTPROTO_RFCOMM) as b:
  b.settimeout(8);b.connect((__import__('device').address(),1));upload(b,'fluid',payload);time.sleep(.8)