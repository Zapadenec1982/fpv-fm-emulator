"""The window comes back the way it was left.

Settings are written to a temporary .ini here, never to the real QSettings store —
a test that persisted "tezuka" or a scenario mode into the operator's own settings
would silently change what their next launch does.
"""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# must be set before QApplication exists — there is no display on CI or in a shell
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from fpv_emulator.i18n import get_language, set_language, t
from gui.app import MainWindow, _as_bool, _SettingsColumn


@pytest.fixture(scope="module")
def qt_app():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(autouse=True)
def keep_the_process_language():
    """Constructing a MainWindow sets the language for the whole process, from its
    settings or from the environment. Left alone it leaks into every test module
    that asserts on an English string — and only when the machine's locale is not
    English, which is the machine this is developed on."""
    saved = get_language()
    yield
    set_language(saved)


@pytest.fixture
def settings(tmp_path):
    return QtCore.QSettings(str(tmp_path / "gui.ini"), QtCore.QSettings.IniFormat)


def _window(settings):
    """A window on throwaway settings. Not shown — offscreen and never mapped."""
    return MainWindow(settings=settings)


# --------------------------- the round trip --------------------------------
def test_a_first_launch_has_nothing_to_restore(qt_app, settings):
    w = _window(settings)
    assert w._restore_state() is None
    assert w.cb_pattern.currentText() == "color_bars", "the shipped default moved"


def test_every_captured_field_survives_a_restart(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("soapy")
    w.ed_uri.setText("ip:192.168.3.7")
    w.ed_device.setText("driver=lime")
    w.cb_std.setCurrentText("NTSC60")
    w.cb_pattern.setCurrentText("smpte75")
    w.sp_fs.setValue(30.72)
    w.sp_freq.setValue(1200.0)
    w.sl_gain.setValue(-30)
    w.cb_fw.setCurrentIndex(w.cb_fw.findData("tezuka"))
    w.sp_pluto_buf.setValue(63)
    w._save_state()

    again = _window(settings)
    assert again.cb_backend.currentText() == "soapy"
    assert again.ed_uri.text() == "ip:192.168.3.7"
    assert again.ed_device.text() == "driver=lime"
    assert again.cb_std.currentText() == "NTSC60"
    assert again.cb_pattern.currentText() == "smpte75"
    assert again.sp_fs.value() == pytest.approx(30.72)
    assert again.sp_freq.value() == pytest.approx(1200.0)
    assert again.sl_gain.value() == -30
    assert again.cb_fw.currentData() == "tezuka"
    assert again.sp_pluto_buf.value() == 63


def test_the_log_is_not_persisted(qt_app, settings):
    """It would grow without bound, and yesterday's log in a fresh window reads
    as if it belonged to this session."""
    w = _window(settings)
    w._log("something that happened last time")
    w._save_state()
    settings.beginGroup("state")
    assert "log" not in set(settings.childKeys())
    settings.endGroup()
    assert "last time" not in _window(settings).log.toPlainText()


def test_as_bool_reads_what_qsettings_writes():
    assert _as_bool("false") is False and _as_bool("true") is True
    assert _as_bool(False) is False and _as_bool("0") is False


# --------------------------- selections by key ------------------------------
def test_the_band_is_restored_by_key_not_by_position(qt_app, settings):
    """An index would name a different band as soon as bands.yaml gains an entry,
    and this snapshot now outlives the session that made it."""
    w = _window(settings)
    assert w.cb_band.count() > 2
    w.cb_band.setCurrentIndex(2)
    key = w.cb_band.currentData()
    w._save_state()

    settings.beginGroup("state")
    assert settings.value("band") == key, "the position was stored, not the key"
    settings.endGroup()
    assert _window(settings).cb_band.currentData() == key


def test_the_all_bands_row_is_restored_too(qt_app, settings):
    """Its userData is None, which must not be mistaken for 'nothing was saved'."""
    w = _window(settings)
    w.cb_band.setCurrentIndex(0)
    w._save_state()
    again = _window(settings)
    assert again.cb_band.currentIndex() == 0
    assert again.cb_band.currentData() is None


def test_the_channel_is_restored(qt_app, settings):
    w = _window(settings)
    i = w.cb_channel.findData("R:R4")
    assert i >= 0, "the qualified channel key moved"
    w.cb_channel.setCurrentIndex(i)
    w._save_state()
    assert _window(settings).cb_channel.currentData() == "R:R4"


def test_the_scenario_mode_is_restored_by_name(qt_app, settings):
    w = _window(settings)
    assert w.cb_mode.count() > 1
    w.cb_mode.setCurrentIndex(1)
    name = w.cb_mode.currentData()
    w._save_state()
    again = _window(settings)
    assert again.cb_mode.currentData() == name
    assert not again.cb_std.isEnabled(), "scenario mode must still own the Signal group"


# --------------------------- stale and broken state -------------------------
def test_a_value_that_no_longer_exists_is_ignored(qt_app, settings):
    """A pattern removed between versions must leave the default standing, not
    blank the combo or raise on startup."""
    settings.beginGroup("state")
    settings.setValue("pattern", "a_pattern_that_was_deleted")
    settings.setValue("standard", "PAL")          # retired in favour of PAL50
    settings.endGroup()
    w = _window(settings)
    assert w.cb_pattern.currentText() in [w.cb_pattern.itemText(i)
                                          for i in range(w.cb_pattern.count())]
    assert w.cb_std.currentText() in [w.cb_std.itemText(i)
                                      for i in range(w.cb_std.count())]


def test_an_unparsable_number_does_not_stop_the_window_opening(qt_app, settings):
    settings.beginGroup("state")
    settings.setValue("fs", "not a number")
    settings.setValue("gain", "")
    settings.endGroup()
    w = _window(settings)                  # must not raise
    assert w.sp_fs.value() == pytest.approx(20.0)


def test_an_out_of_range_number_is_clamped_not_applied(qt_app, settings):
    """sp_fs stops at 61.44 MSPS; a stored 999 must not become the transmitted rate."""
    settings.beginGroup("state")
    settings.setValue("fs", "999")
    settings.endGroup()
    assert _window(settings).sp_fs.value() <= 61.44


def test_saving_writes_nothing_outside_its_own_group(qt_app, settings):
    """The language lives at the top level because run_gui.py reads it before this
    module can be imported — the state group must not disturb it."""
    settings.setValue("language", "uk")
    _window(settings)._save_state()
    assert settings.value("language") == "uk"


def test_a_restored_dry_run_still_warns_that_nothing_goes_on_air(qt_app, settings):
    """The backend is remembered now, so a dry run follows the operator to the next
    session. Restoring an empty log over the hints that were just appended left them
    pressing Start on backend=null with a log that reads like a transmission."""
    w = _window(settings)
    w.cb_backend.setCurrentText("null")
    w._save_state()

    again = _window(settings)
    assert again.cb_backend.currentText() == "null"
    assert "null" in again.log.toPlainText(), "the dry-run warning was thrown away"


def test_a_language_rebuild_still_replaces_the_log_rather_than_doubling_it(qt_app, settings):
    """The other side of the same line: there the snapshot does carry the log, and
    the hints are already in it."""
    w = _window(settings)
    w.cb_backend.setCurrentText("null")
    before = w.log.toPlainText().count("null")
    w._build_ui(w._capture_state())          # what switching language does
    assert w.log.toPlainText().count("null") == before


# --------------------------- the verbose switch -----------------------------
def _warn_through_the_hook(w, text, category):
    """Raise a warning the way the sink does and let the queued signal arrive."""
    import warnings
    warnings.warn(text, category)
    QtWidgets.QApplication.processEvents()
    return w.log.toPlainText().count(text)


@pytest.mark.parametrize("checked", [True, False])
def test_the_verbose_switch_survives_a_restart(qt_app, settings, checked):
    w = _window(settings)
    w.chk_verbose.setChecked(checked)
    w._save_state()
    assert _window(settings).chk_verbose.isChecked() is checked


def test_a_device_detail_is_shown_once_per_session_by_default(qt_app, settings):
    """A board that always needs the same accommodation says so on every Start,
    and by the third one it is noise the operator reads past."""
    from fpv_emulator.backends import DeviceDetail
    w = _window(settings)
    text = "the FIR filter was switched off"
    assert _warn_through_the_hook(w, text, DeviceDetail) == 1
    assert _warn_through_the_hook(w, text, DeviceDetail) == 1


def test_verbose_repeats_the_detail_on_every_run(qt_app, settings):
    from fpv_emulator.backends import DeviceDetail
    w = _window(settings)
    w.chk_verbose.setChecked(True)
    text = "the FIR filter was switched off, again"
    assert _warn_through_the_hook(w, text, DeviceDetail) == 1
    assert _warn_through_the_hook(w, text, DeviceDetail) == 2


def test_an_ordinary_warning_is_never_filed_away(qt_app, settings):
    """Aliasing, a dead transmitter, a rate that does not fit — those repeat
    whatever the switch says, because they mean the signal is wrong."""
    w = _window(settings)
    assert not w.chk_verbose.isChecked()
    text = "Aliasing risk: the pattern folds past Nyquist"
    assert _warn_through_the_hook(w, text, UserWarning) == 1
    assert _warn_through_the_hook(w, text, UserWarning) == 2


# ------------------------------- hackrf ------------------------------------
@pytest.mark.parametrize("amp", [True, False])
def test_the_hackrf_serial_and_amplifier_survive_a_restart(qt_app, settings, amp):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w.ed_serial.setText("b65c67dc327cba5f")
    w.chk_amp.setChecked(amp)
    w._save_state()

    again = _window(settings)
    assert again.cb_backend.currentText() == "hackrf"
    assert again.ed_serial.text() == "b65c67dc327cba5f"
    assert again.chk_amp.isChecked() is amp


def test_choosing_hackrf_unlocks_its_fields_and_its_range(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("pluto")
    assert not w.ed_serial.isEnabled() and not w.chk_amp.isEnabled()

    w.cb_backend.setCurrentText("hackrf")
    assert w.ed_serial.isEnabled() and w.chk_amp.isEnabled()
    assert w.cb_hw.currentText() == "hackrf"
    assert w.btn_probe.text() == t("Probe HackRF")
    assert not w.cb_fw.isEnabled(), "the firmware profile is Pluto-only"

    # leaving hackrf must not keep a HackRF range for a Pluto
    w.cb_backend.setCurrentText("pluto")
    assert w.cb_hw.currentText() == "hacked"
    assert w.btn_probe.text() == t("Probe Pluto")


def test_the_sink_gets_the_serial_and_the_amplifier(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w.ed_serial.setText("  abc  ")
    w.chk_amp.setChecked(True)
    sink = w._make_sink(20e6)
    assert type(sink).__name__ == "HackRFSink"
    assert sink.cfg.serial == "abc" and sink.cfg.amp is True

def _hw_item_enabled(w, text):
    i = w.cb_hw.findText(text)
    return w.cb_hw.model().item(i).isEnabled()


def test_a_hackrf_gets_none_of_the_pluto_settings(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    assert not w.ed_uri.isEnabled(), "URI is Pluto-only"
    assert not w.cb_fw.isEnabled(), "firmware profile is Pluto-only"
    assert not w.cb_hw.isEnabled() and w.cb_hw.currentText() == "hackrf"
    for box in (w.ed_uri, w.cb_fw, w.sp_pluto_buf, w.cb_hw, w.ed_device, w.ed_file):
        assert box.isHidden(), "a field the backend does not read is only in the way"
    assert not w.ed_serial.isHidden() and not w.chk_amp.isHidden()
    assert not _hw_item_enabled(w, "hacked") and not _hw_item_enabled(w, "stock")
    assert w.sl_gain.minimum() == -47
    assert not w.ed_device.isEnabled() and not w.btn_devices.isEnabled()


def test_a_pluto_gets_none_of_the_hackrf_settings(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w.cb_backend.setCurrentText("pluto")
    assert w.ed_uri.isEnabled() and w.cb_fw.isEnabled()
    assert not w.ed_serial.isEnabled() and not w.chk_amp.isEnabled()
    assert w.cb_hw.isEnabled() and w.cb_hw.currentText() in ("hacked", "stock")
    assert not _hw_item_enabled(w, "hackrf")
    assert w.sl_gain.minimum() == -89


def test_the_amplifier_extends_the_hackrf_power_scale(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w.chk_amp.setChecked(True)
    assert w.sl_gain.minimum() == -61
    w.sl_gain.setValue(-55)
    w.chk_amp.setChecked(False)
    assert w.sl_gain.minimum() == -47 and w.sl_gain.value() == -47


def test_a_hackrf_is_offered_only_the_links_it_can_send(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("pluto")
    w._set_board_fs_max(61.44e6)
    w.cb_link.setCurrentIndex(w.cb_link.findData("dji15"))
    w.cb_link_width.setCurrentIndex(w.cb_link_width.findData(36.0))
    assert w._current_signal()["sample_rate"] == 54e6
    w.cb_backend.setCurrentText("hackrf")
    assert [w.cb_link_width.itemData(i) for i in range(w.cb_link_width.count())] == [9.5, 18.0]
    assert w._current_signal()["sample_rate"] == 20e6


def test_a_restored_hackrf_comes_back_with_its_own_limits(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w._save_state()
    again = _window(settings)
    assert again.cb_hw.currentText() == "hackrf" and not again.ed_uri.isEnabled()
    assert again._current_signal()["sample_rate"] == 20e6


def test_nothing_backend_specific_can_be_changed_on_air(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    w.thread = object()                      # what _on_start sets; no real run
    try:
        w._set_running(True)
        assert not w.ed_serial.isEnabled() and not w.chk_amp.isEnabled()
    finally:
        w.thread = None
        w._set_running(False)
    assert w.ed_serial.isEnabled()



def test_a_hackrf_carrier_reaches_7250_and_a_pluto_stops_at_6000(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("hackrf")
    assert w.sp_freq.maximum() == pytest.approx(7250.0)
    w.sp_freq.setValue(6500.0)
    w._save_state()
    again = _window(settings)
    assert again.sp_freq.value() == pytest.approx(6500.0), "restored HackRF carrier was clamped"
    again.cb_backend.setCurrentText("pluto")
    assert again.sp_freq.maximum() == pytest.approx(6000.0)
    assert again.sp_freq.value() == pytest.approx(6000.0)


# --------------------------- transmitter effects ----------------------------
def test_the_manual_signal_has_no_transmitter_effects(qt_app, settings):
    """A drone sends video only: the sound, like the other effects, is for the command line."""
    from fpv_emulator.vtx import VtxEffects
    w = _window(settings)
    assert VtxEffects.from_dict(w._current_signal()) == VtxEffects()
    assert not hasattr(w, "cb_sound")


def test_the_sound_of_a_scenario_is_inside_the_filter_the_board_gets(qt_app, settings):
    w = _window(settings)
    w.cb_pattern.setCurrentText("black")
    scenario = w._build_scenario()
    assert w._rf_bw_for(scenario, 40e6) < 12e6
    scenario["signal"]["sound_mhz"] = 6.5
    assert w._rf_bw_for(scenario, 40e6) == pytest.approx(7e6 + 2 * 6.525e6)


# ------------------------------- file output --------------------------------
def test_the_file_options_survive_a_restart(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("file")
    assert w._current_file() == {"seconds": 0.0, "cnr_db": None, "cfo_hz": 0.0,
                                 "drift_hz_s": 0.0}, "the file must start out clean"
    w.chk_noise.setChecked(True)
    w.sp_cnr.setValue(-3.0)
    w.sp_cfo.setValue(-50.0)
    w.sp_drift.setValue(1.5)
    w.sp_seconds.setValue(2.0)
    w._save_state()
    assert _window(settings)._current_file() == {
        "seconds": 2.0, "cnr_db": -3.0, "cfo_hz": -50e3, "drift_hz_s": 1500.0}


def test_the_file_options_belong_to_the_file_backend(qt_app, settings):
    """On a board they can do nothing, so they must neither show nor be passed on."""
    w = _window(settings)
    w.cb_backend.setCurrentText("file")
    w.chk_noise.setChecked(True)
    assert not w.gb_file.isHidden()
    assert "CNR 20 dB" in w.lbl_read.text()
    assert w._build_scenario()["file"]["cnr_db"] == 20.0
    w.cb_backend.setCurrentText("pluto")
    assert w.gb_file.isHidden()
    assert "CNR" not in w.lbl_read.text()
    assert "file" not in w._build_scenario()


def test_the_sink_gets_the_options(qt_app, settings, tmp_path):
    w = _window(settings)
    w.cb_backend.setCurrentText("file")
    w.ed_file.setText(str(tmp_path / "a.iq"))
    w.chk_noise.setChecked(True)
    w.sp_cnr.setValue(7.0)
    assert w._make_sink(20e6, w._build_scenario()).options.cnr_db == 7.0


def test_start_is_on_screen_however_low_the_window(qt_app, settings):
    """The settings scroll; what is used during a run must not scroll away."""
    w = _window(settings)
    w.cb_backend.setCurrentText("file")
    assert w.minimumSizeHint().height() < 700
    column = w.findChild(_SettingsColumn)
    assert column.isAncestorOf(w.sp_cnr) and column.isAncestorOf(w.cb_backend)
    for control in (w.btn_start, w.btn_stop, w.cb_mode, w.sl_gain):
        assert not column.isAncestorOf(control)


def test_the_window_opens_tall_enough_if_the_screen_is(qt_app, settings):
    w = _window(settings)
    full = w.opening_size(QtCore.QSize(3840, 2160)).height()
    assert full >= w.sizeHint().height() > 700
    assert w.opening_size(QtCore.QSize(1366, 768)).height() <= 768


def test_building_the_window_raises_nothing_in_a_slot(qt_app, settings, monkeypatch):
    """Qt swallows an exception in a slot: it goes to stderr and the window still
    opens, so a widget that fires before the next one exists passes unnoticed."""
    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, exc, tb: caught.append(exc))
    _window(settings)
    assert caught == []


def test_an_interlaced_standard_is_described_by_its_real_buffer(qt_app, settings):
    w = _window(settings)
    w.cb_std.setCurrentText("PAL625")
    assert "3200000" in w.lbl_read.text() and "160.0 ms" in w.lbl_read.text()
    assert w._current_signal()["standard"] == "PAL625"
    w._save_state()
    assert _window(settings).cb_std.currentText() == "PAL625"


# ------------------------------ image or video -------------------------------
def test_a_picture_file_replaces_the_pattern_and_survives_a_restart(qt_app, settings,
                                                                    monkeypatch):
    import numpy as np

    import gui.app as app
    asked = []

    def first(path):
        asked.append(path)
        return np.ones((240, 320, 3))
    monkeypatch.setattr(app, "first_picture", first)
    w = _window(settings)
    assert w._current_signal()["media"] is None
    w.ed_media.setText("/clips/flight.mp4")
    w.ed_media.editingFinished.emit()
    w.ed_media.editingFinished.emit()               # the focus leaves the field once more
    assert asked == ["/clips/flight.mp4"], "ffmpeg is started once per file"
    assert w._current_signal()["media"] == "/clips/flight.mp4"
    assert "flight.mp4" in w.lbl_read.text()
    assert "1.60" not in w.lbl_read.text(), "the buffer of a video is not one frame"
    assert not w.cb_pattern.isEnabled()
    w._save_state()
    again = _window(settings)
    assert again.ed_media.text() == "/clips/flight.mp4" and len(asked) == 2
    assert not again.cb_pattern.isEnabled()
    again._set_running(True)
    assert not again.ed_media.isEnabled() and not again.btn_media.isEnabled()
    again._set_running(False)
    assert again.ed_media.isEnabled() and not again.cb_pattern.isEnabled()
    again.ed_media.clear()
    again.ed_media.editingFinished.emit()
    assert again._current_signal()["media"] is None
    assert again.cb_pattern.isEnabled()


def test_a_picture_file_that_is_gone_is_said_in_the_log(qt_app, settings):
    w = _window(settings)
    w.ed_media.setText("/nowhere/flight.mp4")
    w.ed_media.editingFinished.emit()
    log = w.log.toPlainText()
    assert "flight.mp4" in log or "ffmpeg" in log


def test_the_filter_is_as_wide_as_a_colour_picture_needs(qt_app, settings):
    w = _window(settings)
    w.cb_pattern.setCurrentText("black")
    narrow = w._rf_bw_for(w._build_scenario(), 40e6)
    w.ed_media.setText("flight.mp4")
    assert w._rf_bw_for(w._build_scenario(), 40e6) > narrow + 5e6


# ------------------- the worker never touches a widget ----------------------
class _FailingSink:
    """A sink that refuses to transmit, the way a missing libiio does."""

    def __getattr__(self, name):
        if name in ("close", "stop"):
            return lambda *a, **k: None
        def _fail(*a, **k):
            raise RuntimeError("the board is not there")
        return _fail


def test_a_transmit_error_is_logged_from_the_gui_thread(qt_app, settings):
    """An error raised on the worker thread used to reach the log through a lambda,
    which PySide6 runs in the emitting thread: appendPlainText() off the GUI thread,
    and a segfault in libQt6Gui under a real Linux display the moment Start failed."""
    w = _window(settings)
    w._make_sink = lambda fs, scenario: _FailingSink()
    seen = []
    real_log = w._log

    def spy(msg):
        seen.append((msg, QtCore.QThread.currentThread() is qt_app.thread()))
        real_log(msg)

    w._log = spy
    w._on_start()
    deadline = QtCore.QDeadlineTimer(10000)
    while w.thread is not None and not deadline.hasExpired():
        qt_app.processEvents(QtCore.QEventLoop.AllEvents, 50)
    assert w.thread is None, "the run did not finish"
    errors = [ok for msg, ok in seen if "the board is not there" in msg]
    assert errors, f"the error never reached the log: {seen}"
    assert all(errors), "the error was written to the log from the worker thread"


def test_a_digital_link_is_chosen_and_restored(qt_app, settings):
    w = _window(settings)
    assert w.cb_link.currentData() == "fm", "the shipped default moved"
    assert w.cb_link_width.isHidden() and w.cb_link_channel.isHidden()
    w.cb_link.setCurrentIndex(w.cb_link.findData("dji30"))
    w.cb_link_width.setCurrentIndex(w.cb_link_width.findData(18.0))
    w.cb_link_channel.setCurrentIndex(1)
    # what only the FM video reads is out of the way
    for box in (w.cb_std, w.cb_pattern, w.ed_media, w.btn_media,
                w.cb_band, w.cb_channel, w.sp_freq):
        assert box.isHidden()
    assert w.cb_link_band.currentData() == "5.8", "the link must open where it always was"
    assert w._build_scenario()["static"]["freq_mhz"] == 5789.5
    sig = w._build_scenario()["signal"]
    assert sig["link"] == "dji30" and sig["link_width_mhz"] == 18.0 and sig["media"] is None
    w._save_state()

    again = _window(settings)
    assert again.cb_link.currentData() == "dji30"
    assert again.cb_link_width.currentData() == 18.0
    assert again._carrier_mhz() == 5789.5
    again.cb_link.setCurrentIndex(again.cb_link.findData("fm"))
    assert again.cb_pattern.isEnabled() and again.cb_link_width.count() == 0
    assert "link_width_mhz" not in again._build_scenario()["signal"] or \
        again._build_scenario()["signal"]["link_width_mhz"] is None


def test_the_band_of_a_digital_link_is_chosen_and_restored(qt_app, settings):
    w = _window(settings)
    w._set_board_fs_max(61.44e6)
    assert w.cb_link_band.isHidden()
    w.cb_link.setCurrentIndex(w.cb_link.findData("dji30"))
    assert not w.cb_link_band.isHidden()
    w.cb_link_width.setCurrentIndex(w.cb_link_width.findData(46.0))
    w.cb_link_band.setCurrentIndex(w.cb_link_band.findData("5.1"))
    assert w.cb_link_width.findData(46.0) < 0 and w._carrier_mhz() == 5200.0
    w.cb_link_band.setCurrentIndex(w.cb_link_band.findData("2.4"))
    w.cb_link_width.setCurrentIndex(w.cb_link_width.findData(18.0))
    w.cb_link_channel.setCurrentIndex(2)
    w._save_state()

    again = _window(settings)
    assert again.cb_link_band.currentData() == "2.4"
    assert again.cb_link_width.currentData() == 18.0 and again._carrier_mhz() == 2460.5
    # the O3 keeps the band it shares, and leaves the one it does not have
    again.cb_link.setCurrentIndex(again.cb_link.findData("dji15"))
    assert again._carrier_mhz() == 2460.5
    again.cb_link.setCurrentIndex(again.cb_link.findData("dji30"))
    again.cb_link_band.setCurrentIndex(again.cb_link_band.findData("5.1"))
    again.cb_link.setCurrentIndex(again.cb_link.findData("dji15"))
    assert again.cb_link_band.currentData() == "5.8" and again._carrier_mhz() == 5768.5


def test_the_window_opens_with_the_picture_of_its_signal(qt_app, settings, monkeypatch):
    """main() drew the pattern over it: colour bars beside a digital link."""
    import gui.app as app
    made = []

    class Window(MainWindow):
        def __init__(self):
            super().__init__(settings=settings)
            made.append(self)

        def show(self):
            pass
    monkeypatch.setattr(app, "MainWindow", Window)
    monkeypatch.setattr(app.QtWidgets, "QApplication", lambda *_a: SimpleNamespace(
        exec=lambda: 0, setWindowIcon=lambda *_a: None, setStyle=lambda *_a: None,
        setDesktopFileName=lambda *_a: None, setApplicationName=lambda *_a: None))

    def opened():
        with pytest.raises(SystemExit):
            sys.exit(app.main())
        return made[-1], made[-1].preview._source.toImage()
    w, bars = opened()
    w.cb_link.setCurrentIndex(w.cb_link.findData("dji30"))
    noise = w.preview._source.toImage()
    assert noise != bars
    w._save_state()
    assert opened()[1] == noise


def test_a_scenario_locks_the_channel_it_would_ignore(qt_app, settings):
    """A scenario sends on the carrier of its file; the channel fields went nowhere."""
    w = _window(settings)
    fields = (w.sp_freq, w.cb_band, w.cb_channel, w.cb_link_band, w.cb_link_channel)
    assert all(f.isEnabled() for f in fields)
    w.cb_mode.setCurrentIndex(1)
    assert not any(f.isEnabled() for f in fields)
    assert "Manual carrier" in w.sp_freq.toolTip()
    w.cb_mode.setCurrentIndex(0)
    assert all(f.isEnabled() for f in fields)
    w.cb_channel.setCurrentIndex(w.cb_channel.findData("R:R4"))
    assert w._build_scenario()["static"]["freq_mhz"] == pytest.approx(5769.0)


@pytest.mark.parametrize("backend", ["pluto", "pluto 61.44", "hackrf", "soapy", "null"])
def test_every_manual_choice_is_a_signal_that_exists(qt_app, settings, backend):
    """Whatever is picked, a detector has to be able to take it for what it is."""
    from fpv_emulator.digital import check_link
    from fpv_emulator.video import get_standard
    w = _window(settings)
    w.cb_backend.setCurrentText(backend.split()[0])
    if " " in backend:
        w._set_board_fs_max(61.44e6)
    for i in range(w.cb_std.count()):
        w.cb_std.setCurrentIndex(i)
        sig = w._current_signal()
        fs = sig["sample_rate"]
        assert sig["deviation_pp_hz"] == 7e6 and 20e6 <= fs <= w._fs_ceiling_hz()
        assert "ALIASING" not in w.lbl_read.text() and "cut off" not in w.lbl_read.text()
        std = get_standard(sig["standard"])
        assert std.loop_samples(fs) * 4 <= 16 * 2 ** 20, "over the default Pluto buffer"
    for link in ("dji15", "dji30"):
        w.cb_link.setCurrentIndex(w.cb_link.findData(link))
        bands = [w.cb_link_band.itemData(b) for b in range(w.cb_link_band.count())]
        assert bands == (["5.8", "2.4"] if link == "dji15" else ["5.8", "2.4", "5.1"])
        for b, band in enumerate(bands):
            w.cb_link_band.setCurrentIndex(b)
            low, high = {"2.4": (2400e6, 2483.5e6), "5.1": (5170e6, 5250e6),
                         "5.8": (5725e6, 5850e6)}[band]
            assert w.cb_link_width.count() >= 2
            for i in range(w.cb_link_width.count()):
                w.cb_link_width.setCurrentIndex(i)
                sig = w._current_signal()
                _, width = check_link(link, sig["link_width_mhz"], sig["sample_rate"])
                assert sig["sample_rate"] <= w._fs_ceiling_hz()
                assert w.cb_link_channel.count() == (
                    3 if width < 20e6 and band != "5.1" else 1)
                assert band != "5.1" or width <= 40e6, "no 60 MHz mode is certified there"
                for k in range(w.cb_link_channel.count()):
                    w.cb_link_channel.setCurrentIndex(k)
                    at = w._build_scenario()["static"]["freq_mhz"] * 1e6
                    assert low <= at - width / 2 and at + width / 2 <= high


def _finish_on_a_board(w, top_hz):
    """What is left of a run, started or refused, on a board that publishes this rate."""
    w.worker = SimpleNamespace(sink=SimpleNamespace(fs_range=(520833.0, top_hz)))
    w._on_finished()


def test_a_board_is_offered_only_the_widths_it_takes(qt_app, settings):
    """36.4 MHz asked a 30.72 MSPS board for 54: the first Start was always refused, and
    the message sent the operator to a field that is no longer there."""
    def widths(w):
        return [w.cb_link_width.itemData(i) for i in range(w.cb_link_width.count())]

    w = _window(settings)
    w.cb_backend.setCurrentText("pluto")
    w.cb_link.setCurrentIndex(w.cb_link.findData("dji30"))
    w.cb_link_band.setCurrentIndex(w.cb_link_band.findData("2.4"))
    # a board not met yet is asked for nothing it could refuse
    assert widths(w) == [10.9, 18.0]
    for i in range(2):
        w.cb_link_width.setCurrentIndex(i)
        assert w._sample_rate_hz() <= 30.72e6

    _finish_on_a_board(w, 61.44e6)
    assert widths(w) == [10.9, 18.0, 36.4, 46.0] and w.cb_link_width.currentData() == 18.0
    assert "61.44 MSPS" in w.log.toPlainText() and "46 MHz" in w.log.toPlainText()
    w.cb_link_width.setCurrentIndex(2)
    w._save_state()
    again = _window(settings)
    assert again.cb_link_width.currentData() == 36.4, "remembered"

    # another board at the same address: refused once, then the nearest width that fits
    _finish_on_a_board(again, 30.72e6)
    assert widths(again) == [10.9, 18.0] and again.cb_link_width.currentData() == 18.0
    assert "36.4 MHz" in again.log.toPlainText()
    _finish_on_a_board(again, 61.44e6)
    again.ed_uri.textEdited.emit("ip:192.168.2.2")
    assert widths(again) == [10.9, 18.0], "nothing is known about a board at a new address"


def test_settings_that_are_gone_are_left_in_the_old_file(qt_app, settings):
    """A 0.13 window could have saved a deviation no receiver takes for video."""
    from fpv_emulator.vtx import VtxEffects
    settings.beginGroup("state")
    for key, value in (("dev", "0.1"), ("ac_tau", "1"), ("inverted", "true"),
                       ("preemphasis", "true"), ("sound", "6.0,6.5"), ("fs", "17"),
                       ("freq", "5733")):
        settings.setValue(key, value)
    settings.endGroup()
    w = _window(settings)
    sig = w._current_signal()
    assert sig["deviation_pp_hz"] == 7e6 and sig["sample_rate"] == 20e6
    assert VtxEffects.from_dict(w._build_scenario()["signal"]) == VtxEffects()
    assert w._build_scenario()["static"]["freq_mhz"] == pytest.approx(5733.0)


def test_only_a_file_has_a_sample_rate_to_choose(qt_app, settings):
    w = _window(settings)
    w.cb_backend.setCurrentText("file")
    w.sp_fs.setValue(30.72)
    assert w._current_signal()["sample_rate"] == pytest.approx(30.72e6)
    w.cb_backend.setCurrentText("pluto")
    assert w.gb_file.isHidden() and w._current_signal()["sample_rate"] == 20e6


def test_the_wheel_scrolls_the_settings_and_changes_none(qt_app, settings):
    """Scrolling past the deviation once took it to 0.1 MHz: a carrier with no video."""
    QTest = pytest.importorskip("PySide6.QtTest").QTest
    if not hasattr(QTest, "wheelEvent"):
        pytest.skip("this PySide6 cannot turn the wheel the way a mouse does")
    w = _window(settings)
    w.resize(900, 420)          # lower than the column, so there is something to scroll
    w.show()
    try:
        qt_app.processEvents()
        column = w.findChild(_SettingsColumn)
        bar = column.verticalScrollBar()
        assert bar.maximum() > 0
        before = w._capture_state()
        boxes = [b for kind in (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)
                 for b in column.widget().findChildren(kind)
                 if b.isEnabled() and b.isVisible()]
        assert w.sp_freq in boxes and w.cb_channel in boxes
        for box in boxes:
            for step in (-120, 120):
                column.ensureWidgetVisible(box)
                qt_app.processEvents()
                was = bar.value()
                at = box.mapTo(w, box.rect().center())
                assert w.childAt(at) in (box, *box.findChildren(QtWidgets.QWidget))
                # through the window system: Qt passes only such an event on to the parent
                QTest.wheelEvent(w.windowHandle(), QtCore.QPointF(at), QtCore.QPoint(0, step))
                qt_app.processEvents()
                end = bar.maximum() if step < 0 else bar.minimum()
                assert bar.value() != was or was == end, "the column did not scroll"
        assert w._capture_state() == before
    finally:
        w.hide()
