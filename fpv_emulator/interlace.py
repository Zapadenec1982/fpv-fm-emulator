"""Interlaced composite video with the timing of the broadcast standards.

The progressive standards in video.py are built from lines of a whole number of
samples and one solid vertical pulse: enough to be recognised, and short enough for
any buffer. A decoder that checks what it receives wants more: two fields half a line
apart, equalising and serrated pulses, and a subcarrier in its exact ratio to the line
rate. This module makes that signal.

Time is continuous here. Every edge is computed at its exact place and then sampled,
so a line need not be a whole number of samples; only the whole LOOP has to be — the
number of frames after which the subcarrier phase and PAL's V switch repeat (4 in PAL,
2 in NTSC). Rounding that length to a sample changes every frequency by less than one
part per million together, and leaves all their ratios exact.

Numbers: ITU-R BT.470-6 (tables 1-1 and 2) and SMPTE 170M, cross-checked with the
tables in OnAir-SDR (core/src/atv/atv_std.cpp) and AnalG3N (sdr/cvbs/cvbs_std.h).
Only the numbers come from there; the code is this project's own.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional, Tuple

import numpy as np

#: A picture for one frame: luma, and chroma U and V or None for a black and white
#: one. Arrays of rows x columns, luma 0..1, rows from top to bottom of the FRAME.
Picture = Tuple[np.ndarray, Optional[np.ndarray], Optional[np.ndarray]]


@dataclass(frozen=True)
class Interlace:
    """What an interlaced standard has on top of VideoStandard. Times in us, counted
    from the leading edge of the line sync unless said otherwise."""

    frames: int                 # frames until the subcarrier and V switch repeat
    cycles: int                 # subcarrier cycles in that many frames, exactly
    first_line: Tuple[int, int]  # picture's first line in each field (lines from 1)
    equalising: int             # equalising pulses before and after the broad ones
    broad: int                  # broad pulses per field
    broad_start: Tuple[int, int]  # first broad pulse of each field, half lines from 0
    equalising_us: float
    broad_us: float
    burst_start_us: float
    burst_cycles: int
    burst_level: float          # burst amplitude as a share of black to white
    sync_rise_us: float         # 10 to 90 %
    blank_rise_us: float
    half_line_picture: bool     # 625: the picture starts and ends with half a line


#: 625/50. Subcarrier (1135/4 + 1/625) * 15625 = 4 433 618.75 Hz: the 1/625 is the
#: 25 Hz offset that makes the dot pattern crawl instead of standing still.
PAL_625 = Interlace(
    frames=4, cycles=709_379, first_line=(23, 336),
    equalising=5, broad=5, broad_start=(0, 625),
    equalising_us=2.35, broad_us=27.3,
    burst_start_us=5.6, burst_cycles=10, burst_level=3 / 14,
    sync_rise_us=0.2, blank_rise_us=0.3, half_line_picture=True,
)

#: 525/59.94. Subcarrier 455/2 times the line rate = 3 579 545.45 Hz.
NTSC_525 = Interlace(
    frames=2, cycles=238_875, first_line=(22, 285),
    equalising=6, broad=6, broad_start=(6, 531),
    equalising_us=2.3, broad_us=27.1,
    burst_start_us=5.3, burst_cycles=9, burst_level=0.2,
    sync_rise_us=0.14, blank_rise_us=0.14, half_line_picture=False,
)

# a raised-cosine edge takes this many times its 10-90 % rise time from end to end
_EDGE = 1.0 / 0.59
#: chroma bandwidth of the encoder, -3 dB (BT.470: 1.3 MHz)
_CHROMA_BW_HZ = 1.3e6


def loop_samples(std, fs: float) -> int:
    """Samples in the loop: after that many the signal repeats exactly."""
    return int(round(std.interlace.frames * std.total_lines * std.line_us * 1e-6 * fs))


def _edge(t: np.ndarray, rise: float) -> np.ndarray:
    """A step at t = 0 with the given 10-90 % rise time."""
    x = np.clip(t / (rise * _EDGE), -0.5, 0.5)
    return 0.5 + 0.5 * np.sin(np.pi * x)


def _pulse_type(ilc: Interlace, half_lines: int, h: int) -> str:
    """What sync pulse starts at half line h of the frame."""
    for start in ilc.broad_start:
        d = (h - start + ilc.equalising) % half_lines
        if d < 2 * ilc.equalising + ilc.broad:
            inside = ilc.equalising <= d < ilc.equalising + ilc.broad
            return "broad" if inside else "equalising"
    return "none" if h % 2 else "line"


def _has_burst(std, frame: int, line: int) -> bool:
    if std.name.startswith("PAL"):
        # Nine lines without a burst in each field, placed so that the burst before
        # and after the gap always has the same phase: the gap moves by a line from
        # frame to frame, because the V switch does.
        odd = frame % 2
        return not (line <= 6 - odd or 310 + odd <= line <= 318 + odd or line >= 622 + odd)
    # NTSC: on every line that begins with an ordinary sync pulse
    return _pulse_type(std.interlace, 2 * std.total_lines, 2 * (line - 1)) == "line"


def fft_length(n: int) -> int:
    """The smallest product of 2, 3 and 5 from n up; a large prime factor is slow."""
    best = 2 ** math.ceil(math.log2(n))
    for odd in (3 ** a * 5 ** b for a in range(4) for b in range(4)):
        best = min(best, odd * 2 ** max(0, math.ceil(math.log2(n / odd))))
    return best


def limit_chroma(c: np.ndarray, rate_hz: float) -> np.ndarray:
    """Gaussian low-pass along the rows, as an encoder has before its modulator."""
    cols = c.shape[1]
    # Mirrored at both ends, so there is no step at the edges of the picture. 1 us is ten
    # sigma of the filter; the rest of the padding makes the length quick to transform.
    margin = min(cols, int(1e-6 * rate_hz) + 1)
    n = fft_length(cols + 2 * margin)
    mirror = c[:, ::-1]
    gap = np.zeros((c.shape[0], n - cols - 2 * margin), c.dtype)
    padded = np.concatenate([c, mirror[:, :margin], gap, mirror[:, cols - margin:]], axis=1)
    f = np.fft.rfftfreq(n, 1.0 / rate_hz)
    gain = (0.5 ** (0.5 * (f / _CHROMA_BW_HZ) ** 2)).astype(c.dtype)
    return np.fft.irfft(np.fft.rfft(padded, axis=1) * gain, n, axis=1)[:, :cols]


@dataclass(frozen=True)
class _FrameMap:
    """One frame of the loop without its picture, and where the picture goes.

    Everything here depends on the standard and the rate only. A video needs it 25 times
    a second with a new picture each time, so it is computed once; see _frame_map().
    """

    base: np.ndarray        # sync, burst and blanking, volts
    active: np.ndarray      # samples that carry the picture
    pixel: np.ndarray       # for each of them, the picture's element on its left...
    share: np.ndarray       # ...and how much of the next one to take
    gain_y: np.ndarray      # volts per unit of luma, 0 in the blanking
    gain_u: np.ndarray      # the same times the subcarrier; None without colour
    gain_v: np.ndarray


# one loop of one standard; about 25 bytes per sample
@lru_cache(maxsize=4)
def _frame_map(std, fs: float, frame: int, rows: int, cols: int, colour: bool,
               burst: bool) -> _FrameMap:
    ilc: Interlace = std.interlace
    total = loop_samples(std, fs)
    frame_us = std.total_lines * std.line_us
    half_us = std.line_us / 2
    # sample k is at k / total of the loop; the frame owns those from its first instant
    first = -(-frame * total // ilc.frames)
    last = -(-(frame + 1) * total // ilc.frames)
    k = np.arange(first, last)
    t = (k * ilc.frames - frame * total) / total * frame_us       # us into the frame
    step = ilc.frames * frame_us / total
    out = np.full(k.size, std.blank_level)

    def span(a: float, b: float) -> slice:
        """The samples between two instants, us into the frame."""
        lo, hi = np.ceil((np.array([a, b]) - t[0]) / step).astype(int)
        return slice(max(lo, 0), min(max(hi, 0), k.size))

    # -- sync: one pulse per line, or per half line around the vertical sync. One more
    # on either side, because an edge belongs partly to the neighbouring frame.
    half_lines = 2 * std.total_lines
    widths = {"line": std.sync_us, "equalising": ilc.equalising_us, "broad": ilc.broad_us}
    depth = std.sync_level - std.blank_level
    for h in range(-1, half_lines + 1):
        kind = _pulse_type(ilc, half_lines, h % half_lines)
        if kind == "none":
            continue
        t0, w = h * half_us, widths[kind]
        s = span(t0 - ilc.sync_rise_us, t0 + w + ilc.sync_rise_us)
        out[s] += depth * (_edge(t[s] - t0, ilc.sync_rise_us)
                           - _edge(t[s] - t0 - w, ilc.sync_rise_us))

    # -- subcarrier: whole cycles per loop, so its phase is exact integer arithmetic
    phase = 2 * np.pi * (k * ilc.cycles % total) / total
    sc_sin, sc_cos = np.sin(phase), np.cos(phase)
    pal = std.name.startswith("PAL")

    def v_sign(line: int) -> float:
        return 1.0 if not pal or (frame * std.total_lines + line) % 2 else -1.0

    if colour or burst:
        amp = ilc.burst_level * (std.white_level - std.black_level)
        length = ilc.burst_cycles / std.color_subcarrier_hz * 1e6
        for line in range(1, std.total_lines + 1):
            if not _has_burst(std, frame, line):
                continue
            t0 = (line - 1) * std.line_us + ilc.burst_start_us
            s = span(t0 - 0.3, t0 + length + 0.3)
            envelope = _edge(t[s] - t0, 0.3) - _edge(t[s] - t0 - length, 0.3)
            # 180 degrees in NTSC, 180 -+ 45 in PAL: it tells the receiver the V sign
            angle = np.pi - (v_sign(line) * np.pi / 4 if pal else 0.0)
            out[s] += amp * envelope * (np.cos(angle) * sc_sin[s] + np.sin(angle) * sc_cos[s])

    # -- picture: even rows of the frame in the first field, odd rows in the second
    a0, a1 = _active_us(std)
    where, window, left, share, sign = [], [], [], [], []
    for row in range(rows):
        line = ilc.first_line[row % 2] + row // 2
        t0 = (line - 1) * std.line_us
        begin, end = a0, a1
        if ilc.half_line_picture and row == 0:
            begin += half_us                            # line 23: second half only
        if ilc.half_line_picture and row == rows - 1:
            end -= half_us                              # line 623: first half only
        s = span(t0 + begin - ilc.blank_rise_us, t0 + end + ilc.blank_rise_us)
        x = t[s] - t0
        at = np.clip((x - a0) / (a1 - a0) * cols - 0.5, 0, cols - 1)    # in columns
        col = np.minimum(at.astype(int), max(cols - 2, 0))
        where.append(np.arange(s.start, s.stop))
        window.append(_edge(x - begin, ilc.blank_rise_us) - _edge(x - end, ilc.blank_rise_us))
        left.append(row * cols + col)
        share.append(at - col)
        sign.append(np.full(x.size, v_sign(line)))
    active, window = np.concatenate(where), np.concatenate(window)
    out[active] += window * (std.black_level - std.blank_level)
    gain = window * (std.white_level - std.black_level)

    def keep(x):
        return x.astype(np.float32)
    return _FrameMap(
        base=keep(out), active=active.astype(np.int32),
        pixel=np.concatenate(left).astype(np.int32), share=keep(np.concatenate(share)),
        gain_y=keep(gain),
        gain_u=keep(gain * sc_sin[active]) if colour else None,
        gain_v=keep(gain * sc_cos[active] * np.concatenate(sign)) if colour else None)


def _active_us(std) -> Tuple[float, float]:
    """Where the picture begins and ends in a line, us from its sync edge."""
    return std.sync_us + std.back_porch_us, std.line_us - std.front_porch_us


def render_frame(std, fs: float, frame: int, picture: Picture, burst: bool) -> np.ndarray:
    """The samples of one frame, volts (float32). Frame numbers may go past the loop,
    so a video of any length is render_frame() for 0, 1, 2 and so on."""
    luma, u, v = picture
    rows, cols = luma.shape
    colour = u is not None
    m = _frame_map(std, fs, frame % std.interlace.frames, rows, cols, colour, burst)

    def sampled(plane: np.ndarray) -> np.ndarray:
        p = plane.astype(np.float32, copy=False).ravel()
        left = p[m.pixel]
        return left + m.share * (p[m.pixel + 1] - left)

    value = m.gain_y * sampled(luma)
    if colour:
        a0, a1 = _active_us(std)
        rate = cols / ((a1 - a0) * 1e-6)
        value += m.gain_u * sampled(limit_chroma(u, rate))
        value += m.gain_v * sampled(limit_chroma(v, rate))
    out = m.base.copy()
    out[m.active] += value
    return out


def interlaced_composite(std, fs: float, picture: Callable[[int], Picture],
                         burst: bool, frames: Optional[int] = None) -> np.ndarray:
    """Composite video in volts (float32), by default one whole loop.

    ``picture(i)`` gives the picture of frame i. A loop of loop_samples() samples
    tiles seamlessly; any other number of frames does not.
    """
    n = std.interlace.frames if frames is None else frames
    return np.concatenate([render_frame(std, fs, i, picture(i), burst) for i in range(n)])
