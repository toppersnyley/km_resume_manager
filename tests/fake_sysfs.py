"""Builds a small imitation of /sys for tests."""

import shutil
from pathlib import Path

KEYBOARD_KEYS = "1000000000007 ff9f207ac14057ff febeffdfffefffff fffffffffffffffe"
MOUSE_KEYS = "1f0000 0 0 0 0"


class FakeSysfs:
    def __init__(self, root):
        self.root = Path(root)
        self.controller = self.root / "devices/pci0000:00/0000:00:14.0"
        self.bus = self.root / "bus/usb/devices"
        self.bus.mkdir(parents=True)
        self._write(self.controller / "power/wakeup", "disabled")

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")

    def plug(self, port, vid, pid, product, *, maker="", serial="", wakeup="disabled",
             protocol="00", keys="", rel="", cls="03"):
        path = self.controller / "usb1" / port
        self._write(path / "idVendor", vid)
        self._write(path / "idProduct", pid)
        self._write(path / "product", product)
        if maker:
            self._write(path / "manufacturer", maker)
        if serial:
            self._write(path / "serial", serial)
        self._write(path / "power/wakeup", wakeup)
        interface = path / f"{port}:1.0"
        self._write(interface / "bInterfaceClass", cls)
        self._write(interface / "bInterfaceProtocol", protocol)
        if keys:
            caps = interface / "0003:0001:0001.0001/input/input1/capabilities"
            self._write(caps / "key", keys)
            self._write(caps / "rel", rel or "0")
            self._write(caps / "abs", "0")
        (self.bus / port).symlink_to(path)
        return path

    def unplug(self, port):
        (self.bus / port).unlink()
        shutil.rmtree(self.controller / "usb1" / port)
