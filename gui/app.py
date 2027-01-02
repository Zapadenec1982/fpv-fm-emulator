"""PySide6 GUI: manual control + scenario runner for the FPV FM video emulator.

Run:  python -m gui.app     (or  python run_gui.py)
"""
from __future__ import annotations

import os
import sys
import threading
import warnings

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtCore, QtGui, QtWidgets

from fpv_emulator import __version__
from fpv_emulator.backends import PLUTO_BUFFER_MIB_RANGE, DeviceDetail, TxConfig, make_sink
from fpv_emulator.bands import load_band_table
from fpv_emulator.config import list_scenarios, load_scenario
from fpv_emulator.firmware import AUTO, PROFILE_KEYS, profile_label
from fpv_emulator.digital import (
    FM, LINK_BANDS, LINK_NAMES, LINKS, MAX_WIDTH_OF_FS, check_link, link_channels_mhz,
    link_label)
from fpv_emulator.fm import occupied_bandwidth_hz
from fpv_emulator.signal_gen import (
    MAX_TX_RF_BANDWIDTH_HZ,
    check_offset_aliasing,
    required_rf_bandwidth_hz,
    video_bandwidth_hz,
)
from fpv_emulator.i18n import LANGUAGES, detect_language, get_language, set_language, t
from fpv_emulator.iqfile import FileOptions
from fpv_emulator.scenarios import ScenarioRunner, SignalParams
from fpv_emulator.video import (
    STANDARDS,
    get_standard,
    list_all_patterns,
    render_pattern_image,
)
from fpv_emulator.media import WIDEST_PATTERN, MediaError, first_picture
from fpv_emulator.vtx import VtxEffects

try:
    # shared aliasing criterion — keeps the readout and the generator from disagreeing
    from fpv_emulator.signal_gen import would_alias as _would_alias
except ImportError:      # older signal_gen: fall back to the local dev/2 test
    _would_alias = None


# ---------------------------------------------------------------------------
#  Background scenario worker (runs in its own QThread)
# ---------------------------------------------------------------------------
class ScenarioWorker(QtCore.QObject):
    event = QtCore.Signal(dict)
    finished = QtCore.Signal()
    error = QtCore.Signal(str)

    def __init__(self, sink, band_table, scenario):
        super().__init__()
        self.sink = sink
        self.bands = band_table
        self.scenario = scenario
        self._stop = threading.Event()
        self.runner = None

    @QtCore.Slot()
    def run(self):
        self.runner = ScenarioRunner(self.sink, self.bands, on_event=self.event.emit)
        try:
            self.runner.run(self.scenario, self._stop)
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))
        finally:
            try:
                self.sink.close()
            except Exception:
                pass
            self.finished.emit()

    def set_gain(self, gain_db: float):
        # request the desired power; the worker thread applies it (do not touch libiio here)
        if self.runner is not None:
            self.runner.set_live_gain(gain_db)

    def stop(self):
        self._stop.set()


# ---------------------------------------------------------------------------
#  Pattern preview widget
# ---------------------------------------------------------------------------
class PatternPreview(QtWidgets.QLabel):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 240)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setStyleSheet("background:#101014; border:1px solid #333;")
        # the unscaled source: show_pattern can run before the widget is laid out
        # (e.g. during a language rebuild), so the scaling is redone on every resize
        self._source: QtGui.QPixmap | None = None
        self._scaled_for = QtCore.QSize()

    def show_pattern(self, pattern: str):
        self.show_picture(render_pattern_image(pattern, 240, 320))

    def show_picture(self, arr: np.ndarray):
        """Luma or RGB, 0..1."""
        img = np.ascontiguousarray((arr * 255).astype(np.uint8))
        if img.ndim == 3:  # RGB (color pattern)
            h, w, _ = img.shape
            qimg = QtGui.QImage(img.data, w, h, w * 3, QtGui.QImage.Format_RGB888)
        else:              # luma (monochrome)
            h, w = img.shape
            qimg = QtGui.QImage(img.data, w, h, w, QtGui.QImage.Format_Grayscale8)
        # QPixmap.fromImage copies, so the numpy buffer may go out of scope
        self._source = QtGui.QPixmap.fromImage(qimg)
        self._scaled_for = QtCore.QSize()
        self._rescale()

    def _rescale(self):
        if self._source is None or self._source.isNull():
            return
        size = self.size()
        if size == self._scaled_for:
            return
        self._scaled_for = size
        self.setPixmap(self._source.scaled(
            size, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))

    def resizeEvent(self, ev: QtGui.QResizeEvent):
        super().resizeEvent(ev)
        self._rescale()


# ---------------------------------------------------------------------------
#  Main window
# ---------------------------------------------------------------------------
def _as_bool(value) -> bool:
    """QSettings returns "false" as a string, and bool("false") is True."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


#: what each persisted field must be turned back into when it is read.
#: The language is NOT here: it is kept as a top-level key because run_gui.py
#: reads it before this module is importable, to translate a startup failure.
_STATE_TYPES = {
    "backend": str, "uri": str, "device": str, "file": str,
    "serial": str, "amp": _as_bool,
    "band": str, "channel": str, "link_band": str, "link_channel": float,
    "firmware": str, "hw": str,
    "standard": str, "pattern": str, "mode": str, "media": str,
    "freq": float, "fs": float,
    "noise": _as_bool, "cnr": float, "cfo": float, "drift": float, "seconds": float,
    "gain": int, "verbose": _as_bool, "pluto_buffer": int,
    "link": str, "link_width": float, "board_fs_max": float,
}

#: The highest sample rate of a Pluto, Hz: what some boards take, and what every board met
#: so far does. The second is assumed until the board has said, which it does at a Start.
_PLUTO_FS_MAX_HZ = 61.44e6
_PLUTO_FS_SURE_HZ = 30.72e6


class _SettingsColumn(QtWidgets.QScrollArea):
    """A column of controls that scrolls when the window is lower than the column.

    QScrollArea's own size hint is capped at a few dozen text lines and its minimum
    ignores the content, so the window would open with controls hidden and could be
    squeezed until they are cut off. Both follow the content here.

    The mouse wheel only scrolls it. Qt hands the wheel to the box under the pointer, so
    scrolling past the deviation, when it was a setting, took it from 7 to 0.1 MHz, and
    the carrier went out with next to no video on it.
    """

    def __init__(self, inner: QtWidgets.QWidget):
        super().__init__()
        self.setWidget(inner)
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        for kind in (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox):
            for box in inner.findChildren(kind):
                box.installEventFilter(self)

    def eventFilter(self, obj: QtCore.QObject, ev: QtCore.QEvent) -> bool:
        if (ev.type() == QtCore.QEvent.Wheel
                and isinstance(obj, (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox))):
            ev.ignore()         # not taken here: Qt passes it on to the column
            return True
        return super().eventFilter(obj, ev)

    def sizeHint(self) -> QtCore.QSize:
        hint = self.widget().sizeHint()
        return QtCore.QSize(hint.width() + self.verticalScrollBar().sizeHint().width(),
                            hint.height())

    def minimumSizeHint(self) -> QtCore.QSize:
        width = (self.widget().minimumSizeHint().width()
                 + self.verticalScrollBar().sizeHint().width())
        return QtCore.QSize(width, 160)


class MainWindow(QtWidgets.QMainWindow):
    # generator warnings are raised on the worker thread — queued into the log
    warning_logged = QtCore.Signal(str)

    # closeEvent grace period: 30 * (100 ms wait + 200 ms timer) ~ 9 s after the first 2 s
    _CLOSE_MAX_ATTEMPTS = 30

    def __init__(self, settings: QtCore.QSettings | None = None):
        super().__init__()
        # language must be active BEFORE any widget is created
        self.settings = settings or QtCore.QSettings("fpv-fm-emulator", "gui")
        saved = str(self.settings.value("language", "") or "")
        set_language(saved if saved in LANGUAGES else detect_language())

        self.bands = load_band_table()
        self.thread = None
        self.worker = None
        self._close_attempts = 0
        # what the Pluto at the URI said when it was last opened
        self._board_fs_max = _PLUTO_FS_SURE_HZ
        self._prev_showwarning = None
        # device-detail texts already shown this session (see _install_warning_hook)
        self._detail_seen: set = set()

        self._build_ui(self._restore_state())
        self._log(t("FPV FM emulator v{version}", version=__version__))
        # run_gui.bat starts pythonw — stderr is discarded, so warnings.warn() from the
        # generator would never reach the operator. Route them into the event log.
        self.warning_logged.connect(self._log, QtCore.Qt.QueuedConnection)
        self._install_warning_hook()

    def _install_warning_hook(self) -> None:
        """Mirror every ``warnings.warn()`` into the event log.

        Device-detail warnings say how the board had to be configured — true on
        every run for a board that always needs it, and noise by the third Start.
        They are shown once per session, and on every run only when the verbose
        switch is on. Everything else always goes through: a warning that the
        signal is not what was asked for must never be filed away.
        """
        previous = warnings.showwarning

        def _to_log(message, category, filename, lineno, file=None, line=None):
            try:
                if isinstance(category, type) and issubclass(category, DeviceDetail):
                    text = str(message)
                    if not self.chk_verbose.isChecked() and text in self._detail_seen:
                        return
                    self._detail_seen.add(text)
                self.warning_logged.emit(t("[WARN] {msg}", msg=message))
            except RuntimeError:
                pass                       # window already destroyed
            try:
                previous(message, category, filename, lineno, file, line)
            except Exception:              # noqa: BLE001 — stderr may not exist (pythonw)
                pass

        # without this the aliasing warning is printed once per location per process
        warnings.simplefilter("always", UserWarning)
        warnings.showwarning = _to_log
        self._prev_showwarning = previous

    def _remove_warning_hook(self) -> None:
        if self._prev_showwarning is not None:
            warnings.showwarning = self._prev_showwarning
            self._prev_showwarning = None

    # -- ui construction (re-runnable: used to retranslate in place) ---------
    def _build_ui(self, state: dict | None = None):
        # The version goes in the title because that is where it survives a
        # screenshot, which is how a problem usually arrives from a colleague.
        self.setWindowTitle(
            t("FPV FM emulator for Pluto+ and HackRF · test signal for FPV detectors")
            + f"  ·  v{__version__}")

        central = QtWidgets.QWidget()
        root = QtWidgets.QHBoxLayout(central)
        root.addLayout(self._build_left(), 0)
        root.addLayout(self._build_right(), 1)
        self.setCentralWidget(central)   # old central widget is deleteLater()'d

        self._refresh_channels()
        if state is None:
            # _refresh_channels() -> _on_channel_changed() has just parked sp_freq on the
            # LOWEST channel of the "— all —" list (900 MHz, a licensed band). Preselect
            # the documented default channel instead.
            i = self.cb_channel.findData("R:R1")
            if i >= 0:
                self.cb_channel.setCurrentIndex(i)
                self._on_channel_changed()   # setCurrentIndex is silent if i was current
            self.cb_pattern.setCurrentText("color_bars")   # default: realistic FPV profile
            self.preview.show_pattern(self.cb_pattern.currentText())
        else:
            self._apply_state(state)
        self._update_readouts()
        self._set_running(self.thread is not None)
        self._on_backend_changed(self.cb_backend.currentText())   # initial SDR field state
        # Restore the log last, and ONLY when the snapshot carries one. A language
        # rebuild does: _capture_state() hands back a log that already contains the
        # hints _on_backend_changed() has just re-appended, so replacing it is right.
        # A restored launch does not — the state read from settings has no log on
        # purpose — and the hints on the line above are new. Overwriting them there
        # threw away "backend = null — nothing goes on air" for an operator who had
        # last done a dry run and now, with the backend remembered too, would press
        # Start and see a log that reads exactly like a transmission.
        if state is not None and "log" in state:
            self.log.setPlainText(state["log"])
            self.log.moveCursor(QtGui.QTextCursor.End)

    def opening_size(self, available: QtCore.QSize) -> QtCore.QSize:
        """Tall enough to show every control, as far as the screen allows."""
        title_bar = 40
        return QtCore.QSize(920, max(640, min(self.sizeHint().height(),
                                              available.height() - title_bar)))

    # -- left: controls -----------------------------------------------------
    def _build_left(self) -> QtWidgets.QVBoxLayout:
        """The settings scroll if the window is too low for them; power, mode and
        Start/Stop stay put below, because they are used while transmitting."""
        outer = QtWidgets.QVBoxLayout()
        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)

        # backend
        gb_be = QtWidgets.QGroupBox(t("Output"))
        f = self._form_out = QtWidgets.QFormLayout(gb_be)
        self.cb_backend = QtWidgets.QComboBox()
        self.cb_backend.addItems(["pluto", "hackrf", "soapy", "null", "file"])
        self.cb_backend.currentTextChanged.connect(self._on_backend_changed)
        self.ed_uri = QtWidgets.QLineEdit("ip:192.168.2.1")
        # typed by hand: another board, and nothing is known about it yet
        self.ed_uri.textEdited.connect(lambda _text: self._set_board_fs_max(_PLUTO_FS_SURE_HZ))
        self.ed_device = QtWidgets.QLineEdit("driver=hackrf")   # SoapySDR args
        self.ed_serial = QtWidgets.QLineEdit()                  # HackRF serial
        self.ed_serial.setPlaceholderText(t("empty = the first HackRF found"))
        self.chk_amp = QtWidgets.QCheckBox(t("RF amplifier +14 dB"))
        self.chk_amp.setToolTip(
            t("Lets the power slider reach 14 dB further: without it 0 dB is TXVGA "
              "47 dB, with it 0 dB is TXVGA 47 dB + the amplifier. The amplifier is "
              "switched on only when the slider asks for more than TXVGA alone gives. "
              "Never run it without an antenna or a load on the output."))
        # the amplifier moves the bottom of the power scale (-47 / -61 dB)
        self.chk_amp.toggled.connect(lambda _on: self._sync_backend_controls())
        self.ed_file = QtWidgets.QLineEdit("out.iq")
        # Firmware profile: which ways of setting the sample rate the sink may
        # try. Deliberately NOT called stock/hacked — those two words already
        # mean the AD9363-vs-AD9361 tuning range in the «HW range» box below,
        # and one word for two axes gets the wrong one set.
        self.cb_fw = QtWidgets.QComboBox()
        for key in PROFILE_KEYS:
            self.cb_fw.addItem(profile_label(key), key)
        self.cb_fw.setCurrentIndex(0)      # Auto; _restore_state may move it
        self.cb_fw.setToolTip(
            t("Auto tries the filtered path first and falls back if the board "
              "refuses it — right for both boards here. Pick a firmware only to "
              "force one route: Tezuka skips the attempt, Analog Devices refuses "
              "to fall back."))
        self.cb_fw.currentIndexChanged.connect(self._on_firmware_changed)
        self.sp_pluto_buf = QtWidgets.QSpinBox()
        self.sp_pluto_buf.setRange(*PLUTO_BUFFER_MIB_RANGE)
        self.sp_pluto_buf.setValue(16)
        self.sp_pluto_buf.setSuffix(" " + t("MiB"))
        self.sp_pluto_buf.setToolTip(
            t("Memory of the Pluto that holds a video; the board repeats what fits: 16 MiB "
              "is 0.2 s at 20 MSPS. Images and test patterns need little of it. A board "
              "without room for more says so at Start — a LibreSDR on Tezuka took up to "
              "63 MiB."))
        self.cb_hw = QtWidgets.QComboBox()
        self.cb_hw.addItems(["hacked", "stock", "hackrf"])
        self.cb_hw.currentIndexChanged.connect(self._update_readouts)
        self.cb_lang = QtWidgets.QComboBox()
        for code, label in LANGUAGES.items():
            self.cb_lang.addItem(label, code)
        i_lang = self.cb_lang.findData(get_language())
        if i_lang >= 0:
            self.cb_lang.setCurrentIndex(i_lang)
        self.cb_lang.currentIndexChanged.connect(self._on_language_changed)
        f.addRow(t("Backend:"), self.cb_backend)
        f.addRow(t("URI Pluto:"), self.ed_uri)
        f.addRow(t("Firmware:"), self.cb_fw)
        f.addRow(t("Pluto buffer:"), self.sp_pluto_buf)
        f.addRow(t("HackRF serial:"), self.ed_serial)
        f.addRow(t("HackRF:"), self.chk_amp)
        f.addRow(t("SDR (soapy):"), self.ed_device)
        f.addRow(t("File (file):"), self.ed_file)
        f.addRow(t("HW range:"), self.cb_hw)
        f.addRow(t("Language:"), self.cb_lang)
        hb_probe = QtWidgets.QHBoxLayout()
        self.btn_probe = QtWidgets.QPushButton(t("Probe Pluto"))
        self.btn_probe.clicked.connect(self._on_probe)
        self.btn_devices = QtWidgets.QPushButton(t("List SDRs"))
        self.btn_devices.clicked.connect(self._on_list_devices)
        hb_probe.addWidget(self.btn_probe)
        hb_probe.addWidget(self.btn_devices)
        f.addRow(hb_probe)
        col.addWidget(gb_be)

        # frequency
        gb_fr = QtWidgets.QGroupBox(t("Frequency"))
        f = self._form_freq = QtWidgets.QFormLayout(gb_fr)
        self.cb_band = QtWidgets.QComboBox()
        self.cb_band.addItem(t("— all —"), None)
        for b in self.bands.list_bands():
            # show the translated band name; userData stays the raw YAML key
            self.cb_band.addItem(t(self.bands.bands[b].get("name", b)), b)
        self.cb_band.currentIndexChanged.connect(self._refresh_channels)
        self.cb_channel = QtWidgets.QComboBox()
        self.cb_channel.currentIndexChanged.connect(self._on_channel_changed)
        self.sp_freq = QtWidgets.QDoubleSpinBox()
        # From the lowest channel of bands.yaml: no video transmitter works below it. Up to
        # the widest any backend allows (HackRF, unofficially); _sync_backend_controls
        # narrows it. Narrower here would clamp a restored HackRF carrier before the
        # restored backend could widen the box again.
        self.sp_freq.setRange(min(c.freq_mhz for b in self.bands.list_bands()
                                  for c in self.bands.channels_in_band(b)), 7250.0)
        self.sp_freq.setDecimals(1)
        self.sp_freq.setSuffix(" " + t("MHz"))
        # no setValue() here: _refresh_channels() -> _on_channel_changed() owns this
        # field, and _build_ui() preselects the default channel (R1).
        self.cb_link_band = QtWidgets.QComboBox()
        self.cb_link_band.currentIndexChanged.connect(self._on_link_band_changed)
        self.cb_link_channel = QtWidgets.QComboBox()
        self.cb_link_channel.currentIndexChanged.connect(self._update_readouts)
        self.sp_freq.valueChanged.connect(self._update_readouts)
        f.addRow(t("Band:"), self.cb_band)
        f.addRow(t("Channel:"), self.cb_channel)
        f.addRow(t("Carrier:"), self.sp_freq)
        f.addRow(t("DJI band:"), self.cb_link_band)
        f.addRow(t("DJI channel:"), self.cb_link_channel)
        col.addWidget(gb_fr)

        # signal
        self.gb_sig = gb_sig = QtWidgets.QGroupBox(t("Signal"))
        f = self._form_sig = QtWidgets.QFormLayout(gb_sig)
        self.cb_link = QtWidgets.QComboBox()
        for name in LINK_NAMES:
            self.cb_link.addItem(link_label(name), name)
        self.cb_link.setToolTip(
            t("Analog FM video, or OFDM with random data that has the physical marks of a "
              "DJI link: subcarrier spacing, symbol period, width, the share of time on the "
              "air and the symbol that repeats. No picture in it, and no real controller "
              "or receiver would take it. What was measured and what is assumed: README."))
        self.cb_link_width = QtWidgets.QComboBox()
        self.cb_link_width.setToolTip(
            t("Width of the digital link. The channels on offer depend on it, and the "
              "band decides which widths there are. On a Pluto the ones above 18 MHz appear "
              "after the first Start, if the board takes their sample rate."))
        self.cb_link_width.currentIndexChanged.connect(self._on_link_width_changed)
        self.cb_link.currentIndexChanged.connect(self._on_link_changed)
        self.cb_std = QtWidgets.QComboBox()
        self.cb_std.addItems(list(STANDARDS.keys()))
        self.cb_std.setToolTip(
            t("PAL50 and NTSC60 are simplified progressive signals. PAL625 and NTSC525 "
              "are interlaced, with the exact timing of the broadcast standards; their "
              "buffer is 8 and 4 times longer."))
        self.cb_pattern = QtWidgets.QComboBox()
        self.cb_pattern.addItems(list_all_patterns())   # luma + color
        self.cb_pattern.currentTextChanged.connect(self._on_pattern_changed)
        self.ed_media = QtWidgets.QLineEdit()
        self.ed_media.setPlaceholderText(t("none — the pattern is shown"))
        self.ed_media.setClearButtonEnabled(True)
        self.ed_media.setToolTip(
            t("An image or a video file shown instead of the pattern (needs ffmpeg). A "
              "Pluto repeats the first fraction of a second of a video, a HackRF or "
              "SoapySDR device several seconds, a file holds as much as its length says."))
        self.ed_media.editingFinished.connect(self._on_media_changed)
        self.btn_media = QtWidgets.QToolButton()
        self.btn_media.setText("…")
        self.btn_media.setToolTip(t("Choose an image or a video file"))
        self.btn_media.clicked.connect(self._choose_media)
        media_row = self._media_row = QtWidgets.QHBoxLayout()
        media_row.addWidget(self.ed_media)
        media_row.addWidget(self.btn_media)
        self._media_shown = ""
        self._noise_shown = False
        self.cb_std.currentIndexChanged.connect(self._update_readouts)
        f.addRow(t("Link:"), self.cb_link)
        f.addRow(t("Link width:"), self.cb_link_width)
        f.addRow(t("Standard:"), self.cb_std)
        f.addRow(t("Pattern:"), self.cb_pattern)
        f.addRow(t("Image/video:"), media_row)
        col.addWidget(gb_sig)

        # what happens to the signal on its way into a file (backend=file only)
        self.gb_file = QtWidgets.QGroupBox(t("File output"))
        f = QtWidgets.QFormLayout(self.gb_file)

        def spin(low, high, decimals, suffix, step, special=None, value=0.0):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSuffix(" " + suffix)
            box.setSingleStep(step)
            if special:
                box.setSpecialValueText(special)
            box.setValue(value)     # before connecting: the readout does not exist yet
            box.valueChanged.connect(self._update_readouts)
            return box

        self.sp_fs = spin(13.5, 61.44, 2, "MSPS", 1.0, value=20.0)
        self.sp_fs.setToolTip(
            t("Sample rate of the file: what the program that reads it expects. A board "
              "gets its rate by itself, from what the signal needs."))
        self.sp_seconds = spin(0.0, 600.0, 2, t("s"), 1.0, t("one frame"))
        self.chk_noise = QtWidgets.QCheckBox(t("Noise, CNR:"))
        self.chk_noise.toggled.connect(self._update_readouts)
        self.sp_cnr = spin(-30.0, 60.0, 1, t("dB"), 1.0, value=20.0)
        self.sp_cnr.setToolTip(
            t("Carrier-to-noise ratio in 17 MHz, the width of this FM video. The "
              "reference bandwidth and the noise seed can be changed in a scenario "
              "or on the command line."))
        self.sp_cfo = spin(-10000.0, 10000.0, 1, t("kHz"), 10.0)
        self.sp_drift = spin(-10000.0, 10000.0, 2, t("kHz/s"), 1.0)
        f.addRow(t("Sample rate:"), self.sp_fs)
        f.addRow(t("Length:"), self.sp_seconds)
        f.addRow(self.chk_noise, self.sp_cnr)
        f.addRow(t("Carrier offset:"), self.sp_cfo)
        f.addRow(t("Carrier drift:"), self.sp_drift)
        col.addWidget(self.gb_file)
        col.addStretch(1)
        settings = QtWidgets.QWidget()
        settings.setLayout(col)
        outer.addWidget(_SettingsColumn(settings), 1)

        # power
        self.gb_pw = gb_pw = QtWidgets.QGroupBox(t("Power (tx_hardwaregain)"))
        v = QtWidgets.QVBoxLayout(gb_pw)
        self.sl_gain = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl_gain.setRange(-89, 0)
        self.sl_gain.setValue(-10)
        self.lbl_gain = QtWidgets.QLabel(t("{v} dB", v=-10))
        self.sl_gain.valueChanged.connect(
            lambda x: (self.lbl_gain.setText(t("{v} dB", v=x)), self._live_gain(x)))
        v.addWidget(self.sl_gain)
        v.addWidget(self.lbl_gain)
        outer.addWidget(gb_pw)

        # mode + start/stop
        gb_run = QtWidgets.QGroupBox(t("Mode"))
        v = QtWidgets.QVBoxLayout(gb_run)
        self.cb_mode = QtWidgets.QComboBox()
        self.cb_mode.addItem(t("Manual carrier (static)"), None)
        for name in list_scenarios():
            self.cb_mode.addItem(t("Scenario: {name}", name=name), name)
        # connect AFTER filling: the readout widgets do not exist yet while filling
        self.cb_mode.currentIndexChanged.connect(self._on_mode_changed)
        v.addWidget(self.cb_mode)
        hb = QtWidgets.QHBoxLayout()
        self.btn_start = QtWidgets.QPushButton(t("▶ Start"))
        self.btn_start.clicked.connect(self._on_start)
        self.btn_stop = QtWidgets.QPushButton(t("■ Stop"))
        self.btn_stop.clicked.connect(self._on_stop)
        hb.addWidget(self.btn_start)
        hb.addWidget(self.btn_stop)
        v.addLayout(hb)
        outer.addWidget(gb_run)
        return outer

    # -- right: preview + readouts + log ------------------------------------
    def _build_right(self) -> QtWidgets.QVBoxLayout:
        col = QtWidgets.QVBoxLayout()
        self.preview = PatternPreview()
        col.addWidget(self.preview)

        self.lbl_read = QtWidgets.QLabel()
        self.lbl_read.setStyleSheet("font-family:monospace;")
        self.lbl_read.setWordWrap(True)
        col.addWidget(self.lbl_read)

        hb_log = QtWidgets.QHBoxLayout()
        hb_log.addWidget(QtWidgets.QLabel(t("Event log:")))
        hb_log.addStretch(1)
        self.chk_verbose = QtWidgets.QCheckBox(t("Verbose"))
        self.chk_verbose.setToolTip(
            t("Repeat the notes about how the board had to be configured on every "
              "run. Off, each one is shown once per session — a board that always "
              "needs the same accommodation says so once, not every Start. Problems "
              "with the signal are never filed away here."))
        hb_log.addWidget(self.chk_verbose)
        col.addLayout(hb_log)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setStyleSheet("font-family:monospace; font-size:11px;")
        col.addWidget(self.log, 1)

        self.status = self.statusBar()
        return col

    # -- language -----------------------------------------------------------
    def _capture_state(self) -> dict:
        """Snapshot every user-set value so a rebuild does not lose it."""
        return {
            "backend": self.cb_backend.currentText(),
            "uri": self.ed_uri.text(),
            "device": self.ed_device.text(),
            "serial": self.ed_serial.text(),
            "amp": self.chk_amp.isChecked(),
            "file": self.ed_file.text(),
            # keys, not indices: an index means a different band once bands.yaml
            # gains an entry, and this snapshot now outlives the session
            "band": self.cb_band.currentData() or "",
            "channel": self.cb_channel.currentData() or "",
            "freq": self.sp_freq.value(),
            "firmware": self.cb_fw.currentData(),
            "pluto_buffer": self.sp_pluto_buf.value(),
            "hw": self.cb_hw.currentText(),
            "link": self.cb_link.currentData(),
            "link_width": self.cb_link_width.currentData() or 0.0,
            "board_fs_max": self._board_fs_max,
            "link_band": self.cb_link_band.currentData() or "",
            "link_channel": self.cb_link_channel.currentData() or 0.0,
            "standard": self.cb_std.currentText(),
            "pattern": self.cb_pattern.currentText(),
            "media": self.ed_media.text().strip(),
            "fs": self.sp_fs.value(),
            "noise": self.chk_noise.isChecked(),
            "cnr": self.sp_cnr.value(),
            "cfo": self.sp_cfo.value(),
            "drift": self.sp_drift.value(),
            "seconds": self.sp_seconds.value(),
            "verbose": self.chk_verbose.isChecked(),
            "gain": self.sl_gain.value(),
            "mode": self.cb_mode.currentData() or "",
            "log": self.log.toPlainText(),
        }

    def _save_state(self) -> None:
        """Persist the window's settings so the next launch starts where this one left off."""
        state = self._capture_state()
        # The log is captured for the in-session rebuild only. Persisting it would
        # grow without bound in the registry, and a log from yesterday restored
        # into a fresh window reads as if it belonged to this session.
        state.pop("log", None)
        self.settings.beginGroup("state")
        for key, value in state.items():
            self.settings.setValue(key, "" if value is None else value)
        self.settings.endGroup()
        self.settings.sync()

    def _restore_state(self) -> dict | None:
        """Read back what :meth:`_save_state` wrote, or None on a first launch.

        Every value is cast on the way in. QSettings hands most things back as
        text on Windows, and bool("false") is True — a checkbox restored without
        this would be stuck on. A value that no longer fits (a pattern that was
        renamed, a band that was removed) is dropped rather than applied: the
        widget keeps its default, which is always a valid one.
        """
        self.settings.beginGroup("state")
        present = set(self.settings.childKeys())
        out: dict = {}
        for key, cast in _STATE_TYPES.items():
            if key not in present:
                continue
            try:
                out[key] = cast(self.settings.value(key))
            except (TypeError, ValueError):
                pass
        self.settings.endGroup()
        return out or None

    def _apply_state(self, state: dict):
        """Restore a snapshot taken by :meth:`_capture_state` without firing handlers."""
        for widget, value in (
            (self.cb_backend, state.get("backend")),
            (self.cb_hw, state.get("hw")),
            (self.cb_std, state.get("standard")),
            (self.cb_pattern, state.get("pattern")),
        ):
            if value:
                widget.blockSignals(True)
                widget.setCurrentText(value)
                widget.blockSignals(False)
        # findData, not setCurrentText: the labels are translated, the keys are not
        i_link = self.cb_link.findData(state.get("link") or FM)
        if i_link >= 0:
            self.cb_link.blockSignals(True)
            self.cb_link.setCurrentIndex(i_link)
            self.cb_link.blockSignals(False)
        self._board_fs_max = state.get("board_fs_max") or _PLUTO_FS_SURE_HZ
        self._fill_link_bands(state.get("link_band"))
        self._fill_link_widths(state.get("link_width"), state.get("link_channel"))
        i_fw = self.cb_fw.findData(state.get("firmware"))
        if i_fw >= 0:
            self.cb_fw.blockSignals(True)
            self.cb_fw.setCurrentIndex(i_fw)
            self.cb_fw.blockSignals(False)
        self.ed_uri.setText(state.get("uri", ""))
        if state.get("pluto_buffer") is not None:
            self.sp_pluto_buf.setValue(int(state["pluto_buffer"]))
        self.ed_device.setText(state.get("device", ""))
        self.ed_serial.setText(state.get("serial", ""))
        self.chk_amp.setChecked(bool(state.get("amp", False)))
        self.ed_file.setText(state.get("file", ""))

        # "" is the «— all —» row, whose userData is None
        i_band = self.cb_band.findData(state.get("band") or None)
        if i_band >= 0:
            self.cb_band.blockSignals(True)
            self.cb_band.setCurrentIndex(i_band)
            self.cb_band.blockSignals(False)
        self._refresh_channels()
        chan = state.get("channel")
        if chan:
            i = self.cb_channel.findData(chan)
            if i >= 0:
                self.cb_channel.blockSignals(True)
                self.cb_channel.setCurrentIndex(i)
                self.cb_channel.blockSignals(False)

        for spin, value in ((self.sp_freq, state.get("freq")),
                            (self.sp_fs, state.get("fs")),
                            (self.sp_cnr, state.get("cnr")),
                            (self.sp_cfo, state.get("cfo")),
                            (self.sp_drift, state.get("drift")),
                            (self.sp_seconds, state.get("seconds"))):
            if value is not None:
                spin.blockSignals(True)
                spin.setValue(float(value))
                spin.blockSignals(False)

        self.chk_noise.setChecked(bool(state.get("noise")))
        self.chk_verbose.setChecked(bool(state.get("verbose")))

        gain = int(state.get("gain", self.sl_gain.value()))
        self.sl_gain.blockSignals(True)
        self.sl_gain.setValue(gain)
        self.sl_gain.blockSignals(False)
        self.lbl_gain.setText(t("{v} dB", v=gain))

        i_mode = self.cb_mode.findData(state.get("mode") or None)
        if i_mode >= 0:
            self.cb_mode.setCurrentIndex(i_mode)

        self.preview.show_pattern(self.cb_pattern.currentText())
        self.ed_media.setText(state.get("media") or "")
        self._on_media_changed()
        self._on_link_changed()

    def _on_firmware_changed(self, index: int):
        key = self.cb_fw.itemData(index) or AUTO
        if key != AUTO:
            self._log(t("[info] firmware profile forced to «{name}» — it stays set "
                        "for the next launch too. Auto is right for both boards.",
                        name=profile_label(key)))

    def _on_language_changed(self, index: int):
        code = self.cb_lang.itemData(index)
        if not code or code == get_language():
            return
        self.settings.setValue("language", code)
        set_language(code)
        state = self._capture_state()
        # rebuild outside this signal handler — the combo itself is about to be replaced
        QtCore.QTimer.singleShot(0, lambda: self._build_ui(state))

    # -- helpers ------------------------------------------------------------
    def _refresh_channels(self):
        self.cb_channel.blockSignals(True)
        self.cb_channel.clear()
        band = self.cb_band.currentData()
        chans = (self.bands.channels_in_band(band) if band
                 else sorted((c for g in self.bands.groups()
                              for c in self.bands.channels_in_group(g)),
                             key=lambda c: c.freq_hz))
        for ch in chans:
            # userData = unambiguous 'band:channel' key (channel names repeat across bands)
            self.cb_channel.addItem(f"{ch.name}  ({ch.freq_mhz:.0f})", f"{ch.band}:{ch.name}")
        self.cb_channel.blockSignals(False)
        self._on_channel_changed()

    def _on_channel_changed(self):
        key = self.cb_channel.currentData()
        if key:
            self.sp_freq.blockSignals(True)
            self.sp_freq.setValue(self.bands.channel(key).freq_mhz)
            self.sp_freq.blockSignals(False)
            self._update_readouts()

    def _choose_media(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, t("Choose an image or a video file"),
            os.path.dirname(self.ed_media.text().strip()))
        if path:
            self.ed_media.setText(path)
            self._on_media_changed()

    def _on_media_changed(self):
        """Show the first picture of the file, or the pattern again once it is cleared."""
        path = self.ed_media.text().strip()
        if path == self._media_shown:
            return                          # the field only lost the focus
        self._media_shown = path
        self.preview.show_pattern(self.cb_pattern.currentText())
        if path:
            try:
                self.preview.show_picture(first_picture(path))
            except (MediaError, OSError) as exc:
                self._log(t("[WARN] {msg}", msg=exc))
        self._sync_pattern()
        self._update_readouts()

    def _link(self) -> str:
        return self.cb_link.currentData() or FM

    def _fill_link_bands(self, keep=None) -> None:
        """The bands of the chosen link; ``keep`` stays selected if it is one of them."""
        link = self._link()
        keep = self.cb_link_band.currentData() if keep is None else keep
        bands = [b for b in LINK_BANDS if link != FM and b in LINKS[link].channels_mhz]
        self.cb_link_band.blockSignals(True)
        self.cb_link_band.clear()
        for band in bands:
            self.cb_link_band.addItem(t("{ghz} GHz", ghz=band), band)
        self.cb_link_band.setCurrentIndex(bands.index(keep) if keep in bands else 0)
        self.cb_link_band.blockSignals(False)

    def _fill_link_widths(self, keep=None, keep_channel=None) -> None:
        """The widths of the chosen link that the band has and the backend can send;
        ``keep`` stays selected if it is one of them, or else the widest below it."""
        link = self._link()
        band = self.cb_link_band.currentData()
        keep = self.cb_link_width.currentData() if keep is None else keep
        room = MAX_WIDTH_OF_FS * self._fs_ceiling_hz() / 1e6
        self.cb_link_width.blockSignals(True)
        self.cb_link_width.clear()
        for mhz in (LINKS[link].widths_mhz if link != FM else ()):
            if mhz <= room and link_channels_mhz(link, mhz, band):
                self.cb_link_width.addItem(f"{mhz:g} " + t("MHz"), mhz)
        fit = [i for i in range(self.cb_link_width.count())
               if self.cb_link_width.itemData(i) <= (keep or 0.0)]
        self.cb_link_width.setCurrentIndex(fit[-1] if fit else 0)
        self.cb_link_width.blockSignals(False)
        self._fill_link_channels(keep_channel)

    def _fill_link_channels(self, keep=None) -> None:
        """The channels of the chosen link in the chosen band at the chosen width."""
        band = self.cb_link_band.currentData()
        width = self.cb_link_width.currentData()
        keep = self.cb_link_channel.currentData() if keep is None else keep
        self.cb_link_channel.blockSignals(True)
        self.cb_link_channel.clear()
        for n, mhz in enumerate(
                link_channels_mhz(self._link(), width, band) if width else (), 1):
            self.cb_link_channel.addItem(f"{n}  ({mhz:g})", mhz)
        i = self.cb_link_channel.findData(keep) if keep else -1
        self.cb_link_channel.setCurrentIndex(max(0, i))
        self.cb_link_channel.blockSignals(False)

    def _on_link_band_changed(self, _index: int = 0):
        self._fill_link_widths()
        self._update_readouts()

    def _on_link_width_changed(self, _index: int = 0):
        self._fill_link_channels()
        self._update_readouts()

    def _carrier_mhz(self) -> float:
        """The manual carrier: a channel of the digital link, or the one of the FM video."""
        return self.cb_link_channel.currentData() or self.sp_freq.value()

    def _fs_ceiling_hz(self) -> float:
        from fpv_emulator.hackrf import FS_MAX_HZ
        return {"hackrf": FS_MAX_HZ, "pluto": self._board_fs_max}.get(
            self.cb_backend.currentText(), _PLUTO_FS_MAX_HZ)

    def _set_board_fs_max(self, hz: float) -> None:
        """Offer the link widths that fit in what the board takes, and no others."""
        if hz == self._board_fs_max:
            return
        self._board_fs_max = hz
        was, had = self.cb_link_width.currentData(), self.cb_link_width.count()
        self._fill_link_widths()
        now, has = self.cb_link_width.currentData(), self.cb_link_width.count()
        if was and now != was:
            self._log(t("[info] this board takes up to {fs} MSPS, so a link {was} MHz wide does "
                        "not fit in it and is no longer offered. {now} MHz is selected: press "
                        "Start again.", fs=f"{hz / 1e6:g}", was=f"{was:g}", now=f"{now:g}"))
        elif has > had:
            self._log(t("[info] this board takes up to {fs} MSPS: links up to {max} MHz wide are "
                        "offered now.", fs=f"{hz / 1e6:g}",
                        max=f"{self.cb_link_width.itemData(has - 1):g}"))
        self._update_readouts()

    def _sample_rate_hz(self) -> float:
        """What the manual signal needs. Only a file has a rate to choose: its reader's."""
        backend = self.cb_backend.currentText()
        if backend == "file":
            return self.sp_fs.value() * 1e6
        # only a Pluto is known to take any rate up to its ceiling
        roomy = backend in ("pluto", "null")
        width = (self.cb_link_width.currentData() or 0.0) * 1e6
        if width:
            # room beside the band for the filters of the board, where there is any
            share = 0.75 if roomy else MAX_WIDTH_OF_FS
            top = self._fs_ceiling_hz()
            return next((fs for fs in (20e6, 27e6, 54e6, 61.44e6)
                         if fs <= top and width <= share * fs), top)
        std = self.cb_std.currentText()
        if roomy and std == "NTSC60" and self._fs_ceiling_hz() >= 27e6:
            return 27e6         # holds a whole line, which NTSC60 needs for its colours
        return SignalParams().sample_rate

    def _on_link_changed(self, _index: int = 0):
        """FM video or a digital link: the video settings mean nothing to the second."""
        self._fill_link_bands()
        self._fill_link_widths()
        if self._link() == FM:
            if self._noise_shown:
                self._noise_shown = False
                self._media_shown = None        # let the picture come back
                self._on_media_changed()
        else:
            # random data has no picture: noise says so better than the last pattern
            self._noise_shown = True
            self.preview.show_picture(np.random.default_rng(0).random((240, 320)))
        self._set_running(self.thread is not None)
        self._update_readouts()

    def _on_pattern_changed(self, pattern: str):
        self.preview.show_pattern(pattern)
        self._update_readouts()   # bandwidth depends on the pattern (color is wider)

    def _on_mode_changed(self, _index: int = 0):
        """Manual <-> scenario: the scenario file owns the whole Signal group."""
        self._set_running(self.thread is not None)
        self._update_readouts()

    def _sync_pattern(self):
        """The pattern is shown unless a file is, and only the FM video shows either."""
        self.cb_pattern.setEnabled(
            self.thread is None and self.cb_mode.currentData() is None
            and self._link() == FM and not self.ed_media.text().strip())

    def _current_signal(self) -> dict:
        digital = self._link() != FM
        return {
            "link": self._link(),
            "link_width_mhz": self.cb_link_width.currentData() if digital else None,
            "standard": self.cb_std.currentText(),
            "pattern": self.cb_pattern.currentText(),
            "sample_rate": self._sample_rate_hz(),
            "deviation_pp_hz": SignalParams().deviation_pp_hz,
            "gain_db": float(self.sl_gain.value()),
            "media": None if digital else (self.ed_media.text().strip() or None),
        }

    def _current_file(self) -> dict:
        """The «File output» group as a scenario's file: block."""
        return {
            "seconds": self.sp_seconds.value(),
            "cnr_db": self.sp_cnr.value() if self.chk_noise.isChecked() else None,
            "cfo_hz": self.sp_cfo.value() * 1e3,
            "drift_hz_s": self.sp_drift.value() * 1e3,
        }

    def _file_options(self, scenario: dict | None) -> FileOptions:
        """What this run does to the file: nothing unless the backend writes one.
        ``scenario`` None is the manual carrier, whose options are the widgets'."""
        if self.cb_backend.currentText() != "file":
            return FileOptions()
        block = self._current_file() if scenario is None else scenario.get("file")
        return FileOptions.from_dict(block)

    # -- scenario introspection (the readout must describe what really goes on air) --
    def _selected_scenario(self) -> dict | None:
        """The scenario picked in the Mode combo, or None for the manual carrier."""
        name = self.cb_mode.currentData()
        if name is None:
            return None
        try:
            return load_scenario(list_scenarios()[name])
        except Exception:   # noqa: BLE001 — a broken file must not blank the readout
            return None

    def _scenario_first_channel(self, stype: str, cfg: dict):
        """(label, freq_hz) of the first frequency the scenario transmits on, or None."""
        try:
            if stype == "sweep":
                if cfg.get("channels"):
                    ch = self.bands.channel(cfg["channels"][0])
                    return ch.name, ch.freq_hz
                if cfg.get("band"):
                    chans = self.bands.channels_in_band(cfg["band"])
                    return (chans[0].name, chans[0].freq_hz) if chans else None
                if cfg.get("group"):
                    chans = self.bands.channels_in_group(cfg["group"])
                    return (chans[0].name, chans[0].freq_hz) if chans else None
                if cfg.get("freq_list_mhz"):
                    f = float(cfg["freq_list_mhz"][0])
                    return f"{f:.0f}MHz", f * 1e6
                if cfg.get("ranges"):
                    f = float(cfg["ranges"][0]["start_mhz"])
                    return f"{f:.0f}MHz", f * 1e6
                return None
            key = "center_channel" if stype == "multi_drone" else "channel"
            if cfg.get(key):
                ch = self.bands.channel(cfg[key])
                return ch.name, ch.freq_hz
            if cfg.get("freq_mhz") is not None:
                f = float(cfg["freq_mhz"])
                return f"{f:.0f}MHz", f * 1e6
        except Exception:   # noqa: BLE001
            return None
        return None

    def _scenario_view(self, scen: dict) -> dict:
        """What the scenario will actually transmit (mirrors SignalParams/ScenarioRunner)."""
        sig = scen.get("signal") or {}
        stype = str(scen.get("type", "static")).lower()
        cfg = scen.get(stype) or {}
        view = {
            "standard": str(sig.get("standard", "PAL50")),
            "pattern": str(sig.get("pattern", "color_bars")),
            "fs": float(sig.get("sample_rate", 20e6)),
            "dev": float(sig.get("deviation_pp_hz", 6e6)),
            "vtx": VtxEffects.from_dict(sig),
            "offsets_hz": [],
            "channel": None,
            "freq_hz": None,
        }
        view["alias_patterns"] = [view["pattern"]]
        if sig.get("media"):
            view["pattern"] = os.path.basename(str(sig["media"]))
            view["alias_patterns"] = [WIDEST_PATTERN]
        if stype == "multi_drone":
            drones = cfg.get("drones") or []
            if drones:
                # generate_multi_drone_iq() always uses the LUMA generator
                pats = [str(d.get("pattern", view["pattern"])) for d in drones]
                view["pattern"] = "+".join(pats)
                view["alias_patterns"] = pats   # the joined name is not a real pattern
                view["offsets_hz"] = [float(d.get("offset_mhz", 0.0)) * 1e6 for d in drones]
        ref = self._scenario_first_channel(stype, cfg)
        if ref:
            view["channel"], view["freq_hz"] = ref
        return view

    def _alias_check(self, pattern: str, std, fs: float, dev: float,
                     max_offset_hz: float = 0.0, vtx: VtxEffects = VtxEffects()):
        """(aliases, peak_hz) — via the shared generator helper when it is available."""
        if _would_alias is not None:
            try:
                aliases, peak = _would_alias(pattern, std, fs, dev,
                                             max_offset_hz=max_offset_hz, vtx=vtx)
                return bool(aliases), float(peak)
            except Exception:   # noqa: BLE001 — never let the readout die
                pass
        peak = dev / 2.0 + abs(max_offset_hz)
        return peak > 0.45 * fs, peak

    def _update_readouts(self):
        scen = self._selected_scenario()
        sig = self._current_signal() if scen is None else (scen.get("signal") or {})
        if str(sig.get("link") or FM).lower() != FM:
            self._link_readout(scen, sig)
            return
        head: list[str] = []
        offsets: list[float] = []
        chan = None
        media = (self.ed_media.text().strip() if scen is None
                 else (scen.get("signal") or {}).get("media"))
        if scen is None:
            std_name = self.cb_std.currentText()
            pattern = self.cb_pattern.currentText()
            fs = sig["sample_rate"]
            dev = sig["deviation_pp_hz"]
            vtx = VtxEffects()
            freq = self._carrier_mhz() * 1e6
            alias_patterns = [pattern]
            if media:
                alias_patterns = [WIDEST_PATTERN]
                head.append(t("Picture:     {file}", file=os.path.basename(media)))
        else:
            view = self._scenario_view(scen)
            std_name = view["standard"]
            pattern = view["pattern"]
            alias_patterns = view["alias_patterns"]
            fs = view["fs"]
            dev = view["dev"]
            vtx = view["vtx"]
            offsets = view["offsets_hz"]
            chan = view["channel"]
            # a scenario without a resolvable frequency still opens the sink on the manual one
            freq = view["freq_hz"] or self._carrier_mhz() * 1e6
            head.append(t("Scenario «{name}» — values below come from the scenario file.",
                          name=t(str(scen.get("name", "")))))
        try:
            std = get_standard(std_name)
        except Exception:   # noqa: BLE001 — malformed scenario: keep the panel alive
            std = get_standard(self.cb_std.currentText())

        n = std.loop_samples(fs)
        mb = n * 4 / 1e6  # complex int16 = 4 bytes/sample
        # alias_patterns, not `pattern`: a multi-drone run joins the names into
        # "color_bars+color_bars100", which is not a pattern, so asking about it
        # answered "monochrome" and understated the width by 7.9 MHz — enough to
        # withhold the too-wide warning below on exactly the colour multi-drone runs.
        video_bw = video_bandwidth_hz(alias_patterns, std, vtx)
        bw = occupied_bandwidth_hz(dev, video_bw)
        max_offset = max((abs(o) for o in offsets), default=0.0)
        file_opt = self._file_options(scen)
        max_offset += file_opt.max_offset_hz(file_opt.seconds or std.loop_period_s)
        if offsets:
            bw += max(offsets) - min(offsets)   # multi-drone span, as in signal_gen
        ok, warn = self._check_reachable(freq)
        aliases = any(self._alias_check(p, std, fs, dev, max_offset, vtx)[0]
                      for p in alias_patterns)
        alias = ("  " + t("⚠ ALIASING (raise fs)")) if aliases else ""

        lines = list(head)
        if chan:
            lines.append(t("Carrier:     {mhz} MHz  ({ch})",
                           mhz=f"{freq/1e6:.1f}", ch=chan))
        else:
            lines.append(t("Carrier:     {mhz} MHz", mhz=f"{freq/1e6:.1f}"))
        if scen is not None:
            lines.append(t("Signal:      {std} · {pattern} · deviation {dev} MHz pp",
                           std=std.name, pattern=pattern, dev=f"{dev/1e6:.2f}"))
        ms = f"{std.loop_period_s*1e3:.1f}"
        lines += [
            # how much of a video goes into the buffer is known only once it is rendered
            t("Frame:       {n} samples · {ms} ms", n=n, ms=ms) if media else
            t("Frame:       {n} samples · {ms} ms · buffer ~{mb} MB",
              n=n, ms=ms, mb=f"{mb:.2f}"),
            t("Occupied bandwidth ~{bw} MHz (fs={fs} MSPS){alias}",
              bw=f"{bw/1e6:.1f}", fs=f"{fs/1e6:.1f}", alias=alias),
            t("Line rate:   {khz} kHz", khz=f"{std.line_rate_hz/1e3:.2f}"),
        ]
        lines += vtx.describe()
        lines += file_opt.describe(fs, self.ed_file.text())
        if bw > fs and scen is None and self.cb_backend.currentText() != "file":
            lines.append(t("⚠ A little wider than this device can send: the very edges "
                           "are cut off."))
        elif bw > fs:
            lines.append(t("⚠ Occupied bandwidth is wider than the sample rate — "
                           "raise fs or lower the deviation."))
        if not ok:
            lines.append(f"⚠ {warn}")
        self.lbl_read.setText("\n".join(lines))

    def _check_reachable(self, freq_hz: float):
        """(ok, warning): only a Pluto and a HackRF have a range that is known here."""
        if self.cb_backend.currentText() not in ("pluto", "hackrf"):
            return True, None
        return self.bands.check_reachable(freq_hz, self.cb_hw.currentText())

    def _link_readout(self, scen: dict | None, sig: dict) -> None:
        """The readout for a digital link: no frame, no deviation, no line rate."""
        lines = []
        if scen is not None:
            lines.append(t("Scenario «{name}» — values below come from the scenario file.",
                           name=t(str(scen.get("name", "")))))
            ref = self._scenario_first_channel(str(scen.get("type", "static")).lower(),
                                               scen.get(str(scen.get("type", "static"))) or {})
        else:
            ref = None
        freq = ref[1] if ref else self._carrier_mhz() * 1e6
        lines.append(t("Carrier:     {mhz} MHz", mhz=f"{freq / 1e6:.1f}"))
        try:
            sp = SignalParams.from_dict(sig)
            prof, width = check_link(sp.link, sp.link_width_mhz, sp.sample_rate)
            lines.append(t("Link:        {label}, {width} MHz, on the air {duty} % of the time",
                           label=link_label(sp.link), width=f"{width / 1e6:g}",
                           duty=f"{prof.duty * 100:.0f}"))
            lines.append(t("Symbol:      {us} µs, {sp} kHz apart; one repeats every {ms} ms",
                           us=f"{prof.symbol_s * 1e6:.2f}", sp=f"{prof.spacing_hz / 1e3:g}",
                           ms=f"{prof.repeat_s * 1e3:g}"))
            if width > MAX_TX_RF_BANDWIDTH_HZ and self.cb_backend.currentText() == "pluto":
                lines.append(t("⚠ Wider than the TX filter of the AD9361 ({limit} MHz): the "
                               "edges go out weaker.",
                               limit=f"{MAX_TX_RF_BANDWIDTH_HZ / 1e6:.0f}"))
        except ValueError as exc:
            lines.append(f"⚠ {exc}")
            sp = None
        file_opt = self._file_options(scen)
        if sp is not None:
            lines += file_opt.describe(sp.sample_rate, self.ed_file.text())
        ok, warn = self._check_reachable(freq)
        if not ok:
            lines.append(f"⚠ {warn}")
        self.lbl_read.setText("\n".join(lines))

    def _build_scenario(self) -> dict:
        mode = self.cb_mode.currentData()
        if mode is None:
            scenario = {
                "name": "GUI-static",
                "type": "static",
                "signal": self._current_signal(),
                "static": {"freq_mhz": self._carrier_mhz(), "hold_s": 0},
            }
            # only for a file: left in for a board, they would draw a warning about
            # settings that are not even on the screen
            if self.cb_backend.currentText() == "file":
                scenario["file"] = self._current_file()
            return scenario
        return load_scenario(list_scenarios()[mode])

    def _rf_bw_for(self, scenario, fs: float) -> float:
        """The TX analog filter width this run needs.

        It used to be min(fs, 20e6), which has nothing to do with the signal: a
        two-drone run at +-9 MHz occupies 27.6 MHz and was radiated through a
        20 MHz filter. Harmless there — the filter is symmetric about the LO, so
        both carriers lose the same fraction of a dB — but it does not scale, and
        a wider split would have come back attenuated and been read as "spreading
        them out does not help".
        """
        scenario = scenario or self._build_scenario()
        sig = scenario.get("signal") or {}
        sp = SignalParams.from_dict(sig)
        if sp.digital:
            width = sp.check_link()     # one that does not fit fs stops Start here
            if width > MAX_TX_RF_BANDWIDTH_HZ and self.cb_backend.currentText() == "pluto":
                warnings.warn(t("The link is {width} MHz wide, the TX filter of the AD9361 "
                                "stops at {limit} MHz: its edges go out weaker.",
                                width=f"{width / 1e6:g}",
                                limit=f"{MAX_TX_RF_BANDWIDTH_HZ / 1e6:.0f}"))
            return min(width, MAX_TX_RF_BANDWIDTH_HZ)
        std = get_standard(sp.standard)
        drones = (scenario.get("multi_drone") or {}).get("drones") or []
        offsets = [float(d.get("offset_mhz", 0.0)) * 1e6 for d in drones]
        pats = ([str(d.get("pattern", "")) for d in drones]
                or [WIDEST_PATTERN if sp.media else sp.pattern])
        return required_rf_bandwidth_hz(
            sp.deviation_pp_hz, video_bandwidth_hz(pats, std, sp.vtx), offsets, fs)

    def _make_sink(self, fs: float, scenario: dict | None = None):
        kind = self.cb_backend.currentText()
        cfg = TxConfig(fs=fs, freq_hz=self._carrier_mhz() * 1e6,
                       gain_db=float(self.sl_gain.value()),
                       uri=self.ed_uri.text(), rf_bw_hz=self._rf_bw_for(scenario, fs),
                       device=self.ed_device.text(),
                       serial=self.ed_serial.text().strip(),
                       amp=self.chk_amp.isChecked(),
                       firmware=str(self.cb_fw.currentData() or AUTO),
                       pluto_buffer_mib=self.sp_pluto_buf.value())
        file_opt = FileOptions.from_dict((scenario or {}).get("file"))
        digital = str(((scenario or {}).get("signal") or {}).get("link") or FM) != FM
        if kind == "file" and scenario is not None and not digital:
            self._check_file_offset(scenario, file_opt, fs)
        return make_sink(kind, cfg, file_path=self.ed_file.text(), file_options=file_opt)

    def _check_file_offset(self, scenario: dict, opt: FileOptions, fs: float) -> None:
        """The readout shows aliasing too, but the log is what is read afterwards."""
        view = self._scenario_view(scenario)
        std = get_standard(view["standard"])
        reach = max((abs(o) for o in view["offsets_hz"]), default=0.0)
        check_offset_aliasing(
            view["alias_patterns"], std, fs, view["dev"],
            reach + opt.max_offset_hz(opt.seconds or std.loop_period_s), view["vtx"])

    #: «HW range» presets that describe a Pluto, and the one that describes a HackRF
    _PLUTO_HW = ("hacked", "stock")
    _HACKRF_HW = "hackrf"

    def _sync_backend_controls(self) -> None:
        """Show only the settings the selected backend actually reads.

        A Pluto's URI, firmware profile, AD9363/AD9361 range and -89 dB attenuation mean
        nothing to a HackRF, and its serial, amplifier and 0..-47/-61 dB scale mean
        nothing to a Pluto. Everything here is also frozen while on air: the device is
        opened with these values at Start.
        """
        from fpv_emulator.hackrf import AMP_GAIN_DB, FREQ_TUNE_MAX_HZ, TXVGA_MAX_DB

        name = self.cb_backend.currentText()
        idle = self.thread is None
        pluto, hackrf, soapy = (name == "pluto"), (name == "hackrf"), (name == "soapy")

        for box, used in ((self.ed_uri, pluto), (self.cb_fw, pluto),
                          (self.sp_pluto_buf, pluto), (self.cb_hw, pluto),
                          (self.ed_serial, hackrf), (self.chk_amp, hackrf),
                          (self.ed_device, soapy), (self.ed_file, name == "file")):
            self._form_out.setRowVisible(box, used)
            box.setEnabled(used and idle)
        self.btn_probe.setVisible(pluto or hackrf)
        self.btn_devices.setVisible(soapy)
        self.btn_devices.setEnabled(soapy and idle)
        self.gb_file.setVisible(name == "file")
        self.btn_probe.setText(t("Probe HackRF") if hackrf else t("Probe Pluto"))

        # HW range: a HackRF has exactly one, and the Pluto presets cannot be
        # picked for it — nor its preset for anything else
        model = self.cb_hw.model()
        for i in range(self.cb_hw.count()):
            is_hackrf_item = self.cb_hw.itemText(i) == self._HACKRF_HW
            model.item(i).setEnabled(is_hackrf_item == hackrf)
        if hackrf:
            self.cb_hw.setCurrentText(self._HACKRF_HW)
        elif self.cb_hw.currentText() == self._HACKRF_HW:
            self.cb_hw.setCurrentText(self._PLUTO_HW[0])

        # carrier ceiling: a HackRF tunes on to 7250 MHz, unofficially — the
        # readout says so for anything above its rated 6 GHz
        f_max = FREQ_TUNE_MAX_HZ / 1e6 if hackrf else 6000.0
        if self.sp_freq.maximum() != f_max:
            if self.sp_freq.value() > f_max:
                self._log(t("[info] carrier lowered to {max} MHz — the top of this "
                            "backend's range.", max=f"{f_max:.0f}"))
            self.sp_freq.setMaximum(f_max)

        # power scale: what the device can actually do, 0 = maximum either way
        if hackrf:
            g_min = -(TXVGA_MAX_DB + (AMP_GAIN_DB if self.chk_amp.isChecked() else 0))
            self.gb_pw.setTitle(t("Power (TXVGA + RF amplifier)") if self.chk_amp.isChecked()
                                else t("Power (TXVGA)"))
        else:
            g_min = -89
            self.gb_pw.setTitle(t("Power (tx_hardwaregain)"))
        self.sl_gain.setMinimum(g_min)

    def _on_backend_changed(self, name: str):
        soapy = (name == "soapy")
        hackrf = (name == "hackrf")
        self._sync_backend_controls()
        self._fill_link_widths()    # a HackRF has no room for the wide ones
        self._update_readouts()     # the file options appear in it and disappear
        if name == "null":
            self._log(t("[WARN] backend = null — dry run, nothing goes on air."))
        elif hackrf:
            self._log(t("[info] backend = hackrf — 2–20 MSPS, power 0..-47 dB "
                        "(0..-61 dB with the RF amplifier), carrier up to 7250 MHz "
                        "(above 6000 unofficially; on this bench the detector saw it up "
                        "to 7250 MHz at maximum power). «Probe HackRF» checks the board."))
        elif soapy:
            self._log(t("[info] backend = soapy — set the device in the «SDR (soapy)» field "
                        "(e.g. driver=hackrf|lime|uhd). «List SDRs» shows what is available."))

    def _on_list_devices(self):
        if self.thread is not None:
            self.status.showMessage(
                t("Not available while transmitting — press Stop first."), 4000)
            return
        from fpv_emulator.backends import soapy_enumerate
        devs = soapy_enumerate()
        if not devs:
            self._log(t("No SoapySDR devices found (or SoapySDR is not installed)."))
            return
        self._log(t("SDRs found (SoapySDR):"))
        for d in devs:
            self._log(f"  driver={d.get('driver','?')}  {d.get('label','')}")

    # -- actions ------------------------------------------------------------
    def _on_probe(self):
        # the probe opens a SECOND adi.Pluto on the same URI and sweeps tx_lo over
        # 70 MHz .. 6 GHz — it would drag the live carrier away while transmitting
        if self.thread is not None:
            self.status.showMessage(
                t("Not available while transmitting — press Stop first."), 4000)
            return
        if self.cb_backend.currentText() == "hackrf":
            from fpv_emulator.hackrf import probe_hackrf
            self.status.showMessage(t("Probing HackRF…"))
            QtWidgets.QApplication.processEvents()
            res = probe_hackrf(serial=self.ed_serial.text().strip() or None)
        else:
            from fpv_emulator.probe import probe
            self.status.showMessage(t("Probing Pluto…"))
            QtWidgets.QApplication.processEvents()
            res = probe(uri=self.ed_uri.text())
        self._log(res.summary())
        if res.inferred_preset:
            self.cb_hw.setCurrentText(res.inferred_preset)
        self.status.showMessage(t("Probe finished"), 4000)

    def _commit_spin_edits(self) -> None:
        """Force every spin box to accept what is typed in it.

        A QDoubleSpinBox only turns its edit text into a value when editing ends
        (focus change, Enter). Pressing Start with the caret still in the field
        would otherwise transmit the PREVIOUS frequency while the box shows the
        new one — indistinguishable, from the outside, from "it did not start".
        """
        for box in (self.sp_freq, self.sp_fs, self.sp_seconds,
                    self.sp_cnr, self.sp_cfo, self.sp_drift):
            box.interpretText()

    def _on_start(self):
        if self.thread is not None:
            return
        self._commit_spin_edits()
        # A forced profile persists across launches, so it could silently apply
        # to a board that was never meant to have it. Say so every time.
        fw_key = str(self.cb_fw.currentData() or AUTO)
        if fw_key != AUTO and self.cb_backend.currentText() == "pluto":
            self._log(t("[info] firmware profile: {name} (not auto)",
                        name=profile_label(fw_key)))
        # anything warned on the way to the sink must be visible (stderr is discarded
        # under pythonw); warnings raised later, on the worker thread, come through
        # the showwarning hook installed in __init__
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            failure = None
            try:
                scenario = self._build_scenario()
                fs = float(scenario.get("signal", {}).get(
                    "sample_rate", SignalParams().sample_rate))
                sink = self._make_sink(fs, scenario)
            except Exception as exc:  # noqa: BLE001
                failure = exc
        for w in caught:
            self._log(t("[WARN] {msg}", msg=w.message))
        if failure is not None:
            self._log(t("[ERROR] {msg}", msg=failure))
            return

        self.thread = QtCore.QThread()
        self.worker = ScenarioWorker(sink, self.bands, scenario)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.event.connect(self._on_event)
        # A bound slot, never a lambda: PySide6 runs a lambda with no receiver in
        # the thread that emitted the signal - here the worker - and a widget
        # touched from there takes the process down inside libQt6Gui on Linux.
        self.worker.error.connect(self._on_worker_error)
        self.worker.finished.connect(self._on_finished)
        self.thread.start()
        # Also save here, not only on close: a run that is killed, or that takes
        # the process down inside libiio, would otherwise lose the configuration
        # it was started with — which is the one worth keeping.
        self._save_state()
        self._set_running(True)
        self._log(t("— start: {name} —", name=t(scenario.get("name", ""))))

    def _on_stop(self):
        if self.worker:
            self.worker.stop()
            self.status.showMessage(t("Stopping…"))

    @QtCore.Slot(str)
    def _on_worker_error(self, msg: str):
        self._log(t("[ERROR] {msg}", msg=msg))

    def _on_finished(self):
        if self.thread:
            self.thread.quit()
            self.thread.wait(2000)
        rates = getattr(self.worker.sink, "fs_range", None) if self.worker else None
        self.thread = None
        self.worker = None
        self._close_attempts = 0
        self._set_running(False)
        if rates:
            self._set_board_fs_max(rates[1])
        self.status.showMessage(t("Stopped"), 3000)

    def _live_gain(self, gain_db: int):
        # live power change while transmitting — routed through the worker thread
        if self.worker:
            self.worker.set_gain(float(gain_db))

    def _on_event(self, e: dict):
        from fpv_emulator.cli import _fmt_event
        self._log(_fmt_event(e))
        if e.get("action") in ("tune", "power"):
            self.status.showMessage(t(
                "{ch} @ {mhz} MHz, {gain} dB",
                ch=e.get("channel", ""),
                mhz=f"{e.get('freq_mhz', 0):.1f}",
                gain=e.get("gain_db", "")))

    def _log(self, msg: str):
        self.log.appendPlainText(msg)

    def _set_running(self, running: bool):
        """Single source of truth for what the operator may touch right now."""
        scenario_mode = self.cb_mode.currentData() is not None
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        # frozen while on air: everything the running sink would NOT follow
        for w in (self.cb_backend, self.cb_mode, self.cb_lang, self.btn_probe):
            w.setEnabled(not running)
        # a scenario takes its carrier from its file: a channel picked here went nowhere
        link_tip = t("At 5.8 GHz these are the channels DJI publishes. At 2.4 GHz they come "
                     "from recordings of an Air 3S; a wide link there, and any at 5.1 GHz, "
                     "goes out in the middle of the range certified with the FCC.")
        for w, tip in ((self.sp_freq, ""), (self.cb_band, ""), (self.cb_channel, ""),
                       (self.cb_link_band, link_tip), (self.cb_link_channel, link_tip)):
            w.setEnabled(not running and not scenario_mode)
            w.setToolTip(t("The scenario file sets the carrier. Choose «Manual carrier "
                           "(static)» to send on a channel of your own; a digital link "
                           "is chosen there under «Link».") if scenario_mode else tip)
        # backend-specific fields: only the selected backend's, and none on air
        self._sync_backend_controls()
        # in scenario mode the YAML file owns the whole Signal group
        manual_signal = (not running) and (not scenario_mode)
        for w in (self.cb_link, self.cb_link_width, self.cb_std,
                  self.ed_media, self.btn_media):
            w.setEnabled(manual_signal)
        # what the chosen link does not read is not shown
        fm = self._link() == FM
        for row in (self.cb_std, self.cb_pattern, self._media_row):
            self._form_sig.setRowVisible(row, fm)
        self._form_sig.setRowVisible(self.cb_link_width, not fm)
        for row in (self.cb_band, self.cb_channel, self.sp_freq):
            self._form_freq.setRowVisible(row, fm)
        for row in (self.cb_link_band, self.cb_link_channel):
            self._form_freq.setRowVisible(row, not fm)
        self.gb_file.setEnabled(manual_signal)      # the scenario's file: block rules
        self.gb_sig.setToolTip(
            t("The scenario file sets the standard, pattern, sample rate and "
              "deviation. Choose «Manual carrier (static)» to set them by hand.")
            if scenario_mode else "")
        self._sync_pattern()

    def closeEvent(self, ev: QtGui.QCloseEvent):
        # Once, on the way in: a close that has to wait for the device comes back
        # through here up to _CLOSE_MAX_ATTEMPTS times, and by then _on_stop() has
        # already run.
        if self._close_attempts == 0:
            self._save_state()
        if self.thread is None:
            self._remove_warning_hook()
            ev.accept()
            return

        self._on_stop()
        self.thread.quit()
        # the worker still has to leave sink.stop()/sink.close() — closing before that
        # leaves the device claimed and can take the process down inside libiio
        first = (self._close_attempts == 0)
        if self.thread.wait(2000 if first else 100):
            self.thread = None
            self.worker = None
            self._remove_warning_hook()
            ev.accept()
            return

        self._close_attempts += 1
        if self._close_attempts <= self._CLOSE_MAX_ATTEMPTS:
            self.status.showMessage(
                t("Stopping the transmission — the window will close once the "
                  "device is released…"))
            ev.ignore()
            QtCore.QTimer.singleShot(200, self.close)
            return

        self._log(t("[WARN] The device was not released in time — closing anyway."))
        self.thread = None
        self.worker = None
        self._remove_warning_hook()
        ev.accept()


def main():
    # The name of the .desktop file that scripts/install_shortcut.sh creates: on
    # Wayland it is the window's app id, and the dock finds the icon by it.
    QtGui.QGuiApplication.setDesktopFileName("fpv-fm-emulator")
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(QtGui.QIcon(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.svg")))
    win = MainWindow()
    win.resize(win.opening_size(win.screen().availableSize()))
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
