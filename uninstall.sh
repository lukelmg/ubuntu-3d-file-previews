#!/usr/bin/env bash
# Removes ubuntu-3d-file-previews and restores the system GNOME Files.
set -euo pipefail
DATA="$HOME/.local/share/step-spin"
OPT="${OPT_ROOT:-/opt/ubuntu-3d-file-previews}"
systemctl --user disable --now step-spin-render.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/step-spin-render.service"
systemctl --user daemon-reload 2>/dev/null || true
rm -f "$HOME/.local/share/applications/org.gnome.Nautilus.desktop" \
      "$HOME/.local/share/applications/io.github.lukelmg.StepSpin.Settings.desktop" \
      "$HOME/.local/share/dbus-1/services/org.gnome.Nautilus.service" \
      "$HOME/.local/share/dbus-1/services/org.freedesktop.FileManager1.service"
rm -rf "$DATA" "$HOME/.cache/step-spin"
if [ -d "$OPT" ]; then
    sudo rm -rf "$OPT"
fi
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Removed. Close all Files windows and reopen Files to use the system version."
