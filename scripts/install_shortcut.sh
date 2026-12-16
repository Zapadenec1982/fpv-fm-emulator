#!/usr/bin/env bash
# Create the Linux shortcut: one entry in the application menu, one on the desktop.
#
#    bash scripts/install_shortcut.sh            create (or refresh after a move)
#    bash scripts/install_shortcut.sh --remove   delete both
#
# A .desktop file holds absolute paths, so it is generated here instead of being
# kept in the repository. Run this again if the project folder is moved.
set -eu
ROOT="$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")"

# The GUI announces this same name as its Wayland app id (gui/app.py), which is how
# the dock puts the running window under this icon. Keep the two equal.
NAME="fpv-fm-emulator.desktop"
MENU_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
# xdg-user-dir answers with the home folder when there is no desktop folder
[ "$DESKTOP_DIR" != "$HOME" ] && [ -d "$DESKTOP_DIR" ] || DESKTOP_DIR=""

refresh_menu() { update-desktop-database "$MENU_DIR" >/dev/null 2>&1 || true; }

if [ "${1:-}" = "--remove" ]; then
    rm -f -- "$MENU_DIR/$NAME" ${DESKTOP_DIR:+"$DESKTOP_DIR/$NAME"}
    refresh_menu
    echo "[i] Shortcut removed."
    exit 0
fi

# Desktop Entry spec: every value escapes the backslash; a quoted Exec argument
# additionally escapes \ " ` $ before that, and a literal % is written %%.
value() { printf '%s' "$1" | sed 's/\\/\\\\/g'; }
exec_arg() { value "\"$(printf '%s' "$1" | sed 's/[\\"`$]/\\&/g; s/%/%%/g')\""; }

mkdir -p "$MENU_DIR"
# Started through bash, so it works even where the executable bit was lost (a ZIP
# download, an NTFS or exFAT disk).
cat > "$MENU_DIR/$NAME" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=FPV FM Emulator
Name[uk]=FPV FM-емулятор
Comment=Analog FPV video test signal generator for Pluto+ and HackRF
Comment[uk]=Генератор тестового аналогового FPV-відеосигналу для Pluto+ і HackRF
Exec=bash $(exec_arg "$ROOT/run_gui.sh")
Path=$(value "$ROOT")
Icon=$(value "$ROOT/gui/icon.svg")
Terminal=false
Categories=Development;Electronics;
Keywords=FPV;SDR;Pluto;HackRF;
EOF
chmod +x "$MENU_DIR/$NAME"
refresh_menu
echo "[i] Application menu: $MENU_DIR/$NAME"

if [ -n "$DESKTOP_DIR" ]; then
    cp -- "$MENU_DIR/$NAME" "$DESKTOP_DIR/$NAME"
    chmod +x "$DESKTOP_DIR/$NAME"
    # GNOME opens a desktop icon only once it is marked as trusted - the same as
    # right-click, "Allow Launching".
    if ! gio set "$DESKTOP_DIR/$NAME" metadata::trusted true 2>/dev/null; then
        echo "[i] If the desktop icon does not start: right-click it, \"Allow Launching\"."
    fi
    echo "[i] Desktop:          $DESKTOP_DIR/$NAME"
fi
