#!/usr/bin/env bash
# Start the GUI on Linux. The shortcut made by scripts/install_shortcut.sh runs
# this file; from a terminal: bash run_gui.sh
set -u
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" || exit 1

PY=".venv-linux/bin/python"

# Started from the shortcut there is no terminal to print to, so a failure has to
# become a dialog or it looks like nothing happened.
fail() {
    local title="FPV FM emulator" message="$1"
    printf '[!] %s\n' "$message" >&2
    if [ ! -t 2 ]; then
        if command -v zenity >/dev/null 2>&1; then
            zenity --error --no-markup --width=480 --title="$title" --text="$message" 2>/dev/null
        elif command -v kdialog >/dev/null 2>&1; then
            kdialog --title "$title" --error "$message" 2>/dev/null
        elif command -v notify-send >/dev/null 2>&1; then
            notify-send -u critical "$title" "$message"
        fi
    fi
    exit 1
}

[ -x "$PY" ] || fail "Environment not found. Run setup.sh first:

bash \"$PWD/setup.sh\""

# The same imports the GUI starts with: a missing system library (libGL, libEGL)
# only shows up when QtWidgets itself is loaded, not with "import PySide6".
if ! err=$("$PY" -c "import numpy, yaml; from PySide6 import QtWidgets" 2>&1); then
    fail "The .venv-linux environment does not work:

$(printf '%s\n' "$err" | tail -n 1)

Run setup.sh again - it rebuilds an environment that was copied from another
computer or left behind by a Python upgrade:

bash \"$PWD/setup.sh\""
fi

# Python errors get their dialog from run_gui.py. Qt does not raise when it finds
# no usable display plugin, it aborts the process - that one is reported here.
log=$(mktemp) || exit 1
trap 'rm -f -- "$log"' EXIT
"$PY" run_gui.py "$@" 2> >(tee "$log" >&2)
status=$?
if [ "$status" = 134 ] || [ "$status" = 139 ]; then
    cp -- "$log" startup_error.log 2>/dev/null
    fail "The program crashed:

$(tail -n 8 "$log")

In an X11 session Qt needs libxcb-cursor0 (sudo apt install libxcb-cursor0).
Details: $PWD/startup_error.log"
fi
exit "$status"
