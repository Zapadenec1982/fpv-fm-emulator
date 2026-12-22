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


def _crash(tmp_path, stderr, how="kill -SEGV $$"):
    """Run run_gui.sh with a "python" that prints ``stderr`` and dies; the dialog's text."""
    root = tmp_path / "p"
    (root / ".venv-linux" / "bin").mkdir(parents=True)
    (root / "fpv_emulator").mkdir()
    (root / "fpv_emulator" / "__init__.py").write_text('__version__ = "1.2.3"\n')
    shutil.copy(ROOT / "run_gui.sh", root)
    (tmp_path / "stderr").write_text(stderr, encoding="utf-8")
    fake = {root / ".venv-linux" / "bin" / "python":
            f'[ "$1" = -c ] && exit 0\ncat "{tmp_path}/stderr" >&2\n{how}\n',
            tmp_path / "zenity": f'printf "%s\\n" "$@" > "{tmp_path}/dialog"\n'}
    for path, body in fake.items():
        path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        path.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["bash", str(root / "run_gui.sh")], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert done.returncode == 1
    assert (root / "startup_error.log").read_text(encoding="utf-8") == stderr
    return (tmp_path / "dialog").read_text(encoding="utf-8")


@linux_only
def test_a_crash_shows_where_and_not_the_last_warning(tmp_path):
    """The dialog once showed a note about the board's filter and advice about libxcb for
    a crash that had nothing to do with either."""
    text = _crash(tmp_path, """\
/x/backends.py:578: DeviceDetail: This board refused the filter
  self._ensure_open()
Fatal Python error: Segmentation fault

Thread 0x01 [QThread] (most recent call first):
  File "/x/elsewhere.py", line 1 in wait

Current thread 0x02 [QThread] (most recent call first):
  Garbage-collecting
  File "/x/iio.py", line 995 in __del__
  File "/x/backends.py", line 615 in close

Current thread's C stack trace (most recent call first):
  Binary file "/usr/lib/libiio.so.0", at iio_buffer_destroy+0x1a
""")
    assert "v1.2.3" in text and "Segmentation fault" in text
    assert "line 995 in __del__" in text and "line 615 in close" in text
    for noise in ("refused the filter", "elsewhere", "Binary file", "libxcb"):
        assert noise not in text


@linux_only
def test_a_missing_display_plugin_keeps_its_advice(tmp_path):
    text = _crash(tmp_path, 'qt.qpa.plugin: Could not load the Qt platform plugin "xcb"\n',
                  "kill -ABRT $$")
    assert "Could not load the Qt platform plugin" in text and "libxcb-cursor0" in text


@linux_only
def test_a_silent_crash_is_said_to_be_silent(tmp_path):
    assert "exit code 139" in _crash(tmp_path, "")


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
