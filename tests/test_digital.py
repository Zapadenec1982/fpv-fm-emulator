"""The DJI-like digital link: the marks a scanner measures, and how it is chosen."""
import math

import numpy as np
import pytest

from fpv_emulator.cli import main
from fpv_emulator.digital import BURST_RMS, LINKS, MIN_LOOP_S, DigitalSignal, check_link
from fpv_emulator.fm import INT16_SCALE
from fpv_emulator.scenarios import SignalParams

FS = 27e6           # what the scanner under test reads; on the grid of both links


def _sim(a, b) -> float:
    """How alike two pieces of signal are, 0..1, whatever their level and phase."""
    a, b = a.astype(np.complex128), b.astype(np.complex128)
    return abs(np.vdot(a, b)) / math.sqrt(np.vdot(a, a).real * np.vdot(b, b).real)


def _starts(sig: DigitalSignal):
    """Where each symbol of the first slot starts, with its prefix, at FS."""
    at, out = 0, []
    for cp in sig._cps:
        out.append((at, cp))
        at += cp + sig._n
    return out, at


@pytest.mark.parametrize("link", list(LINKS))
def test_symbol_period_and_prefix_are_the_measured_ones(link):
    sig = DigitalSignal(link, None, FS)
    prof = sig.profile
    x = sig.loop()
    n = round(FS / prof.spacing_hz)
    assert sig._n == n, "useful part of a symbol is 1/spacing"
    starts, slot = _starts(sig)
    assert slot == round(prof.slot_s * FS), "7 symbols to a slot"
    assert slot / 7 / FS == pytest.approx(prof.symbol_s)
    assert prof.symbol_s * 1e6 == pytest.approx({"dji15": 71.43, "dji30": 35.71}[link], abs=0.01)
    mean_cp = sum(cp for _, cp in starts) / 7 / FS
    assert mean_cp * 1e6 == pytest.approx({"dji15": 4.76, "dji30": 2.38}[link], abs=0.01)
    for at, cp in starts:
        # the prefix is the end of its symbol
        assert _sim(x[at:at + cp], x[at + n:at + n + cp]) > 0.99


@pytest.mark.parametrize("link", list(LINKS))
def test_the_spacing_shows_at_any_sample_rate(link):
    """Off the grid the link is resampled; the prefix still repeats 1/spacing later."""
    fs = 20e6
    sig = DigitalSignal(link, None, fs)
    x = sig.loop().astype(np.complex128)
    lags = np.arange(400, 1800)
    seg = x[: int(0.01 * fs)]
    score = [abs(np.vdot(seg[:-lag], seg[lag:])) for lag in lags]
    assert lags[int(np.argmax(score))] == pytest.approx(fs / LINKS[link].spacing_hz, abs=1)


@pytest.mark.parametrize("link,width", [(k, w) for k, p in LINKS.items()
                                        for w in p.widths_mhz if w * 1e6 <= 0.9 * FS])
def test_width_is_the_measured_one(link, width):
    sig = DigitalSignal(link, width, FS)
    x = sig.loop().astype(np.complex128)
    spec = np.fft.fftshift(np.abs(np.fft.fft(x)) ** 2)
    f = np.fft.fftshift(np.fft.fftfreq(x.size, 1 / FS))
    edge = width * 1e6 / 2 + sig.profile.spacing_hz
    assert spec[np.abs(f) <= edge].sum() / spec.sum() > 0.99
    smooth = np.convolve(spec, np.ones(512) / 512, "same")
    level = np.median(smooth[np.abs(f) < width * 1e6 / 4])
    occupied = (smooth > level / 10).sum() * FS / x.size       # within 10 dB of the middle
    assert occupied == pytest.approx(width * 1e6, rel=0.03)


@pytest.mark.parametrize("link,duty", [("dji15", 0.75), ("dji30", 0.20)])
def test_share_of_time_on_the_air(link, duty):
    sig = DigitalSignal(link, None, FS)
    x = sig.loop()
    on = np.abs(x) > 0
    assert on.mean() == pytest.approx(duty, abs=0.01)
    if link == "dji15":
        assert 0.73 <= on.mean() <= 0.79, "the measured 73-79 %"
    p = np.abs(x[on].astype(np.complex128)) ** 2
    assert math.sqrt(p.mean()) == pytest.approx(BURST_RMS, rel=0.02)
    clipped = (np.abs(x.real) >= 32767) | (np.abs(x.imag) >= 32767)
    assert clipped.mean() < 1e-5, "the peaks fit int16"
    fm_db = 20 * math.log10(INT16_SCALE / BURST_RMS)
    assert fm_db == pytest.approx(6.0, abs=0.1), "a burst is 6 dB under the FM carrier"


@pytest.mark.parametrize("link", list(LINKS))
def test_one_symbol_repeats_and_nothing_else_does(link):
    sig = DigitalSignal(link, None, FS)
    prof = sig.profile
    x = sig.loop()
    n = sig._n
    starts, _ = _starts(sig)
    rep = round(prof.repeat_s * FS)
    body = lambda at, cp: x[at + cp: at + cp + n]   # noqa: E731
    first = body(*starts[0])
    # the same symbol, the whole width, every repeat_s: across the loop and its seam
    again = np.concatenate([x, x])
    for k in range(1, 2 * x.size // rep - 1):
        at, cp = starts[0]
        nxt = again[k * rep + at + cp: k * rep + at + cp + n]
        if not np.any(nxt):
            continue                    # a slot left silent (dji15: one in four)
        assert _sim(first, nxt) > 0.99
    # every other symbol is new each time
    for at, cp in starts[1:]:
        assert _sim(body(at, cp), x[at + cp + rep: at + cp + rep + n]) < 0.2
    # no other period: what a scanner takes for interference
    for lag_s in (125e-6, 625e-6):
        lag = round(lag_s * FS)
        seg = x[: int(0.01 * FS)]
        assert _sim(seg[:-lag], seg[lag:]) < 0.1


def test_dji30_repeats_every_2_5_ms():
    assert LINKS["dji30"].repeat_s == pytest.approx(2.5e-3)
    assert LINKS["dji15"].repeat_s == pytest.approx(0.5e-3)


@pytest.mark.parametrize("link", list(LINKS))
def test_a_loop_is_whole_frames_and_long_enough(link):
    sig = DigitalSignal(link, None, FS)
    x = sig.loop(1000)                  # asked for almost nothing
    frame = round(sig.profile.frame_s * FS)
    assert x.size % frame == 0
    assert x.size / FS >= MIN_LOOP_S - 1e-9
    assert sig.buffered_s == pytest.approx(x.size / FS)
    # a frame ends in silence, so the buffer starts again without a seam
    assert not np.any(x[-frame // 8:])
    big = sig.loop(int(0.1 * FS))
    assert big.size % frame == 0 and big.size / FS == pytest.approx(0.1, abs=frame / FS)


def test_a_stream_brings_new_data_every_frame():
    sig = DigitalSignal("dji15", None, FS)
    frames = iter(sig)
    a, b = next(frames), next(frames)
    assert a.size == b.size == round(2e-3 * FS)
    at, cp = _starts(sig)[0][1]
    assert _sim(a[at + cp: at + cp + sig._n], b[at + cp: at + cp + sig._n]) < 0.2


def test_filled_converts_frame_by_frame():
    sig = DigitalSignal("dji30", None, FS)
    out = sig.filled(int(0.05 * FS), lambda iq: np.stack([iq.real, iq.imag], -1)
                     .astype(np.int16))
    assert out.dtype == np.int16 and out.shape[1] == 2
    assert out.shape[0] == round(0.05 * FS)


def test_what_does_not_fit_is_refused_with_a_reason():
    with pytest.raises(ValueError, match="36"):
        check_link("dji15", 36, FS)                  # 36 MHz in 27 MSPS
    check_link("dji15", 36, 40e6)
    with pytest.raises(ValueError, match="9.5 / 18 / 36"):
        check_link("dji15", 20, FS)                  # a width it does not come in
    with pytest.raises(ValueError, match="dji15"):
        check_link("dji15", None, 20.0001e6)         # 2 ms is not whole samples
    with pytest.raises(ValueError, match="Unknown link|Невідомий"):
        check_link("wifi", None, FS)


def test_the_default_signal_is_still_fm():
    sp = SignalParams.from_dict({})
    assert sp.link == "fm" and not sp.digital


def test_a_scenario_takes_the_link_and_refuses_a_picture_with_it():
    sp = SignalParams.from_dict({"link": "DJI30", "link_width_mhz": 18, "sample_rate": FS})
    assert sp.link == "dji30" and sp.check_link() == pytest.approx(18e6)
    with pytest.raises(ValueError):
        SignalParams.from_dict({"link": "dji15", "media": "clip.mp4"})
    with pytest.raises(ValueError):
        SignalParams.from_dict({"link": "lte"})


def test_scenario_runs_the_link_through_a_sink():
    from fpv_emulator.backends import TxConfig, make_sink
    from fpv_emulator.bands import load_band_table
    from fpv_emulator.scenarios import ScenarioRunner

    sink = make_sink("null", TxConfig(fs=FS, freq_hz=0.0, gain_db=-10))
    events = []
    runner = ScenarioRunner(sink, load_band_table(), on_event=events.append)
    runner.run({"name": "t", "type": "static",
                "signal": {"link": "dji15", "sample_rate": FS},
                "static": {"freq_mhz": 5780, "hold_s": 0.05}})
    link = [e for e in events if e["action"] == "link"]
    assert link and link[0]["width_mhz"] == pytest.approx(9.5)
    tune = [e for e in events if e["action"] == "tune"]
    assert tune and tune[0]["bw_mhz"] == pytest.approx(9.5)

    with pytest.raises(ValueError):
        ScenarioRunner(sink, load_band_table()).run(
            {"type": "multi_drone", "signal": {"link": "dji15"},
             "multi_drone": {"center_channel": "R1", "drones": [{"offset_mhz": 0}]}})


def test_gen_writes_the_link_to_a_file(tmp_path, capsys):
    out = tmp_path / "at_5780_test.sigmf-data"
    assert main(["gen", "--link", "dji30", "--link-width-mhz", "18", "--sample-rate", "27e6",
                 "--seconds", "0.1", "--out", str(out)]) == 0
    raw = np.fromfile(out, np.int16)
    assert raw.size == 2 * round(0.1 * FS)
    iq = raw[0::2] + 1j * raw[1::2]
    assert (np.abs(iq) > 0).mean() == pytest.approx(0.2, abs=0.01)
    assert main(["gen", "--link", "dji15", "--link-width-mhz", "36", "--sample-rate", "27e6",
                 "--out", str(out)]) == 1
    assert "27" in capsys.readouterr().err


def test_tx_takes_the_link_over_a_scenario(tmp_path):
    scen = tmp_path / "s.yaml"
    scen.write_text("name: t\ntype: static\nsignal: {pattern: bars, sample_rate: 27.0e6}\n"
                    "static: {freq_mhz: 5780, hold_s: 0.05}\n", encoding="utf-8")
    out = tmp_path / "x.iq"
    assert main(["tx", "--backend", "file", "--scenario", str(scen), "--link", "dji15",
                 "--out", str(out)]) == 0
    iq = np.fromfile(out, np.int16)
    assert (np.abs(iq[0::2] + 1j * iq[1::2]) > 0).mean() == pytest.approx(0.75, abs=0.01)
