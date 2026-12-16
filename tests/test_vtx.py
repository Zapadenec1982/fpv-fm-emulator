"""Transmitter effects: what they do, and that off means untouched.

Two things matter more than the filter itself. The default signal must not move —
it is the reference two other projects are tested against. And a frame that carries
an effect must still tile without a step, or the cyclic buffer radiates a click
every field that no real transmitter makes.
"""
import math
import os
import sys
import threading

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import cli
from fpv_emulator.backends import NullSink, TxConfig
from fpv_emulator.bands import load_band_table
from fpv_emulator.config import validate_scenario
from fpv_emulator.fm import fm_modulate, to_int16_iq
from fpv_emulator.scenarios import ScenarioRunner, SignalParams
from fpv_emulator.signal_gen import (
    DroneSpec,
    generate_frame_iq,
    generate_multi_drone_iq,
    video_bandwidth_hz,
    would_alias,
)
from fpv_emulator.video import (
    NTSC60,
    PAL50,
    STANDARDS,
    generate_composite,
    generate_composite_color,
)
from fpv_emulator.vtx import VtxEffects, ac_couple, parse_sound, preemphasise

FS = 20e6


def _tips(comp, std, fs):
    """Mean level of the horizontal sync pulse of every line."""
    n_line = int(round(std.line_us * 1e-6 * fs))
    a, b = int(0.5e-6 * fs), int(4.0e-6 * fs)
    return comp.reshape(-1, n_line)[:, a:b].mean(axis=1)


# ------------------------------- AC coupling -------------------------------
def test_off_is_the_default_and_changes_nothing():
    comp = generate_composite_color("color_bars", PAL50, FS)
    assert not VtxEffects().active
    assert VtxEffects().apply(comp, FS) is comp
    plain = generate_frame_iq("color_bars", PAL50, FS, 7e6)
    off = generate_frame_iq("color_bars", PAL50, FS, 7e6, vtx=VtxEffects(ac_tau_ms=0.0))
    assert np.array_equal(plain.iq, off.iq)


def test_it_matches_a_capacitor_run_until_it_settles():
    """Against the textbook recursion, started discharged and left to settle."""
    fs, tau = 2e6, 0.3e-3
    comp = generate_composite("bars", PAL50, fs).astype(float)
    a = math.exp(-1.0 / (tau * fs))
    cap, out = 0.0, []
    for frame in range(2):              # one 20 ms field is already 66 time constants
        out = []
        for x in comp:
            cap = a * cap + (1.0 - a) * x
            out.append(x - cap)
    assert np.allclose(ac_couple(comp, fs, tau), out, atol=2e-3)


@pytest.mark.parametrize("std", [PAL50, NTSC60], ids=lambda s: s.name)
@pytest.mark.parametrize("tau_ms", [0.3, 1.0, 3.0])
def test_the_baseline_jumps_at_the_vertical_sync_and_decays_with_tau(std, tau_ms):
    """Black picture: every line after the sync block is the same, so whatever is
    left in the sync tips is the capacitor, and it must decay as exp(-t/tau)."""
    tips = _tips(ac_couple(generate_composite("black", std, FS), FS, tau_ms * 1e-3), std, FS)
    after = tips[std.vsync_lines:]
    assert after[0] > after[-1], "the broad pulses must push the baseline UP"
    line_ms = round(std.line_us * 1e-6 * FS) / FS * 1e3
    n = max(4, int(tau_ms / line_ms))   # one time constant
    # ratio of successive differences: free of the unknown settled level
    ratio = (after[n] - after[2 * n]) / (after[0] - after[n])
    assert -n * line_ms / math.log(ratio) == pytest.approx(tau_ms, rel=0.02)


def test_the_measured_transmitter_shifts_a_few_percent_of_the_sync():
    """tau = 13 ms is what fits the recordings, where the sync tip moves ~3 % of its
    own height across the vertical sync. The model must land there, not at 30 %."""
    comp = ac_couple(generate_composite_color("color_bars", NTSC60, FS), FS, 13e-3)
    tips = _tips(comp, NTSC60, FS)
    jump = (tips[NTSC60.vsync_lines] - tips[-1]) / 0.30
    assert 0.02 < jump < 0.06


@pytest.mark.parametrize("tau_ms", [0.1, 13.0])
def test_the_frame_still_tiles_without_a_step(tau_ms):
    comp = generate_composite_color("color_bars", PAL50, FS).astype(float)
    out = ac_couple(comp, FS, tau_ms * 1e-3)
    droop = np.abs(out).max() / (tau_ms * 1e-3 * FS)    # the most one sample may drift
    assert abs((out[0] - out[-1]) - (comp[0] - comp[-1])) <= 2 * droop
    assert abs(out.mean()) < 1e-9, "a capacitor passes no DC"


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf")])
def test_a_nonsense_time_constant_is_refused(bad):
    with pytest.raises(ValueError):
        VtxEffects(ac_tau_ms=bad)


def test_the_aliasing_check_sees_the_shifted_baseline():
    """The shift adds to the peak excursion; a cached answer for the ideal signal
    must not be handed out for the coupled one."""
    ideal = would_alias("color_bars", PAL50, FS, 7e6)[1]
    coupled = would_alias("color_bars", PAL50, FS, 7e6, vtx=VtxEffects(ac_tau_ms=0.3))[1]
    assert coupled > 1.2 * ideal
    assert would_alias("color_bars", PAL50, FS, 7e6)[1] == ideal


def test_every_drone_gets_it():
    drones = [DroneSpec("color_bars", -9e6), DroneSpec("color_bars", 9e6)]
    args = (drones, PAL50, 30.72e6, 6e6)
    plain = generate_multi_drone_iq(*args).iq
    coupled = generate_multi_drone_iq(*args, vtx=VtxEffects(ac_tau_ms=1.0)).iq
    assert coupled.size == plain.size
    assert not np.allclose(coupled, plain, atol=0.1)


# ---------------------------------- polarity ---------------------------------
def test_inverted_video_mirrors_the_spectrum():
    """The same signal with every frequency on the other side of the carrier."""
    plain = generate_frame_iq("color_bars", PAL50, FS, 7e6).iq
    inverted = generate_frame_iq("color_bars", PAL50, FS, 7e6, vtx=VtxEffects(inverted=True)).iq
    assert np.allclose(inverted, np.conj(plain), atol=1e-5)


def _frequency(iq, fs=FS):
    """Instantaneous frequency, Hz. FM at one sample rate throughout: this is exact."""
    return np.angle(iq * np.conj(np.roll(iq, 1))) * fs / (2 * np.pi)


@pytest.mark.parametrize("inverted", [False, True])
def test_the_sync_tip_is_where_the_option_says(inverted):
    f = _frequency(generate_frame_iq("color_bars", PAL50, FS, 7e6,
                                     vtx=VtxEffects(inverted=inverted)).iq)
    tip = np.median(_tips(f, PAL50, FS))
    assert tip == pytest.approx((f.max() if inverted else f.min()), abs=0.1e6)


# ----------------------------- CCIR 405 pre-emphasis --------------------------
def _gain(hz, lines, fs=FS, n=200_000):
    """Complex gain at one frequency, from a sine through the filter."""
    hz = round(hz * n / fs) * fs / n
    x = np.exp(2j * np.pi * hz / fs * np.arange(n))
    y = preemphasise(x.real, fs, lines)
    return 2 * np.mean(y * np.conj(x)), hz


@pytest.mark.parametrize("lines, r1, c, crossover, low_mhz", [
    (525, 275.8, 3085e-12, 0.7616e6, 2.530),
    (625, 300.0, 1695e-12, 1.512e6, 2.255),
])
def test_it_is_the_network_of_the_recommendation(lines, r1, c, crossover, low_mhz):
    """ITU-R F.405-1 also gives an example network, Table 2: a bridged T of constant 75
    ohms with R1 and C in parallel in the series arm. Amplitude AND phase must be that
    network's, up to the flat loss that sets 0 dB at the crossover frequency."""
    def network(hz):
        z1 = r1 / (1 + 2j * np.pi * hz * r1 * c)
        return 1 / (1 + z1 / 75.0)
    flat = 1 / abs(network(crossover))
    for hz in (10e3, 100e3, crossover, 3e6, 4.43e6, 6e6):
        got, hz = _gain(hz, lines)
        want = network(hz) * flat
        assert abs(got / want) == pytest.approx(1, abs=0.005)
        assert abs(np.angle(got / want, deg=True)) < 0.3
    # Table 1: 1 V of low frequency swings this much where the crossover swings 8 MHz
    assert 8 * abs(_gain(1e3, lines)[0]) == pytest.approx(low_mhz, rel=0.005)


def test_the_line_count_of_the_standard_picks_the_curve():
    lines = {name: std.system_lines for name, std in STANDARDS.items()}
    assert lines == {"PAL50": 625, "PAL625": 625, "NTSC60": 525, "NTSC525": 525}
    comp = generate_composite("bars", NTSC60, FS)
    iq = generate_frame_iq("bars", NTSC60, FS, 5e6, vtx=VtxEffects(preemphasis=True)).iq
    want = preemphasise(comp, FS, 525).astype(float)
    assert np.allclose(_frequency(iq), 5e6 * (want - want.mean()), atol=2e3)


def test_the_overshoot_counts_as_excursion():
    """The edges swing further than the flat signal although its large areas shrink."""
    vtx = VtxEffects(preemphasis=True)
    frame = generate_frame_iq("color_bars100", PAL50, 30e6, 6e6, vtx=vtx)
    peak = would_alias("color_bars100", PAL50, 30e6, 6e6, vtx=vtx)[1]
    assert peak == pytest.approx(np.abs(_frequency(frame.iq, 30e6)).max(), rel=1e-3)


# -------------------------------- sound carrier -------------------------------
def _sound_only(mhz, std=PAL50, fs=FS):
    """The frequency the sound adds: with it minus without it."""
    kw = dict(pattern="color_bars", std=std, fs=fs, deviation_pp_hz=5e6)
    return (_frequency(generate_frame_iq(vtx=VtxEffects(sound_mhz=mhz), **kw).iq, fs)
            - _frequency(generate_frame_iq(**kw).iq, fs))


@pytest.mark.parametrize("std", [PAL50, NTSC60], ids=lambda s: s.name)
@pytest.mark.parametrize("mhz", [6.0, 6.5])
def test_the_subcarrier_is_an_fm_tone(std, mhz):
    s = _sound_only((mhz,), std)
    n = s.size
    z = np.fft.fft(s)
    z[n // 2:] = 0                                      # the analytic signal
    z = np.fft.ifft(z)
    f = np.angle(z * np.conj(np.roll(z, 1))) * FS / (2 * np.pi)
    seam = 1 / (n / FS)                                 # what whole cycles may cost
    assert f.mean() == pytest.approx(mhz * 1e6, abs=seam)
    assert np.ptp(f) / 2 == pytest.approx(25e3, rel=0.02)
    tone = np.abs(np.fft.rfft(f - f.mean())).argmax() * FS / n
    assert tone == pytest.approx(1000, abs=seam)
    assert np.ptp(np.abs(z)) < 0.01 * np.abs(z).mean(), "also across the seam"


@pytest.mark.parametrize("mhz", [(6.0,), (6.5,), (6.0, 6.5)])
def test_its_level_is_that_of_the_datasheet(mhz):
    """RTC6705: 25 to 30 dB below the carrier, measured without video."""
    n, fs = 400_000, 20e6
    iq = fm_modulate(np.zeros(n), fs, 5e6, extra_hz=VtxEffects(sound_mhz=mhz).sound_hz(n, fs))
    power = np.abs(np.fft.fft(iq) / n) ** 2
    f = np.fft.fftfreq(n, 1 / fs)
    carrier = power[np.abs(f) < 1e3].sum()
    for side in (-1, 1):
        for m in mhz:
            got = power[np.abs(f - side * m * 1e6) < 0.15e6].sum()
            assert 10 * math.log10(got / carrier) == pytest.approx(-27.5, abs=0.3)


def test_the_sound_does_not_follow_the_video_deviation():
    sound = VtxEffects(sound_mhz=(6.5,))
    quiet = [would_alias("color_bars", PAL50, FS, dev)[1] for dev in (2e6, 6e6)]
    loud = [would_alias("color_bars", PAL50, FS, dev, vtx=sound)[1] for dev in (2e6, 6e6)]
    assert loud[0] - quiet[0] == pytest.approx(loud[1] - quiet[1]) == pytest.approx(
        2 * 10 ** (-27.5 / 20) * 6.5e6)


def test_it_widens_the_band_the_analog_filter_must_pass():
    sound = VtxEffects(sound_mhz=(6.5,))
    assert video_bandwidth_hz("black", PAL50) == 1.5e6
    assert video_bandwidth_hz("black", PAL50, sound) == pytest.approx(6.525e6)
    frame = generate_frame_iq("black", PAL50, 30e6, 6e6, vtx=sound)
    assert frame.occupied_bw_hz == pytest.approx(2 * (3e6 + 6.525e6))


def test_a_sample_rate_too_low_for_it_is_refused():
    with pytest.raises(ValueError, match="13.05 MSPS"):
        generate_frame_iq("black", PAL50, 13e6, 4e6, vtx=VtxEffects(sound_mhz=(6.5,)))


@pytest.mark.parametrize("value, want", [
    (None, ()), (0, ()), ("0", ()), (False, ()), ([], ()),
    (6.5, (6.5,)), ("6", (6.0,)), ([6.5, 6.0], (6.0, 6.5)), ("6.0,6.5", (6.0, 6.5)),
])
def test_how_a_subcarrier_may_be_written(value, want):
    assert parse_sound(value) == want


@pytest.mark.parametrize("bad", [5.5, "loud", True, [6.5, 6.5], {"a": 1}, float("nan")])
def test_a_subcarrier_nothing_receives_is_refused(bad):
    with pytest.raises(ValueError, match="sound_mhz"):
        parse_sound(bad)


# --------------------------------- all of them --------------------------------
ALL = VtxEffects(ac_tau_ms=13, inverted=True, preemphasis=True, sound_mhz=(6.0, 6.5))


@pytest.mark.parametrize("std", list(STANDARDS.values()), ids=lambda s: s.name)
def test_with_everything_on_the_buffer_still_tiles(std):
    """Two buffers in a row are what the transmitter makes of two periods of the video,
    and the phase comes back to where it started. (That the sound has no seam of its own
    is checked above.)"""
    iq = generate_frame_iq("color_bars", std, FS, 5e6, vtx=ALL).iq
    assert abs(_frequency(iq).mean()) < 1.0
    comp = generate_composite_color("color_bars", std, FS).astype(float)
    assert iq.size == comp.size
    lines = std.system_lines
    once, twice = ALL.apply(comp, FS, lines), ALL.apply(np.tile(comp, 2), FS, lines)
    assert np.allclose(twice, np.tile(once, 2), atol=1e-9)


def test_every_drone_gets_its_effects():
    drones = [DroneSpec("color_bars", -9e6), DroneSpec("bars", 9e6, level_db=-6)]
    got = generate_multi_drone_iq(drones, PAL50, 40e6, 5e6, vtx=ALL).iq
    want = sum(10 ** (d.level_db / 20) * np.exp(2j * np.pi * d.offset_hz / 40e6 * np.arange(got.size))
               * generate_frame_iq(d.pattern, PAL50, 40e6, 5e6, vtx=ALL).iq for d in drones)
    assert np.allclose(got, want / np.abs(want).max(), atol=1e-4)


# ------------------------------ YAML scenarios -----------------------------
def _scenario(**signal):
    return {"name": "t", "type": "static", "signal": signal,
            "static": {"freq_mhz": 5800, "hold_s": 0.01}}


def test_a_scenario_without_the_field_keeps_it_off():
    assert SignalParams.from_dict({}).vtx == VtxEffects()
    assert SignalParams.from_dict({"ac_tau_ms": None}).vtx == VtxEffects()


@pytest.mark.parametrize("bad", [-5, "soon", float("nan")])
def test_a_bad_value_is_named_when_the_scenario_loads(bad):
    with pytest.raises(ValueError, match="ac_tau_ms"):
        validate_scenario(_scenario(ac_tau_ms=bad))


@pytest.mark.parametrize("field, bad", [
    ("inverted", "false"), ("inverted", 1), ("preemphasis", "ccir"), ("sound_mhz", 5.5)])
def test_a_bad_switch_is_named_when_the_scenario_loads(field, bad):
    """bool("false") is True: text must not turn an effect on."""
    with pytest.raises(ValueError, match=field):
        validate_scenario(_scenario(**{field: bad}))


def test_a_scenario_round_trips_all_of_them():
    assert VtxEffects.from_dict(ALL.to_dict()) == ALL
    assert SignalParams.from_dict(ALL.to_dict()).vtx == ALL
    off = {"inverted": None, "preemphasis": None, "sound_mhz": None}
    assert SignalParams.from_dict(off).vtx == VtxEffects()


class _Recorder(NullSink):
    def start(self, iq_int16):
        self.buffer = iq_int16
        super().start(iq_int16)


def test_a_scenario_puts_it_on_air():
    validate_scenario(_scenario(ac_tau_ms="13"))
    sink = _Recorder(TxConfig(fs=FS, freq_hz=0.0))
    ScenarioRunner(sink, load_band_table()).run(
        _scenario(ac_tau_ms="13"), stop=threading.Event())
    want = generate_frame_iq("color_bars", PAL50, FS, 7e6, vtx=VtxEffects(ac_tau_ms=13))
    assert np.array_equal(sink.buffer, to_int16_iq(want.iq))


# ----------------------------------- CLI -----------------------------------
def _read_iq(path):
    raw = np.fromfile(path, dtype=np.int16)
    return raw[0::2] + 1j * raw[1::2]


def test_gen_writes_it(tmp_path, capsys):
    out = tmp_path / "ac.iq"
    assert cli.main(["--lang", "en", "gen", "--ac-tau-ms", "13", "--out", str(out)]) == 0
    assert "AC coupling: 13 ms" in capsys.readouterr().out
    want = generate_frame_iq("color_bars", PAL50, FS, 6e6, vtx=VtxEffects(ac_tau_ms=13))
    assert np.array_equal(_read_iq(out), to_int16_iq(want.iq))


def test_the_flag_overrides_a_scenario_file(tmp_path):
    """A flag that parses and is then ignored reads as a setting that applied."""
    path = tmp_path / "s.yaml"
    path.write_text("type: static\nsignal: {ac_tau_ms: 5}\n"
                    "static: {freq_mhz: 5800, hold_s: 0.01}\n", encoding="utf-8")

    def run(*extra):
        out = tmp_path / "tx.iq"
        assert cli.main(["tx", "--backend", "file", "--scenario", str(path),
                         "--out", str(out), *extra]) == 0
        return _read_iq(out)

    def want(tau):
        return to_int16_iq(generate_frame_iq("color_bars", PAL50, FS, 7e6,
                                             vtx=VtxEffects(ac_tau_ms=tau)).iq)
    assert np.array_equal(run(), want(5))
    assert np.array_equal(run("--ac-tau-ms", "1"), want(1))
    assert np.array_equal(run("--ac-tau-ms", "0"), want(0))


@pytest.mark.parametrize("cmd", [["gen"], ["tx"], ["bench-tx"], ["latency", "--port", "X"]])
def test_every_command_that_makes_a_signal_takes_it(cmd):
    parser = cli.build_parser()
    assert parser.parse_args(cmd).ac_tau_ms is None
    assert parser.parse_args(cmd + ["--ac-tau-ms", "13"]).ac_tau_ms == 13.0
    with pytest.raises(SystemExit):
        parser.parse_args(cmd + ["--ac-tau-ms", "-1"])


FLAGS = ["--ac-tau-ms", "13", "--inverted", "--preemphasis", "--sound-mhz", "6.0,6.5"]


def test_gen_writes_all_of_them(tmp_path, capsys):
    out = tmp_path / "all.iq"
    assert cli.main(["--lang", "en", "gen", *FLAGS, "--out", str(out)]) == 0
    said = capsys.readouterr().out
    for line in ("Inverted video", "CCIR 405", "Sound subcarrier: 6.0 + 6.5 MHz, -27.5 dBc"):
        assert line in said
    want = generate_frame_iq("color_bars", PAL50, FS, 6e6, vtx=ALL)
    assert np.array_equal(_read_iq(out), to_int16_iq(want.iq))


def test_the_flags_switch_a_scenario_both_ways(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text("type: static\nsignal: {inverted: true, preemphasis: true, sound_mhz: 6.5}\n"
                    "static: {freq_mhz: 5800, hold_s: 0.01}\n", encoding="utf-8")

    def run(*extra):
        out = tmp_path / "tx.iq"
        assert cli.main(["tx", "--backend", "file", "--scenario", str(path),
                         "--out", str(out), *extra]) == 0
        return _read_iq(out)

    def want(**kw):
        return to_int16_iq(generate_frame_iq("color_bars", PAL50, FS, 7e6,
                                             vtx=VtxEffects(**kw)).iq)
    assert np.array_equal(run(), want(inverted=True, preemphasis=True, sound_mhz=(6.5,)))
    assert np.array_equal(run("--no-inverted", "--no-preemphasis", "--sound-mhz", "0"), want())
    assert np.array_equal(run("--no-preemphasis", "--sound-mhz", "6"),
                          want(inverted=True, sound_mhz=(6.0,)))


@pytest.mark.parametrize("cmd", [["gen"], ["tx"], ["bench-tx"], ["latency", "--port", "X"]])
def test_every_command_takes_every_effect(cmd):
    parser = cli.build_parser()
    assert cli._vtx_from_args(parser.parse_args(cmd)) == VtxEffects()
    assert cli._vtx_from_args(parser.parse_args(cmd + FLAGS)) == ALL
    with pytest.raises(SystemExit):
        parser.parse_args(cmd + ["--sound-mhz", "5.5"])
