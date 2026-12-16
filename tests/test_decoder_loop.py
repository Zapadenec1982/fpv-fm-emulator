"""Closed loop: a file from ``gen`` goes through somebody else's decoder and has to
come back as the colours that went in.

Every other test checks the signal against our own idea of it. If that idea is wrong —
a mirrored hue, a V switch on the wrong line — they all pass. Here the judge is a
decoder written by other people for real transmitters.

The decoder is AnalG3N's ``cvbs_replay`` (GPL-3). It is an external program: it is run,
never copied into this repository. Its place is the FPV_CVBS_REPLAY variable or the
PATH; without it these tests are skipped. README.md, "Tests", says how to build it.
"""
import math
import os
import shutil
import struct
import subprocess
import sys
from fractions import Fraction

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import cli, video
from fpv_emulator.video import get_standard, render_pattern_image

DECODER_FS = 15_360_000         # the rate cvbs_replay works at
SECONDS = 0.4                   # 20 fields or more: the decoder settles within a few
FIELD = 12                      # the one that is looked at


def _decoder():
    path = os.environ.get("FPV_CVBS_REPLAY")
    if path:
        # set but wrong is a mistake to report, not a reason to skip in silence
        assert os.access(path, os.X_OK), f"FPV_CVBS_REPLAY is not a program: {path}"
        return path
    return shutil.which("cvbs_replay") or pytest.skip(
        "no cvbs_replay: set FPV_CVBS_REPLAY to run the decoder loop")


# ------------------------- from our file to its input ------------------------
def _demodulate(path, fs):
    """int16 IQ file -> instantaneous frequency in Hz at DECODER_FS.

    The discriminator runs at the file's own rate and only the video is resampled:
    resampling the IQ instead would cut FM sidebands off.
    """
    raw = np.fromfile(path, dtype=np.int16).astype(np.float32)
    iq = raw[0::2] + 1j * raw[1::2]
    freq = np.angle(iq[1:] * np.conj(iq[:-1])) * fs / (2 * math.pi)
    ratio = Fraction(DECODER_FS, int(fs))
    # a whole number of periods of both rates; the multiple of 4096 keeps large primes
    # out of the FFT length, with which it takes minutes
    n = freq.size // ratio.denominator // 4096 * 4096
    spectrum = np.fft.rfft(freq[: n * ratio.denominator])
    size = n * ratio.numerator
    out = np.zeros(size // 2 + 1, complex)
    k = min(out.size, spectrum.size)
    out[:k] = spectrum[:k]
    return np.fft.irfft(out, size) * float(ratio)


def _write_bbd(path, freq):
    """cvbs_replay's input: ten 32-bit words, then one signed byte per sample, 127
    being half the sample rate. +127 and -128 mark gaps in a recording: kept clear."""
    data = np.clip(np.round(freq / (DECODER_FS / 2) * 127), -126, 126).astype(np.int8)
    header = struct.pack("<10I", 0x31444242, 0, data.size, 0, 0, 0, 0, 0, 0, 0)
    path.write_bytes(header + data.tobytes())


def _read_ppm(path):
    magic, width, height, _, pixels = path.read_bytes().split(None, 4)
    assert magic == b"P6"
    w, h = int(width), int(height)
    return np.frombuffer(pixels[-w * h * 3:], np.uint8).reshape(h, w, 3) / 255.0


def _decode(tmp_path, std, fs):
    decoder = _decoder()
    iq, bbd, out = tmp_path / "a.iq", tmp_path / "a.bbd", tmp_path / "out"
    out.mkdir()
    assert cli.main(["gen", "--pattern", "color_bars", "--standard", std,
                     "--sample-rate", str(fs), "--seconds", str(SECONDS),
                     "--out", str(iq)]) == 0
    _write_bbd(bbd, _demodulate(iq, fs))
    # -N: no noise reduction between fields; -S 100: saturation by the standard
    run = subprocess.run([decoder, str(bbd), str(out), "-n", "1", "-s", str(FIELD),
                          "-N", "-S", "100"], capture_output=True, text=True, timeout=60)
    fields = list(out.glob("field_*.ppm"))
    assert run.returncode == 0 and fields, f"no picture:\n{run.stdout[-600:]}{run.stderr}"
    return _read_ppm(fields[0])


# ------------------------------- what to expect ------------------------------
def _yuv(rgb):
    """Luma, and chroma as one complex number: its length is the saturation, its
    angle the hue."""
    r, g, b = np.moveaxis(np.asarray(rgb), -1, 0)
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return y, 0.492 * (b - y) + 0.877j * (r - y)


def _bars(img):
    """Mean colour of the middle of each of the eight bars, over half the height."""
    h, w, _ = img.shape
    row = img[h // 4: 3 * h // 4].mean(axis=0)
    centre = (np.arange(8) + 0.5) * w / 8
    half = w // 40
    return np.array([row[int(c) - half: int(c) + half].mean(axis=0) for c in centre])


def _scale(std):
    """(luma, chroma) a correct decoder must show, as a share of the pattern.

    A decoder takes its scale from the sync pulse and the burst, trusting their
    nominal ratio to white: 0.7 V to 0.3 V and a 0.15 V burst in PAL, 100 to 40 IRE
    and a 20 IRE burst in NTSC. The emulator has PAL's sync ratio in both standards
    and a chroma gain of 0.5 V where PAL has 0.7 V, so the colours come out paler than
    the pattern: a property of the default signal, spelled out here, not a tolerance.
    """
    white_to_sync, white_to_burst = (0.7 / 0.3, 0.7 / 0.15) if std.name == "PAL50" \
        else (100 / 40, 100 / 20)
    luma = (std.white_level - std.blank_level) / (std.blank_level - std.sync_level)
    chroma = video._CHROMA_GAIN / video._BURST_AMP
    return luma / white_to_sync, chroma / white_to_burst


# ------------------------------------ tests ----------------------------------
@pytest.mark.parametrize("std, fs, hue_tolerance", [
    ("PAL50", 20e6, 5),
    # a line is a whole number of samples, and only at some rates does that leave
    # NTSC its 227.5 subcarrier cycles per line. At 18 MSPS it does…
    ("NTSC60", 18e6, 5),
    # …at the default 20 MSPS it is 227.48, which turns every hue by some 10-16
    # degrees. The bars are still told apart: the closest two hues are 43 degrees apart.
    ("NTSC60", 20e6, 20),
])
def test_the_bars_come_back_in_their_colours(tmp_path, std, fs, hue_tolerance):
    luma, chroma = _yuv(_bars(_decode(tmp_path, std, fs)))
    want_luma, want_chroma = _yuv(_bars(render_pattern_image("color_bars", 64, 640)))
    luma_scale, chroma_scale = _scale(get_standard(std))

    assert luma == pytest.approx(want_luma * luma_scale, abs=0.03)
    assert abs(chroma[[0, 7]]).max() < 0.02, "white and black must have no colour"
    ratio = chroma[1:7] / want_chroma[1:7]
    assert abs(ratio) == pytest.approx(np.full(6, chroma_scale), abs=0.06)
    assert np.abs(np.degrees(np.angle(ratio))).max() < hue_tolerance


def test_the_adapter_keeps_the_signal(tmp_path):
    """Runs without the decoder, so that the bridge to it cannot rot unnoticed."""
    iq = tmp_path / "a.iq"
    assert cli.main(["gen", "--pattern", "bars", "--seconds", "0.1", "--deviation", "6e6",
                     "--out", str(iq)]) == 0
    freq = _demodulate(iq, 20e6)
    sync, white = np.percentile(freq, [2, 97])
    assert white - sync == pytest.approx(6e6, rel=0.03), "1 V of video is the deviation"
    _write_bbd(tmp_path / "a.bbd", freq)
    raw = (tmp_path / "a.bbd").read_bytes()
    assert raw[:4] == b"BBD1"
    assert struct.unpack("<I", raw[8:12])[0] == len(raw) - 40 == freq.size
    codes = np.frombuffer(raw[40:], np.int8)
    assert codes.max() - codes.min() > 90 and abs(codes.astype(int)).max() < 127
