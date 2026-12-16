"""The launchers have to survive being downloaded and double-clicked.

Both Windows failures below happened on a colleague's PC, on a machine where the project
had never run: they are not hypothetical.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, str(ROOT))

BATCH = sorted(ROOT.glob("*.bat"))


def test_there_are_launchers_to_check():
    assert {p.name for p in BATCH} >= {"setup.bat", "run_gui.bat"}


@pytest.mark.parametrize("path", BATCH, ids=lambda p: p.name)
def test_a_launcher_is_pure_ascii(path):
    """cmd.exe tracks its position in a batch file by BYTE offset. Under
    `chcp 65001` a multi-byte character makes it resume two bytes late on the
    following lines, so "echo" is read as "ho" and everything after it fails with
    "is not recognized". An em dash in setup.bat did exactly that."""
    data = path.read_bytes()
    bad = [(i, hex(b)) for i, b in enumerate(data) if b > 127]
    assert not bad, f"{path.name}: non-ASCII at {bad[:5]}"


@pytest.mark.parametrize("path", BATCH, ids=lambda p: p.name)
def test_a_launcher_has_windows_line_endings(path):
    """A GitHub ZIP hands out what the repository stores, so a .bat kept with LF
    is downloaded with LF, and cmd.exe mis-parses it. .gitattributes pins it."""
    data = path.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n"), f"{path.name} has bare LF endings"


def test_gitattributes_pins_the_line_endings():
    text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in text


def test_setup_does_not_depend_on_python_being_on_the_path():
    """The python.org installer always provides the `py` launcher, and "Add to
    PATH" is the box people miss — which is exactly how a machine ends up with
    Python installed and setup.bat unable to find it."""
    text = (ROOT / "setup.bat").read_text(encoding="ascii")
    assert "where py " in text and "py -3" in text


# --------------------------------- Linux ----------------------------------

SHELL = [ROOT / "setup.sh", ROOT / "run_gui.sh", ROOT / "scripts" / "install_shortcut.sh"]
linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux launchers")


@pytest.mark.parametrize("path", SHELL, ids=lambda p: p.name)
def test_a_shell_launcher_has_unix_line_endings(path):
    """With CRLF the kernel looks for an interpreter called "bash\\r"."""
    data = path.read_bytes()
    assert data.startswith(b"#!/usr/bin/env bash\n")
    assert b"\r" not in data


@linux_only
@pytest.mark.parametrize("path", SHELL, ids=lambda p: p.name)
def test_a_shell_launcher_parses(path):
    subprocess.run(["bash", "-n", str(path)], check=True)


@linux_only
def test_the_shortcut_starts_this_copy_and_can_be_removed(tmp_path):
    """The folder name holds every character the Exec line has to escape."""
    root = tmp_path / 'a b $x `y` "z" 100% \\w'
    (root / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "install_shortcut.sh", root / "scripts")
    (root / "run_gui.sh").write_text("")
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    script = ["bash", str(root / "scripts" / "install_shortcut.sh")]

    subprocess.run(script, check=True, env=env)
    made = [home / ".local/share/applications/fpv-fm-emulator.desktop",
            home / "Desktop/fpv-fm-emulator.desktop"]
    for path in made:
        line = next(s for s in path.read_text(encoding="utf-8").splitlines()
                    if s.startswith("Exec="))
        # undo the two layers in the order a desktop reads them: value, then argument
        arg = line[len('Exec=bash "'):-1].replace("\\\\", "\\")
        assert re.sub(r'\\([\\"`$])', r"\1", arg).replace("%%", "%") == str(root / "run_gui.sh")

    subprocess.run(script + ["--remove"], check=True, env=env)
    assert not any(path.exists() for path in made)


def test_the_window_and_the_shortcut_share_one_name():
    """On Wayland the dock pairs a window with its icon by this name alone."""
    script = (ROOT / "scripts" / "install_shortcut.sh").read_text(encoding="utf-8")
    app = (ROOT / "gui" / "app.py").read_text(encoding="utf-8")
    assert 'NAME="fpv-fm-emulator.desktop"' in script
    assert 'setDesktopFileName("fpv-fm-emulator")' in app


def test_pylibiio_stays_on_the_0x_api():
    """pylibiio 1.x refuses to load the libiio 0.x every instruction here installs,
    so an open-ended requirement leaves a fresh setup unable to reach a Pluto."""
    text = (ROOT / "requirements-hw.txt").read_text(encoding="utf-8")
    assert re.search(r"^pylibiio>=0\.\d+,<1$", text, re.M)
