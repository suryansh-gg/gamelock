"""Minimal WMI client over COM (ctypes only): find an instance, call a method, read a number.

Not thread-safe: create and use a Wmi object on one thread. Vtable positions are from wbemcli.h.
"""
import ctypes
import ctypes.wintypes as wt
import uuid

ole32 = ctypes.WinDLL("ole32")
oleaut = ctypes.WinDLL("oleaut32")
oleaut.SysAllocString.restype = ctypes.c_void_p
oleaut.SysAllocString.argtypes = [wt.LPCWSTR]
oleaut.SysFreeString.argtypes = [ctypes.c_void_p]
P, L, PP = ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p)
ole32.CoInitializeEx.argtypes = [P, wt.DWORD]
ole32.CoCreateInstance.argtypes = [P, P, wt.DWORD, P, PP]
ole32.CoSetProxyBlanket.argtypes = [P, wt.DWORD, wt.DWORD, P, wt.DWORD, wt.DWORD, P, wt.DWORD]

CLSID_LOCATOR = uuid.UUID("4590f811-1d3a-11d0-891f-00aa004b2e24").bytes_le
IID_LOCATOR = uuid.UUID("dc12a687-737f-11cf-884d-00aa004b2e24").bytes_le
VT_I4, VT_BSTR = 3, 8
TIMEOUT_MS = 3000


class WmiError(OSError):
    pass


class _Value(ctypes.Union):
    _fields_ = [("i4", L), ("bstr", ctypes.c_wchar_p), ("raw", P * 2)]


class Variant(ctypes.Structure):
    _fields_ = [("vt", wt.WORD), ("r", wt.WORD * 3), ("v", _Value)]


oleaut.VariantClear.argtypes = [ctypes.POINTER(Variant)]


def _check(hr, what):
    if hr < 0:
        raise WmiError("%s failed (0x%08X)" % (what, hr & 0xFFFFFFFF))


def _call(obj, index, types, *args):
    vtbl = ctypes.cast(obj, ctypes.POINTER(PP))[0]
    return ctypes.WINFUNCTYPE(L, P, *types)(vtbl[index])(obj, *args)


def _release(obj):
    if obj:
        _call(obj, 2, ())


class _Bstr:
    def __init__(self, s):
        self.s = s

    def __enter__(self):
        self.p = oleaut.SysAllocString(self.s)
        return self.p

    def __exit__(self, *_):
        oleaut.SysFreeString(self.p)


class Wmi:
    def __init__(self, namespace):
        self.svc = P()
        self.sigs = {}          # (class, method) -> input-parameter class object, or None
        ole32.CoInitializeEx(None, 0)   # multithreaded; "already initialised" is fine
        loc = P()
        _check(ole32.CoCreateInstance(CLSID_LOCATOR, None, 1, IID_LOCATOR, ctypes.byref(loc)), "WMI start")
        try:
            with _Bstr(namespace) as ns:
                _check(_call(loc, 3, (P, P, P, P, L, P, P, PP), ns, None, None, None, 0x80, None, None,
                             ctypes.byref(self.svc)), "WMI connect")
        finally:
            _release(loc)
        hr = ole32.CoSetProxyBlanket(self.svc, 10, 0, None, 3, 3, None, 0)
        if hr < 0:
            self.close()
            _check(hr, "WMI security")

    def close(self):
        for o in self.sigs.values():
            _release(o)
        self.sigs = {}
        _release(self.svc)
        self.svc = P()

    def _get(self, obj, name):
        v = Variant()
        _check(_call(obj, 4, (wt.LPCWSTR, L, ctypes.POINTER(Variant), P, P), name, 0, ctypes.byref(v), None, None), name)
        try:
            return v.v.i4 if v.vt == VT_I4 else v.v.bstr if v.vt == VT_BSTR else None
        finally:
            oleaut.VariantClear(ctypes.byref(v))

    def first_path(self, cls):
        """Path of the first instance of a class, or None."""
        en, obj, n = P(), P(), wt.ULONG()
        with _Bstr(cls) as c:
            _check(_call(self.svc, 18, (P, L, P, PP), c, 0x30, None, ctypes.byref(en)), cls)
        try:
            hr = _call(en, 4, (L, wt.ULONG, PP, ctypes.POINTER(wt.ULONG)), TIMEOUT_MS, 1, ctypes.byref(obj), ctypes.byref(n))
            _check(hr, cls)
            return self._get(obj, "__PATH") if n.value else None
        finally:
            _release(obj)
            _release(en)

    def _signature(self, cls, method):
        if (cls, method) not in self.sigs:
            c, sig = P(), P()
            with _Bstr(cls) as name:
                _check(_call(self.svc, 6, (P, L, P, PP, P), name, 0, None, ctypes.byref(c), None), cls)
            try:
                _check(_call(c, 19, (wt.LPCWSTR, L, PP, P), method, 0, ctypes.byref(sig), None), method)
            finally:
                _release(c)
            self.sigs[(cls, method)] = sig
        return self.sigs[(cls, method)]

    def call(self, path, cls, method, out, **params):
        """Run a method with integer or text inputs and return the output parameter `out`."""
        inp, res = P(), P()
        try:
            if params:
                _check(_call(self._signature(cls, method), 15, (L, PP), 0, ctypes.byref(inp)), method)
                for k, val in params.items():
                    v = Variant(vt=VT_BSTR if isinstance(val, str) else VT_I4)
                    if isinstance(val, str):
                        v.v.raw[0] = oleaut.SysAllocString(val)
                    else:
                        v.v.i4 = val
                    try:
                        _check(_call(inp, 5, (wt.LPCWSTR, L, ctypes.POINTER(Variant), L), k, 0, ctypes.byref(v), 0), k)
                    finally:
                        oleaut.VariantClear(ctypes.byref(v))
            with _Bstr(path) as p, _Bstr(method) as m:
                _check(_call(self.svc, 24, (P, P, L, P, P, PP, P), p, m, 0, None, inp, ctypes.byref(res), None), method)
            return self._get(res, out) if res else None
        finally:
            _release(res)
            _release(inp)
