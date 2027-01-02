#!/usr/bin/env bash
# ---------------------------------------------------------------------------
#  FPV FM emulator - Linux setup (run once):   bash setup.sh
#
#    --no-shortcut   do not create the desktop / application-menu shortcut
#
#  Nothing here needs root. The system libraries that only a real transmission
#  needs are checked at the end, and the apt command for them is printed.
#
#  The environment is .venv-linux, not .venv: on a dual-boot computer Windows
#  and Linux can share this folder, and setup.bat keeps its own .venv here.
# ---------------------------------------------------------------------------
set -u
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" || exit 1

VENV=".venv-linux"
PY="$VENV/bin/python"
SHORTCUT=1
for arg in "$@"; do
    case "$arg" in
        --no-shortcut) SHORTCUT=0 ;;
        *) echo "Usage: bash setup.sh [--no-shortcut]"; exit 2 ;;
    esac
done

echo "============================================================"
echo "  FPV FM emulator - setup (run once)"
echo "============================================================"
echo

if ! command -v python3 >/dev/null 2>&1; then
    echo "[!] No Python found. Debian/Ubuntu: sudo apt install python3 python3-venv"
    exit 1
fi
echo "[i] Using: $(command -v python3) ($(python3 --version 2>&1))"

# Debian and Ubuntu split venv into its own package; without it "python3 -m venv"
# leaves a half-made directory behind.
if ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
    echo "[!] The Python venv module is missing. Debian/Ubuntu: sudo apt install python3-venv"
    exit 1
fi

# An environment copied from another computer, or left behind by a system Python
# upgrade, does not work and is not repaired by running venv over it.
if [ -e "$VENV" ] && ! "$PY" -c "import numpy" >/dev/null 2>&1; then
    echo "[i] The existing $VENV does not work with its Python - rebuilding it."
    rm -rf -- "$VENV"
fi

# --copies: on an NTFS disk the two Linux drivers (ntfs3, ntfs-3g) do not read each
# other's symbolic links, and an environment made of links is lost with a driver change.
echo "[1/5] Creating the $VENV environment ..."
if ! python3 -m venv --copies "$VENV"; then
    echo "[!] Failed to create $VENV"
    exit 1
fi
echo "*" > "$VENV/.gitignore"

echo "[2/5] Upgrading pip ..."
"$PY" -m pip install --quiet --upgrade pip

echo "[3/5] Installing the core dependencies (numpy, PyYAML, PySide6) ..."
if ! "$PY" -m pip install -r requirements.txt; then
    echo
    echo "[!] Dependency installation FAILED - see the errors above."
    echo "    The GUI will not start like this. Check the network connection; if pip"
    echo "    found no matching package, this Python is too new or too old for it."
    exit 1
fi

echo "[4/5] Installing the hardware dependencies (pyadi-iio, pylibiio) ..."
if ! "$PY" -m pip install -r requirements-hw.txt; then
    echo
    echo "[i] The hardware dependencies were NOT installed - this is NOT fatal."
    echo "    The GUI, the CLI and the file/null backends work without them;"
    echo "    only real transmission through Pluto+ needs pyadi-iio + pylibiio."
fi

if [ "$SHORTCUT" = 1 ]; then
    echo "[5/5] Creating the shortcut ..."
    bash scripts/install_shortcut.sh || echo "[i] No shortcut - start the GUI with: bash run_gui.sh"
else
    echo "[5/5] Shortcut skipped (--no-shortcut)."
fi

# Looked up the way the program itself looks them up.
has_lib() { "$PY" -c "import sys; from ctypes.util import find_library as f; sys.exit(not f('$1'))"; }
echo
missing=()
has_lib iio        || { echo "[i] libiio is missing - needed to transmit through Pluto+."; missing+=(libiio0); }
has_lib hackrf     || { echo "[i] libhackrf is missing - needed to transmit through HackRF One."; missing+=(libhackrf0); }
has_lib xcb-cursor || { echo "[i] libxcb-cursor is missing - the GUI needs it in an X11 session (not on Wayland)."; missing+=(libxcb-cursor0); }
if [ "${#missing[@]}" -gt 0 ]; then
    echo "    Debian/Ubuntu: sudo apt install ${missing[*]}"
fi

echo
echo "============================================================"
echo "  Done. Start the GUI from the shortcut or with: bash run_gui.sh"
echo "============================================================"
