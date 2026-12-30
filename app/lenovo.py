"""CPU temperature and fan speed on Lenovo Legion / LOQ / IdeaPad Gaming laptops - read-only.

Uses the WMI interface in the laptop's own firmware (root\\WMI, needs admin); no driver is installed.
Only Get* methods are called. The Set* methods next to them (fans, power modes) are never used.
Newer models answer GetFeatureValue, older ones GetCPUTemp / GetFan1Speed / GetFan2Speed.
"""
import time

import wmi

OTHER, ZONE = "LENOVO_OTHER_METHOD", "LENOVO_GAMEZONE_DATA"
# reading -> (class, method, output, inputs)
FEATURES = {k: (OTHER, "GetFeatureValue", "value", {"IDs": i})
            for k, i in (("temp", 0x05040000), ("cpu", 0x04030001), ("gpu", 0x04030002))}
GAMEZONE = {k: (ZONE, m, "Data", {}) for k, m in (("temp", "GetCPUTemp"), ("cpu", "GetFan1Speed"), ("gpu", "GetFan2Speed"))}
EVERY, RETRY = 2, 30      # seconds between readings / after a failure


class Lenovo:
    def __init__(self, connect=lambda: wmi.Wmi("root\\WMI"), clock=time.monotonic):
        self.connect, self.clock = connect, clock
        self.wmi, self.paths, self.source = None, {}, None
        self.next, self.last = 0, {"ok": False, "error": "not read yet"}

    def _value(self, spec):
        cls, method, out, params = spec
        try:
            if cls not in self.paths:
                self.paths[cls] = self.wmi.first_path(cls)
            return self.wmi.call(self.paths[cls], cls, method, out, **params) if self.paths[cls] else None
        except OSError as e:
            self.err = str(e)
            return None

    def _read(self):
        self.err = "the laptop's firmware gave no CPU temperature"
        if self.wmi is None:
            self.wmi, self.paths, self.source = self.connect(), {}, None
        for src in ([self.source] if self.source else [FEATURES, GAMEZONE]):
            t = self._value(src["temp"])
            if t is not None and 0 < t < 120:
                self.source = src
                fans = {k: self._value(src[k]) for k in ("cpu", "gpu")}
                return {"ok": True, "cpu_temp": t, "fans": {k: v for k, v in fans.items() if v is not None and 0 <= v < 20000}}
        raise OSError(self.err)

    def read(self):
        """Call from one thread only (COM)."""
        if self.clock() < self.next:
            return self.last
        try:
            self.last = self._read()
            self.next = self.clock() + EVERY - 0.5
        except OSError as e:      # not supported, no admin rights, or WMI restarted: connect again later
            if self.wmi:
                self.wmi.close()
            self.wmi = None
            self.last = {"ok": False, "error": "Lenovo firmware: %s" % e}
            self.next = self.clock() + RETRY
        return self.last
