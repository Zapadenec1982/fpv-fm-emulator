"""Closed loop: a file from ``gen`` goes through somebody else's decoder and has to
come back as the colours that went in.

Every other test checks the signal against our own idea of it. If that idea is wrong —
a mirrored hue, a V switch on the wrong line — they all pass. Here the judge is a
decoder written by other people for real transmitters.

Two decoders, both GPL-3 and both external programs: they are run, never copied into
this repository. Each is looked for in its variable and then on the PATH, and its tests
are skipped without it:

* AnalG3N's ``cvbs_replay`` (FPV_CVBS_REPLAY); README.md, "Tests", says how to build it;
* OnAir-SDR's ``atvtool`` (FPV_ATVTOOL), for the interlaced standards only: it insists
  on the serrated vertical sync that the progressive ones do not have.
"""
import math
import os
import re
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


def _program(name, variable):
    path = os.environ.get(variable)
    if path:
        # set but wrong is a mistake to report, not a reason to skip in silence
        assert os.access(path, os.X_OK), f"{variable} is not a program: {path}"
        return path
    return shutil.which(name) or pytest.skip(f"no {name}: set {variable} to run this test")


def _gen(path, std, fs, seconds, *extra):
    assert cli.main(["gen", "--pattern", "color_bars", "--standard", std,
                     "--sample-rate", str(fs), "--seconds", str(seconds),
                     "--out", str(path), *extra]) == 0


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
    # a whole number of periods of both rates, and with no large prime factor: an FFT of
    # such a length takes minutes
    limit = freq.size // ratio.denominator
    n = max(m for m in (2 ** a * 3 ** b * 5 ** c for a in range(1, 24) for b in range(6)
                        for c in range(6)) if m <= limit)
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
    """(picture, what the decoder said about the field) by AnalG3N."""
    decoder = _program("cvbs_replay", "FPV_CVBS_REPLAY")
    iq, bbd, out = tmp_path / "a.iq", tmp_path / "a.bbd", tmp_path / "out"
    out.mkdir()
    _gen(iq, std, fs, SECONDS)
    _write_bbd(bbd, _demodulate(iq, fs))
    # -N: no noise reduction between fields; -S 100: saturation by the standard
    run = subprocess.run([decoder, str(bbd), str(out), "-n", "1", "-s", str(FIELD),
                          "-N", "-S", "100"], capture_output=True, text=True, timeout=60)
    fields = list(out.glob("field_*.ppm"))
    assert run.returncode == 0 and fields, f"no picture:\n{run.stdout[-600:]}{run.stderr}"
    said = [line for line in run.stdout.splitlines() if line.startswith("field")]
    return _read_ppm(fields[0]), said[FIELD]


def _decode_onair(tmp_path, std, fs, *extra):
    """(picture, summary) by OnAir: it takes the IQ itself and demodulates it."""
    decoder = _program("atvtool", "FPV_ATVTOOL")
    iq, cs8 = tmp_path / "a.iq", tmp_path / "a.cs8"
    _gen(iq, std, fs, 1.0, *extra)
    (np.fromfile(iq, dtype=np.int16) // 2 ** 8).astype(np.int8).tofile(cs8)
    run = subprocess.run([decoder, "rx", str(cs8), "--rate", f"{fs / 1e6:g}", "--format",
                          "cs8", "--fm", "--ppm", str(tmp_path / "p")],
                         capture_output=True, text=True, timeout=60)
    pictures = list(tmp_path.glob("p*last*.ppm"))
    assert run.returncode == 0 and pictures, f"no picture:\n{run.stdout[-600:]}{run.stderr}"
    return _read_ppm(pictures[0]), run.stdout.strip().splitlines()[-1]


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
    The interlaced standards have the nominal levels.
    """
    if std.interlace:
        return 1.0, 1.0
    white_to_sync, white_to_burst = (0.7 / 0.3, 0.7 / 0.15) if std.name == "PAL50" \
        else (100 / 40, 100 / 20)
    luma = (std.white_level - std.blank_level) / (std.blank_level - std.sync_level)
    chroma = video._CHROMA_GAIN / video._BURST_AMP
    return luma / white_to_sync, chroma / white_to_burst


def _check(img, std, hue_tolerance, bars=range(1, 7)):
    luma, chroma = _yuv(_bars(img))
    want_luma, want_chroma = _yuv(_bars(render_pattern_image("color_bars", 64, 640)))
    luma_scale, chroma_scale = _scale(get_standard(std))
    bars = list(bars)
    grey = [0, 7]
    assert luma[grey + bars] == pytest.approx(want_luma[grey + bars] * luma_scale, abs=0.03)
    assert abs(chroma[grey]).max() < 0.02, "white and black must have no colour"
    ratio = chroma[bars] / want_chroma[bars]
    assert abs(ratio) == pytest.approx(np.full(len(bars), chroma_scale), abs=0.06)
    assert np.abs(np.degrees(np.angle(ratio))).max() < hue_tolerance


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
    img, _ = _decode(tmp_path, std, fs)
    _check(img, std, hue_tolerance)


@pytest.mark.parametrize("std, fs, bars", [
    # exact at any rate, also where NTSC60 loses its colour altogether
    ("NTSC525", 20e6, range(1, 7)),
    ("NTSC525", 15.36e6, range(1, 7)),
    # Yellow and blue only. The decoder takes a sample further than half of white from
    # its neighbours for an FM click; at 15.36 MSPS that cuts PAL chroma above 0.40 of
    # white, and the standard level of the other four bars is 0.44 to 0.47. OnAir below
    # sees all six.
    ("PAL625", 20e6, (1, 6)),
])
def test_the_interlaced_bars_come_back(tmp_path, std, fs, bars):
    img, said = _decode(tmp_path, std, fs)
    assert " il 1 " in said, "the decoder must see two different fields"
    assert " conc   0 " in said, "no row may have to be made up"
    _check(img, std, 5, bars)


@pytest.mark.parametrize("std, recognised", [
    ("PAL625", "625/50"), ("NTSC525", "525/59.94")])
def test_a_broadcast_receiver_locks_to_the_interlaced_standards(tmp_path, std, recognised):
    img, summary = _decode_onair(tmp_path, std, 20e6)
    assert recognised in summary
    assert int(re.search(r"fields ok (\d+)", summary).group(1)) > 25
    assert "bad 0" in summary
    # it takes off 7.5 IRE of black level that this signal does not have: the colours
    # come out up to 2 % darker in NTSC, within the tolerance
    _check(img, std, 5)


def test_a_real_transmitter_does_not_disturb_the_receiver(tmp_path):
    """Sound and AC coupling at their real values: the same picture."""
    img, summary = _decode_onair(tmp_path, "NTSC525", 20e6,
                                 "--ac-tau-ms", "13", "--sound-mhz", "6.0,6.5")
    assert "525/59.94" in summary and "bad 0" in summary
    _check(img, "NTSC525", 5)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_video_file_comes_back(tmp_path):
    """A video through ffmpeg, the streamed signal and a decoder: the bars it shows."""
    from PySide6.QtGui import QImage
    rgb = (render_pattern_image("color_bars", 480, 640) * 255).round().astype(np.uint8)
    png, clip = tmp_path / "bars.png", tmp_path / "bars.mkv"
    QImage(rgb.tobytes(), 640, 480, 640 * 3, QImage.Format_RGB888).save(str(png))
    subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(png), "-t", "0.6",
                    "-c:v", "ffv1", str(clip)], check=True)
    img, summary = _decode_onair(tmp_path, "NTSC525", 20e6, "--media", str(clip))
    assert "bad 0" in summary
    _check(img, "NTSC525", 5)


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
