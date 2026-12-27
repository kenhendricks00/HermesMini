"""Display only: the desktop owns listening. No stored slots or audio settings touched."""
import datetime as dt, json, time, threading, urllib.request
from pathlib import Path
from PIL import Image,ImageDraw
import blocks, os
ROOT=Path(__file__).resolve().parent
MARK=ROOT/'morning.json'
URL='https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,weather_code&temperature_unit=fahrenheit&timezone=auto'

def weather():
    with urllib.request.urlopen(URL.format(lat=float(os.environ["MINI_LAT"]),lon=float(os.environ["MINI_LON"])),timeout=6) as f: cur=json.load(f)['current']
    if abs(time.time()-dt.datetime.fromisoformat(cur['time']).timestamp())>3600: raise ValueError('old observation')
    w=int(cur['weather_code']); temp=round(cur['temperature_2m'])
    if not -50<temp<135 or not 0<=w<=99: raise ValueError('invalid weather')
    label=('Clear' if w==0 else 'Mostly clear' if w==1 else 'Partly cloudy' if w==2 else 'Overcast' if w==3 else 'Fog' if w in (45,48) else 'Thunderstorms' if w>=95 else 'Snow' if 70<=w<=79 or w in (85,86) else 'Freezing rain' if w in (56,57,66,67) else 'Rain')
    return f'Local|{temp}°F|{label}'

def today():
    rows=[]
    try: rows.append(weather())
    except Exception as ex: print('weather unavailable',type(ex).__name__,flush=True)
    try:
        import agenda
        event=agenda.google_today(); now=dt.datetime.now().astimezone()
        if event is None: rows.append('Calendar|No more events|Today')
        elif event.tzinfo and event>now and event.astimezone().date()==now.date():
            rows.append('Calendar|'+event.astimezone().strftime('%I:%M %p').lstrip('0')+'|Next event')
    except Exception as ex: print('calendar unavailable',type(ex).__name__,flush=True)
    return rows

def hello():
    from face import frame
    # Lift and stretch the same cyan eyes that settle into listening.
    return frame(('listening',0,-5,0,15))

class Wake:
    def __init__(self):
        self.until=self.active=self.deadline=0; self.result=None;self.day='';self.shown=False
        try:self.day=json.loads(MARK.read_text())['day']
        except (OSError,ValueError,KeyError,TypeError):pass
    def fetch(self):self.result=today()
    def step(self,voice,now):
        if voice=='idle':return
        if now>=self.active:
            self.until=now+1 if voice=='listening' else 0
            local=dt.datetime.fromtimestamp(now);day=local.date().isoformat()
            if 5<=local.hour<12 and day!=self.day:
                self.day=day;self.deadline=now+45;self.result=None;self.shown=False
                threading.Thread(target=self.fetch,daemon=True).start()
        self.active=now+4
        if voice=='speaking':self.until=0
    def take(self,now):
        if self.result and self.until<=now<self.deadline:
            rows,self.result=self.result,None
            return blocks.make('today',*rows)
    def mark(self):
        if not self.shown:
            try: blocks.put(MARK,dict(day=self.day));self.shown=True
            except OSError:pass

if __name__=='__main__':
    import sys
    rows=today();print(rows)
    if rows and '--show' in sys.argv:blocks.main('today',*rows)
