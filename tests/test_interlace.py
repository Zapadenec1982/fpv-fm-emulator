"""PAL625 and NTSC525: is it the signal the broadcast standards describe?

Everything is measured on the finished waveform — edges, pulse widths, burst phases —
and compared with the numbers of ITU-R BT.470-6 and SMPTE 170M written out here, not
with the tables the generator works from.
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import cli
from fpv_emulator.interlace import interlaced_composite
from fpv_emulator.signal_gen import (
    DroneSpec,
    generate_frame_iq,
    generate_multi_drone_iq,
    would_alias,
)
from fpv_emulator.video import (
    NTSC525,
    PAL625,
    generate_composite,
    generate_composite_color,
    get_standard,
)

FS = 20e6
BOTH = pytest.mark.parametrize("std", [PAL625, NTSC525], ids=lambda s: s.name)


def _crossings(v, level, rising):
    """Where the signal crosses a level, in samples, interpolated between two."""
    s = v - level
    if not rising:
        s = -s
    i = np.flatnonzero((s[:-1] < 0) & (s[1:] >= 0))
    return i + s[i] / (s[i] - s[i + 1])


def _sync_pulses(std, fs=FS, frames=None):
    """(start, width) of every sync pulse in us, over a black picture. The waveform is
    rolled so that no pulse straddles its ends."""
    v = generate_composite("black", std, fs).astype(float)
    us = std.loop_period_s * 1e6 / v.size
    roll = int(10 / us)                 # the first sync edge lies exactly at time 0
    v = np.roll(v, roll)
    level = std.sync_level / 2
    start, end = _crossings(v, level, False), _crossings(v, level, True)
    assert start.size == end.size
    return (start - roll) * us, (end - start) * us


# ----------------------------------- timing ----------------------------------
@pytest.mark.parametrize("std, line_hz, field_hz, counts, widths", [
    # per frame: (ordinary, equalising, broad) pulses and their widths in us
    (PAL625, 15_625.0, 50.0, (610, 20, 10), (4.7, 2.35, 27.3)),
    (NTSC525, 15_734.266, 59.94006, (507, 24, 12), (4.7, 2.3, 27.1)),
], ids=["PAL625", "NTSC525"])
@pytest.mark.parametrize("fs", [13.5e6, 20e6])
def test_every_sync_pulse_is_there_and_in_place(std, line_hz, field_hz, counts, widths, fs):
    start, width = _sync_pulses(std, fs)
    broad = width > 15
    equalising = width < 3.5
    line = ~broad & ~equalising
    frames = std.loop_frames
    assert (line.sum(), equalising.sum(), broad.sum()) == tuple(n * frames for n in counts)
    for kind, want in zip((line, equalising, broad), widths):
        assert width[kind] == pytest.approx(want, abs=0.02)
    # all of them on one grid of half lines, though no line is a whole number of samples
    half = 0.5e6 / line_hz
    assert np.abs(start / half - np.round(start / half)).max() * half < 0.01
    # the two fields are equally long: the half-line offset that makes the interlace
    first = start[broad].reshape(2 * frames, -1)[:, 0]
    assert np.diff(first) == pytest.approx(1e6 / field_hz, abs=0.01)
    assert (np.round(np.diff(first) / half) % 2 == 1).all()


@BOTH
def test_the_levels_are_those_of_the_standard(std):
    v = generate_composite("white", std, FS)
    sync, white = -0.3, 0.7
    if std is NTSC525:
        sync, white = -40 / 140, 100 / 140
    assert v.min() == pytest.approx(sync, abs=1e-3)
    assert np.percentile(v, 90) == pytest.approx(white, abs=1e-3)


@BOTH
def test_the_loop_closes(std):
    """The frame after the loop is the first one again, subcarrier and V switch
    included, and no shorter loop would do."""
    total = generate_composite_color("color_bars", std, FS).size
    assert total == std.loop_samples(FS) == round(std.loop_period_s * FS)
    again = generate_composite_color("color_bars", std, FS, frames=std.loop_frames + 1)
    n = again.size - total
    assert np.allclose(again[total:], again[:n], atol=1e-5)
    for frame in range(1, std.loop_frames):
        at = -(-frame * total // std.loop_frames)
        assert not np.allclose(again[at:at + 100_000], again[:100_000], atol=0.1)


def test_rounding_the_loop_costs_less_than_a_millionth():
    for std in (PAL625, NTSC525):
        for fs in (13.5e6, 15.36e6, 20e6, 30.72e6):
            assert std.loop_samples(fs) / fs == pytest.approx(std.loop_period_s, rel=1e-6)


# ---------------------------------- colour -----------------------------------
def _bursts(std, hz):
    """{(frame, line): phasor of its burst against a free-running sin(2 pi hz t)}."""
    v = generate_composite("black", std, FS, color_burst=True).astype(float)
    t = np.arange(v.size) * (std.loop_period_s / v.size)
    mixed = v * np.exp(-2j * np.pi * hz * t)
    out = {}
    start = 5.6e-6 if std is PAL625 else 5.3e-6
    for n in range(std.total_lines * std.loop_frames):
        t0 = n * std.line_us * 1e-6 + start + 0.3e-6
        a = int(t0 * FS)
        # seven whole cycles of the subcarrier, well inside the burst
        b = a + int(round(7 / std.color_subcarrier_hz * FS))
        z = 2j * np.mean(mixed[a:b])            # sin(wt) -> phasor 1
        if abs(z) > 0.05:
            out[n // std.total_lines, n % std.total_lines + 1] = z
    return out


def test_pal_subcarrier_has_the_25_hz_offset_and_the_swinging_burst():
    """Against an oscillator at exactly 4 433 618.75 Hz every burst of 160 ms sits at
    +135 or -135 degrees. Without the 25 Hz the phase would turn by four cycles."""
    bursts = _bursts(PAL625, 4_433_618.75)
    for (frame, line), z in bursts.items():
        want = 135 if (frame * 625 + line) % 2 else -135
        error = np.angle(z * np.exp(-1j * np.radians(want)), deg=True)
        assert abs(error) < 3, f"frame {frame} line {line}"
        assert abs(z) == pytest.approx(0.15, abs=0.01)


def test_pal_burst_gap_moves_with_the_v_switch():
    """BT.470-6: nine lines per field without a burst, in a sequence of four fields."""
    bursts = _bursts(PAL625, 4_433_618.75)
    gone = [{line for line in range(1, 626) if (f, line) not in bursts} for f in range(4)]
    even = set(range(1, 7)) | set(range(310, 319)) | {622, 623, 624, 625}
    odd = set(range(1, 6)) | set(range(311, 320)) | {623, 624, 625}
    assert gone == [even, odd, even, odd]


def test_ntsc_has_exactly_227_and_a_half_cycles_per_line():
    bursts = _bursts(NTSC525, 227.5 * 4.5e6 / 286)
    assert len(bursts) == 2 * 507
    for (frame, line), z in bursts.items():
        assert abs(np.angle(-z, deg=True)) < 3, f"frame {frame} line {line}"
        assert abs(z) == pytest.approx(20 / 140, abs=0.01)


# ---------------------------------- picture ----------------------------------
@BOTH
def test_the_rows_go_to_the_right_lines(std):
    """Every row a grey of its own: read the lines back and find row 0 on the first
    line of field one, row 1 on the first line of field two, half a line lower."""
    rows = std.active_lines
    level = np.linspace(0.1, 1.0, rows)
    luma = np.repeat(level[:, None], 64, axis=1)
    v = interlaced_composite(std, FS, lambda i: (luma, None, None), False, frames=1)
    us = std.loop_period_s * 1e6 / std.loop_samples(FS)
    first = (23, 336) if std is PAL625 else (22, 285)
    for row in range(rows):
        line = first[row % 2] + row // 2
        for side, at in ((0, 20.0), (1, 50.0)):         # us after the sync: left, right
            got = v[int(((line - 1) * std.line_us + at) / us)]
            # 625 lines: line 23 carries only its second half, line 623 only its first
            blank = std is PAL625 and (row, side) in ((0, 0), (rows - 1, 1))
            want = 0.0 if blank else level[row] * std.white_level
            assert got == pytest.approx(want, abs=0.003), f"row {row} line {line}"


@BOTH
def test_an_edge_stands_still_from_line_to_line(std):
    """No line is a whole number of samples at 20 MSPS in NTSC; the picture must not
    show it as a ragged edge."""
    luma = np.zeros((std.active_lines, 1000))
    luma[:, 500:] = 1.0
    v = interlaced_composite(std, FS, lambda i: (luma, None, None), False, frames=1).astype(float)
    us = std.loop_period_s * 1e6 / std.loop_samples(FS)
    at = _crossings(v, std.white_level / 2, True) * us
    in_line = at % std.line_us
    middle = in_line[np.abs(in_line - 36.5) < 1.0]
    # in 625 lines the two half lines end or begin before the edge
    assert middle.size == std.active_lines - (2 if std is PAL625 else 0)
    assert np.ptp(middle) < 0.01, "more than 10 ns of jitter, a fifth of a sample"


# ------------------------------- where it is used ----------------------------
def test_the_progressive_standards_stay_the_default():
    assert get_standard("PAL").name == "PAL50" and get_standard("NTSC").name == "NTSC60"
    assert cli.build_parser().parse_args(["gen"]).standard == "PAL50"
    assert get_standard("pal625") is PAL625


def test_gen_writes_the_whole_loop(tmp_path, capsys):
    out = tmp_path / "a.iq"
    assert cli.main(["--lang", "en", "gen", "--standard", "NTSC525", "--sample-rate", "13.5e6",
                     "--out", str(out)]) == 0
    assert out.stat().st_size == 4 * NTSC525.loop_samples(13.5e6)
    assert "33.37 ms/frame" in capsys.readouterr().out


def test_two_interlaced_drones_fill_one_loop():
    iq = generate_multi_drone_iq([DroneSpec("bars", -7e6), DroneSpec("white", 7e6)],
                                 NTSC525, 30.72e6, 6e6).iq
    assert iq.size == NTSC525.loop_samples(30.72e6)


def test_the_quick_look_at_the_excursion_agrees_with_the_signal():
    """The GUI asks one frame how far the carrier swings; the loop must not swing further."""
    quick = would_alias("color_bars", NTSC525, 18e6, 6e6)[1]
    frame = generate_frame_iq("color_bars", NTSC525, 18e6, 6e6)
    true = np.abs(np.angle(frame.iq[1:] * np.conj(frame.iq[:-1]))).max() * 18e6 / (2 * np.pi)
    assert quick == pytest.approx(true, rel=0.01)
