"""MiniToo custom slots. Protocol reference: bugzmanov/divoom-minitoo."""
import struct,json,time,secrets
from mini import packet
names=('idle','listening','speaking')
def receive(s,seconds):
 end=time.monotonic()+seconds;buf=b''
 try:
  while time.monotonic()<end:
   s.settimeout(max(.1,end-time.monotonic()));part=s.recv(4096)
   if not part:raise ConnectionError()
   buf+=part
   while len(buf)>=3:
    if buf[0]!=1:buf=buf[1:];continue
    n=int.from_bytes(buf[1:3],'little')+4
    if len(buf)<n:break
    payload=buf[3:n-3];raw,buf=buf[:n],buf[n:]
    if packet(payload)==raw:yield payload
 finally:s.settimeout(8)
 raise TimeoutError()
def identify(s):
 s.sendall(packet(bytes.fromhex('bd2b00')))
 for p in receive(s,4):
  if p.startswith(bytes.fromhex('04bd552b')) and len(p)>=8:return int.from_bytes(p[4:8],'little')
def send(s,uid,cmd,**kw):
 msg=packet(b'\x01'+json.dumps(dict(Command=cmd,DeviceId=uid,**kw),separators=(',',':')).encode());s.sendall(msg);return len(msg)
def select(s,uid,state,style=False):
 opts=dict(ClockId=984+2*names.index(state),ParentClockId=0,ParentItemId='',PageIndex=0,LcdIndependence=0,LcdIndex=0,Language='en')
 if style:return send(s,uid,'Channel/SetClockStyle',StyleId=798,**opts)
 return send(s,uid,'Channel/SetClockSelectId',**opts)
def store(s,uid,state,data):
 page=names.index(state);fid='mini'+secrets.token_hex(5);f=fid.encode();size=struct.pack('<I',len(data));chunks=[packet(b'\xbe\x01'+size+struct.pack('<H',i//256)+data[i:i+256]) for i in range(0,len(data),256)]
 base=dict(CustomPageIndex=page,ClockId=0,ParentClockId=0,ParentItemId='');sent=False
 print('saving',state,len(data));send(s,uid,'Channel/CleanCustom',**base);time.sleep(.45)
 send(s,uid,'Channel/SetCustom',CustomId=0,FileId=fid,LcdIndependence=0,LcdIndex=0,Language='en',**base)
 for p in receive(s,85):
  if p.startswith(b'\x04\x01\x55'):
   try:q=json.loads(p[3:])
   except ValueError:continue
   cmd=q.get('Command');reply=dict(ReturnCode=0,ReturnMessage='',FileId=fid)
   if cmd=='Channel/GetOneCustom' and q.get('CustomPageIndex',page)==page:send(s,uid,cmd,CustomPageIndex=page,CustomId=0,**reply)
   if cmd=='Device/GetFileVersion':send(s,uid,cmd,FileType=q.get('FileType',1),Version=1,**reply)
  elif p.startswith(b'\x04\xbd\x55\x30'+bytes([len(f)])+f) and not sent:
   print('requested',state);s.sendall(packet(b'\xbe\x00'+size+bytes([len(f)])+f))
  elif p.startswith(b'\x04\xbe\x55\x00') and not sent:
   for chunk in chunks:s.sendall(chunk);time.sleep(.023)
   sent=True;print('transferred',len(chunks))
  elif p.startswith(b'\x04\xbe\x55\x01') and len(p)>=6:
   i=int.from_bytes(p[4:6],'little')
   if i<len(chunks):s.sendall(chunks[i])
  elif sent and p.startswith(bytes.fromhex('04bd5513010500')):
   print('saved',state);time.sleep(.4);select(s,uid,state,True);time.sleep(.6);return
if __name__=='__main__':
 import sys,msvcrt
 from panel import connect,build,root
 if sys.argv[1:]!=['--replace-all-three']:raise SystemExit('Requires --replace-all-three')
 lock=open(root/'panel.lock','a+b');msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
 frames={n:build(n) for n in names}
 for n in names:
  with connect() as s:store(s,identify(s),n,frames[n])
  time.sleep(1)
 (root/'stored.enabled').touch()
