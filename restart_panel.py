import subprocess,time,sys,msvcrt
from pathlib import Path
if __name__=='__main__':
 root=Path(__file__).resolve().parent
 stop=root/'panel.stop';stop.touch()
 with (root/'panel.lock').open('a+b') as f:
  for _ in range(125):
   try: msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:time.sleep(.2)
  else:raise TimeoutError('Panel still busy')
  stop.unlink(missing_ok=True)
 with (root/'panel-live.log').open('ab') as log:
  p=subprocess.Popen([sys.executable,'-u','panel.py'],cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP);print(p.pid)
