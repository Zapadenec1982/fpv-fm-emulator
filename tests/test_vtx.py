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
from fpv_emulator.fm import to_int16_iq
from fpv_emulator.scenarios import ScenarioRunner, SignalParams
from fpv_emulator.signal_gen import (
    DroneSpec,
    generate_frame_iq,
    generate_multi_drone_iq,
    would_alias,
)
from fpv_emulator.video import NTSC60, PAL50, generate_composite, generate_composite_color
from fpv_emulator.vtx import VtxEffects, ac_couple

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
