import unittest,sleepy
class Sleep(unittest.TestCase):
 def test_idle(self):
  r=sleepy.Rest();start=r.last;idle=('idle',0)
  self.assertEqual(r.choose(idle,start+599),idle)
  for n in [600,601,1800]:self.assertEqual(r.choose(idle,start+n),('sleep',0))
  for name in ['card','timer','speaking','listening']:
   now=r.last+800;self.assertEqual(r.choose((name,0),now),(name,0));self.assertEqual(r.choose(idle,now+599),idle)
 def test_peek(self):
  r=sleepy.Rest();t=r.last+601;i=('idle',0);r.choose(i,t,lambda:0)
  self.assertEqual(r.choose(i,t+1,lambda:.9)[0],'peek');self.assertEqual(r.choose(i,t+3)[0],'sleep')
 def test_frames(self):
  for peek,n in [(False,36),(True,1)]:
   a=sleepy.animation(peek);self.assertEqual(a[1],n);pos=6
   for _ in range(n):pos+=5+int.from_bytes(a[pos+1:pos+5],'big')
   self.assertEqual(pos,len(a))
