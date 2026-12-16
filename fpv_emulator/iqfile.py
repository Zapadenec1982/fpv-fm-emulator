"""IQ written to a file: how long, how noisy, how far off frequency.

On the air the channel supplies the noise and the receiver supplies the frequency
error. A file has neither, so a detector run from files only ever meets a perfect
signal. The options here add both in a controlled way, for runs that step the
carrier-to-noise ratio 1 dB at a time. They apply to files only — backend=file and
the CLI's ``gen`` — and never to what a board radiates.

Without options the file is one frame, exactly as the cyclic buffer holds it.
"""
from __future__ import annotations

import itertools
import math
import os
from dataclasses import dataclass, fields
from typing import Any, Callable, Iterable, Iterator, List, Mapping, Optional, Union

import numpy as np

from .i18n import t

#: The bandwidth the CNR is quoted in unless told otherwise: what this FM video
#: occupies by Carson's rule, and the reference OnAir-SDR uses for FPV video
#: (FpvGenConfig::cnrDb, "carrier to noise in 17 MHz"), so the numbers compare.
DEFAULT_CNR_BW_HZ = 17e6

_BLOCK = 1 << 18            # samples generated at a time: a file may exceed the RAM
_INT16_MAX = 32767
#: Room left above the carrier for noise peaks, in standard deviations of I or Q.
#: Beyond 5 sigma about one sample in 10^6 clips, which no detector can notice.
_HEADROOM_SIGMA = 5.0


class WriteCancelled(RuntimeError):
    """The operator pressed Stop while the file was being written."""


@dataclass(frozen=True)
class FileOptions:
    """What to do to the frame on its way into a file. The defaults do nothing.

    The field names are the keys of a scenario's ``file:`` block and, with dashes,
    the CLI flags.
    """

    #: carrier-to-noise ratio, dB, in cnr_bw_hz; None = no noise
    cnr_db: Optional[float] = None
    #: bandwidth the CNR refers to. The noise itself is white across the whole
    #: file, so one CNR means the same noise DENSITY at any sample rate.
    cnr_bw_hz: float = DEFAULT_CNR_BW_HZ
    #: carrier offset at the first sample, Hz
    cfo_hz: float = 0.0
    #: how fast the offset changes, Hz per second (linear)
    drift_hz_s: float = 0.0
    #: length of the file; 0 = one frame. Longer ones repeat the frame.
    seconds: float = 0.0
    #: noise seed: the same one gives the same noise
    seed: int = 1

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "cnr_db" and value is None:
                continue
            ok = isinstance(value, (int, float)) and math.isfinite(value)
            if f.name == "cnr_bw_hz":
                ok = ok and value > 0
            elif f.name in ("seconds", "seed"):
                ok = ok and value >= 0
            if not ok:
                raise ValueError(t("File option '{field}': {value} is not a usable value",
                                   field=f.name, value=value))

    @classmethod
    def from_dict(cls, d: Optional[Mapping[str, Any]]) -> "FileOptions":
        """From a scenario's ``file:`` block. An unknown key is refused: a misspelt
        ``cnr_db`` would otherwise write a clean file that claims to be a noisy one."""
        known = {f.name for f in fields(cls)}
        out = {}
        for key, value in dict(d or {}).items():
            if key not in known:
                raise ValueError(t("Unknown file option '{field}'. Available: {list}",
                                   field=key, list=", ".join(sorted(known))))
            if value is None:
                continue
            try:
                out[key] = int(value) if key == "seed" else float(value)
            except (TypeError, ValueError):
                raise ValueError(t("Field '{field}' must be a number, got '{value}'",
                                   field=key, value=value)) from None
        return cls(**out)

    @property
    def active(self) -> bool:
        """True if the file will differ from the bare frame."""
        return (self.cnr_db is not None or self.cfo_hz != 0 or self.drift_hz_s != 0
                or self.seconds > 0)

    def n_samples(self, frame_len: int, fs: float) -> int:
        return int(round(self.seconds * fs)) if self.seconds > 0 else frame_len

    def max_offset_hz(self, duration_s: float) -> float:
        """The furthest the carrier gets from the centre over the file."""
        return max(abs(self.cfo_hz), abs(self.cfo_hz + self.drift_hz_s * duration_s))

    def cn0_dbhz(self) -> Optional[float]:
        """The same ratio per hertz — the form that needs no bandwidth to compare."""
        return None if self.cnr_db is None else self.cnr_db + 10 * math.log10(self.cnr_bw_hz)

    def describe(self, fs: float, path: str = "") -> List[str]:
        """What was asked for, in words, for the CLI and the GUI readout."""
        out = []
        if self.cnr_db is not None:
            cn0 = self.cn0_dbhz()
            out.append(t("Noise: CNR {cnr} dB in {bw} MHz (C/N0 {cn0} dB·Hz, {full} dB "
                         "across the whole {fs} MSPS)",
                         cnr=f"{self.cnr_db:g}", bw=f"{self.cnr_bw_hz / 1e6:g}",
                         cn0=f"{cn0:.1f}", full=f"{cn0 - 10 * math.log10(fs):.1f}",
                         fs=f"{fs / 1e6:g}"))
        if self.cfo_hz or self.drift_hz_s:
            out.append(t("Carrier offset: {cfo} kHz, drift {drift} kHz/s",
                         cfo=f"{self.cfo_hz / 1e3:g}", drift=f"{self.drift_hz_s / 1e3:g}"))
        if self.seconds:
            size = self.seconds * fs * (8 if path.endswith(".npy") else 4)
            out.append(t("File length: {s} s, ~{mb} MB", s=f"{self.seconds:g}",
                         mb=f"{size / 1e6:.0f}"))
        return out


class _Reader:
    """Samples in order from an endless stream of arrays of any length."""

    def __init__(self, chunks: Iterable[np.ndarray]):
        self._chunks, self._rest = iter(chunks), np.empty(0, np.complex64)

    def take(self, n: int) -> np.ndarray:
        parts = [self._rest]
        while sum(p.size for p in parts) < n:
            parts.append(next(self._chunks))
        x = np.concatenate(parts)
        self._rest = x[n:]
        return x[:n]


def blocks(source: Union[np.ndarray, Iterable[np.ndarray]], fs: float,
           opt: FileOptions) -> Iterator[np.ndarray]:
    """The file's samples as int16 (n, 2) arrays.

    ``source`` is what to_int16_iq() returns, integers in a complex64: one frame, which
    is repeated as needed, or an endless series of them (a video; then ``opt`` has to say
    how long the file is). "Carrier" is its mean power, which for several drones means
    all of them together; a series is taken to be one FM carrier, all of it as strong as
    its beginning.
    """
    stream = None
    if isinstance(source, np.ndarray):
        frame = source
    else:
        if not opt.seconds:
            raise ValueError("an endless signal needs a length")
        chunks = iter(source)
        frame = next(chunks)
        stream = _Reader(itertools.chain([frame], chunks))
    total = opt.n_samples(frame.size, fs)
    peak = float(np.abs(frame).max()) if frame.size else 0.0
    sigma, rng = 0.0, None
    if opt.cnr_db is not None:
        carrier = float(np.mean(np.abs(frame.astype(np.complex128)) ** 2))
        noise = carrier / 10 ** (opt.cnr_db / 10) * fs / opt.cnr_bw_hz
        sigma = math.sqrt(noise / 2)            # per I and per Q
        rng = np.random.default_rng(opt.seed)
    # Carrier and noise are scaled together, so the ratio survives. While there is
    # room the carrier keeps the level it has in a clean file.
    scale = min(1.0, _INT16_MAX / max(peak + _HEADROOM_SIGMA * sigma, 1.0))
    moving = opt.cfo_hz != 0 or opt.drift_hz_s != 0

    for start in range(0, total, _BLOCK):
        n = np.arange(start, min(start + _BLOCK, total))
        x = frame[n % frame.size] if stream is None else stream.take(n.size)
        if moving:
            sec = n / fs
            # in cycles, wrapped before the exponent so a long file keeps its precision
            cycles = (opt.cfo_hz + 0.5 * opt.drift_hz_s * sec) * sec
            x = x * np.exp(2j * np.pi * (cycles - np.floor(cycles)))
        iq = np.stack([x.real, x.imag], axis=-1)
        if rng is not None:
            # drawn I, Q, I, Q…: a longer file starts with the shorter one's samples
            iq = (iq + sigma * rng.standard_normal(iq.shape, dtype=np.float32)) * scale
        yield np.clip(np.round(iq), -_INT16_MAX - 1, _INT16_MAX).astype(np.int16)


def write_iq(path: str, source: Union[np.ndarray, Iterable[np.ndarray]], fs: float,
             opt: FileOptions = FileOptions(),
             should_stop: Callable[[], bool] = lambda: False) -> int:
    """Write the signal (see blocks()) to ``path``; returns the samples in the file.

    ``.npy`` is complex64 for numpy; anything else is interleaved int16 (I,Q,I,Q…).
    The data goes to ``path + '.part'`` first, so a run that is stopped or fails
    never leaves a short file under the name of a complete one.
    """
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    total = opt.n_samples(source.size if isinstance(source, np.ndarray) else 0, fs)
    npy = path.endswith(".npy")
    part = path + ".part"
    try:
        with open(part, "wb") as fh:
            if npy:
                header = np.lib.format.header_data_from_array_1_0(np.empty(0, np.complex64))
                np.lib.format.write_array_header_1_0(fh, {**header, "shape": (total,)})
            for iq in blocks(source, fs, opt):
                if should_stop():
                    raise WriteCancelled(t("Stopped before the file was complete — "
                                           "nothing was written to {path}", path=path))
                fh.write((iq.astype(np.float32) if npy else iq).tobytes())
        os.replace(part, path)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise
    return total
