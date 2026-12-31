#!/usr/bin/python3
"""Window to choose which USB keyboards and mice may wake the computer."""

import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from dbus_api import BUS_NAME, INTERFACE, OBJECT_PATH  # noqa: E402

KIND_LABELS = {
    ("keyboard",): "Keyboard",
    ("mouse",): "Mouse",
    ("keyboard", "mouse"): "Keyboard and mouse",
}
CALL_TIMEOUT_MS = 120_000  # leaves time to type a password, should polkit ask


def describe(device):
    parts = [KIND_LABELS.get(tuple(device["kinds"]), "Input device")]
    if device["connected"] == 0:
        parts.append("not connected")
    elif device["connected"] > 1:
        parts.append(f"{device['connected']} identical devices connected")
    if not device["supported"]:
        parts.append("cannot wake the computer")
    return " · ".join(parts)


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="USB Wake-up",
                         default_width=520, default_height=420,
                         icon_name="input-keyboard")
        self.devices = None

        self.error_label = Gtk.Label(wrap=True, xalign=0)
        self.error_bar = Gtk.InfoBar(message_type=Gtk.MessageType.ERROR,
                                     show_close_button=True, no_show_all=True)
        self.error_bar.get_content_area().add(self.error_label)
        self.error_bar.connect("response", lambda bar, _response: bar.hide())

        intro = Gtk.Label(
            label="Tick the devices that may wake the computer from sleep. "
                  "The choice is remembered, whichever USB port you use.",
            wrap=True, xalign=0, margin=12)

        placeholder = Gtk.Label(label="No USB keyboard or mouse found", margin=24)
        placeholder.show()
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list.set_placeholder(placeholder)
        self.list.connect("row-activated", self.on_row_activated)
        scroller = Gtk.ScrolledWindow(vexpand=True, margin=12, margin_top=0,
                                      shadow_type=Gtk.ShadowType.IN,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.add(self.list)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for child in (self.error_bar, intro, scroller):
            box.add(child)
        self.add(box)

        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.bus.signal_subscribe(BUS_NAME, INTERFACE, "Changed", OBJECT_PATH, None,
                                  Gio.DBusSignalFlags.NONE, lambda *_args: self.refresh())
        self.refresh()

    def call(self, method, parameters, on_success, on_failure=None):
        def done(bus, result):
            try:
                reply = bus.call_finish(result)
            except GLib.Error as error:
                Gio.DBusError.strip_remote_error(error)
                self.show_error(error.message)
                if on_failure:
                    on_failure()
            else:
                on_success(reply)

        self.bus.call(BUS_NAME, OBJECT_PATH, INTERFACE, method, parameters, None,
                      Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                      CALL_TIMEOUT_MS, None, done)

    def show_error(self, message):
        self.error_label.set_text(message)
        self.error_label.show()
        self.error_bar.show()

    def refresh(self, force=False):
        def show(reply):
            devices = reply.unpack()[0]
            if force or devices != self.devices:
                self.devices = devices
                self.rebuild()

        self.call("ListDevices", None, show)

    def rebuild(self):
        focused = None
        for row in self.list.get_children():
            if row.check.has_focus():
                focused = row.device["id"]
            row.destroy()
        for device in self.devices:
            row = self.make_row(device)
            self.list.add(row)
            row.show_all()
            if device["id"] == focused:
                row.check.grab_focus()

    def make_row(self, device):
        row = Gtk.ListBoxRow(can_focus=False)
        row.device = device
        row.check = Gtk.CheckButton(active=device["wakeup"], sensitive=device["supported"],
                                    valign=Gtk.Align.CENTER)
        row.check.get_accessible().set_name(f"{device['name']} may wake the computer")
        row.check.connect("toggled", self.on_toggled, device["id"])

        icon = "input-keyboard" if "keyboard" in device["kinds"] else "input-mouse"
        name = Gtk.Label(label=device["name"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
        details = Gtk.Label(label=describe(device), xalign=0,
                            ellipsize=Pango.EllipsizeMode.END)
        details.get_style_context().add_class("dim-label")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        text.add(name)
        text.add(details)

        box = Gtk.Box(spacing=12, margin=10)
        box.add(row.check)
        box.add(Gtk.Image(icon_name=icon, icon_size=Gtk.IconSize.DND))
        box.add(text)
        if device["connected"] == 0:
            forget = Gtk.Button.new_from_icon_name("edit-delete-symbolic", Gtk.IconSize.BUTTON)
            forget.set_tooltip_text("Forget this device")
            forget.set_valign(Gtk.Align.CENTER)
            forget.connect("clicked", self.on_forget, device["id"])
            box.add(forget)
        row.set_tooltip_text(f"USB ID {device['id']}")
        row.add(box)
        return row

    def on_row_activated(self, _list, row):
        if row.check.get_sensitive():
            row.check.set_active(not row.check.get_active())

    def on_toggled(self, check, id_):
        self.error_bar.hide()
        self.change("SetWakeup", GLib.Variant("(sb)", (id_, check.get_active())))

    def on_forget(self, _button, id_):
        self.error_bar.hide()
        self.change("Forget", GLib.Variant("(s)", (id_,)))

    def change(self, method, parameters):
        # Rebuild even if nothing changed, so a failed tick jumps back.
        self.call(method, parameters, lambda _reply: self.refresh(),
                  lambda: self.refresh(force=True))


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.usbwakemanager.Gui")

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            window = Window(self)
            window.show_all()
        window.present()


if __name__ == "__main__":
    sys.exit(Application().run(sys.argv))
