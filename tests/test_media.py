"""An image or a video as the picture.

Most tests replace ffmpeg by arrays: what matters here is what happens to the pictures
afterwards, and it can be checked to the sample. The tests that run the real ffmpeg are
at the end and are skipped without it.
"""
import os
import shutil
import subprocess
import sys
import threading

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import cli, media
from fpv_emulator.backends import (
    LOOP_MAX_SAMPLES,
    FileSink,
    HackRFSink,
    NullSink,
    PlutoSink,
    SoapySink,
    TxConfig,
)
from fpv_emulator.bands import load_band_table
from fpv_emulator.config import load_scenario, validate_scenario
from fpv_emulator.fm import to_int16_iq
from fpv_emulator.hackrf import int16_iq_to_int8_interleaved
from fpv_emulator.iqfile import FileOptions, blocks
from fpv_emulator.media import MediaError, MediaSignal, read_pictures
from fpv_emulator.scenarios import ScenarioRunner
from fpv_emulator.signal_gen import generate_frame_iq
from fpv_emulator.video import (
    NTSC525,
    NTSC60,
    PAL50,
    PAL625,
    STANDARDS,
    generate_composite_color,
    render_pattern_image,
    render_picture,
)
from fpv_emulator.vtx import VtxEffects, VtxStream

FS = 20e6
DEV = 7e6
ALL = VtxEffects(ac_tau_ms=1, inverted=True, preemphasis=True, sound_mhz=(6.0, 6.5))
EVERY_STANDARD = pytest.mark.parametrize("std", list(STANDARDS.values()), ids=lambda s: s.name)


@pytest.fixture
def clip(monkeypatch):
    """clip(pictures) -> a path that "ffmpeg" decodes into them. A picture is a function
    (rows, cols) -> RGB 0..1, or one grey level."""
    def make(pictures):
        def read(path, rows, cols, rate):
            for p in pictures:
                rgb = np.full((rows, cols, 3), p) if np.isscalar(p) else p(rows, cols)
                yield np.round(rgb * 255).astype(np.uint8)
        monkeypatch.setattr(media, "read_pictures", read)
        return "clip.mp4"
    return make


def _frequency(iq, fs=FS):
    """Instantaneous frequency of a buffer that repeats, Hz."""
    iq = iq.astype(np.complex128)
    return np.angle(iq * np.conj(np.roll(iq, 1))) * fs / (2 * np.pi)


def _bars(rows, cols):
    return render_pattern_image("color_bars100", rows, cols)


def _luma(iq, std, dev=DEV):
    """Mean picture level of every frame in a buffer, 0 black to 1 white, from the
    frequency of the lines against their sync tips."""
    n = std.loop_samples(FS) / std.loop_frames
    f = _frequency(iq)
    out = []
    for i in range(round(iq.size / n)):
        frame = f[int(i * n):int((i + 1) * n)]
        tip = np.percentile(frame, 1)
        # a line in the middle of the picture, 20 to 50 us after its sync
        at = int((100 * std.line_us + 20) * FS / 1e6)
        level = frame[at:at + int(30e-6 * FS)].mean()
        out.append(((level - tip) / dev + std.sync_level) / std.white_level)
    return np.array(out)


# ------------------------------- one picture -------------------------------
@EVERY_STANDARD
def test_a_picture_of_the_bars_is_the_pattern(std):
    """render_picture() is a second, faster way to make the same composite."""
    want = generate_composite_color("color_bars100", std, FS, frames=std.loop_frames)
    rows, cols = std.active_lines, media.active_columns(std, FS)
    got = np.concatenate([render_picture(std, FS, i, _bars(rows, cols))
                          for i in range(std.loop_frames)])
    assert got.size == want.size
    if std.interlace:
        assert np.allclose(got, want, atol=1e-5)
        return
    # PAL50 and NTSC60 leave the chroma of their bars unfiltered, a picture does not:
    # equal everywhere but within 0.5 us of the edges between bars
    picture = np.zeros(got.size, bool)
    lines = picture.reshape(std.total_lines, -1)
    a0 = round((std.sync_us + std.back_porch_us) * FS / 1e6)
    for edge in range(9):
        x = a0 + edge * cols // 8
        lines[:, max(0, x - 10):x + 10] = True
    assert np.allclose(got[~picture], want[~picture], atol=2e-4)
    assert not np.allclose(got, want, atol=0.05)


@pytest.mark.parametrize("std", [PAL50, NTSC525], ids=lambda s: s.name)
@pytest.mark.parametrize("copies", [1, 2, 5])
def test_a_still_is_one_loop_like_a_pattern(clip, std, copies):
    """One JPEG comes out of ffmpeg as two or three equal pictures."""
    signal = MediaSignal(clip([_bars] * copies), std, FS, DEV)
    assert signal.still
    iq = signal.loop(LOOP_MAX_SAMPLES)
    assert iq.size == std.loop_samples(FS)
    if std.interlace:
        want = to_int16_iq(generate_frame_iq("color_bars100", std, FS, DEV).iq)
        assert np.abs(iq - want).max() < 25         # of 16384: the 8 bits of a picture


def test_a_short_clip_that_moves_is_not_a_still(clip):
    assert not MediaSignal(clip([0.2, 0.8]), PAL50, FS, DEV).still
    assert not MediaSignal(clip([0.5] * 10), PAL50, FS, DEV).still


# ----------------------------------- video -----------------------------------
def test_every_field_shows_its_own_picture(clip):
    levels = np.linspace(0.1, 0.9, 12)
    signal = MediaSignal(clip(levels), PAL50, FS, DEV)
    iq = np.concatenate(list(signal.chunks(repeat=False)))
    assert iq.size == 12 * PAL50.loop_samples(FS)
    assert _luma(iq, PAL50) == pytest.approx(levels, abs=0.01)


def test_the_two_fields_of_an_interlaced_frame_are_two_moments(clip):
    levels = np.linspace(0.1, 0.9, 16)
    signal = MediaSignal(clip(levels), NTSC525, FS, DEV)
    iq = np.concatenate(list(signal.chunks(repeat=False)))
    assert iq.size == 4 * NTSC525.loop_samples(FS)      # 16 pictures, 8 frames, 4 loops
    f = _frequency(iq)
    tip = np.percentile(f, 1)
    half = NTSC525.loop_samples(FS) / 4                 # samples in a field
    got = []
    for field in range(16):
        # line 122 of the frame and the one 263 lines later, 20 to 50 us after the sync
        line = 121 if field % 2 == 0 else 384
        at = (field // 2 * 525 + line) * NTSC525.line_us + 20
        a = int(at * iq.size / (8 * 525 * NTSC525.line_us))
        got.append(((f[a:a + 600].mean() - tip) / DEV + NTSC525.sync_level)
                   / NTSC525.white_level)
        assert abs(a / half - field - 0.5) < 0.5
    assert got == pytest.approx(levels, abs=0.01)


@EVERY_STANDARD
def test_a_video_that_stands_still_is_the_still(clip, std):
    """The stream is made block by block with filters and phases carried over; the still in
    one piece. On the same picture they must agree, with every effect on."""
    stream = MediaSignal(clip([_bars] * 20), std, FS, 5e6, ALL)
    still = MediaSignal(clip([_bars]), std, FS, 5e6, ALL)
    assert still.still and not stream.still
    a = np.concatenate(list(stream.chunks(repeat=False))[:std.loop_frames])
    fa, fb = _frequency(a), _frequency(still.loop())
    # a pre-emphasised stream runs 256 samples late, and so does not its sound
    for f in (fa, fb):
        f -= f.mean()
    want = VtxEffects(ac_tau_ms=1, inverted=True, preemphasis=True)
    sound = ALL.sound_hz(a.size, FS)
    fa, fb = fa - sound, fb - sound
    assert want.active
    diff = (np.roll(fa, -256) - fb)[300:-300]
    assert np.sqrt(np.mean(diff ** 2)) < 0.003 * 5e6


def test_the_phase_runs_on_from_frame_to_frame(clip):
    """The step between two chunks is the frequency of the next sample and nothing else;
    so is the step from the end of a filled buffer back to its start."""
    levels = np.linspace(0.1, 0.9, 12)
    signal = MediaSignal(clip(levels), PAL50, FS, DEV, VtxEffects(sound_mhz=(6.5,)))
    chunks = list(signal.chunks(repeat=False))
    whole = signal.filled(10 ** 8, lambda iq: iq)
    n = PAL50.loop_samples(FS)
    f = _frequency(whole)
    for i in range(12):
        # both sides of a seam are the same samples of their frame: blanking, sync edge
        around = f[(np.arange(-3, 4) + i * n) % f.size]
        assert np.allclose(around, f[np.arange(-3, 4) + n], atol=3e3), f"seam {i}"
    assert np.array_equal(whole[:-n], np.concatenate(chunks[:-1]))


def test_the_carrier_is_the_middle_of_the_swing(clip):
    """Not the mean of the picture, which a stream does not know."""
    for level in (0.0, 1.0):
        levels = [level, 1.0 - level] + [level] * 12
        signal = MediaSignal(clip(levels), PAL50, FS, DEV)
        iq = np.concatenate(list(signal.chunks(repeat=False))[2:])
        assert np.percentile(_frequency(iq), 1) == pytest.approx(-DEV / 2, abs=2e4)


def test_the_stream_repeats_the_clip(clip):
    signal = MediaSignal(clip([0.2, 0.8]), PAL50, FS, DEV)
    chunks = signal.chunks()
    iq = np.concatenate([next(chunks) for _ in range(6)])
    assert _luma(iq, PAL50) == pytest.approx([0.2, 0.8] * 3, abs=0.01)


# ---------------------------- effects on a stream ----------------------------
@pytest.mark.parametrize("vtx", [
    VtxEffects(), VtxEffects(inverted=True), VtxEffects(ac_tau_ms=13),
    VtxEffects(ac_tau_ms=0.05), VtxEffects(preemphasis=True),
    VtxEffects(ac_tau_ms=13, inverted=True, preemphasis=True)],
    ids=["none", "inverted", "ac13", "ac0.05", "ccir405", "all"])
def test_the_streamed_effects_are_the_effects(vtx):
    """Against VtxEffects.apply() on a frame that repeats, and cut into odd blocks."""
    comp = generate_composite_color("color_bars", PAL50, FS).astype(float)
    want = np.tile(vtx.apply(comp, FS, 625), 3)
    stream = VtxStream(vtx, FS, 625)
    long = np.tile(comp, 3)
    cuts = [0, comp.size, comp.size + 7, comp.size + 5000, long.size]
    got = np.concatenate([stream(long[a:b]) for a, b in zip(cuts, cuts[1:])])
    assert got.size == want.size
    late = 256 if vtx.preemphasis else 0
    got, want = got[late:], want[:want.size - late]
    assert np.abs(got - want).max() < (0.02 if vtx.preemphasis else 2e-3)
    assert np.sqrt(np.mean((got - want) ** 2)) < 2e-3


def test_the_capacitor_remembers_the_picture_before():
    """From black to white: the baseline creeps away with the time constant, over several
    blocks. Compared with the recursion written out."""
    fs, tau = 1e6, 2e-3
    v = np.concatenate([np.zeros(3000), np.ones(7000)])
    stream = VtxStream(VtxEffects(ac_tau_ms=tau * 1e3), fs)
    got = np.concatenate([stream(v[a:a + 1000]) for a in range(0, v.size, 1000)])
    a = np.exp(-1 / (tau * fs))
    cap, want = 0.0, []
    for x in v:
        cap = a * cap + (1 - a) * x
        want.append(x - cap)
    assert np.allclose(got, want, atol=1e-9)
    assert got[3000] > 0.99 and got[-1] < 0.05


# --------------------------------- the buffers --------------------------------
def test_a_pluto_gets_what_fits_its_memory(clip):
    path = clip(np.linspace(0, 1, 100))
    for std, fs in ((PAL50, 20e6), (PAL625, 20e6), (NTSC525, 20e6), (NTSC60, 30.72e6)):
        signal = MediaSignal(path, std, fs, DEV)
        iq = PlutoSink(TxConfig(fs=fs, freq_hz=0.0)).prepare(signal)
        loops = LOOP_MAX_SAMPLES // std.loop_samples(fs)
        assert iq.size == loops * std.loop_samples(fs)
        assert iq.size * 4 <= 2 ** 24
        assert signal.buffered_s == pytest.approx(iq.size / fs)
        assert iq.dtype == np.complex64 and np.array_equal(iq.real, np.round(iq.real))


def test_a_pluto_holds_as_much_video_as_its_buffer_is_given(clip):
    """63 MiB: what a LibreSDR on Tezuka played from start to end on the bench."""
    path = clip(np.linspace(0, 1, 100))
    signal = MediaSignal(path, PAL50, 20e6, DEV)
    iq = PlutoSink(TxConfig(fs=20e6, freq_hz=0.0, pluto_buffer_mib=63)).prepare(signal)
    loop = PAL50.loop_samples(20e6)
    assert iq.size == 63 * 2 ** 20 // 4 // loop * loop
    assert signal.buffered_s == pytest.approx(iq.size / 20e6)
    assert signal.buffered_s > 0.8


def test_a_short_clip_fills_whole_loops(clip):
    """Three frames of PAL625 are not a loop: the fourth is the first again."""
    signal = MediaSignal(clip([0.1, 0.1, 0.5, 0.5, 0.9, 0.9]), PAL625, FS, DEV)
    for iq in (signal.loop(LOOP_MAX_SAMPLES), signal.filled(10 ** 8, lambda iq: iq)):
        assert iq.size == PAL625.loop_samples(FS)
        assert _luma(iq, PAL625) == pytest.approx([0.1, 0.5, 0.9, 0.1], abs=0.01)


def test_a_hackrf_and_a_soapy_device_get_seconds(clip):
    signal = MediaSignal(clip(np.linspace(0.1, 0.9, 30)), PAL50, FS, DEV)
    want = np.concatenate(list(signal.chunks(repeat=False)))
    cfg = TxConfig(fs=FS, freq_hz=0.0)
    eight = HackRFSink(cfg).prepare(signal)
    assert eight.dtype == np.int8 and eight.size == 2 * want.size
    assert np.array_equal(eight[:10 ** 6], int16_iq_to_int8_interleaved(want[:500_000]))
    sixteen = SoapySink(cfg).prepare(signal)
    assert sixteen.dtype == np.int16 and sixteen.shape == (want.size, 2)
    assert np.array_equal(sixteen[:10 ** 6, 1], want[:10 ** 6].imag)
    assert signal.buffered_s == pytest.approx(30 * PAL50.loop_samples(FS) / FS)
    # a still image stays what a pattern is
    still = MediaSignal(clip([0.5]), PAL50, FS, DEV)
    for sink in (HackRFSink(cfg), SoapySink(cfg)):
        assert sink.prepare(still).size == PAL50.loop_samples(FS)


def test_a_hackrf_plays_it_as_it_is(clip, monkeypatch):
    """start() must not convert the prepared video once more."""
    from fpv_emulator import hackrf as hk

    class Device:
        streaming = False

        def __init__(self, serial):
            pass

        def set_sample_rate(self, fs, want):
            return want

        def set_gain(self, vga, amp):
            pass

        def start_tx(self, feeder):
            self.feeder, self.streaming = feeder, True

        stop_tx = close = lambda self: None
    monkeypatch.setattr(hk, "HackRFDevice", Device)
    sink = HackRFSink(TxConfig(fs=FS, freq_hz=0.0))
    buf = sink.prepare(MediaSignal(clip([0.2, 0.8]), PAL50, FS, DEV))
    sink.start(buf)
    got = np.zeros(buf.size + 4, np.int8)
    sink._dev.feeder.fill(got.ctypes.data, got.size)
    assert np.array_equal(got, np.concatenate([buf, buf[:4]]))


def test_a_soapy_device_gets_the_usual_numbers(clip):
    """A pattern is converted once, a video piece by piece: the device sees the same."""
    sink = SoapySink(TxConfig(fs=FS, freq_hz=0.0))
    signal = MediaSignal(clip([0.2, 0.8]), PAL50, FS, DEV)
    whole = signal.filled(10 ** 8, lambda iq: iq)
    sent, stop = [], threading.Event()

    class Device:
        def getStreamMTU(self, stream):
            return 65536

        def writeStream(self, stream, buffers, n, timeoutUs):
            sent.append(buffers[0].copy())
            if sum(map(len, sent)) > whole.size:
                stop.set()
            return n
    sink._buf = sink._to_cf32(sink.prepare(signal))
    sink._tx_loop(Device(), None, stop)
    assert sink.poll_error() is None
    got = np.concatenate(sent)
    assert got.dtype == np.complex64
    assert np.array_equal(got[:whole.size], sink._to_cf32(whole))


def test_the_memory_for_a_video_is_limited(clip, monkeypatch):
    from fpv_emulator import backends
    n = PAL50.loop_samples(FS)
    monkeypatch.setattr(backends, "VIDEO_MAX_BYTES", 5.5 * n * 2)
    path = clip(np.linspace(0.1, 0.9, 30))
    sink = HackRFSink(TxConfig(fs=FS, freq_hz=0.0))
    assert sink.prepare(MediaSignal(path, PAL50, FS, DEV)).size == 5 * n * 2


# ------------------------------------ files -----------------------------------
def test_a_file_is_as_long_as_asked_and_carries_the_noise(clip):
    signal = MediaSignal(clip(np.linspace(0.1, 0.9, 30)), PAL50, FS, DEV)
    clean = np.concatenate(list(blocks(signal, FS, FileOptions(seconds=0.3))))
    assert clean.shape == (6_000_000, 2)
    want = np.concatenate([c for c, _ in zip(signal.chunks(), range(16))])[:6_000_000]
    assert np.array_equal(clean[:, 0], want.real)
    noisy = np.concatenate(list(blocks(signal, FS, FileOptions(seconds=0.3, cnr_db=12))))
    z, w = (x[:, 0] + 1j * x[:, 1] for x in (noisy.astype(float), want.view(np.float32)
                                             .reshape(-1, 2).astype(float)))
    gain = np.vdot(w, z) / np.vdot(w, w)
    noise = np.mean(np.abs(z - gain * w) ** 2)
    got = np.mean(np.abs(gain * w) ** 2) / (noise * 17e6 / FS)
    assert 10 * np.log10(got) == pytest.approx(12, abs=0.1)


def test_a_file_without_a_length_is_the_short_loop(clip, tmp_path):
    path = clip(np.linspace(0.1, 0.9, 30))
    signal = MediaSignal(path, PAL50, FS, DEV)
    cfg = TxConfig(fs=FS, freq_hz=0.0)
    short = FileSink(cfg, str(tmp_path / "a.iq")).prepare(signal)
    assert np.array_equal(short, NullSink(cfg).prepare(signal))
    long = FileSink(cfg, str(tmp_path / "a.iq"), FileOptions(seconds=1)).prepare(signal)
    assert long is signal


def test_an_endless_signal_without_a_length_is_refused():
    with pytest.raises(ValueError):
        next(blocks(iter([np.zeros(4, np.complex64)]), FS, FileOptions()))


# ---------------------------------- scenarios ---------------------------------
def _scenario(media_, **signal):
    return {"name": "t", "type": "static", "signal": {"media": media_, **signal},
            "static": {"freq_mhz": 5800, "hold_s": 0.01}}


class _Recorder(NullSink):
    buffer = None

    def start(self, iq_int16):
        self.buffer = iq_int16
        super().start(iq_int16)


@pytest.mark.parametrize("stype, block", [
    ("static", {"freq_mhz": 5800, "hold_s": 0.01}),
    ("sweep", {"freq_list_mhz": [5800, 5840], "dwell_s": 0.01, "pause_s": 0.01, "loops": 1}),
    ("power_ramp", {"freq_mhz": 5800, "duration_s": 0.02, "steps": 2, "loops": 1}),
])
def test_a_scenario_shows_it(clip, stype, block):
    path = clip(np.linspace(0.1, 0.9, 30))
    scen = {"name": "t", "type": stype, "signal": {"media": path}, stype: block}
    validate_scenario(scen)
    sink, events = _Recorder(TxConfig(fs=FS, freq_hz=0.0)), []
    ScenarioRunner(sink, load_band_table(), on_event=events.append).run(scen)
    assert np.array_equal(sink.buffer, MediaSignal(path, PAL50, FS, DEV).loop(LOOP_MAX_SAMPLES))
    said = [cli._fmt_event(e) for e in events if e["action"] == "media"]
    assert len(said) == 2 and "0.20 s" in said[1]


def test_stop_during_the_preparation_transmits_nothing(clip):
    stop = threading.Event()

    class Stopped(_Recorder):
        def prepare(self, signal):
            stop.set()
            return super().prepare(signal)
    sink = Stopped(TxConfig(fs=FS, freq_hz=0.0))
    ScenarioRunner(sink, load_band_table()).run(_scenario(clip([0.1, 0.9])), stop=stop)
    assert sink.buffer is None
    # and a long preparation notices it by itself, after a frame or so
    sink = HackRFSink(TxConfig(fs=FS, freq_hz=0.0))
    sink.stop_requested = stop
    signal = MediaSignal(clip(np.linspace(0, 1, 30)), PAL50, FS, DEV)
    assert sink.prepare(signal).size <= 2 * PAL50.loop_samples(FS) * 2


def test_the_file_is_looked_for_next_to_the_scenario(tmp_path):
    path = tmp_path / "s.yaml"
    body = "type: static\nsignal: {media: %s}\nstatic: {freq_mhz: 5800}\n"
    path.write_text(body % "clip.mp4", encoding="utf-8")
    assert load_scenario(str(path))["signal"]["media"] == str(tmp_path / "clip.mp4")
    absolute = str(tmp_path / "other" / "clip.mp4")
    path.write_text(body % f"'{absolute}'", encoding="utf-8")
    assert load_scenario(str(path))["signal"]["media"] == absolute


def test_what_a_scenario_may_not_ask():
    with pytest.raises(ValueError, match="media"):
        validate_scenario(_scenario(5))
    drones = {"type": "multi_drone", "signal": {"media": "a.mp4"},
              "multi_drone": {"center_channel": "R4", "drones": [{"pattern": "bars"}]}}
    with pytest.raises(ValueError, match="multi_drone"):
        validate_scenario(drones)
    # --media on the command line comes after the check of the file
    with pytest.raises(ValueError, match="multi_drone"):
        ScenarioRunner(_Recorder(TxConfig(fs=FS, freq_hz=0.0)), load_band_table()).run(drones)


# ------------------------------- the real ffmpeg ------------------------------
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@needs_ffmpeg
@pytest.mark.parametrize("size, box", [
    ("640x480", (0, 1, 0, 1)),                  # 4:3 fills the screen
    ("1280x720", (1 / 8, 7 / 8, 0, 1)),         # 16:9 leaves black above and below
    ("480x640", (0, 1, 7 / 32, 25 / 32)),       # upright: black at the sides
])
def test_the_picture_keeps_its_shape(tmp_path, size, box):
    _ffmpeg("-f", "lavfi", "-i", f"color=white:s={size}", "-frames:v", 1, tmp_path / "a.png")
    picture = next(read_pictures(str(tmp_path / "a.png"), 288, 1000, "50"))
    assert picture.shape == (288, 1000, 3)
    white = picture.min(axis=2) > 128
    rows, cols = np.flatnonzero(white.any(axis=1)), np.flatnonzero(white.any(axis=0))
    got = (rows[0] / 288, (rows[-1] + 1) / 288, cols[0] / 1000, (cols[-1] + 1) / 1000)
    assert got == pytest.approx(box, abs=0.01)


@needs_ffmpeg
@pytest.mark.parametrize("name", ["a.png", "a.jpg", "a.gif", "a.bmp"])
def test_an_image_file_is_a_still(tmp_path, name):
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x240", "-frames:v", 1, tmp_path / name)
    for std in (PAL50, NTSC525):
        assert MediaSignal(str(tmp_path / name), std, FS, DEV).still


@needs_ffmpeg
def test_a_video_keeps_its_speed(tmp_path):
    """One second at 30 frames, getting brighter: also one second at 50 fields."""
    _ffmpeg("-f", "lavfi", "-i", "color=black:s=64x48:r=30:d=1", "-vf",
            "format=gray,geq=lum='16+N*7'", "-c:v", "ffv1", tmp_path / "a.mkv")
    levels = [p.mean() for p in read_pictures(str(tmp_path / "a.mkv"), 48, 64, "50")]
    assert len(levels) == 50
    assert (np.diff(levels) >= 0).all()
    assert levels[25] == pytest.approx((levels[0] + levels[-1]) / 2, abs=10)


@needs_ffmpeg
def test_a_file_without_a_picture_is_named(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not a video", encoding="utf-8")
    with pytest.raises(MediaError, match="notes.txt"):
        list(read_pictures(str(path), 48, 64, "50"))
    with pytest.raises(MediaError, match="No such"):
        list(read_pictures(str(tmp_path / "gone.mp4"), 48, 64, "50"))


def test_a_missing_ffmpeg_is_explained(monkeypatch, tmp_path):
    monkeypatch.setattr(media, "ffmpeg_path", lambda: None)
    with pytest.raises(MediaError, match="ffmpeg"):
        next(read_pictures(str(tmp_path), 48, 64, "50"))


@needs_ffmpeg
def test_gen_and_tx_take_it(tmp_path, capsys):
    clip_, out = tmp_path / "clip.mkv", tmp_path / "a.iq"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=0.4", "-c:v", "ffv1", clip_)
    assert cli.main(["--lang", "en", "gen", "--media", str(clip_), "--seconds", "0.1",
                     "--out", str(out)]) == 0
    assert "pattern=clip.mkv" in capsys.readouterr().out
    assert out.stat().st_size == 4 * 2_000_000
    first = np.fromfile(out, np.int16)
    assert cli.main(["--lang", "en", "tx", "--backend", "file", "--media", str(clip_),
                     "--channel", "R1", "--deviation", "6e6", "--duration", "0.01",
                     "--seconds", "0.1", "--out", str(out)]) == 0
    assert "made while the file is written" in capsys.readouterr().out
    assert np.array_equal(np.fromfile(out, np.int16), first)
    assert cli.main(["gen", "--media", str(tmp_path / "gone.mp4"), "--out", str(out)]) == 1
