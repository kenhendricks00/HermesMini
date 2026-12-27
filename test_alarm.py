"""Offline only: temporary deadlines, mocked audio, no panel or endpoint access."""
from array import array
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, MagicMock, patch
from PIL import Image
import alarm
import minigui


class Alarm(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / 'deadline.json'
        self.enterContext(patch.object(minigui, 'timer', self.path))
        self.enterContext(patch.object(alarm, '_last_attempt', None))
        self.thread = self.enterContext(patch.object(alarm.threading, 'Thread'))
        with patch('time.time', return_value=100):
            minigui.main('timer', '10', 'Tea')
        self.key = minigui.deadline()['id']

    def test_expiry(self):
        self.assertEqual(minigui.countdown(109.99)['value'], '0:01')
        self.assertIsNone(alarm.poll(109.99))
        self.assertIsNone(minigui.countdown(110))
        self.assertEqual(alarm.poll(110, speaking=True), self.key)
        self.thread.assert_not_called()
        self.assertEqual({alarm.poll(t) for t in (111, 112, 169)}, {self.key})
        self.thread.assert_called_once_with(target=alarm._chime, args=(self.key,), daemon=True)
        self.thread.return_value.start.assert_called_once()
        with patch('time.time', return_value=100):
            minigui.main('timer', '10', 'Tea')
        self.assertNotEqual(alarm.poll(110), self.key)
        self.assertEqual(self.thread.call_count, 2)
        alarm.dismiss()
        self.assertIsNone(alarm.poll(120))

    def test_stale_and_legacy(self):
        self.assertIsNone(alarm.poll(170))
        minigui.put(self.path, dict(end=110, name='Old'))
        self.assertIsNone(alarm.poll(999))
        self.assertIsInstance(alarm.poll(110, True), str)
        self.thread.assert_not_called()

    def test_invalid(self):
        for raw in ('{', 'null', '[]', '{"name":"a","end":NaN}', '{"end":3,"id":[],"name":"x"}'):
            self.path.write_text(raw)
            self.assertIsNone(alarm.poll(110))
            self.assertIsNone(minigui.countdown(109))
        for seconds in ('0', '86401'):
            with self.assertRaises(ValueError):
                minigui.main('timer', seconds)

    def test_cli(self):
        for name in ('alarm.py', 'minigui.py'):
            shutil.copy(Path(__file__).with_name(name), self.path.parent)
        for command in ('dismiss', 'cancel'):
            for args in [('timer', '1'), (command,)]:
                subprocess.run([sys.executable, 'minigui.py', *args], cwd=self.path.parent,
                               check=True, timeout=5)
                self.assertEqual(self.path.exists(), args[0] == 'timer')

    def test_timeout(self):
        with patch('alarm.subprocess.run', side_effect=subprocess.TimeoutExpired('probe',4)) as run:
            alarm._worker(self.key)
            self.assertEqual(run.call_args.kwargs['timeout'], 10)
        with patch('alarm.subprocess.run', side_effect=subprocess.TimeoutExpired('audio',7)) as run:
            alarm._chime(self.key)
            self.assertEqual(run.call_args.kwargs['timeout'], 60)

    @patch('time.time', return_value=110)
    def test_routing_and_speech(self, clock):
        sd = MagicMock()
        sd.query_hostapis.side_effect = lambda i: {'name': ['MME','Windows WASAPI'][i]}
        good = dict(index=17, hostapi=1, name='Speakers (Divoom Audio)', max_output_channels=2)
        wrong = [dict(good, hostapi=0), dict(good, name='Speakers (Divoom MiniToo-Audio)'),
                 dict(good, max_output_channels=0), dict(good, index=None)]
        for devices in ([], wrong[:-1], wrong[-1:], [good, good]):
            sd.query_devices.return_value = devices
            alarm._play(self.key, sd, lambda: 'idle')
        sd.query_devices.return_value = [good]
        alarm._play(self.key, sd, lambda: 'speaking')
        alarm._play('replaced', sd, lambda: 'idle')
        sd.RawOutputStream.assert_not_called()
        alarm._play(self.key, sd, lambda: 'idle')
        self.assertEqual(sd.RawOutputStream.call_args.kwargs['device'], 17)
        stream = sd.RawOutputStream.return_value.__enter__.return_value
        pcm = array('h', b''.join(c.args[0] for c in stream.write.call_args_list))
        self.assertEqual(len(pcm), 25920 * 2)
        self.assertTrue(0 < max(map(abs, pcm)) < 2200)
        alarm._play(self.key, sd, Mock(side_effect=['idle','idle','speaking']))
        stream.abort.assert_called_once()

    def test_repeat(self):
        for cutoff in (7,60):
            t=[0.0]; rings=[]
            def tick(dt):
                t[0]+=dt
                if cutoff==7 and t[0]>=7:alarm.dismiss()
            minigui.put(self.path,dict(id=self.key,end=110,name='Test'))
            with patch('alarm.time.monotonic',side_effect=lambda:t[0]),patch('alarm.time.time',side_effect=lambda:110+t[0]),patch('alarm.time.sleep',side_effect=tick),patch('alarm._play',side_effect=lambda k,s,v,n:rings.append((t[0],n)) or True):
                alarm._repeat(self.key,None,lambda:'idle')
            self.assertLess(t[0],cutoff+.11)
            self.assertEqual(len(rings),3 if cutoff==7 else 20)
            self.assertEqual([n for _,n in rings],[min(i,6) for i in range(len(rings))])
        peaks=[max(map(abs,array('h',alarm._tone(i)))) for i in range(7)]
        self.assertEqual(peaks,sorted(set(peaks)));self.assertLess(peaks[-1],8200)

    def test_native(self):
        data = alarm.animation()
        self.assertIs(data, alarm.animation())
        self.assertLess(len(data), 80000)
        self.assertEqual(struct.unpack_from('>BBHBB', data), (35,20,55,8,10))
        pos = 6
        frames = set()
        for _ in range(20):
            kind, size = struct.unpack_from('>BI', data, pos)
            self.assertEqual(kind, 1)
            pos += 5
            with Image.open(io.BytesIO(data[pos:pos+size])) as im:
                self.assertEqual(im.size, (160,128))
                frames.add(im.tobytes())
            pos += size
        self.assertEqual(pos, len(data))
        self.assertGreaterEqual(len(frames), 10)


if __name__ == '__main__':
    unittest.main()
