import unittest,json
from unittest.mock import Mock
import stored
class Slots(unittest.TestCase):
 def test_selector(self):
  s=Mock()
  for state,clock in zip(stored.names,(984,986,988)):
   self.assertLess(stored.select(s,0,state),200)
   raw=s.sendall.call_args.args[0];self.assertEqual(raw[3],1)
   info=json.loads(raw[4:-3]);self.assertEqual(info['ClockId'],clock);self.assertEqual(info['Command'],'Channel/SetClockSelectId')
 def test_split(self):
  s=Mock();buf=stored.packet(bytes.fromhex('04bd552b01000000'));s.recv.side_effect=[buf[:2],buf[2:]];self.assertEqual(stored.identify(s),1)
