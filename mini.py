import socket,struct,time,io,sys
from face import frame
def packet(data):
 body=struct.pack('<H',len(data)+2)+data
 return b'\1'+body+struct.pack('<H',sum(body)%65536)+b'\2'
def show(b,state):
 buf=io.BytesIO();frame(state).save(buf,'JPEG',quality=94,subsampling=0);jpg=buf.getvalue();payload=struct.pack('>BBHBBBI',35,1,100,8,10,1,len(jpg))+jpg
 upload(b,state,payload)
def upload(b,state,payload):
 if len(payload)>600000:raise ValueError()
 size=struct.pack('<I',len(payload));b.sendall(packet(b'\x8b\0'+size));ack=packet(bytes.fromhex('048b550001'));rx=b'';end=time.monotonic()+8
 while ack not in rx:
  if time.monotonic()>end:raise TimeoutError(rx[:32].hex())
  b.settimeout(max(.05,end-time.monotonic()))
  part=b.recv(2048)
  if not part:raise ConnectionError()
  rx+=part
 b.settimeout(8)
 print('ready',state,flush=True)
 for i in range(0,len(payload),256):
  b.sendall(packet(b'\x8b\1'+size+struct.pack('<H',i//256)+payload[i:i+256]));time.sleep(.005 if state=="fluid" else .012)
 time.sleep(.25)
 print('sent',len(payload),flush=True)
if __name__=='__main__':
 with socket.socket(socket.AF_BLUETOOTH,socket.SOCK_STREAM,socket.BTPROTO_RFCOMM) as b:
  b.connect((__import__('device').address(),int(sys.argv[1])));print('connected',flush=True);b.settimeout(4)
  for state in sys.argv[2:]:show(b,state);time.sleep(1.4)