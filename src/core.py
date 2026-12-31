"""Finding USB keyboards/mice in sysfs, and remembering their wake-up setting."""

import json
import logging
import os
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("usb-wake-manager")

HID_CLASS = "03"
BOOT_PROTOCOLS = {"01": "keyboard", "02": "mouse"}

REL_X, ABS_X, BTN_LEFT = 0, 0, 0x110
# The keys ESC..S: the same test udev uses to recognise a full keyboard.
KEYBOARD_MASK = 0xFFFFFFFE
LONG_BITS = struct.calcsize("P") * 8


def _read(path):
    """Contents of a sysfs attribute, or "" if it is missing or unreadable."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "".join(c for c in text if c.isprintable()).strip()


def _read_bitmap(path):
    value = 0
    for word in _read(path).split():
        value = (value << LONG_BITS) | int(word, 16)
    return value


@dataclass
class Device:
    path: Path
    id: str
    name: str
    kinds: frozenset
    wakeup: "bool | None"  # None: the device cannot wake the system


def _interface_kinds(interface):
    """What a HID interface acts as: a subset of {"keyboard", "mouse"}."""
    kinds = set()
    boot = BOOT_PROTOCOLS.get(_read(interface / "bInterfaceProtocol"))
    if boot:
        kinds.add(boot)
    # Many devices (gaming mice, wireless receivers) do not declare a boot
    # protocol, so also look at what the input devices can actually do.
    for root, _dirs, _files in os.walk(interface):
        if os.path.basename(root) != "capabilities":
            continue
        caps = Path(root)
        keys = _read_bitmap(caps / "key")
        if keys & KEYBOARD_MASK == KEYBOARD_MASK:
            kinds.add("keyboard")
        moves = (_read_bitmap(caps / "rel") >> REL_X | _read_bitmap(caps / "abs") >> ABS_X) & 1
        if moves and keys >> BTN_LEFT & 1:
            kinds.add("mouse")
    return kinds


def scan(sysfs="/sys"):
    """All connected USB keyboards and mice."""
    devices = []
    for path in sorted(Path(sysfs, "bus/usb/devices").glob("*")):
        vendor, product = _read(path / "idVendor"), _read(path / "idProduct")
        if not vendor or not product:
            continue  # an interface, or a device that was just unplugged
        kinds = set()
        for interface in path.glob(path.name + ":*"):
            if _read(interface / "bInterfaceClass") == HID_CLASS:
                kinds |= _interface_kinds(interface)
        if not kinds:
            continue

        serial = _read(path / "serial")
        maker, model = _read(path / "manufacturer"), _read(path / "product")
        if maker and not model.lower().startswith(maker.lower()):
            model = f"{maker} {model}".strip()
        state = _read(path / "power/wakeup")
        devices.append(Device(
            path=path,
            # Deliberately independent of the port the device is plugged into.
            id=":".join(filter(None, (vendor, product, serial))),
            name=model or f"USB device {vendor}:{product}",
            kinds=frozenset(kinds),
            wakeup={"enabled": True, "disabled": False}.get(state),
        ))
    return devices


def set_wakeup(device, enabled):
    if device.wakeup is None:
        raise OSError("this device does not support waking the system")
    if enabled:
        _enable_controller(device)
    if device.wakeup != enabled:
        (device.path / "power/wakeup").write_text("enabled" if enabled else "disabled")
        device.wakeup = enabled
        log.info("%s wake-up for %s (%s)",
                 "Enabled" if enabled else "Disabled", device.name, device.path.name)


def _enable_controller(device):
    """A device can only wake the system if its USB controller may do so too."""
    for parent in device.path.resolve().parents:
        if re.fullmatch(r"usb\d+", parent.name):
            attribute = parent.parent / "power/wakeup"
            if _read(attribute) == "disabled":
                attribute.write_text("enabled")
                log.info("Enabled wake-up for USB controller %s", parent.parent.name)
            return


class Settings:
    """The remembered devices: {id: {"name", "kinds", "wakeup"}}."""

    def __init__(self, path):
        self.path = Path(path)
        self.devices = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.devices = {
                str(id_): {
                    "name": str(entry["name"]),
                    "kinds": [str(kind) for kind in entry["kinds"]],
                    "wakeup": bool(entry["wakeup"]),
                }
                for id_, entry in data["devices"].items()
            }
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            backup = self.path.with_suffix(".bad")
            log.error("Ignoring damaged settings (%s), kept as %s", error, backup)
            os.replace(self.path, backup)

    def _save(self, devices):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"devices": devices}, file, indent=2, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            os.unlink(temporary)
            raise
        self.devices = devices

    def remember(self, id_, name, kinds, wakeup):
        entry = {"name": name, "kinds": sorted(kinds), "wakeup": wakeup}
        self._save({**self.devices, id_: entry})

    def forget(self, id_):
        self._save({key: entry for key, entry in self.devices.items() if key != id_})


class Manager:
    def __init__(self, settings, sysfs="/sys"):
        self.settings = settings
        self.sysfs = sysfs

    def apply(self):
        """Apply remembered settings. Devices never ticked/unticked are left alone."""
        for device in scan(self.sysfs):
            entry = self.settings.devices.get(device.id)
            if entry is None or device.wakeup is None:
                continue
            try:
                set_wakeup(device, entry["wakeup"])
            except OSError as error:  # e.g. unplugged in the meantime
                log.warning("Could not configure %s: %s", device.name, error)

    def list(self):
        """Connected devices plus remembered ones; one entry per id."""
        result = {}
        for device in scan(self.sysfs):
            entry = result.setdefault(device.id, {
                "id": device.id, "name": device.name, "kinds": sorted(device.kinds),
                "connected": 0, "supported": False, "wakeup": True,
            })
            entry["connected"] += 1
            entry["supported"] |= device.wakeup is not None
            entry["wakeup"] &= device.wakeup is True
        for id_, saved in self.settings.devices.items():
            result.setdefault(id_, {
                "id": id_, "name": saved["name"], "kinds": saved["kinds"],
                "connected": 0, "supported": True, "wakeup": saved["wakeup"],
            })
        return sorted(result.values(),
                      key=lambda d: (not d["connected"], d["name"].lower(), d["id"]))

    def set(self, id_, enabled):
        matching = [device for device in scan(self.sysfs) if device.id == id_]
        saved = self.settings.devices.get(id_)
        if not matching and saved is None:
            raise KeyError("unknown device")
        for device in matching:
            set_wakeup(device, enabled)
        if matching:
            self.settings.remember(id_, matching[0].name, matching[0].kinds, enabled)
        else:
            self.settings.remember(id_, saved["name"], saved["kinds"], enabled)

    def forget(self, id_):
        if any(device.id == id_ for device in scan(self.sysfs)):
            raise ValueError("a connected device cannot be forgotten")
        if id_ not in self.settings.devices:
            raise KeyError("unknown device")
        self.settings.forget(id_)
