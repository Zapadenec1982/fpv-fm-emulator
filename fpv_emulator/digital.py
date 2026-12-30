"""A digital video link like DJI's, as a test signal: OFDM with random data.

No picture travels in it. It has the physical marks a scanner can measure — subcarrier
spacing, symbol period, cyclic prefix, width, the share of time on the air and the one
symbol that comes back unchanged — and nothing else: no DroneID, no Remote ID, nothing a
real controller would answer.

What was measured — by the scanner this mode is made to test, on public RFUAV recordings
and one live drone heard at 5738–5814 MHz — and what is assumed here:

==================  ============================  ==============================
                    dji15 (O3, FPV Combo)          dji30 (O4, Avata 2)
==================  ============================  ==============================
spacing             15 kHz (measured)              30 kHz (measured)
symbol period       71.43 µs, 7 per 0.5 ms         35.71 µs, 7 per 0.25 ms
                    (measured)                     (measured)
cyclic prefix       ≈ 4.76 µs (measured)           ≈ 2.38 µs (measured)
width               9.5 / 18 / 36 MHz (measured)   10.9 / 18 / 36.4 / 46 MHz
                                                   (measured)
on the air          73–79 % (measured);            ≈ 20 %, in bursts (measured);
                    here 75 %: 3 slots of every    here a 0.5 ms burst every
                    4 (assumed)                    2.5 ms (assumed)
repeated symbol     one of 7 every 0.5 ms,         every 2.5, 5, 7.5 ms (measured);
                    the whole width (measured);    here the first of each burst
                    here the first of each slot    (assumed)
                    (assumed)
subcarriers         QPSK (assumed)                 QPSK (assumed)
==================  ============================  ==============================

The prefix is split as evenly as whole samples allow, the remainder on the first symbol
of a slot (LTE splits it 5.2 / 4.7 µs the same way). Every frame ends in silence, so
frames made one after the other join without a seam at any sample rate.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, Mapping, Optional, Tuple

import numpy as np

from .fm import INT16_SCALE
from .i18n import t

#: The analog FM video, what every scenario sends unless told otherwise.
FM = "fm"

#: Level of the subcarriers while a burst is on, RMS of I+Q in to_int16_iq() units: half
#: the FM carrier (-6 dB), so 4x the RMS still fits int16. The envelope of OFDM is
#: Rayleigh: it passes 4x its RMS in exp(-16) = 1e-7 of the samples. A quarter (0.13.0)
#: kept 18 dB in hand where 12 do, and went out 12 dB under the FM video.
BURST_RMS = INT16_SCALE / 2

#: A loop shorter than this would bring the random data back often enough for a scanner
#: to take it for a repeat the real link does not have.
MIN_LOOP_S = 0.020

#: Width over sample rate that still leaves the band edges inside the file.
MAX_WIDTH_OF_FS = 0.9


@dataclass(frozen=True)
class LinkProfile:
    name: str
    spacing_hz: float       # subcarrier spacing
    slot_s: float           # 7 symbols with their prefixes
    frame_s: float          # one period of on and off
    on_slots: int           # slots sent at the start of every frame, the rest is silence
    ref_every_slot: bool    # the repeated symbol opens every slot, or only a burst
    widths_mhz: Tuple[float, ...]
    #: band -> (widest width, centres), narrowest first; a wider link is not sent there
    channels_mhz: Mapping[str, Tuple[Tuple[float, Tuple[float, ...]], ...]]

    @property
    def duty(self) -> float:
        return self.on_slots * self.slot_s / self.frame_s

    @property
    def symbol_s(self) -> float:
        return self.slot_s / 7

    @property
    def useful_s(self) -> float:
        return 1.0 / self.spacing_hz

    @property
    def repeat_s(self) -> float:
        """How soon the repeated symbol comes back."""
        return self.slot_s if self.ref_every_slot else self.frame_s


#: Bands of the links, as the GUI names them (GHz); the first is the one it opens with.
LINK_BANDS = ("5.8", "2.4", "5.1")

#: Where the channels come from, read on 2026-12-30. That a measured width of up to 18 MHz
#: is DJI's «10» or «20 MHz», and a wider one «40» or «60 MHz», is inferred.
#:
#: 5.8 GHz: the «Channels Info» DJI publishes for the O3 Air Unit (FCC/SRRC/CE) and for the
#: O4 Air Unit family (the same in every region): dji.com/support/product/o3-air-unit and
#: dji.com/my/support/product/o4-air-unit. It gives none for the bands below, nor for its
#: racing mode.
#:
#: 2.4 GHz, narrow: where recordings of an Air 3S (O4) had the video, in
#: github.com/huangjiansheng321-cloud/dji-drone-ocusync-research. For the O3 they are
#: assumed; the O3 Air Unit itself only receives there, an Air 2S or a Mavic 3 transmits.
#:
#: 2.4 GHz, wide, and 5.1 GHz: no recording gave a centre, so it is the middle of the range
#: certified with the FCC for the Avata 2 and the Mini 4 Pro (fccid.io/SS3-QF3W4K23 and
#: SS3-MT4MFVD23): 2422.5-2452.5 and 2432.5-2442.5, 5170-5230 MHz. Which width a range
#: belongs to is inferred. 5.1 GHz has no 60 MHz mode, and only the O4 uses it.
_AIR3S_2G4 = (2420.5, 2440.5, 2460.5)
LINKS: Dict[str, LinkProfile] = {
    "dji15": LinkProfile("dji15", 15e3, 0.5e-3, 2.0e-3, 3,
                         True, (9.5, 18.0, 36.0),
                         {"5.8": ((20.0, (5768.5, 5804.5, 5839.5)), (60.0, (5794.5,))),
                          "2.4": ((20.0, _AIR3S_2G4), (60.0, (2437.5,)))}),
    "dji30": LinkProfile("dji30", 30e3, 0.25e-3, 2.5e-3, 2,
                         False, (10.9, 18.0, 36.4, 46.0),
                         {"5.8": ((20.0, (5768.5, 5789.5, 5814.5)), (60.0, (5794.5,))),
                          "2.4": ((20.0, _AIR3S_2G4), (60.0, (2437.5,))),
                          "5.1": ((40.0, (5200.0,)),)}),
}

#: What the "link" setting takes, the FM video first.
LINK_NAMES = (FM, *LINKS)


def link_label(name: str) -> str:
    """The link as a person reads it."""
    return {FM: t("Analog FM video"),
            "dji15": t("DJI-like OFDM, 15 kHz (O3)"),
            "dji30": t("DJI-like OFDM, 30 kHz (O4)")}[name]


def link_channels_mhz(link: str, width_mhz: float, band: str) -> Tuple[float, ...]:
    """The centres of this link in this band at this width, MHz; none where a drone does
    not send it, and none for the FM video."""
    if link not in LINKS:
        return ()
    for widest, centres in LINKS[link].channels_mhz.get(band, ()):
        if width_mhz <= widest:
            return centres
    return ()


def check_link(link: str, width_mhz: Optional[float], fs: float) -> Tuple[LinkProfile, float]:
    """(profile, width in Hz), or a ValueError that says what to change."""
    if link not in LINKS:
        raise ValueError(t("Unknown link '{link}'. Available: {list}",
                           link=link, list=", ".join(LINK_NAMES)))
    prof = LINKS[link]
    width = prof.widths_mhz[0] if width_mhz is None else float(width_mhz)
    if not any(math.isclose(width, w) for w in prof.widths_mhz):
        raise ValueError(t("{link} comes {widths} MHz wide, not {width}",
                           link=link, widths=" / ".join(f"{w:g}" for w in prof.widths_mhz),
                           width=f"{width:g}"))
    if width * 1e6 > MAX_WIDTH_OF_FS * fs:
        raise ValueError(t("{link} {width} MHz does not fit in {fs} MSPS: it needs at least "
                           "{need} MSPS. Raise the sample rate or take a narrower width.",
                           link=link, width=f"{width:g}", fs=f"{fs / 1e6:g}",
                           need=f"{width / MAX_WIDTH_OF_FS:.1f}"))
    frame = prof.frame_s * fs
    if abs(frame - round(frame)) > 1e-6:
        raise ValueError(t("{link} needs a sample rate that holds its {ms} ms frame in whole "
                           "samples; {fs} MSPS does not.",
                           link=link, ms=f"{prof.frame_s * 1e3:g}", fs=f"{fs / 1e6:g}"))
    return prof, width * 1e6


def _resample(x: np.ndarray, m: int) -> np.ndarray:
    """x, taken as one period, at m samples instead of x.size: exact for a signal narrower
    than the lower of the two rates. A frame ends in silence, so its period is harmless."""
    n = x.size
    if m == n:
        return x
    spec = np.fft.fft(x)
    out = np.zeros(m, np.complex128)
    h = min(n, m) // 2
    out[:h] = spec[:h]
    out[m - h:] = spec[n - h:]
    return np.fft.ifft(out) * (m / n)


class DigitalSignal:
    """The OFDM link, with the interface of MediaSignal that the sinks take: loop() for a
    board that repeats its own memory, filled() for one the computer feeds, chunks() for
    a file of any length. IQ is as to_int16_iq() returns it: whole numbers in complex64.
    """

    still = False

    def __init__(self, link: str, width_mhz: Optional[float], fs: float, seed: int = 1):
        self.profile, self.width_hz = check_link(link, width_mhz, fs)
        self.link, self.fs, self.seed = link, float(fs), int(seed)
        self.occupied_bw_hz = self.width_hz
        p = self.profile
        self.loop_len = int(round(p.frame_s * fs))         # one frame at fs
        self.min_frames = math.ceil(MIN_LOOP_S / p.frame_s - 1e-9)
        #: how much of the link loop() or filled() took; 0 before that
        self.buffered_s = 0.0
        # Built on a grid of its own, N * spacing, the smallest even N at or above fs:
        # a slot is then 7.5 * N samples and its prefix 0.5 * N.
        n = math.ceil(fs / p.spacing_hz - 1e-9)
        self._n = n + (n % 2)
        self._native_frame = int(round(p.frame_s * self._n * p.spacing_hz))
        total_cp = self._n // 2
        base = total_cp // 7
        self._cps = (total_cp - 6 * base,) + (base,) * 6
        k = int(round(self.width_hz / p.spacing_hz))
        half = k // 2
        # used subcarriers, the one on the carrier left empty
        self._bins = np.r_[np.arange(-half, 0), np.arange(1, k - half + 1)] % self._n
        self._k = self._bins.size
        # unit QPSK on every subcarrier: ifft scales by 1/N, so the mean power is k/N^2
        self._gain = BURST_RMS * self._n / math.sqrt(self._k)
        rng = np.random.default_rng([self.seed, 0])
        self._ref = self._qpsk(rng, 1)[0]

    # -- one frame ------------------------------------------------------------
    def _qpsk(self, rng: np.random.Generator, rows: int) -> np.ndarray:
        """rows x k unit QPSK values."""
        return np.exp(1j * np.pi / 4 * (2 * rng.integers(0, 4, size=(rows, self._k)) + 1))

    def _symbols(self, rng: np.random.Generator) -> np.ndarray:
        """The subcarrier values of every symbol of a frame, the repeated one in place."""
        p = self.profile
        rows = p.on_slots * 7
        data = self._qpsk(rng, rows)
        for s in range(p.on_slots):
            if s == 0 or p.ref_every_slot:
                data[s * 7] = self._ref
        return data

    def _frame(self, rng: np.random.Generator) -> np.ndarray:
        """One frame: its slots, then silence, at fs."""
        p = self.profile
        grid = np.zeros((p.on_slots * 7, self._n), np.complex128)
        grid[:, self._bins] = self._symbols(rng)
        body = np.fft.ifft(grid, axis=1) * self._gain
        x = np.zeros(self._native_frame, np.complex128)
        at = 0
        for i, sym in enumerate(body):
            cp = self._cps[i % 7]
            x[at:at + cp] = sym[-cp:]
            x[at + cp:at + cp + self._n] = sym
            at += cp + self._n
        x = _resample(x, self.loop_len)
        lim = 32767
        iq = np.empty(x.size, np.complex64)
        iq.real = np.clip(np.round(x.real), -lim, lim)
        iq.imag = np.clip(np.round(x.imag), -lim, lim)
        return iq

    def _frames(self) -> Iterator[np.ndarray]:
        rng = np.random.default_rng([self.seed, 1])
        while True:
            yield self._frame(rng)

    # -- what the sinks take --------------------------------------------------
    def loop(self, max_samples: int = 0) -> np.ndarray:
        """As many whole frames as fit, never less than MIN_LOOP_S. Only the data repeats
        where the buffer starts again, and only after the loop."""
        n = max(self.min_frames, max_samples // self.loop_len)
        frames = self._frames()
        out = np.concatenate([next(frames) for _ in range(n)])
        self.buffered_s = out.size / self.fs
        return out

    def filled(self, max_samples: int, convert: Callable[[np.ndarray], np.ndarray],
               stopped: Callable[[], bool] = lambda: False) -> np.ndarray:
        n = max(self.min_frames, max_samples // self.loop_len)
        parts = []
        for frame in self._frames():
            if len(parts) >= n or stopped():
                break
            parts.append(convert(frame))
        self.buffered_s = len(parts) * self.loop_len / self.fs
        return np.concatenate(parts)

    def chunks(self) -> Iterator[np.ndarray]:
        """Frame after frame, new data in each: endless."""
        return self._frames()

    def __iter__(self) -> Iterator[np.ndarray]:
        return self.chunks()

    def describe(self) -> list:
        p = self.profile
        return [t("Link: {label}, {width} MHz, {sc} subcarriers {sp} kHz apart, on the air "
                  "{duty} % of the time",
                  label=link_label(self.link), width=f"{self.width_hz / 1e6:g}", sc=self._k,
                  sp=f"{p.spacing_hz / 1e3:g}", duty=f"{p.duty * 100:.0f}")]
