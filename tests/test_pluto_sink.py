"""What PlutoSink does when it opens a board, against a fake one.

tests/test_firmware.py covers identify() and mismatch_warning() as pure functions,
and tests/test_backends.py covers apply_sample_rate — but nothing connected any of
them to the sink, so four separate mutations of _ensure_open passed the whole
suite: dropping the identification, warning on every arming retry instead of once,
never reporting that the FIR was disabled, and ignoring cfg.firmware altogether.

The warnings matter as much as the values: warnings.warn is the only route these
messages have to the GUI log (through the showwarning hook installed in
gui/app.py), and under pythonw there is no stderr to fall back on.
"""
import gc
import os
import sys
import types
import warnings
import weakref

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import backends
from fpv_emulator.backends import PlutoSink, TxConfig
from fpv_emulator.firmware import ADI, AUTO, TEZUKA
from fpv_emulator.iio_layout import STOCK_PHY, STOCK_RX, STOCK_TX

RATES = "[2083333 1 61440000]"


# --------------------------- a board made of dictionaries -------------------
class FakeAttr:
    def __init__(self, value):
        self.value = str(value)


class FakeChan:
    def __init__(self, cid, output, scan_element=False, attrs=None):
        self.id = cid
        self.output = output
        self.scan_element = scan_element
        self.attrs = attrs or {}


class FakeDev:
    def __init__(self, name, channels):
        self.name = self.id = name
        self.channels = list(channels)


class FakeCtx:
    def __init__(self, attrs, devices):
        self.attrs = attrs
        self.devices = list(devices)

    def find_device(self, name):
        for dev in self.devices:
            if dev.name == name:
                return dev
        raise KeyError(name)


class Board:
    """One fake Pluto. ``takes_fir`` is the thing the two real boards differ on."""

    current = None            # the board the fake `adi`/`iio` modules hand out

    def __init__(self, fw_version="v0.35", takes_fir=True, rates=RATES):
        self.takes_fir = takes_fir
        self.pyadi_attempts = 0
        self.opens = 0
        self.contexts_open_at_pyadi = None   # inspection contexts alive when pyadi opened
        self.settings = {}
        phy = FakeDev(STOCK_PHY, [
            FakeChan("voltage0", output=False, attrs={"sampling_frequency": FakeAttr(3000000)}),
            FakeChan("voltage0", output=True, attrs={
                "sampling_frequency_available": FakeAttr(rates),
                # 40 MHz, not the 56 MHz often quoted for these chips: that is the RX path.
        "rf_bandwidth_available": FakeAttr("[200000 1 40000000]"),
                "hardwaregain_available": FakeAttr("[-89.750000 0.250000 0.000000]"),
            }),
            FakeChan("out", output=False, attrs={"voltage_filter_fir_en": FakeAttr(1)}),
        ])
        dma = lambda name, out: FakeDev(name, [FakeChan("voltage0", out, scan_element=True)])
        self.ctx = FakeCtx({"fw_version": fw_version, "hw_model": "PlutoSDR"},
                           [phy, dma(STOCK_RX, False), dma(STOCK_TX, True)])

    # what the phy currently holds, read back the way the code writes it
    def rate(self):
        for ch in self.ctx.find_device(STOCK_PHY).channels:
            if ch.id == "voltage0" and not ch.output:
                return float(ch.attrs["sampling_frequency"].value)

    def fir_enabled(self):
        for ch in self.ctx.find_device(STOCK_PHY).channels:
            if ch.id == "out":
                return ch.attrs["voltage_filter_fir_en"].value == "1"


class OpenCtx:
    """What iio.Context(uri) hands out: the board's context, opened.

    libiio frees a board when the last reference to its context goes — which is
    what lets a USB board be opened again — so openness is tracked the same way
    here: by reference, not by an explicit close.
    """
    alive = weakref.WeakSet()

    def __init__(self, board):
        self.attrs = board.ctx.attrs
        self.devices = board.ctx.devices
        OpenCtx.alive.add(self)


class FakePluto:
    def __init__(self, uri=None):
        self.board = Board.current
        self.board.opens += 1
        self.board.contexts_open_at_pyadi = len(OpenCtx.alive)
        self.ctx = self.board.ctx
        self.uri = uri

    @property
    def sample_rate(self):
        return self.board.rate()

    @sample_rate.setter
    def sample_rate(self, value):
        self.board.pyadi_attempts += 1
        if not self.board.takes_fir:
            raise OSError(22, "Invalid argument")
        for ch in self.ctx.find_device(STOCK_PHY).channels:
            if ch.id == "voltage0" and not ch.output:
                ch.attrs["sampling_frequency"].value = str(int(value))

    def __setattr__(self, name, value):
        if name in ("tx_lo", "tx_rf_bandwidth", "tx_hardwaregain_chan0", "tx_cyclic_buffer"):
            self.board.settings[name] = value
            return
        super().__setattr__(name, value)


@pytest.fixture
def board(monkeypatch):
    """Install fake `adi` and `iio`. Both are imported inside _ensure_open, so
    patching sys.modules is enough — no hardware and no libiio anywhere near this."""
    b = Board()
    Board.current = b
    monkeypatch.setitem(sys.modules, "adi", types.SimpleNamespace(Pluto=FakePluto))
    monkeypatch.setitem(sys.modules, "iio", types.SimpleNamespace(
        Context=lambda uri: OpenCtx(Board.current), scan_contexts=lambda: {}))
    monkeypatch.setattr(backends.time, "sleep", lambda *_a, **_k: None)
    yield b
    Board.current = None


def _sink(fs=20e6, firmware=AUTO):
    return PlutoSink(TxConfig(fs=fs, freq_hz=1200e6, gain_db=-30.0, firmware=firmware))


def _open(sink):
    """Open, collecting whatever was warned. Returns (messages, sink)."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sink._ensure_open()
    return [str(w.message) for w in caught]


# --------------------------- identification ---------------------------------
def test_the_board_is_identified_when_it_is_opened(board):
    sink = _sink()
    _open(sink)
    assert "v0.35" in sink.info()["firmware"]
    assert sink.info()["firmware_profile"] == AUTO


def test_identification_borrows_the_context_and_does_not_open_a_second_device(board):
    """Two live contexts on one device is the EBUSY that costs a USB re-plug."""
    _open(_sink())
    assert board.opens == 1


def test_the_inspection_context_is_closed_before_pyadi_opens_its_own(board):
    """Over USB a board takes ONE context at a time. The one opened to identify
    the board was still alive when pyadi opened its own, which then failed with
    a bare "No device found" — nothing could transmit over usb:. A network link
    takes two, so it went unseen."""
    _open(_sink())
    assert board.contexts_open_at_pyadi == 0


# --------------------------- a board that does not open ---------------------
def _refuse(uri):
    raise OSError(0, "No error")       # what Windows libiio says for every failure


def test_a_board_that_does_not_answer_is_described_not_handed_to_pyadi(board, monkeypatch):
    """pyadi would repeat the very same open, wait out the same timeout, and
    report "No device found"."""
    monkeypatch.setitem(sys.modules, "iio",
                        types.SimpleNamespace(Context=_refuse, scan_contexts=lambda: {}))
    with pytest.raises(RuntimeError) as exc:
        _open(_sink())
    assert board.opens == 0
    assert "192.168.2.1" in str(exc.value) and "Errno 0" not in str(exc.value)


def test_a_refusal_from_pyadi_is_described_too(board, monkeypatch):
    """The board answered the inspection and then would not open for pyadi —
    e.g. something else took it in between."""
    class Refuses(FakePluto):
        def __init__(self, uri=None):
            raise Exception("No device found")
    monkeypatch.setitem(sys.modules, "adi", types.SimpleNamespace(Pluto=Refuses))
    with pytest.raises(RuntimeError) as exc:
        _open(_sink())
    assert "192.168.2.1" in str(exc.value) and "No device found" not in str(exc.value)


# --------------------------- the mismatch notice ----------------------------
def test_a_profile_contradicting_the_board_warns(board):
    notes = _open(_sink(firmware=TEZUKA))
    assert any("Tezuka" in n and "Analog Devices" in n for n in notes)


def test_auto_never_warns_about_a_mismatch(board):
    assert not [n for n in _open(_sink()) if "profile is set to" in n]


def test_the_mismatch_is_announced_once_not_once_per_arming_retry(board):
    """_arm() retries up to three times and _reopen() comes back through
    _ensure_open each time; a notice per retry pushes the rest of the log away."""
    sink = _sink(firmware=TEZUKA)
    first = _open(sink)
    sink._sdr = None                       # what _reopen() leaves behind
    second = _open(sink)
    assert len([n for n in first if "profile is set to" in n]) == 1
    assert not [n for n in second if "profile is set to" in n]


# --------------------------- the profile reaches the board ------------------
def test_a_board_that_takes_the_filter_is_left_on_the_path_that_works(board):
    """The Pluto+ path. It works today; nothing here may move it."""
    notes = _open(_sink())
    assert board.pyadi_attempts == 1 and board.rate() == 20e6
    assert board.fir_enabled() and not notes


def test_the_profile_is_passed_through_not_defaulted_to_auto(board):
    board.takes_fir = True                 # would succeed if auto were used
    _open(_sink(firmware=TEZUKA))
    assert board.pyadi_attempts == 0, "cfg.firmware was ignored"
    assert not board.fir_enabled() and board.rate() == 20e6


def test_dropping_the_filter_is_reported_to_the_operator(board):
    """Under pythonw this warning is the only way the operator ever learns of it."""
    board.takes_fir = False
    notes = _open(_sink())
    assert board.rate() == 20e6 and not board.fir_enabled()
    assert any("20.00" in n and "refused" in n for n in notes)


def test_a_forced_adi_profile_fails_instead_of_falling_back(board):
    board.takes_fir = False
    with pytest.raises(RuntimeError) as exc:
        _open(_sink(firmware=ADI))
    assert "Analog Devices" in str(exc.value) and RATES in str(exc.value)
    assert board.fir_enabled(), "it fell back despite the profile"


# --------------------------- the rest of the open ---------------------------
def test_the_carrier_and_power_are_applied_after_the_rate(board):
    _open(_sink())
    assert board.settings["tx_lo"] == 1200000000
    assert board.settings["tx_hardwaregain_chan0"] == -30.0
    assert board.settings["tx_cyclic_buffer"] is True


def test_a_rate_outside_the_published_range_is_refused_before_anything_is_written(board):
    """It must not half-configure the board: the buffer is generated for the rate
    that was asked for, and a substituted one radiates a picture the detector
    cannot see."""
    with pytest.raises(RuntimeError) as exc:
        _open(_sink(fs=80e6))
    assert "61.44" in str(exc.value)
    assert board.pyadi_attempts == 0 and "tx_lo" not in board.settings


def test_the_fir_notice_is_not_repeated_on_every_reopen(board):
    """Same reasoning as the mismatch notice, and the GUI cannot rely on warning
    de-duplication — it turns that off so a repeated aliasing warning gets through."""
    board.takes_fir = False
    sink = _sink()
    first = _open(sink)
    sink._sdr = None
    second = _open(sink)
    assert len([n for n in first if "refused" in n]) == 1
    assert not [n for n in second if "refused" in n]


def test_a_notice_that_changes_still_gets_through(board):
    """Suppressing repeats must not suppress news: a board that stops taking the
    filter between opens is exactly what the operator needs to hear about."""
    sink = _sink()
    assert not _open(sink)
    board.takes_fir = False
    sink._sdr = None
    assert any("refused" in n for n in _open(sink))


# --------------------------- the transmit filter ---------------------------
def test_the_filter_width_comes_from_the_signal_not_the_sample_rate(board):
    """It was min(fs, 20e6), which has nothing to do with how wide the signal is."""
    sink = PlutoSink(TxConfig(fs=30.72e6, freq_hz=5769e6, gain_db=-6.0,
                              rf_bw_hz=27.65e6))
    _open(sink)
    assert board.settings["tx_rf_bandwidth"] == 27650000
    assert sink.info()["rf_bw_hz"] == 27.65e6


def test_a_filter_wider_than_the_board_allows_is_clamped_and_said_out_loud(board):
    """Clamped, not refused: nothing in the buffer depends on the analog filter,
    unlike the sample rate, where a substitution changes the line rate."""
    sink = PlutoSink(TxConfig(fs=61.44e6, freq_hz=5769e6, gain_db=-6.0,
                              rf_bw_hz=52e6))
    notes = _open(sink)
    assert board.settings["tx_rf_bandwidth"] == 40000000
    assert any("40.00" in n and "52.00" in n for n in notes), notes


def test_a_filter_the_board_allows_passes_silently(board):
    sink = PlutoSink(TxConfig(fs=61.44e6, freq_hz=5769e6, gain_db=-6.0, rf_bw_hz=40e6))
    assert not [n for n in _open(sink) if "transmit filter" in n]


# ------------------------- letting go of the board -------------------------
class CBoard:
    """What libiio keeps in C memory: gone once its context is destroyed."""

    def __init__(self):
        self.open = True
        self.buffers = []       # names of the buffers that exist
        self.crashed = []       # buffers destroyed after the context: a segfault


class LiveCtx:
    def __init__(self, c):
        self.c = c

    def __del__(self):
        self.c.open = False


class LiveBuffer:
    """Holds its context, as iio.Buffer does: enough for reference counting, not for the
    garbage collector, which calls the finalizers of a dead group in any order."""

    def __init__(self, ctx, name):
        self.ctx, self.c, self.name = ctx, ctx.c, name
        self.c.buffers.append(name)

    def __del__(self):
        self.c.buffers.remove(self.name)
        if not self.c.open:
            self.c.crashed.append(self.name)


class LivePluto(FakePluto):
    """A board whose context and buffers have to be destroyed in the right order."""
    loopback, gain_control_mode_chan0, rx_buffer_size = 0, "slow_attack", 1024
    made = []
    refuse_tx = 0               # how many times tx() says EBUSY
    sent = []                   # every buffer given to tx()
    level = 0.0                 # what the DMA plays; belongs to the board, not to us
    plays_on = False            # a destroyed buffer goes on being played (Tezuka)

    def __init__(self, uri=None):
        super().__init__(uri)
        self.c = CBoard()
        LivePluto.made.append((weakref.ref(self), self.c))
        self.open_at_start = [c for _, c in LivePluto.made[:-1] if c.open]
        self.live = LiveCtx(self.c)
        self._rxbuf = self._txbuf = None

    def rx(self):
        self._rxbuf = self._rxbuf or LiveBuffer(self.live, "rx")
        return np.full(self.rx_buffer_size, LivePluto.level + 0j)

    def tx(self, data):
        if LivePluto.refuse_tx:
            LivePluto.refuse_tx -= 1
            raise OSError(16, "Device or resource busy")
        self._txbuf = LiveBuffer(self.live, "tx")
        LivePluto.sent.append(data)
        LivePluto.level = 1000.0 * float(np.abs(data).max())

    def rx_destroy_buffer(self):
        self._rxbuf = None

    def tx_destroy_buffer(self):
        self._txbuf = None
        if not LivePluto.plays_on:
            LivePluto.level = 0.0


@pytest.fixture
def live(board, monkeypatch):
    monkeypatch.setattr(sys.modules["adi"], "Pluto", LivePluto)
    monkeypatch.setattr(LivePluto, "made", [])
    for name, value in (("refuse_tx", 0), ("sent", []), ("level", 0.0), ("plays_on", False)):
        monkeypatch.setattr(LivePluto, name, value)
    board.takes_fir = False     # the refusal is what used to keep the board referenced
    return LivePluto


IQ = np.ones(64, np.complex64)


def test_stop_destroys_every_buffer_before_the_context(live):
    """A crash seen on a Nano with the Tezuka firmware: Start, Stop, segmentation fault.

    The check that the transmitter is really playing opens a receive buffer. It stayed
    open, and on Stop the garbage collector destroyed the context first."""
    sink = _sink()
    _open(sink)
    sink.start(IQ)
    (_, c), = live.made
    assert c.buffers == ["tx"], "the receive buffer is needed only for the check"
    sink.close()
    assert not c.open and c.buffers == [] and c.crashed == []


def test_the_receive_buffer_goes_even_if_the_check_fails(live, monkeypatch):
    sink = _sink()
    _open(sink)

    def broken(self):
        LivePluto.rx_ok(self)
        raise OSError(110, "Connection timed out")
    monkeypatch.setattr(LivePluto, "rx_ok", LivePluto.rx, raising=False)
    monkeypatch.setattr(LivePluto, "rx", broken)
    assert backends.tx_is_playing(sink._sdr, 1200e6) is None
    assert live.made[0][1].buffers == []


def test_a_refused_filter_does_not_keep_the_board_referenced(live):
    """Without the garbage collector: nothing may be left for it to put in order."""
    sink = _sink()
    gc.disable()
    try:
        _open(sink)
        ref, c = live.made[0]
        sink._sdr = None
        assert ref() is None and not c.open
    finally:
        gc.enable()


def test_a_board_without_room_for_the_buffer_says_so_at_once(live, monkeypatch):
    """ENOMEM, as a LibreSDR answered 64 MiB: a retry cannot make room, it only
    repeats the wait three times before an error that says "busy"."""
    tries = []

    def no_room(self, data):
        tries.append(data.size)
        raise OSError(12, "Cannot allocate memory")
    monkeypatch.setattr(LivePluto, "tx", no_room)
    sink = _sink()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(RuntimeError, match="no room for a buffer of 64 MiB"):
            sink.start(np.ones(2 ** 24, np.complex64))
    assert len(tries) == 1 and not sink.running
    sink.close()


def test_a_retry_opens_the_board_only_after_the_old_context_is_closed(live):
    """tx() that fails with EBUSY: the exception kept for the message must not keep the
    context, or the fresh one opens beside it and the DMA stays with the old buffer."""
    LivePluto.refuse_tx = 2
    sink = _sink()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sink.start(IQ)
    assert sink.running and len(live.made) == 3
    assert sink._sdr.open_at_start == []
    assert [c.open for _, c in live.made] == [False, False, True]
    assert not any(c.crashed for _, c in live.made)


def test_the_reason_survives_without_its_frames():
    try:
        try:
            raise OSError(22, "Invalid argument")
        except OSError as inner:
            raise RuntimeError("no filter") from inner
    except RuntimeError as exc:
        kept = backends.without_frames(exc)
    assert str(kept) == "no filter" and kept.__cause__.errno == 22
    assert kept.__traceback__ is None and kept.__cause__.__traceback__ is None


# ------------------- the transmit oscillator and real silence -------------------
class Switch:
    """powerdown of TX LO. ``keeps_off``: the board switches it off again, as Tezuka does
    when it sees no movement of the TX DMA."""

    def __init__(self, value, keeps_off=False):
        self._value, self.keeps_off, self.reads, self.log = value, keeps_off, 0, []

    @property
    def value(self):
        self.reads += 1
        if self.keeps_off and self.reads > 5:
            self._value = "1"
        return self._value

    @value.setter
    def value(self, value):
        self._value = value
        self.log.append((value, LivePluto.level > 0))      # and was a buffer playing then


def _with_lo(board, value, **kw):
    lo = Switch(value, **kw)
    board.ctx.find_device(STOCK_PHY).channels.append(
        FakeChan("altvoltage1", output=True, attrs={"powerdown": lo}))
    return lo


def _on_air(lo):
    return lo.value == "0" and LivePluto.level > 0


def _start(sink):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sink.start(IQ)
    return [str(w.message) for w in caught]


def test_a_switched_off_oscillator_is_switched_on(live, board):
    """Seen on a Nano with Tezuka: every setting right, the buffer playing, no signal."""
    lo = _with_lo(board, "1")
    sink = _sink()
    said = _start(sink)
    assert _on_air(lo) and sink.running
    assert sum("TX LO" in s for s in said) == 1
    sink.stop()
    assert not _on_air(lo) and lo.value == "1", "left as it was found"
    assert not any("TX LO" in s for s in _start(sink)), "said once, not every hop"
    assert _on_air(lo)


def test_the_oscillator_starts_only_when_our_buffer_plays(live, board):
    lo = _with_lo(board, "1")
    _start(_sink())
    assert lo.log == [("0", True)]


def test_a_board_that_keeps_the_oscillator_off_is_an_error(live, board):
    lo = _with_lo(board, "1", keeps_off=True)
    sink = _sink()
    with pytest.raises(RuntimeError, match="tx_power_save"):
        _start(sink)
    assert not sink.running
    sink.close()
    assert LivePluto.level == 0 and lo.value == "1"


def test_stop_is_silence_on_a_board_that_plays_on(live, board):
    """Destroying the buffer did not stop it there: the last picture stayed on air."""
    LivePluto.plays_on = True
    lo = _with_lo(board, "0")
    sink = _sink()
    _start(sink)
    sink.stop()
    assert LivePluto.level == 0 and not LivePluto.sent[-1].any()
    assert lo.log == [("1", True), ("0", False)], "off at once, on again only when silent"
    assert sink._error is None


def test_a_board_that_does_stop_gets_no_extra_buffer(live, board):
    _with_lo(board, "0")
    sink = _sink()
    _start(sink)
    sink.close()
    assert len(LivePluto.sent) == 1 and LivePluto.level == 0


def test_the_oscillator_stays_off_if_the_buffer_cannot_be_silenced(live, board):
    LivePluto.plays_on = True
    lo = _with_lo(board, "0")
    sink = _sink()
    _start(sink)
    LivePluto.refuse_tx = 1
    sink.stop()
    assert LivePluto.level > 0 and lo.value == "1" and sink._error is None


def test_a_board_that_radiates_after_stop_is_reported(live):
    """No switch for the oscillator and no way to replace the buffer."""
    LivePluto.plays_on = True
    sink = _sink()
    _start(sink)
    LivePluto.refuse_tx = 1
    sink.stop()
    assert "may still be radiating" in str(sink._error)


# ------------------- a link that is silent most of the time -------------------
class BurstPluto(LivePluto):
    """Digital loopback of what the DMA plays, sample by sample, from a chosen moment."""
    playing = None
    at = 0                      # where in the buffer the next look begins

    def rx(self):
        if self._rxbuf is None:
            self._rxbuf, self.pos = LiveBuffer(self.live, "rx"), BurstPluto.at
        n, buf = self.rx_buffer_size, BurstPluto.playing
        if buf is None:
            return np.zeros(n, np.complex64)
        got = buf[(self.pos + np.arange(n)) % buf.size]
        self.pos += n
        return got

    def tx(self, data):
        super().tx(data)
        BurstPluto.playing = np.round(data / 16)        # int16 out, 12 bits back

    def tx_destroy_buffer(self):
        super().tx_destroy_buffer()
        if not LivePluto.plays_on:
            BurstPluto.playing = None


@pytest.fixture
def bursts(live, monkeypatch):
    monkeypatch.setattr(sys.modules["adi"], "Pluto", BurstPluto)
    monkeypatch.setattr(BurstPluto, "playing", None)
    return BurstPluto


@pytest.mark.parametrize("fs", [17e6, 27e6, 61.44e6])
@pytest.mark.parametrize("link", ["dji15", "dji30"])
def test_a_pause_of_the_link_is_not_a_stopped_transmitter(bursts, link, fs):
    """The O4 link is silent 80 % of the time. The check looked for 0.24 ms, heard the
    pause and refused to start a transmitter that a scanner could see."""
    from fpv_emulator.digital import LINKS, DigitalSignal
    assert backends._LISTEN_S > LINKS[link].frame_s
    sink = _sink(fs=fs)
    _open(sink)
    sink._sdr.tx(DigitalSignal(link, None, fs).loop())
    step = int(LINKS[link].frame_s * fs) // 40
    for k in range(40):
        bursts.at = k * step
        assert backends.tx_is_playing(sink._sdr, 5768.5e6) is True, k
    assert sink._sdr.rx_buffer_size == 1024, "left as it was found"
    sink._sdr.tx_destroy_buffer()
    assert backends.tx_is_playing(sink._sdr, 5768.5e6) is False


def test_stop_silences_a_link_even_from_its_pause(bursts, board):
    """Taken for silence, the pause left the buffer playing and the oscillator came back on."""
    from fpv_emulator.digital import DigitalSignal
    LivePluto.plays_on = True
    lo = _with_lo(board, "0")
    sink = _sink()
    bursts.at = int(1e-3 * 20e6)            # 0.5 ms into the 2 ms pause
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sink.start(DigitalSignal("dji30", None, 20e6).loop())
    assert sink.running and len(LivePluto.made) == 1, "started at the first attempt"
    sink.stop()
    assert not bursts.playing.any() and sink._error is None
    assert lo.value == "0", "as it was found, and with nothing left to send"


def test_the_range_of_a_refused_rate_is_kept(board):
    """The GUI chooses the rate itself, so it has to learn what this board takes."""
    Board.current = Board(rates="[520833 1 30720000]")
    sink = _sink(fs=54e6)
    assert sink.fs_range is None
    with pytest.raises(RuntimeError, match="30.72"):
        _open(sink)
    assert sink.fs_range == (520833.0, 30720000.0)
