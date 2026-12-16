"""The default signal must not move: two other projects are tested against it.

These are samples of the buffer v0.6.3 put out, taken with that version. If this test
fails, the change belongs behind an option that is off by default.
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator.fm import to_int16_iq
from fpv_emulator.scenarios import SignalParams
from fpv_emulator.signal_gen import generate_frame_iq
from fpv_emulator.video import get_standard

V063 = {
    "PAL50": (399360, [
        (-7469, -14583), (7126, 14753), (-2314, 16220), (-8825, -13804), (16140, -2815),
        (-11872, -11291), (-2718, 16157), (-13392, -9438), (16244, -2137), (-7788, -14415),
        (1066, 16349), (-15803, -4325), (16202, 2435), (-4314, -15806), (7858, 14377),
        (-16367, -749), (13670, 9032), (-3151, -16078), (14054, 8422), (-16384, -5),
        (8171, 14201), (-4914, -15630), (16366, 765), (-16236, -2196)]),
    "NTSC60": (333002, [
        (-6287, -15130), (-15780, 4406), (9959, -13010), (-10509, -12570), (2857, 16133),
        (3037, -16100), (16323, -1418), (-3947, -15902), (5914, -15279), (14757, 7119),
        (-16076, 3163), (11230, 11930), (-15869, 4074), (-6320, -15116), (16228, 2258),
        (5607, -15395), (-9391, 13426), (10179, -12838), (9548, -13314), (16384, -89),
        (16012, 3473), (14712, 7211), (-6223, -15156), (-16342, -1169)]),
}


@pytest.mark.parametrize("name", V063)
def test_the_buffer_is_the_one_of_v0_6_3(name):
    size, samples = V063[name]
    frame = generate_frame_iq("color_bars", get_standard(name), 20e6, 7e6)
    iq = to_int16_iq(frame.iq)
    assert iq.size == size
    at = np.arange(1234, size, size // 24)[:24]
    # the phase of FM sums over the whole frame, so even a small change anywhere shows.
    # Two steps of 16384 are left for another processor's sine.
    got = np.stack([iq[at].real, iq[at].imag], axis=1)
    assert np.abs(got - np.array(samples)).max() <= 2


def test_the_defaults_have_not_moved():
    sp = SignalParams.from_dict({})
    assert (sp.standard, sp.pattern, sp.sample_rate, sp.deviation_pp_hz) == \
        ("PAL50", "color_bars", 20e6, 7e6)
    assert not sp.vtx.active and not sp.color_burst
