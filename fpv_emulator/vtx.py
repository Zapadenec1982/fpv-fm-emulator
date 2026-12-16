"""What a real video transmitter does to the composite signal before modulating it.

video.py builds the composite as a camera would put it out; fm.py is an ideal
modulator. A real VTX sits between the two and is not transparent. Each effect here
is one thing such a transmitter does, off by default, applied to the composite in
volts — so a detector can be tested against it on purpose.

The result stays periodic: a frame that tiled seamlessly still does, which is what
lets the cyclic buffer of a Pluto carry these effects too.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .i18n import t


@dataclass(frozen=True)
class VtxEffects:
    """Transmitter effects to apply. The defaults change nothing.

    Frozen (hashable) because signal_gen keys its aliasing cache on it.
    """

    #: Time constant of the AC coupling at the video input, ms; 0 = DC coupled.
    #:
    #: For scale: ~13 ms (plausible range 10-20) fits the sync-tip drift in the
    #: recordings s8_1, s8_6 and b5_0c of github.com/AndriiShramko/
    #: shramko-analog-fpv-link, demod/data (CC BY 4.0). That is ONE transmitter,
    #: NTSC, in clips shorter than a field. OnAir-SDR models the same effect
    #: (FpvGenConfig::acTauMs) but gives no number.
    ac_tau_ms: float = 0.0

    def __post_init__(self) -> None:
        if not (math.isfinite(self.ac_tau_ms) and self.ac_tau_ms >= 0):
            raise ValueError(
                t("The AC coupling time constant must be 0 (off) or a positive number "
                  "of milliseconds, got {value}", value=self.ac_tau_ms))

    @property
    def active(self) -> bool:
        return self.ac_tau_ms > 0

    def apply(self, composite: np.ndarray, fs: float) -> np.ndarray:
        """The composite as it reaches the modulator. Same length, still periodic."""
        if self.ac_tau_ms > 0:
            composite = ac_couple(composite, fs, self.ac_tau_ms * 1e-3)
        return composite


#: no effects — what every generator uses unless told otherwise
IDEAL = VtxEffects()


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
    v = np.asarray(composite, dtype=np.float64)
    jwt = 2j * np.pi * np.fft.rfftfreq(v.size, 1.0 / fs) * tau_s
    out = np.fft.irfft(np.fft.rfft(v) * (jwt / (1.0 + jwt)), n=v.size)
    return out.astype(np.asarray(composite).dtype, copy=False)
