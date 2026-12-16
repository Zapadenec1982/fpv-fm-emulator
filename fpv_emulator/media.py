"""An image or a video file as the picture, instead of a test pattern.

The file is decoded by ``ffmpeg``, an external program found on the PATH; nothing of it
is part of this project. Everything after that is the usual chain: composite, transmitter
effects, FM.

A still image is one more pattern: one loop of the signal, for any backend. A video is
made frame by frame, and how much of it goes out depends on who repeats the buffer:

* a Pluto repeats its own memory, so it gets loop(): the few frames that fit;
* a HackRF or a SoapySDR device is fed by the computer, which holds seconds of video
  (filled());
* a file takes any length, written as it is made (chunks()).
"""
from __future__ import annotations

import collections
import itertools
import math
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Deque, Iterator, Optional

import numpy as np

from .fm import INT16_SCALE, fm_modulate, occupied_bandwidth_hz, to_int16_iq
from .i18n import t
from .signal_gen import check_excursion, video_bandwidth_hz
from .video import VideoStandard, active_columns, render_picture
from .vtx import IDEAL, VtxEffects, VtxStream

#: A composite camera delivers about this many distinct columns (ITU-R BT.601), whatever
#: the sample rate. A sharper picture would put luma where no real one has any.
_CAMERA_COLUMNS = 720

#: Fewer pictures than this, all alike, are a still image. One JPEG already comes out of
#: ffmpeg as two or three pictures at the field rate, one GIF frame as five.
_STILL_MAX = 10

#: The pattern whose swing no picture exceeds (its bars are the corners of the RGB cube):
#: it stands in for the picture wherever the width of the signal is asked for.
WIDEST_PATTERN = "color_bars100"


class MediaError(ValueError):
    """The file cannot be shown; the text says why."""


def ffmpeg_path() -> Optional[str]:
    return shutil.which("ffmpeg")


def read_pictures(path: str, rows: int, cols: int, rate: str) -> Iterator[np.ndarray]:
    """The pictures of an image or a video, once through: uint8, rows x cols x 3, RGB.

    ``rate`` is pictures per second as ffmpeg takes it ("50", "60000/1001"); the source
    is repeated or thinned to it. The picture keeps its shape inside the 4:3 frame, with
    black on the sides it does not fill.
    """
    exe = ffmpeg_path()
    if exe is None:
        raise MediaError(t("Showing an image or a video needs ffmpeg, and it is not on the "
                           "PATH. Install it (Windows: winget install ffmpeg; Linux: "
                           "apt install ffmpeg; macOS: brew install ffmpeg)."))
    if not os.path.isfile(path):
        raise MediaError(t("No such image or video file: {path}", path=path))
    # square pixels first, so that "keeps its shape" has a meaning
    chain = (f"fps={rate},scale=trunc(iw*sar/2)*2:ih,setsar=1,"
             "scale=768:576:force_original_aspect_ratio=decrease,"
             "pad=768:576:(ow-iw)/2:(oh-ih)/2:black,"
             f"scale={_CAMERA_COLUMNS}:{rows}:flags=area,scale={cols}:{rows}:flags=bicubic")
    cmd = [exe, "-v", "error", "-nostdin", "-i", "file:" + path, "-map", "0:v:0",
           "-vf", chain, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    size = rows * cols * 3
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    # stderr into a file: a pipe nobody reads would stop ffmpeg once it is full
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err,
                                stdin=subprocess.DEVNULL, creationflags=flags)
        n = 0
        try:
            while True:
                raw = proc.stdout.read(size)
                if len(raw) < size:
                    break
                n += 1
                yield np.frombuffer(raw, np.uint8).reshape(rows, cols, 3)
            proc.wait()
            if n == 0:
                err.seek(0)
                said = err.read().decode("utf-8", "replace").strip().splitlines()
                raise MediaError(t("ffmpeg found no picture in {path}: {reason}", path=path,
                                   reason=said[-1] if said else t("no reason given")))
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()


class MediaSignal:
    """The FM signal of an image or a video. IQ is as to_int16_iq() returns it: whole
    numbers in complex64."""

    def __init__(self, path: str, std: VideoStandard, fs: float, deviation_pp_hz: float,
                 vtx: VtxEffects = IDEAL):
        self.path, self.std, self.fs = path, std, fs
        self.deviation_pp_hz, self.vtx = deviation_pp_hz, vtx
        self.occupied_bw_hz = occupied_bandwidth_hz(
            deviation_pp_hz, video_bandwidth_hz(WIDEST_PATTERN, std, vtx))
        #: samples after which sync, subcarrier and sound repeat
        self.loop_len = std.loop_samples(fs)
        self._cols = active_columns(std, fs)
        check_excursion(WIDEST_PATTERN, std, fs, deviation_pp_hz, vtx,
                        name=os.path.basename(path))
        head = list(itertools.islice(self._read(), _STILL_MAX))
        self.still = (len(head) < _STILL_MAX
                      and all(np.array_equal(head[0], p) for p in head[1:]))
        self.first = head[0]
        #: how much of the video loop() or filled() took; 0 before that
        self.buffered_s = 0.0

    # -- pictures -------------------------------------------------------------
    def _read(self) -> Iterator[np.ndarray]:
        # An interlaced camera takes its two fields one after the other, so it gets a
        # picture per field as well.
        rate = "60000/1001" if self.std.system_lines == 525 else "50"
        return read_pictures(self.path, self.std.active_lines, self._cols, rate)

    def _frames(self, repeat: bool) -> Iterator[np.ndarray]:
        """A picture for every frame of the standard; ``repeat``: over and over."""
        if self.still:
            yield from itertools.repeat(self.first, None if repeat else self.std.loop_frames)
            return
        pictures = (itertools.chain.from_iterable(iter(self._read, None)) if repeat
                    else self._read())
        if not self.std.interlace:
            yield from pictures
            return
        for first in pictures:
            second = next(pictures, first)
            frame = first.copy()
            frame[1::2] = second[1::2]
            yield frame

    def _composite(self, i: int, picture: np.ndarray) -> np.ndarray:
        return render_picture(self.std, self.fs, i, picture.astype(np.float32) / 255)

    # -- IQ -------------------------------------------------------------------
    def loop(self, max_samples: int = 0) -> np.ndarray:
        """A buffer that repeats without a seam in the sync, the subcarrier or the carrier
        phase: as many frames as fit, at least one loop of the standard. Only the picture
        jumps back to the first frame."""
        loops = 1 if self.still else max(1, max_samples // self.loop_len)
        n = loops * self.std.loop_frames
        frames = list(itertools.islice(self._frames(False), n))
        n = self._whole_loops(len(frames), n)
        pictures = itertools.islice(itertools.cycle(frames), n)
        v = np.concatenate([self._composite(i, p) for i, p in enumerate(pictures)])
        self.buffered_s = v.size / self.fs
        v = self.vtx.apply(v, self.fs, self.std.system_lines)
        return to_int16_iq(fm_modulate(v, self.fs, self.deviation_pp_hz,
                                       extra_hz=self._sound(v.size)))

    def _whole_loops(self, have: int, limit: int) -> int:
        """``have`` frames rounded up to whole loops of the standard."""
        k = self.std.loop_frames
        return min(limit, -(-have // k) * k)

    def _sound(self, n: int) -> Optional[np.ndarray]:
        """Sound for n samples: one loop of it, repeated."""
        sound = self.vtx.sound_hz(self.loop_len, self.fs)
        return None if sound is None else np.resize(sound, n)

    def _composites(self, repeat: bool) -> Iterator[np.ndarray]:
        """The composite of every frame. Without ``repeat`` a clip that ends inside a loop
        of the standard is started again to finish it."""
        def pictures() -> Iterator[np.ndarray]:
            n = 0
            for n, picture in enumerate(self._frames(repeat), start=1):
                yield picture
            rest = -n % self.std.loop_frames
            yield from itertools.islice(self._frames(True), rest)

        # A frame does not depend on the others up to here, and numpy works without the
        # interpreter lock, so a few are made at once.
        workers = min(4, os.cpu_count() or 1)
        with ThreadPoolExecutor(workers) as pool:
            waiting: Deque = collections.deque()
            for i, picture in enumerate(pictures()):
                waiting.append(pool.submit(self._composite, i, picture))
                if len(waiting) > workers:
                    yield waiting.popleft().result()
            while waiting:
                yield waiting.popleft().result()

    def chunks(self, repeat: bool = True) -> Iterator[np.ndarray]:
        """The signal frame by frame, with every state carried over; endless, or once
        through the video and to the end of the loop of the standard."""
        stream = VtxStream(self.vtx, self.fs, self.std.system_lines)
        sound = self._sound(self.loop_len)
        # A pattern is centred on its mean, which a video has only at its end. So the
        # middle between sync tip and white sits on the carrier.
        middle = stream.gain_dc * (self.std.sync_level + self.std.white_level) / 2
        cycles, at = 0.0, 0
        for composite in self._composites(repeat):
            hz = self.deviation_pp_hz * (stream(composite).astype(np.float64) - middle)
            if sound is not None:
                hz += sound[at:at + hz.size]
            at = (at + hz.size) % self.loop_len
            phase = cycles + np.cumsum(hz) / self.fs
            cycles = phase[-1] % 1.0
            yield _to_iq(phase)

    def __iter__(self) -> Iterator[np.ndarray]:
        """Endless: what write_iq() takes."""
        return self.chunks()

    def filled(self, max_samples: int, convert: Callable[[np.ndarray], np.ndarray],
               stopped: Callable[[], bool] = lambda: False) -> np.ndarray:
        """The video once through as one buffer to be repeated, up to ``max_samples``,
        each frame converted as soon as it is made to keep the memory small."""
        limit = max(1, max_samples // self.loop_len) * self.loop_len
        out = convert(np.zeros(0, np.complex64))        # of the right type, if still empty
        used, n, last = 0, 0, None

        def store(iq: np.ndarray) -> None:
            nonlocal out, used
            part = convert(iq)
            if used == 0:
                # all of it at once: joining the parts would take the memory twice
                out = np.empty((len(part) // iq.size * limit, *part.shape[1:]), part.dtype)
            out[used:used + len(part)] = part
            used += len(part)

        for iq in self.chunks(repeat=False):
            if stopped():
                break
            if last is not None:
                store(last)
            last, n = iq, n + iq.size
            if n >= limit:
                break
        if last is not None:
            store(_close_phase(last))
        self.buffered_s = n / self.fs
        return out[:used]


def _to_iq(phase_cycles: np.ndarray) -> np.ndarray:
    """Constant-envelope IQ at the level of to_int16_iq()."""
    x = (2 * np.pi * (phase_cycles - np.floor(phase_cycles))).astype(np.float32)
    iq = np.empty(x.size, np.complex64)
    iq.real = np.round(np.cos(x) * INT16_SCALE)
    iq.imag = np.round(np.sin(x) * INT16_SCALE)
    return iq


def _close_phase(iq: np.ndarray) -> np.ndarray:
    """The last frame of a buffer turned so that the carrier ends at phase 0, where the
    first sample takes over. At most half a cycle spread over the frame: 25 Hz."""
    end = math.atan2(iq[-1].imag, iq[-1].real)
    turn = np.exp(-1j * end * np.arange(1, iq.size + 1) / iq.size)
    iq = iq * turn
    return (np.round(iq.real) + 1j * np.round(iq.imag)).astype(np.complex64)


def first_picture(path: str, height: int = 288, width: int = 384) -> np.ndarray:
    """The first picture of the file for a preview, RGB 0..1."""
    pictures = read_pictures(path, height, width, "25")
    try:
        return next(pictures) / 255.0
    finally:
        pictures.close()
