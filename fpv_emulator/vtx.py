"""What a real video transmitter does to the composite signal before modulating it.

video.py builds the composite as a camera would put it out; fm.py is an ideal
modulator. A real VTX sits between the two and is not transparent. Each effect here
is one thing such a transmitter does, off by default — so a detector can be tested
against it on purpose.

The result stays periodic: a frame that tiled seamlessly still does, which is what
lets the cyclic buffer of a Pluto carry these effects too.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, fields
from typing import Any, List, Mapping, Optional, Tuple

import numpy as np

from .i18n import t
from .interlace import fft_length

# --- sound subcarrier ---------------------------------------------------------
# From the datasheet of the RTC6705, the chip most analog VTXs are built on
# (RTC6705-DST-001, as quoted in AnalG3N's research notes): two FM sound subcarriers
# at 6.0 and 6.5 MHz, each 25 to 30 dB below the carrier, its sound test a 1 kHz tone
# with +-25 kHz of deviation. The level here is the middle of that range.
SOUND_MHZ: Tuple[float, ...] = (6.0, 6.5)
SOUND_LEVEL_DBC = -27.5
SOUND_DEVIATION_HZ = 25e3
SOUND_TONE_HZ = 1e3

# --- video pre-emphasis -------------------------------------------------------
# ITU-R F.405-1 (formerly CCIR 405), Table 1: A dB, B and C for f in MHz in
#   gain = 10 log10((1 + C f^2) / (1 + B f^2)) - A
# keyed by the number of lines of the broadcast system.
_F405 = {525: (10.0, 1.306, 28.58), 625: (11.0, 0.4083, 10.21)}


@dataclass(frozen=True)
class VtxEffects:
    """Transmitter effects to apply. The defaults change nothing.

    The field names are the keys of a scenario's ``signal:`` block and, with dashes,
    the CLI flags. Frozen (hashable) because signal_gen keys its aliasing cache on it.
    """

    #: Time constant of the AC coupling at the video input, ms; 0 = DC coupled.
    #:
    #: For scale: ~13 ms (plausible range 10-20) fits the sync-tip drift in the
    #: recordings s8_1, s8_6 and b5_0c of github.com/AndriiShramko/
    #: shramko-analog-fpv-link, demod/data (CC BY 4.0). That is ONE transmitter,
    #: NTSC, in clips shorter than a field. OnAir-SDR models the same effect
    #: (FpvGenConfig::acTauMs) but gives no number.
    ac_tau_ms: float = 0.0

    #: White pulls the carrier down instead of up, so the sync tip is the HIGHEST
    #: frequency. Usually it is the lowest: so in the recordings above, and by default
    #: in OnAir-SDR (FpvGenConfig::syncLow).
    inverted: bool = False

    #: Video pre-emphasis by ITU-R F.405-1 (CCIR 405) for the line count of the standard.
    #: Satellite and relay links use it; the RTC6705 datasheet lists none.
    preemphasis: bool = False

    #: FM sound subcarriers, MHz: (), (6.0,), (6.5,) or both, each with a 1 kHz tone.
    sound_mhz: Tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not (math.isfinite(self.ac_tau_ms) and self.ac_tau_ms >= 0):
            raise ValueError(
                t("The AC coupling time constant must be 0 (off) or a positive number "
                  "of milliseconds, got {value}", value=self.ac_tau_ms))
        if (not set(self.sound_mhz) <= set(SOUND_MHZ)
                or len(set(self.sound_mhz)) != len(self.sound_mhz)):
            raise ValueError(
                t("The sound subcarrier (sound_mhz) must be 6.0, 6.5 or both, got {value}",
                  value=self.sound_mhz))

    @classmethod
    def from_dict(cls, d: Optional[Mapping[str, Any]]) -> "VtxEffects":
        """From a scenario's ``signal:`` block, whose other keys are left alone.
        A field that is missing or empty is off."""
        d = dict(d or {})
        out: dict = {}
        for field in ("inverted", "preemphasis"):
            value = d.get(field)
            if value is None:
                continue
            # bool("false") is True: text must not switch an effect on
            if not isinstance(value, bool):
                raise ValueError(t("Field '{field}' must be true or false, got '{value}'",
                                   field=field, value=value))
            out[field] = value
        try:
            out["ac_tau_ms"] = float(d.get("ac_tau_ms") or 0.0)
        except (TypeError, ValueError):
            raise ValueError(t("Field '{field}' must be a number, got '{value}'",
                               field="ac_tau_ms", value=d["ac_tau_ms"])) from None
        out["sound_mhz"] = parse_sound(d.get("sound_mhz"))
        return cls(**out)

    def to_dict(self) -> dict:
        """The inverse of from_dict, in plain types."""
        return {**{f.name: getattr(self, f.name) for f in fields(self)},
                "sound_mhz": list(self.sound_mhz)}

    @property
    def active(self) -> bool:
        return self != IDEAL

    @property
    def sound_peak_hz(self) -> float:
        """How far all the sound subcarriers together can push the carrier."""
        return sum(_sound_swing_hz(mhz * 1e6) for mhz in self.sound_mhz)

    @property
    def sound_top_hz(self) -> float:
        """The highest frequency the sound adds to the modulating signal, 0 without it."""
        return max(self.sound_mhz) * 1e6 + SOUND_DEVIATION_HZ if self.sound_mhz else 0.0

    def describe(self) -> List[str]:
        """What is switched on, in words, for the CLI and the GUI readout."""
        out = []
        if self.ac_tau_ms:
            out.append(t("AC coupling: {tau} ms", tau=f"{self.ac_tau_ms:g}"))
        if self.inverted:
            out.append(t("Inverted video: the sync tip is the highest frequency"))
        if self.preemphasis:
            out.append(t("Pre-emphasis: CCIR 405"))
        if self.sound_mhz:
            out.append(t("Sound subcarrier: {mhz} MHz, {level} dBc",
                         mhz=" + ".join(f"{m:.1f}" for m in self.sound_mhz),
                         level=f"{SOUND_LEVEL_DBC:g}"))
        return out

    def apply(self, composite: np.ndarray, fs: float, lines: int = 625) -> np.ndarray:
        """The composite, in volts, as it reaches the modulator. Same length, still
        periodic. ``lines`` is 625 or 525: pre-emphasis differs between the two."""
        if self.preemphasis:
            composite = preemphasise(composite, fs, lines)
        if self.ac_tau_ms > 0:
            composite = ac_couple(composite, fs, self.ac_tau_ms * 1e-3)
        if self.inverted:
            composite = -composite
        return composite

    def sound_hz(self, n: int, fs: float) -> Optional[np.ndarray]:
        """What the sound adds to the instantaneous frequency, Hz, over a buffer of n
        samples; None without sound.

        In hertz and not in volts: the datasheet gives the level against the carrier,
        so it does not follow the video deviation.
        """
        if not self.sound_mhz:
            return None
        if self.sound_top_hz >= fs / 2:
            raise ValueError(
                t("A sound subcarrier of {mhz} MHz needs a sample rate above {min} MSPS",
                  mhz=f"{max(self.sound_mhz):.1f}", min=f"{2 * self.sound_top_hz / 1e6:.2f}"))
        return sum(_sound(mhz * 1e6, n, fs) for mhz in self.sound_mhz)


#: no effects — what every generator uses unless told otherwise
IDEAL = VtxEffects()


def parse_sound(value: Any) -> Tuple[float, ...]:
    """``6.5``, ``[6.0, 6.5]`` or ``"6.0,6.5"`` -> the subcarriers; nothing or 0 -> ()."""
    if value is None or isinstance(value, bool):
        items: List[Any] = [] if not value else [value]
    elif isinstance(value, str):
        items = value.split(",") if value.strip() else []
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        items = [value]
    try:
        if any(isinstance(x, bool) for x in items):
            raise ValueError
        mhz = sorted(x for x in (float(x) for x in items) if x != 0)
        if not set(mhz) <= set(SOUND_MHZ) or len(set(mhz)) != len(mhz):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(
            t("The sound subcarrier (sound_mhz) must be 6.0, 6.5 or both, got {value}",
              value=value)) from None
    return tuple(mhz)


def ac_couple(composite: np.ndarray, fs: float, tau_s: float) -> np.ndarray:
    """Pass a PERIODIC composite through a series capacitor (first-order high-pass).

    The capacitor holds the average level, so the long low pulses of the vertical
    sync drag the baseline up and it creeps back with the time constant tau_s.
    The shift also follows the picture: a bright one pulls the sync tip lower.

    Filtered in the frequency domain over exactly one period. A recursive filter
    would start from a discharged capacitor and end the frame with a charged one,
    leaving a step at the seam of the cyclic buffer, once per field. This is the
    state it settles into after the frame has been repeated forever.
    """
    def high_pass(f):
        jwt = 2j * np.pi * f * tau_s
        return jwt / (1.0 + jwt)
    return _filter_period(composite, fs, high_pass)


def preemphasise(composite: np.ndarray, fs: float, lines: int) -> np.ndarray:
    """Video pre-emphasis of ITU-R F.405-1, over one period like ac_couple().

    Large areas lose 10 dB (525 lines) or 11 dB (625) of their deviation and detail gains
    about 3, so the edges overshoot. The set deviation keeps its meaning at the crossover
    frequency, 0.76 or 1.51 MHz. The Recommendation gives the gain and asks for a
    minimum-phase network; that is the one zero and one pole below.
    """
    a_db, b, c = _F405[lines]

    def network(f):
        jf = 1j * f / 1e6
        return 10 ** (-a_db / 20) * (1 + math.sqrt(c) * jf) / (1 + math.sqrt(b) * jf)
    return _filter_period(composite, fs, network)


class VtxStream:
    """The effects of VtxEffects.apply() on a signal that never repeats: a video, block by
    block. What the filters remember goes over to the next block.

    Before the first block the filters have settled on it, as if it had been on the air
    forever; a transmitter just switched on is not what is tested here.
    """

    _TAPS = 513         # of the pre-emphasis; its memory is a few dozen samples

    def __init__(self, vtx: VtxEffects, fs: float, lines: int = 625):
        self.vtx, self.fs = vtx, fs
        self._fir: Optional[np.ndarray] = None
        self._tail: Optional[np.ndarray] = None
        self._charge: Optional[float] = None
        #: volts out per volt of steady picture in: where the middle of the swing goes
        self.gain_dc = -1.0 if vtx.inverted else 1.0
        if vtx.preemphasis:
            n, mid = 8192, self._TAPS // 2
            impulse = np.zeros(n)
            impulse[n // 2] = 1.0
            h = preemphasise(impulse, fs, lines)[n // 2 - mid:n // 2 + mid + 1]
            self._fir = h * np.hanning(self._TAPS + 2)[1:-1]
            self.gain_dc *= float(self._fir.sum())
        if vtx.ac_tau_ms > 0:
            self.gain_dc = 0.0

    def __call__(self, block: np.ndarray) -> np.ndarray:
        """The block as it reaches the modulator, the same length. Pre-emphasis delays the
        whole stream by 256 samples."""
        v = np.asarray(block)
        if self._fir is not None:
            v = self._preemphasise(v.astype(np.float64))
        if self.vtx.ac_tau_ms > 0:
            v = self._ac_couple(v.astype(np.float64))
        return -v if self.vtx.inverted else v

    def _preemphasise(self, v: np.ndarray) -> np.ndarray:
        keep = self._TAPS - 1
        tail = v[-keep:] if self._tail is None else self._tail
        x = np.concatenate([tail, v])
        self._tail = x[-keep:].copy()
        n = fft_length(x.size)
        spectrum = np.fft.rfft(x, n) * np.fft.rfft(self._fir, n)
        return np.fft.irfft(spectrum, n)[keep:x.size]

    def _ac_couple(self, v: np.ndarray) -> np.ndarray:
        tau = self.vtx.ac_tau_ms * 1e-3 * self.fs           # samples
        # the capacitor, c[n] = a c[n-1] + (1 - a) v[n], solved a few time constants at a
        # time: over more, exp(+n / tau) would leave the range of the numbers
        step = max(1, int(8 * tau))
        decay = np.exp(-np.arange(1, min(step, v.size) + 1) / tau)
        share = -np.expm1(-1.0 / tau)

        def charge(start: float) -> np.ndarray:
            out, c = np.empty(v.size), start
            for s in range(0, v.size, step):
                part = v[s:s + step]
                d = decay[:part.size]
                out[s:s + step] = d * (c + share * np.cumsum(part / d))
                c = out[min(s + step, v.size) - 1]
            return out
        if self._charge is None:
            # settled on this block: start where a pass over it ends
            self._charge = charge(0.0)[-1] / -np.expm1(-v.size / tau)
        c = charge(self._charge)
        self._charge = c[-1]
        return v - c


def _filter_period(composite: np.ndarray, fs: float, response) -> np.ndarray:
    """Filter a periodic signal, given as one period, by a frequency response."""
    v = np.asarray(composite, dtype=np.float64)
    h = response(np.fft.rfftfreq(v.size, 1.0 / fs))
    out = np.fft.irfft(np.fft.rfft(v) * h, n=v.size)
    return out.astype(np.asarray(composite).dtype, copy=False)


def _sound_swing_hz(subcarrier_hz: float) -> float:
    """Carrier deviation that puts the subcarrier's sideband SOUND_LEVEL_DBC below the
    carrier. A small sine of modulation index m makes sidebands of m/2."""
    return 2 * 10 ** (SOUND_LEVEL_DBC / 20) * subcarrier_hz


def _sound(subcarrier_hz: float, n: int, fs: float) -> np.ndarray:
    """One subcarrier with its tone. Both are moved to the nearest whole number of cycles
    in the buffer, or its seam would click: by less than 0.5 / (buffer length), which is
    25 Hz for a 20 ms field.

    The sinc undoes what fm_modulate does to high frequencies: it sums samples where a
    modulator integrates, which would put the subcarrier 1.3 to 1.6 dB too high on the
    air at 20 MSPS. A discriminator that takes differences of samples sees it that much
    lower than the level on the air."""
    carrier = round(subcarrier_hz * n / fs)
    tone = max(1, round(SOUND_TONE_HZ * n / fs))
    x = 2 * np.pi * np.arange(n) / n
    index = SOUND_DEVIATION_HZ * n / fs / tone
    swing = _sound_swing_hz(subcarrier_hz) * np.sinc(subcarrier_hz / fs)
    return swing * np.cos(carrier * x + index * np.sin(tone * x))
