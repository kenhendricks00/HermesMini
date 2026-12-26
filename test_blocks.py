import unittest,datetime,tempfile,json
from pathlib import Path
import blocks,panel
class Cards(unittest.TestCase):
 def test_cards(self):
  due=(datetime.datetime.now()+datetime.timedelta(minutes=5)).isoformat()
  cases=[('next',due,'Test'),('progress','Test','100'),('chart','Test','2,2,2'),('delivery','Test','3','Test'),('home','Test','Off','Test'),('checklist','1','Test','Item'),('today','Test|1|Page','Test|2|Page'),('agent','done','Test')]
  for c in cases:
   o=blocks.make(*c);im=panel.picture(o);self.assertEqual(im.size,(160,128));self.assertLess(len(panel.encode(im)),20000)
   if c[0]=='today':self.assertNotEqual(im.tobytes(),blocks.render(o,o['stamp']+7).tobytes())
   if c[0]=='next':self.assertEqual(blocks.page(o,o['due']),0)
 def test_persist(self):
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as t,patch.object(blocks,'root',Path(t)):
   blocks.main('checklist','0','Test');blocks.main('tick');self.assertEqual(json.loads((Path(t)/'check.json').read_text())[0],'1')
 def test_invalid(self):
  for c in [('progress','Test','105'),('chart','Test','1,nan'),('today','bad'),('delivery','Test','0','Test')]:
   with self.assertRaises(ValueError):blocks.make(*c)
