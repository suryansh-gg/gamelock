"""Temperatures, fans and battery/power - read-only.

ASUS ACPI (\\\\.\\ATKACPI, the "ASUS System Control Interface" driver G-Helper uses):
  only the DSTS *read* method is ever sent. The DEVS write method (which changes
  fans / power modes) is never used. Lenovo gaming laptops: see lenovo.py. On other
  PCs the CPU temperature and fan speed are reported as unavailable.
  CPU temp = value - 0x10000 (deg C), fan = (value - 0x10000) * 100 RPM.
Battery: documented IOCTL_BATTERY_* calls (no admin). On battery the discharge
  rate is the whole laptop's draw (measured). On AC the wall draw and mains
  voltage cannot be seen from inside the laptop.
"""
import ctypes
import ctypes.wintypes as wt
import struct
import threading
import winreg

import lenovo

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
k32.CreateFileW.restype = wt.HANDLE
k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
k32.DeviceIoControl.argtypes = [wt.HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD, wt.LPVOID, wt.DWORD,
                                ctypes.POINTER(wt.DWORD), wt.LPVOID]
k32.CloseHandle.argtypes = [wt.HANDLE]
INVALID = wt.HANDLE(-1).value

DSTS = 0x53545344          # read-only ACPI method
ATK_IOCTL = 0x0022240C
DEV_CPU_TEMP, DEV_CPU_FAN, DEV_GPU_FAN, DEV_MID_FAN = 0x00120094, 0x00110013, 0x00110014, 0x00110031


class Atk:
    def __init__(self):
        self.h = k32.CreateFileW(r"\\.\ATKACPI", 0xC0000000, 3, None, 3, 0x80, None)
        self.ok = bool(self.h) and self.h != INVALID
        self.err = "" if self.ok else "ASUS System Control Interface not reachable (error %d)" % ctypes.get_last_error()
        self.mu = threading.Lock()

    def _get(self, dev):
        inb = ctypes.create_string_buffer(struct.pack("<IIII", DSTS, 8, dev, 0), 16)
        out = ctypes.create_string_buffer(16)
        n = wt.DWORD()
        with self.mu:
            if not k32.DeviceIoControl(self.h, ATK_IOCTL, inb, 16, out, 16, ctypes.byref(n), None):
                return None
        v = struct.unpack("<i", out.raw[:4])[0]
        return v - 0x10000 if v >= 0x10000 else None   # bit 16 = "present"

    def read(self):
        if not self.ok:
            return {"ok": False, "error": self.err}
        t = self._get(DEV_CPU_TEMP)
        fans = {}
        for name, dev in (("cpu", DEV_CPU_FAN), ("gpu", DEV_GPU_FAN), ("mid", DEV_MID_FAN)):
            v = self._get(dev)
            if v is not None and 0 < v < 200:
                fans[name] = v * 100
            elif v == 0:
                fans[name] = 0
        if "mid" in fans and fans["mid"] == 0:
            fans.pop("mid")
        return {"ok": True, "cpu_temp": t if t is not None and 0 < t < 120 else None, "fans": fans}


def _maker():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as k:
            return str(winreg.QueryValueEx(k, "SystemManufacturer")[0])
    except OSError:
        return ""


def laptop(atk=None, maker=None):
    """The temperature/fan reader for this PC."""
    atk = atk or Atk()
    if not atk.ok and (_maker() if maker is None else maker).strip().lower() == "lenovo":
        return lenovo.Lenovo()
    return atk


# ------------------------------------------------------------------ battery
class _GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


class _IFDATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("guid", _GUID), ("Flags", wt.DWORD), ("Reserved", ctypes.c_size_t)]


class _SPS(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", wt.DWORD), ("BatteryFullLifeTime", wt.DWORD)]


GUID_DEVICE_BATTERY = _GUID(0x72631E54, 0x78A4, 0x11D0, (ctypes.c_ubyte * 8)(0xBC, 0xF7, 0x00, 0xAA, 0x00, 0xB7, 0xB3, 0x2A))
setupapi.SetupDiGetClassDevsW.restype = wt.HANDLE
setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.POINTER(_GUID), wt.DWORD, ctypes.POINTER(_IFDATA)]
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [wt.HANDLE, ctypes.POINTER(_IFDATA), wt.LPVOID, wt.DWORD,
                                                      ctypes.POINTER(wt.DWORD), wt.LPVOID]
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wt.HANDLE]


def _battery_paths():
    paths = []
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(GUID_DEVICE_BATTERY), None, None, 0x12)
    if not hdev or hdev == INVALID:
        return paths
    try:
        for i in range(4):
            did = _IFDATA()
            did.cbSize = ctypes.sizeof(did)
            if not setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(GUID_DEVICE_BATTERY), i, ctypes.byref(did)):
                break
            need = wt.DWORD()
            setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            struct.pack_into("<I", buf, 0, 8)  # cbSize of SP_DEVICE_INTERFACE_DETAIL_DATA_W on x64
            if setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), buf, need, None, None):
                paths.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return paths


def _ioctl(h, code, inb, outlen):
    ib = ctypes.create_string_buffer(inb, len(inb))
    ob = ctypes.create_string_buffer(outlen)
    n = wt.DWORD()
    if not k32.DeviceIoControl(h, code, ib, len(inb), ob, outlen, ctypes.byref(n), None):
        return None
    return ob.raw[:n.value]


class Battery:
    def __init__(self):
        self.paths = _battery_paths()
        self.static = None

    def read(self):
        sps = _SPS()
        k32.GetSystemPowerStatus(ctypes.byref(sps))
        out = {"ac": sps.ACLineStatus == 1, "present": bool(self.paths), "percent": sps.BatteryLifePercent
               if sps.BatteryLifePercent <= 100 else None}
        if not self.paths:
            return out
        h = k32.CreateFileW(self.paths[0], 0xC0000000, 3, None, 3, 0x80, None)
        if not h or h == INVALID:
            out["error"] = "cannot open battery (%d)" % ctypes.get_last_error()
            return out
        try:
            tag = _ioctl(h, 0x294040, struct.pack("<I", 0), 4)
            if not tag:
                return out
            tag = struct.unpack("<I", tag)[0]
            if self.static is None:
                info = _ioctl(h, 0x294044, struct.pack("<IiI", tag, 0, 0), 36)
                st = {}
                if info and len(info) >= 36:
                    _cap, tech = struct.unpack_from("<IB", info, 0)
                    st["chemistry"] = info[8:12].decode("ascii", "ignore").strip("\x00 ")
                    st["design_mwh"], st["full_mwh"] = struct.unpack_from("<II", info, 12)
                    st["cycles"] = struct.unpack_from("<I", info, 32)[0]
                for lvl, key in ((4, "name"), (6, "maker")):
                    raw = _ioctl(h, 0x294044, struct.pack("<IiI", tag, lvl, 0), 256)
                    if raw:
                        st[key] = raw.decode("utf-16-le", "ignore").split("\x00")[0].strip()
                self.static = st
            out.update(self.static)
            s = _ioctl(h, 0x29404C, struct.pack("<IIIII", tag, 0, 0, 0, 0), 16)
            if s and len(s) >= 16:
                state, cap, mv, rate = struct.unpack("<IIIi", s)
                out.update({"capacity_mwh": cap, "volts": mv / 1000 if mv not in (0, 0xFFFFFFFF) else None,
                            "rate_w": rate / 1000 if rate != -0x80000000 else None,
                            "charging": bool(state & 4), "discharging": bool(state & 2)})
            if out.get("design_mwh") and out.get("full_mwh"):
                out["health_pct"] = round(100 * out["full_mwh"] / out["design_mwh"], 1)
        finally:
            k32.CloseHandle(h)
        return out


def power_summary(cpu_w, gpu_w, batt):
    """Where the watts go. Status per number: measured / estimated / unavailable."""
    parts = {"cpu": cpu_w, "gpu": gpu_w}
    total, total_st, src = None, "unavailable", ""
    rate = batt.get("rate_w")
    if batt.get("present") and not batt.get("ac") and rate is not None and rate < 0:
        total, total_st, src = -rate, "measured", "battery discharge rate = whole laptop on battery"
    elif batt.get("ac"):
        src = ("on AC: the charger's wall draw is not reported to Windows" +
               (" (battery charging at %.1f W)" % rate if rate and rate > 0 else ""))
    rest = None
    if total is not None:
        rest = max(0.0, total - (cpu_w or 0) - (gpu_w or 0))
    return {"cpu_w": cpu_w, "gpu_w": gpu_w, "total_w": total, "total_st": total_st, "total_src": src,
            "rest_w": rest, "rest_st": "estimated" if rest is not None else "unavailable",
            "charge_w": rate if rate and rate > 0 else 0.0, "parts": parts}
