#!/usr/bin/python3
"""System service: applies the settings whenever a USB device appears."""

import argparse
import logging
import signal
import sys

import gi

gi.require_version("GUdev", "1.0")
from gi.repository import Gio, GLib, GUdev  # noqa: E402

from core import Manager, Settings  # noqa: E402
from dbus_api import BUS_NAME, INTERFACE, OBJECT_PATH, POLKIT_ACTION  # noqa: E402

log = logging.getLogger("usb-wake-manager")

INTROSPECTION = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="ListDevices"><arg type="aa{{sv}}" direction="out"/></method>
    <method name="SetWakeup">
      <arg name="id" type="s" direction="in"/>
      <arg name="enabled" type="b" direction="in"/>
    </method>
    <method name="Forget"><arg name="id" type="s" direction="in"/></method>
    <signal name="Changed"/>
  </interface>
</node>
"""

# The kernel's HID driver switches wake-up on for keyboards while it initialises
# them, so wait until things are quiet before applying the user's choice.
SETTLE_MS = 500

SIGNATURES = {"id": "s", "name": "s", "kinds": "as",
              "connected": "u", "supported": "b", "wakeup": "b"}


class Service:
    def __init__(self, manager, connection):
        self.manager = manager
        self.connection = connection
        self.pending = 0
        interface = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION).interfaces[0]
        connection.register_object(OBJECT_PATH, interface, self.on_call, None, None)
        self.udev = GUdev.Client(subsystems=["usb", "input"])
        self.udev.connect("uevent", self.on_uevent)
        manager.apply()

    def on_uevent(self, _client, _action, _device):
        if self.pending:
            GLib.source_remove(self.pending)
        self.pending = GLib.timeout_add(SETTLE_MS, self.on_settled)

    def on_settled(self):
        self.pending = 0
        self.manager.apply()
        self.emit_changed()
        return GLib.SOURCE_REMOVE

    def emit_changed(self):
        self.connection.emit_signal(None, OBJECT_PATH, INTERFACE, "Changed", None)

    def on_call(self, _conn, sender, _path, _iface, method, parameters, invocation):
        if method == "ListDevices":
            devices = [{key: GLib.Variant(SIGNATURES[key], value)
                        for key, value in device.items()}
                       for device in self.manager.list()]
            invocation.return_value(GLib.Variant("(aa{sv})", (devices,)))
            return

        action = {"SetWakeup": self.manager.set, "Forget": self.manager.forget}[method]
        arguments = parameters.unpack()

        def on_authorized(connection, result):
            try:
                (allowed, _challenge, _details), = connection.call_finish(result).unpack()
            except GLib.Error as error:
                log.error("Authorization check failed: %s", error.message)
                allowed = False
            if not allowed:
                invocation.return_dbus_error(INTERFACE + ".NotAuthorized", "Not authorized")
                return
            try:
                action(*arguments)
            except (OSError, KeyError, ValueError) as error:
                message = error.args[0] if isinstance(error, KeyError) else str(error)
                log.warning("%s%r failed: %s", method, arguments, message)
                invocation.return_dbus_error(INTERFACE + ".Failed", message)
            else:
                invocation.return_value(None)
            self.emit_changed()

        interactive = bool(invocation.get_message().get_flags()
                           & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        self.connection.call(
            "org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
            "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
            GLib.Variant("((sa{sv})sa{ss}us)",
                         (subject, POLKIT_ACTION, {}, int(interactive), "")),
            GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE,
            GLib.MAXINT32, None, on_authorized)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", default="/var/lib/usb-wake-manager/devices.json")
    parser.add_argument("--sysfs", default="/sys", help="for testing")
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    loop = GLib.MainLoop()
    status = 0
    service = None

    def on_bus_acquired(connection, _name):
        nonlocal service
        service = Service(Manager(Settings(options.state), options.sysfs), connection)

    def on_name_lost(_connection, _name):
        nonlocal status
        log.error("Could not own %s on the system bus", BUS_NAME)
        status = 1
        loop.quit()

    Gio.bus_own_name(Gio.BusType.SYSTEM, BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                     on_bus_acquired, None, on_name_lost)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, loop.quit)
    loop.run()
    return status


if __name__ == "__main__":
    sys.exit(main())
