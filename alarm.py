"""One timer, one native loop. Audio is optional and isolated from the panel."""
from array import array
from functools import lru_cache
import io
import math
import struct
import subprocess
import sys
import threading
import time

import minigui

_SPEAKER = 'Speakers (Divoom Audio)'
_FRESH = 60  # Seconds from expiry, including audio setup.
_last_attempt = None
_lock = threading.Lock()


def dismiss():
    minigui.timer.unlink(missing_ok=True)


def _expired(now):
    v = minigui.deadline()
    if not v or now < v['end']:
        return None
    if now - v['end'] >= (_FRESH if 'id' in v else 12):
        return None  # Don't resurrect pre-upgrade test timers.
    return v.get('id', f"legacy:{v['end']}:{v['name']}"), now - v['end']


def poll(now, speaking=False):
    """Return the expired timer ID until cleared. Defer sound briefly for speech."""
    global _last_attempt
    due = _expired(now)
    if not due:
        return None
    key, age = due
    if not speaking and age < _FRESH:
        with _lock:
            if key != _last_attempt:
                _last_attempt = key
                try:
                    threading.Thread(target=_chime, args=(key,), daemon=True).start()
                except RuntimeError:
                    pass  # A visual alarm must work even if no thread can start.
    return key


# Same read-only parent check as route.ps1; never invoke its routing actions.
_USB_CHECK = r"""
$ErrorActionPreference = 'Stop'
$d = @(Get-PnpDevice -Class AudioEndpoint -PresentOnly | Where-Object {
    $_.FriendlyName -ceq 'Speakers (Divoom Audio)' -and $_.Status -eq 'OK'
})
if ($d.Count -ne 1) { exit 1 }
$p = ($d[0] | Get-PnpDeviceProperty -KeyName DEVPKEY_Device_Parent).Data
if ($p -notlike 'USB\*') { exit 1 }
"""


def _chime(key):
    # A stuck driver cannot strand the panel or keep a stream open indefinitely.
    _run([sys.executable, __file__, '--chime', key], timeout=60)


def _run(command, timeout):
    try:
        subprocess.run(command, timeout=timeout, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False  # Fail silent, never fall back to system audio.


def _worker(key):
    if not _run(['powershell.exe', '-NoProfile', '-NonInteractive',
                 '-Command', _USB_CHECK], timeout=10):
        return
    import sounddevice
    import voice_state
    _repeat(key, sounddevice, voice_state.state)


def _repeat(key, sd, voice):
    stop = time.monotonic() + _FRESH
    count = 0
    next_at = 0
    while time.monotonic() < stop:
        due = _expired(time.time())
        if not due or due[0] != key:
            return
        if time.monotonic() >= next_at and voice() != 'speaking':
            next_at = time.monotonic() + 3
            if _play(key, sd, voice, min(count, 6)):
                count += 1
        time.sleep(.1)


@lru_cache(7)
def _tone(level=0):
    # Soft attack, bounded gain. Never change the endpoint volume.
    amplitude = 1800 * (1.25 ** min(6, max(0, level)))
    pcm = array('h')
    for i in range(25920):
        t = i / 48000
        env = min(1, t / .018, (.54 - t) / .04) * math.exp(-6 * t)
        phase = math.tau * 660 * t
        sample = round(amplitude * env * (math.sin(phase) + .2 * math.sin(2 * phase)))
        pcm.extend((sample, sample))
    return pcm.tobytes()


def _play(key, sd, voice, level=0):
    matches = [d['index'] for d in sd.query_devices()
               if d['name'] == _SPEAKER and d['max_output_channels'] >= 2
               and sd.query_hostapis(d['hostapi'])['name'] == 'Windows WASAPI']
    if len(matches) != 1 or type(matches[0]) is not int or matches[0] < 0:
        return
    pcm = _tone(level)
    due = _expired(time.time())
    if not due or due[0] != key or due[1] >= _FRESH or voice() == 'speaking':
        return
    with sd.RawOutputStream(device=matches[0], channels=2, samplerate=48000,
                            dtype='int16', latency='low') as stream:
        for offset in range(0, len(pcm), 19200):
            due = _expired(time.time())
            if not due or due[0] != key or voice() == 'speaking':
                stream.abort()
                return False
            size = min(19200, int((_FRESH - due[1]) * 48000) * 4)
            if size <= 0: return False
            stream.write(pcm[offset:offset + size])
            if size < 19200: return False
    return True


@lru_cache(1)
def animation():
    from face import frame
    from PIL import ImageChops, ImageFilter, ImageOps
    n = 20
    out = bytearray(struct.pack('>BBHBB', 35, n, 55, 8, 10))
    for i in range(n):
        phase = math.tau * i / n
        sway, pulse = math.sin(phase), math.cos(2 * phase)
        mask = frame(('idle', 9*sway, -3*pulse, -9*sway, 5*pulse)).getchannel('B')
        halo = mask.filter(ImageFilter.GaussianBlur(8))
        mask = ImageChops.add(mask, halo.point(lambda v: v * (.48 + .2*pulse)))
        im = ImageOps.colorize(mask, 'black', (255, int(190 + 36*pulse), 75))
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=88, optimize=True, subsampling=0)
        out.extend(struct.pack('>BI', 1, buf.tell()) + buf.getvalue())
    return bytes(out)


if __name__ == '__main__' and sys.argv[1:2] == ['--chime']:
    _worker(sys.argv[2])
