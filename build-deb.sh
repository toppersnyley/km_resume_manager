#!/bin/sh
# Builds dist/usb-wake-manager_<version>_all.deb
set -eu
cd "$(dirname "$0")"
version=1.0.0
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

lib=$root/usr/lib/usb-wake-manager
install -Dm644 -t "$lib" src/core.py src/dbus_api.py src/daemon.py src/gui.py
install -Dm644 -t "$root/usr/lib/systemd/system" data/usb-wake-manager.service
install -Dm644 -t "$root/usr/share/dbus-1/system-services" data/org.usbwakemanager.Manager.service
install -Dm644 -t "$root/usr/share/dbus-1/system.d" data/org.usbwakemanager.Manager.conf
install -Dm644 -t "$root/usr/share/polkit-1/actions" data/org.usbwakemanager.policy
install -Dm644 -t "$root/usr/share/applications" data/org.usbwakemanager.Gui.desktop
install -d "$root/usr/bin" "$root/DEBIAN"

cat > "$root/usr/bin/usb-wake-manager" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/lib/usb-wake-manager/gui.py "$@"
EOF

cat > "$root/DEBIAN/control" <<EOF
Package: usb-wake-manager
Version: $version
Architecture: all
Maintainer: USB Wake Manager <noreply@localhost>
Depends: python3 (>= 3.8), python3-gi, gir1.2-gtk-3.0, gir1.2-gudev-1.0, polkitd | policykit-1, dbus, systemd
Section: utils
Priority: optional
Description: Choose which USB keyboards and mice may wake the computer
 A small window lists the USB keyboards and mice. The ones that are ticked
 can wake the system from sleep. A background service remembers the choice
 per device and applies it whenever the device is plugged in, in any port.
EOF

cat > "$root/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ] && [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl reload dbus.service || true
fi
if [ "$1" = configure ]; then
    systemctl enable usb-wake-manager.service
    if [ -d /run/systemd/system ]; then
        systemctl restart usb-wake-manager.service
    fi
fi
EOF

cat > "$root/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = remove ]; then
    if [ -d /run/systemd/system ]; then
        systemctl stop usb-wake-manager.service || true
    fi
    systemctl disable usb-wake-manager.service || true
fi
rm -rf /usr/lib/usb-wake-manager/__pycache__
EOF

cat > "$root/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = purge ]; then
    rm -rf /var/lib/usb-wake-manager
fi
if [ -d /run/systemd/system ]; then
    systemctl daemon-reload || true
fi
EOF
chmod 755 "$root/usr/bin/usb-wake-manager" "$root/DEBIAN/postinst" "$root/DEBIAN/prerm" "$root/DEBIAN/postrm"

mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/usb-wake-manager_${version}_all.deb"
