"""Lightweight Windows WASAPI voice state for Hermes Mini.

state() reports 'speaking', 'listening' or 'idle' by inspecting active WASAPI
sessions owned by Hermes Agent.exe (its audio service). Python helpers such as
the wake detector are never counted. Read-only: no streams are opened, only
session state and render meters are queried.
"""
import ctypes
import threading
import time
import uuid
from ctypes import wintypes

__all__ = ["state"]

_HERMES_EXE = "hermes agent.exe"
_DIVOOM = "divoom audio"
_SPEAKING_PEAK = 0.01   # session peak (0..1) that counts as speech
_SPEAKING_HOLD = 0.4    # seconds to stay 'speaking' through pauses between words
_CACHE_TTL = 0.1        # seconds; avoids repeated WASAPI sweeps during frame polling
_COINIT_APARTMENTTHREADED = 0x2
_RPC_E_CHANGED_MODE = -2147417850
_CLSCTX_ALL = 23
_STGM_READ = 0
_DEVICE_STATE_ACTIVE = 1
_FLOW_RENDER = 0
_FLOW_CAPTURE = 1
_SESSION_STATE_ACTIVE = 1
_VT_LPWSTR = 31
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_CLSID_MMDEVICE_ENUMERATOR = "BCDE0395-E52F-467C-8E3D-C4579291692E"
_IID_IMMDEVICE_ENUMERATOR = "A95664D2-9614-4F35-A746-DE8DB63617E6"
_IID_IAUDIO_SESSION_MANAGER2 = "77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"
_IID_IAUDIO_SESSION_CONTROL2 = "BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"
_IID_IAUDIO_METER_INFORMATION = "C02216F6-8C67-4B5B-9D00-D008E73E0064"
_IID_IPROPERTY_STORE = "886D8EEB-8CF2-4446-8D02-CDB526DBCF99"
_PKEY_DEVICE_FRIENDLY_NAME_FMTID = "A45C254E-DF1C-4EFD-8020-67D146A850E0"
_PKEY_DEVICE_FRIENDLY_NAME_PID = 14

_ole32 = ctypes.WinDLL("ole32")
_kernel32 = ctypes.WinDLL("kernel32")

_ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_ole32.CoInitializeEx.restype = ctypes.c_long
_ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_ole32.CoCreateInstance.restype = ctypes.c_long
_ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
_ole32.CoTaskMemFree.restype = None
_ole32.PropVariantClear.argtypes = [ctypes.c_void_p]
_ole32.PropVariantClear.restype = ctypes.c_long

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                 wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_thread_local = threading.local()
_cache_lock = threading.Lock()
_state_lock = threading.Lock()
_name_cache = {}                                  # endpoint id -> friendly name
_divoom_ids = {}                                  # flow -> endpoint id of Divoom Audio
_speaking_until = 0.0
_last_time = 0.0
_last_state = "idle"

_proto_cache = {}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("pwszVal", wintypes.LPWSTR), ("_pad", ctypes.c_byte * 16)]
    _anonymous_ = ("u",)
    _fields_ = [("vt", wintypes.WORD), ("wReserved1", wintypes.WORD),
                ("wReserved2", wintypes.WORD), ("wReserved3", wintypes.WORD),
                ("u", _U)]


def _guid(text):
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


_IID_MANAGER2 = _guid(_IID_IAUDIO_SESSION_MANAGER2)
_IID_CONTROL2 = _guid(_IID_IAUDIO_SESSION_CONTROL2)
_IID_METER = _guid(_IID_IAUDIO_METER_INFORMATION)
_IID_ENUMERATOR = _guid(_IID_IMMDEVICE_ENUMERATOR)
_CLSID_ENUMERATOR = _guid(_CLSID_MMDEVICE_ENUMERATOR)


def _m(ptr, index, argtypes, *args):
    """Call COM vtable method `index` on interface pointer `ptr`."""
    key = (index, tuple(argtypes))
    proto = _proto_cache.get(key)
    if proto is None:
        proto = _proto_cache[key] = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return proto(vtable[index])(ptr, *args)


def _release(ptr):
    if ptr:
        _m(ptr, 2, [])


def _qi(ptr, iid):
    out = ctypes.c_void_p()
    hr = _m(ptr, 0, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
            ctypes.byref(iid), ctypes.byref(out))
    return out.value if hr == 0 and out.value else None


def _com_init():
    if getattr(_thread_local, "com", False):
        return
    hr = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
    # S_FALSE means already initialized; RPC_E_CHANGED_MODE still leaves COM usable.
    if hr >= 0 or hr == _RPC_E_CHANGED_MODE:
        _thread_local.com = True


def _is_hermes(pid, memo):
    """True when `pid` is a live Hermes Agent.exe process (not python.exe etc.)."""
    if pid in memo:
        return memo[pid]
    result = False
    if pid > 4:
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            try:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(len(buf))
                if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    result = buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower() == _HERMES_EXE
            finally:
                _kernel32.CloseHandle(handle)
    memo[pid] = result
    return result


def _enumerator():
    out = ctypes.c_void_p()
    hr = _ole32.CoCreateInstance(ctypes.byref(_CLSID_ENUMERATOR), None, _CLSCTX_ALL,
                                 ctypes.byref(_IID_ENUMERATOR), ctypes.byref(out))
    return out.value if hr == 0 and out.value else None


def _activate(device, iid):
    out = ctypes.c_void_p()
    hr = _m(device, 3, [ctypes.POINTER(_GUID), wintypes.DWORD, ctypes.c_void_p,
                        ctypes.POINTER(ctypes.c_void_p)],
            ctypes.byref(iid), _CLSCTX_ALL, None, ctypes.byref(out))
    return out.value if hr == 0 and out.value else None


def _device_by_id(enum, endpoint_id):
    out = ctypes.c_void_p()
    hr = _m(enum, 5, [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)],
            endpoint_id, ctypes.byref(out))
    return out.value if hr == 0 and out.value else None


def _default_endpoint(enum, flow, role=0):
    out = ctypes.c_void_p()
    hr = _m(enum, 4, [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
            flow, role, ctypes.byref(out))
    return out.value if hr == 0 and out.value else None


def _device_active(device):
    state = wintypes.DWORD()
    hr = _m(device, 6, [ctypes.POINTER(wintypes.DWORD)], ctypes.byref(state))
    return hr == 0 and state.value == _DEVICE_STATE_ACTIVE


def _device_id(device):
    raw = ctypes.c_void_p()
    hr = _m(device, 5, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(raw))
    if hr != 0 or not raw.value:
        return ""
    try:
        return ctypes.wstring_at(raw.value)
    finally:
        _ole32.CoTaskMemFree(raw.value)


def _friendly_name(device):
    store = ctypes.c_void_p()
    hr = _m(device, 4, [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
            _STGM_READ, ctypes.byref(store))
    if hr != 0 or not store.value:
        return ""
    try:
        key = _PROPERTYKEY(_guid(_PKEY_DEVICE_FRIENDLY_NAME_FMTID), _PKEY_DEVICE_FRIENDLY_NAME_PID)
        variant = _PROPVARIANT()
        hr = _m(store.value, 5, [ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)],
                ctypes.byref(key), ctypes.byref(variant))
        if hr != 0:
            return ""
        try:
            if variant.vt == _VT_LPWSTR and variant.pwszVal:
                return variant.pwszVal
            return ""
        finally:
            _ole32.PropVariantClear(ctypes.byref(variant))
    finally:
        _release(store.value)


def _devices(enum, flow):
    """Return active endpoint IMMDevice pointers; caller must release them."""
    collection = ctypes.c_void_p()
    hr = _m(enum, 3, [ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
            flow, _DEVICE_STATE_ACTIVE, ctypes.byref(collection))
    if hr != 0 or not collection.value:
        return []
    result = []
    try:
        count = ctypes.c_int()
        if _m(collection.value, 3, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(count)) != 0:
            return []
        for i in range(count.value):
            device = ctypes.c_void_p()
            if _m(collection.value, 4, [wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)],
                  i, ctypes.byref(device)) == 0 and device.value:
                result.append(device.value)
    finally:
        _release(collection.value)
    return result


def _discover_divoom(enum, flow):
    """Find the Divoom Audio endpoint for `flow` and remember its endpoint id."""
    devices = _devices(enum, flow)
    found = None
    try:
        for device in devices:
            endpoint_id = _device_id(device)
            if not endpoint_id:
                continue
            with _cache_lock:
                name = _name_cache.get(endpoint_id)
            if name is None:
                name = _friendly_name(device) or ""
                if name:
                    with _cache_lock:
                        _name_cache[endpoint_id] = name
            if _DIVOOM in name.lower():
                found = endpoint_id
                break
    finally:
        for device in devices:
            _release(device)
    with _cache_lock:
        if found:
            _divoom_ids[flow] = found
        else:
            _divoom_ids.pop(flow, None)
    return found


def _divoom_device(enum, flow):
    """Return the active Divoom Audio endpoint pointer for `flow`, or None."""
    with _cache_lock:
        endpoint_id = _divoom_ids.get(flow)
    if endpoint_id:
        device = _device_by_id(enum, endpoint_id)
        if device:
            if _device_active(device):
                return device
            _release(device)
        with _cache_lock:
            if _divoom_ids.get(flow) == endpoint_id:
                _divoom_ids.pop(flow, None)
    endpoint_id = _discover_divoom(enum, flow)
    if not endpoint_id:
        return None
    device = _device_by_id(enum, endpoint_id)
    if device and not _device_active(device):
        _release(device)
        return None
    return device


def _peak_of(meter):
    peak = ctypes.c_float()
    hr = _m(meter, 3, [ctypes.POINTER(ctypes.c_float)], ctypes.byref(peak))
    if hr != 0:
        return 0.0
    value = peak.value
    if value != value:  # NaN guard
        return 0.0
    return max(0.0, min(1.0, value))


def _endpoint_peak(device):
    """Endpoint-level peak (max over its sessions), or None if unavailable."""
    meter = _activate(device, _IID_METER)
    if not meter:
        return None
    try:
        return _peak_of(meter)
    finally:
        _release(meter)


def _hermes_sessions(device, memo, with_peak=False):
    """Return [(ACTIVE, peak)] for active sessions on `device` owned by Hermes Agent.exe."""
    manager = _activate(device, _IID_MANAGER2)
    if not manager:
        return []
    endpoint_meter = None
    result = []
    try:
        sessions = ctypes.c_void_p()
        hr = _m(manager, 5, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(sessions))
        if hr != 0 or not sessions.value:
            return []
        try:
            count = ctypes.c_int()
            if _m(sessions.value, 3, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(count)) != 0:
                return []
            for i in range(count.value):
                control = ctypes.c_void_p()
                if _m(sessions.value, 4, [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
                      i, ctypes.byref(control)) != 0 or not control.value:
                    continue
                try:
                    # GetState lives on the base IAudioSessionControl, so quiet
                    # sessions are skipped without QueryInterface/OpenProcess.
                    state = ctypes.c_int()
                    if _m(control.value, 3, [ctypes.POINTER(ctypes.c_int)],
                          ctypes.byref(state)) != 0 or state.value != _SESSION_STATE_ACTIVE:
                        continue
                    session = _qi(control.value, _IID_CONTROL2)
                finally:
                    _release(control.value)
                if not session:
                    continue
                try:
                    pid = wintypes.DWORD()
                    if _m(session, 14, [ctypes.POINTER(wintypes.DWORD)], ctypes.byref(pid)) != 0:
                        continue
                    if not _is_hermes(pid.value, memo):
                        continue
                    peak = 0.0
                    if with_peak:
                        meter = _qi(session, _IID_METER)
                        if meter:
                            peak = _peak_of(meter)
                            _release(meter)
                        else:
                            if endpoint_meter is None:
                                endpoint_meter = _activate(device, _IID_METER) or 0
                            if endpoint_meter:
                                peak = _peak_of(endpoint_meter)
                    result.append((_SESSION_STATE_ACTIVE, peak))
                finally:
                    _release(session)
        finally:
            _release(sessions.value)
    finally:
        if endpoint_meter:
            _release(endpoint_meter)
        _release(manager)
    return result


def _active_peak(device, memo):
    """Return (peak, found) for active Hermes render sessions on `device`."""
    found = False
    peak = 0.0
    for _, value in _hermes_sessions(device, memo, with_peak=True):
        found = True
        if value > peak:
            peak = value
    return peak, found


def _render_peak(enum, memo):
    device = _divoom_device(enum, _FLOW_RENDER)
    with _cache_lock:
        divoom_id = _divoom_ids.get(_FLOW_RENDER)
    if device:
        try:
            # Endpoint peak is the max over its sessions, so a silent Divoom
            # endpoint means Hermes cannot be speaking there. Only enumerate
            # sessions when the endpoint is actually audible.
            peak = _endpoint_peak(device)
            if peak is None or peak > _SPEAKING_PEAK:
                hermes_peak, found = _active_peak(device, memo)
                if found:
                    return hermes_peak
        finally:
            _release(device)
    # Fallback when Hermes renders somewhere other than the Divoom speakers.
    default = _default_endpoint(enum, _FLOW_RENDER)
    if not default:
        return 0.0
    try:
        if _device_id(default) == divoom_id:
            return 0.0
        peak = _endpoint_peak(default)
        if peak is not None and peak <= _SPEAKING_PEAK:
            return 0.0
        return _active_peak(default, memo)[0]
    finally:
        _release(default)


def _mic_active(enum, memo):
    device = _divoom_device(enum, _FLOW_CAPTURE)
    if not device:
        return False
    try:
        return bool(_hermes_sessions(device, memo))
    finally:
        _release(device)


def state():
    """Return 'speaking', 'listening' or 'idle' for Hermes Desktop voice."""
    global _speaking_until, _last_time, _last_state
    now = time.monotonic()
    with _state_lock:
        if _last_time and now - _last_time < _CACHE_TTL:
            return _last_state
    _com_init()
    enum = _enumerator()
    result = "idle"
    if enum:
        try:
            memo = {}
            peak = _render_peak(enum, memo)
            now = time.monotonic()
            with _state_lock:
                if peak > _SPEAKING_PEAK:
                    _speaking_until = now + _SPEAKING_HOLD
                if now < _speaking_until:
                    result = "speaking"
            if result == "idle" and _mic_active(enum, memo):
                result = "listening"
        finally:
            _release(enum)
    with _state_lock:
        _last_time = time.monotonic()
        _last_state = result
    return result
