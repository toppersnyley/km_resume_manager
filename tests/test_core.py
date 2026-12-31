import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from core import Manager, Settings, scan  # noqa: E402
from fake_sysfs import KEYBOARD_KEYS, MOUSE_KEYS, FakeSysfs  # noqa: E402


class CoreTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name, "state/devices.json")
        self.sys = FakeSysfs(Path(temporary.name, "sys"))
        self.manager = self.restart()

    def restart(self):
        return Manager(Settings(self.state), self.sys.root)

    def wakeup(self, path):
        return (path / "power/wakeup").read_text().strip()

    def test_detection(self):
        self.sys.plug("1-1", "0001", "0001", "Boot keyboard", protocol="01")
        self.sys.plug("1-2", "0001", "0002", "Gaming mouse", keys=MOUSE_KEYS, rel="3")
        self.sys.plug("1-3", "0001", "0003", "Other keyboard", keys=KEYBOARD_KEYS)
        self.sys.plug("1-4", "0001", "0004", "Headset buttons", keys="c000000000000 0")
        self.sys.plug("1-5", "0001", "0005", "Stick", cls="08", protocol="01")
        found = {d.name: set(d.kinds) for d in scan(self.sys.root)}
        self.assertEqual(found, {"Boot keyboard": {"keyboard"}, "Gaming mouse": {"mouse"},
                                 "Other keyboard": {"keyboard"}})

    def test_enabled_setting_follows_device_to_other_port(self):
        mouse = dict(vid="046d", pid="c077", product="Mouse", protocol="02")
        path = self.sys.plug("1-1", **mouse)
        self.manager.set("046d:c077", True)
        self.assertEqual(self.wakeup(path), "enabled")
        self.assertEqual(self.wakeup(self.sys.controller), "enabled")
        self.sys.unplug("1-1")
        path = self.sys.plug("1-7", **mouse)
        self.restart().apply()
        self.assertEqual(self.wakeup(path), "enabled")

    def test_disabled_setting_is_reapplied(self):
        path = self.sys.plug("1-1", "0001", "0001", "K", protocol="01", wakeup="enabled")
        self.manager.set("0001:0001", False)
        self.sys.unplug("1-1")
        path = self.sys.plug("1-2", "0001", "0001", "K", protocol="01", wakeup="enabled")
        self.restart().apply()
        self.assertEqual(self.wakeup(path), "disabled")

    def test_unconfigured_device_is_left_alone(self):
        path = self.sys.plug("1-1", "0001", "0001", "K", protocol="01", wakeup="enabled")
        self.manager.apply()
        self.assertEqual(self.wakeup(path), "enabled")
        self.assertFalse(self.state.exists())

    def test_serial_tells_same_models_apart(self):
        a = self.sys.plug("1-1", "0001", "0001", "K", protocol="01", serial="A")
        b = self.sys.plug("1-2", "0001", "0001", "K", protocol="01", serial="B")
        self.manager.set("0001:0001:A", True)
        self.assertEqual((self.wakeup(a), self.wakeup(b)), ("enabled", "disabled"))

    def test_unsupported_device(self):
        self.sys.plug("1-1", "0001", "0001", "K", protocol="01", wakeup="")
        self.assertFalse(self.manager.list()[0]["supported"])
        with self.assertRaises(OSError):
            self.manager.set("0001:0001", True)
        self.assertFalse(self.state.exists())

    def test_disconnected_device_can_be_changed_and_forgotten(self):
        self.sys.plug("1-1", "0001", "0001", "K", protocol="01")
        self.manager.set("0001:0001", True)
        with self.assertRaises(ValueError):
            self.manager.forget("0001:0001")
        self.sys.unplug("1-1")
        self.manager.set("0001:0001", False)
        device, = self.manager.list()
        self.assertEqual((device["connected"], device["wakeup"]), (0, False))
        self.manager.forget("0001:0001")
        self.assertEqual(self.restart().list(), [])

    def test_unknown_device(self):
        with self.assertRaises(KeyError):
            self.manager.set("../../etc", True)

    def test_damaged_settings(self):
        self.state.parent.mkdir()
        for text in ("{oops", "[]", '{"devices": {"a": 1}}'):
            self.state.write_text(text)
            self.assertEqual(self.restart().list(), [])
            self.assertEqual(self.state.with_suffix(".bad").read_text(), text)


if __name__ == "__main__":
    unittest.main()
