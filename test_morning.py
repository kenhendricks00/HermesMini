import datetime as dt, unittest, sys, types
from unittest.mock import patch
import morning as m
class TestMorning(unittest.TestCase):
 def test_wake(self):
  w=m.Wake();w.day='';t=dt.datetime(2026,12,22,8).timestamp()
  with patch('morning.threading.Thread') as worker:
   w.step('idle',t);worker.assert_not_called()
   w.step('listening',t);self.assertEqual(w.until,t+1)
   w.result=['Calendar|9 AM|Next event'];self.assertIsNone(w.take(t+.5))
   w.step('listening',t+.6);self.assertEqual(w.until,t+1)
   o=w.take(t+1);self.assertEqual(m.blocks.render(o,o['stamp']).size,(160,128));self.assertIsNone(w.take(t+2))
   w.step('listening',t+12);worker.assert_called_once();w.step('speaking',t+12.1);self.assertEqual(w.until,0)
 def test_evening(self):
  w=m.Wake();t=dt.datetime(2026,12,22,19).timestamp()
  with patch('morning.threading.Thread') as worker:
   w.step('listening',t);worker.assert_not_called();self.assertEqual(m.hello().size,(160,128))
 def test_unavailable(self):
  with patch('morning.weather',side_effect=TimeoutError),patch.dict(sys.modules,agenda=types.SimpleNamespace(google_today=lambda: (_ for _ in ()).throw(ValueError()))):self.assertEqual(m.today(),[])
 def test_private(self):
  with patch('morning.weather',return_value='Local|40°F|Clear'),patch.dict(sys.modules,agenda=types.SimpleNamespace(google_today=lambda:None)):
   self.assertEqual(m.today(),['Local|40°F|Clear','Calendar|No more events|Today'])
