"""Lenovo temperature/fan reader with a fake firmware, and the WMI client against Windows itself (no admin)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import lenovo  # noqa: E402
import sensors  # noqa: E402
import wmi  # noqa: E402


class Fake:
    def __init__(self, values):
        self.values, self.closed = values, False

    def first_path(self, cls):
        return cls

    def call(self, path, cls, method, out, **params):
        v = self.values.get(params.get("IDs", method))
        if v is None:
            raise wmi.WmiError(method + " failed")
        return v

    def close(self):
        self.closed = True


class Reader(unittest.TestCase):
    def setUp(self):
        self.now = 100

    def reader(self, values):
        self.fw = Fake(values)
        return lenovo.Lenovo(lambda: self.fw, lambda: self.now)

    def test_new_models(self):
        r = self.reader({0x05040000: 71, 0x04030001: 2500, 0x04030002: 0, "GetCPUTemp": 5})
        self.assertEqual(r.read(), {"ok": True, "cpu_temp": 71, "fans": {"cpu": 2500, "gpu": 0}})

    def test_old_models(self):
        for feature in ({}, {0x05040000: 0}):
            r = self.reader({**feature, "GetCPUTemp": 66, "GetFan1Speed": 2100, "GetFan2Speed": 2200})
            self.assertEqual(r.read(), {"ok": True, "cpu_temp": 66, "fans": {"cpu": 2100, "gpu": 2200}})

    def test_failure_is_not_shown_as_a_reading_and_recovers(self):
        r = self.reader({"GetCPUTemp": 66})
        self.assertTrue(r.read()["ok"])
        self.fw.values = {}
        self.now += 5
        self.assertNotIn("cpu_temp", r.read())
        self.assertTrue(self.fw.closed)
        self.fw.values = {"GetCPUTemp": 60}
        self.now += 5
        self.assertFalse(r.read()["ok"])       # waits before it tries again
        self.now += 30
        self.assertEqual(r.read()["cpu_temp"], 60)

    def test_connect_refused(self):
        def refuse():
            raise wmi.WmiError("WMI connect failed")
        self.assertFalse(lenovo.Lenovo(refuse).read()["ok"])


class Choice(unittest.TestCase):
    def test_brand(self):
        asus = type("A", (), {"ok": True})()
        none = type("A", (), {"ok": False})()
        self.assertIs(sensors.laptop(asus, "LENOVO"), asus)
        self.assertIsInstance(sensors.laptop(none, "LENOVO"), lenovo.Lenovo)
        self.assertIs(sensors.laptop(none, "Dell Inc."), none)


class RealWmi(unittest.TestCase):
    def test_instance_and_method_with_input(self):
        w = wmi.Wmi("root\\cimv2")
        try:
            self.assertIn("Win32_OperatingSystem", w.first_path("Win32_OperatingSystem"))
            for root, ok in ((-2147483646, True), (5, False)):      # HKEY_LOCAL_MACHINE, and no such root
                r = w.call("StdRegProv", "StdRegProv", "CheckAccess", "ReturnValue", hDefKey=root, sSubKeyName="SOFTWARE", uRequired=1)
                self.assertEqual(r == 0, ok, r)
            with self.assertRaises(wmi.WmiError):
                w.first_path("No_Such_Class")
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
