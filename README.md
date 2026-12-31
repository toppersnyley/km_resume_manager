# USB Wake-up

Choose which USB keyboards and mice may wake the computer from sleep, on
Ubuntu-based systems (GTK 3, so it fits in with Cinnamon). The choice is
remembered per device, whichever USB port it is plugged into.

## Install

    ./build-deb.sh
    sudo apt install ./dist/usb-wake-manager_1.0.0_all.deb

Then open **USB Wake-up** from the menu (or run `usb-wake-manager`).
Remove it with `sudo apt remove usb-wake-manager` (`purge` also deletes the
remembered devices).

## How it works

- `usb-wake-manager.service` runs as root, watches for USB devices and writes
  the remembered choice to the device's `power/wakeup` file in `/sys`. When a
  device is ticked, wake-up is also enabled for the USB controller it is on.
- The window runs as the normal user and talks to the service over D-Bus.
  polkit lets the user sitting at the computer make changes without a password;
  anyone else needs an administrator password.
- Devices are recognised by vendor ID, product ID and serial number. Identical
  devices without a serial number therefore share one setting.
- Devices you never ticked or unticked keep the system's default.
- Settings are stored in `/var/lib/usb-wake-manager/devices.json`.

## Troubleshooting

    journalctl -u usb-wake-manager
    grep . /sys/bus/usb/devices/*/power/wakeup

If a ticked device does not wake the computer, check the BIOS/UEFI for options
such as "USB wake" or "ErP": the USB ports must stay powered during sleep.

## Tests

    python3 -m unittest discover -s tests
