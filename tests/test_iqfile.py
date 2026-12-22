"""Files with noise, a carrier offset and a length.

The numbers are the point: a run that steps the CNR 1 dB at a time is only worth
something if 1 dB in the option is 1 dB in the file. So the ratio, the offset and the
drift are MEASURED here from the bytes on disk, not read back from the code that
made them.
"""
import math
import os
import sys
import threading

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpv_emulator import cli, iqfile
from fpv_emulator.backends import FileSink, NullSink, TxConfig, make_sink
from fpv_emulator.bands import load_band_table
from fpv_emulator.config import validate_scenario
from fpv_emulator.fm import to_int16_iq
from fpv_emulator.iqfile import FileOptions, WriteCancelled, write_iq
from fpv_emulator.scenarios import ScenarioRunner
from fpv_emulator.signal_gen import check_offset_aliasing, generate_frame_iq
from fpv_emulator.video import PAL50

FS = 20e6


@pytest.fixture(scope="module")
def frame():
    return to_int16_iq(generate_frame_iq("color_bars", PAL50, FS, 6e6).iq)


def _read(path):
    raw = np.fromfile(path, dtype=np.int16)
    return raw[0::2].astype(float) + 1j * raw[1::2]


def _split(path, frame):
    """The file as carrier * gain + residue, by least squares against the clean frame."""
    x = _read(path)
    clean = np.resize(frame, x.size).astype(complex)
    gain = np.vdot(clean, x) / np.vdot(clean, clean)
    return abs(gain) ** 2 * np.mean(abs(clean) ** 2), x - gain * clean


# ------------------------------ off by default -----------------------------
def test_without_options_the_file_is_the_bare_frame(tmp_path, frame):
    assert not FileOptions().active
    path = tmp_path / "a.iq"
    assert write_iq(str(path), frame, FS) == frame.size
    want = np.stack([frame.real, frame.imag], axis=-1).astype(np.int16)
    assert path.read_bytes() == want.tobytes()


def test_npy_is_what_numpy_would_have_saved(tmp_path, frame):
    write_iq(str(tmp_path / "a.npy"), frame, FS)
    np.save(tmp_path / "b.npy", frame.astype(np.complex64))
    assert (tmp_path / "a.npy").read_bytes() == (tmp_path / "b.npy").read_bytes()


# ----------------------------------- noise ----------------------------------
@pytest.mark.parametrize("fs", [15.36e6, 30.72e6])
@pytest.mark.parametrize("cnr", [-5, 3, 4, 25])
def test_the_file_has_the_ratio_that_was_asked_for(tmp_path, fs, cnr):
    """In 17 MHz at any sample rate — including one narrower than that."""
    frame = to_int16_iq(generate_frame_iq("color_bars", PAL50, fs, 6e6).iq)
    path = tmp_path / "n.iq"
    write_iq(str(path), frame, fs, FileOptions(cnr_db=cnr))
    carrier, noise = _split(path, frame)
    density = np.mean(abs(noise) ** 2) / fs
    assert 10 * math.log10(carrier / (density * 17e6)) == pytest.approx(cnr, abs=0.05)


def test_the_reference_bandwidth_is_a_parameter(tmp_path, frame):
    path = tmp_path / "n.iq"
    write_iq(str(path), frame, FS, FileOptions(cnr_db=10, cnr_bw_hz=FS))
    carrier, noise = _split(path, frame)
    assert 10 * math.log10(carrier / np.mean(abs(noise) ** 2)) == pytest.approx(10, abs=0.05)


def test_the_noise_is_white_and_circular(tmp_path, frame):
    path = tmp_path / "n.iq"
    write_iq(str(path), frame, FS, FileOptions(cnr_db=0))
    _, noise = _split(path, frame)
    power = np.mean(abs(noise) ** 2)
    n = noise[: noise.size // 256 * 256].reshape(-1, 256)
    psd = np.mean(abs(np.fft.fft(n, axis=1)) ** 2, axis=0) / 256 / power
    assert psd.min() > 0.85 and psd.max() < 1.15        # 1560 averages: 2.5 % each
    assert abs(np.mean(noise ** 2)) / power < 0.01, "I and Q must be independent and equal"


@pytest.mark.parametrize("cnr", [-20, 0, 30])
def test_the_peaks_fit_into_16_bits(tmp_path, frame, cnr):
    path = tmp_path / "n.iq"
    write_iq(str(path), frame, FS, FileOptions(cnr_db=cnr))
    raw = np.fromfile(path, dtype=np.int16)
    assert np.mean((raw == 32767) | (raw == -32768)) < 1e-5


def test_the_seed_decides_the_noise(tmp_path, frame):
    def make(**kw):
        path = tmp_path / "n.iq"
        write_iq(str(path), frame, FS, FileOptions(cnr_db=10, **kw))
        return path.read_bytes()
    assert make() == make(seed=1)
    assert make() != make(seed=2)
    # a longer file is the shorter one continued, so a run can be extended
    assert make(seconds=0.03).startswith(make(seconds=0.01))


def test_the_noise_does_not_repeat_with_the_frame(tmp_path, frame):
    path = tmp_path / "n.iq"
    write_iq(str(path), frame, FS, FileOptions(cnr_db=0, seconds=2 * frame.size / FS))
    _, noise = _split(path, frame)
    a, b = np.split(noise, 2)
    assert abs(np.vdot(a, b)) / np.vdot(a, a).real < 0.01


# ------------------------------- carrier offset ------------------------------
@pytest.mark.parametrize("cfo, drift", [(50e3, 0.0), (0.0, 2e6), (-120e3, 3e6)])
def test_the_carrier_is_where_it_was_asked_to_be(tmp_path, frame, cfo, drift):
    """Measured as the phase left over against the clean signal, across several
    frames and write blocks — a jump at either kind of seam would show."""
    path = tmp_path / "c.iq"
    write_iq(str(path), frame, FS, FileOptions(cfo_hz=cfo, drift_hz_s=drift, seconds=0.05))
    x = _read(path)
    assert x.size == 1_000_000 > 2 * iqfile._BLOCK
    sec = np.arange(x.size) / FS
    phase = np.unwrap(np.angle(x * np.conj(np.resize(frame, x.size)))) / (2 * np.pi)
    quad, lin, _ = np.polyfit(sec, phase, 2)
    assert lin == pytest.approx(cfo, abs=1.0)
    assert 2 * quad == pytest.approx(drift, abs=50.0)
    assert np.abs(phase - np.polyval([quad, lin, _], sec)).max() < 1e-3


def test_an_offset_that_folds_the_signal_is_reported():
    with pytest.warns(UserWarning, match="Aliasing"):
        check_offset_aliasing(["color_bars"], PAL50, FS, 6e6, 7e6)


def test_the_furthest_offset_counts_the_drift():
    opt = FileOptions(cfo_hz=-1e3, drift_hz_s=-2e3)
    assert opt.max_offset_hz(3.0) == 7e3
    assert FileOptions(cfo_hz=5e3, drift_hz_s=-1e3).max_offset_hz(2.0) == 5e3


# ------------------------------ a run that stops -----------------------------
def test_a_stopped_run_leaves_the_old_file_alone(tmp_path, frame):
    path = tmp_path / "a.iq"
    path.write_bytes(b"yesterday")
    answers = iter([False, True])
    with pytest.raises(WriteCancelled):
        write_iq(str(path), frame, FS, FileOptions(seconds=1.0), should_stop=lambda: next(answers))
    assert path.read_bytes() == b"yesterday"
    assert os.listdir(tmp_path) == ["a.iq"], "no half-written file may stay behind"


def test_stop_reaches_a_file_that_is_being_written(tmp_path):
    stop = threading.Event()
    stop.set()
    sink = FileSink(TxConfig(fs=FS, freq_hz=0.0), str(tmp_path / "a.iq"), FileOptions(seconds=60.0))
    with pytest.raises(WriteCancelled):
        ScenarioRunner(sink, load_band_table()).run(_scenario(), stop=stop)
    assert os.listdir(tmp_path) == []


def test_a_pausing_sweep_writes_its_file_once(tmp_path, monkeypatch):
    written = []
    monkeypatch.setattr("fpv_emulator.backends.write_iq",
                        lambda path, *a, **k: (written.append(path), open(path, "wb").close()))
    sink = FileSink(TxConfig(fs=FS, freq_hz=0.0), str(tmp_path / "a.iq"))
    ScenarioRunner(sink, load_band_table()).run(
        {"type": "sweep", "sweep": {"channels": ["R1", "R2", "R3"], "dwell_s": 0.01,
                                    "pause_s": 0.01, "loops": 1}}, stop=threading.Event())
    assert len(written) == 1


# --------------------------------- scenarios ---------------------------------
def _scenario(**file):
    return {"name": "t", "type": "static", "static": {"freq_mhz": 5800, "hold_s": 0.01},
            **({"file": file} if file else {})}


def test_a_scenario_block_is_read():
    validate_scenario(_scenario(cnr_db="12", cfo_hz=1e3, seed=7, seconds=None))
    opt = FileOptions.from_dict({"cnr_db": "12", "cfo_hz": 1e3, "seed": 7, "seconds": None})
    assert opt == FileOptions(cnr_db=12.0, cfo_hz=1e3, seed=7)


@pytest.mark.parametrize("bad", [
    {"cnr": 10},                    # misspelt: must not pass as a clean file
    {"cnr_db": "loud"},
    {"cnr_db": float("nan")},
    {"cnr_bw_hz": 0},
    {"seconds": -1},
    {"seed": -1},
    {"cfo_hz": float("inf")},
])
def test_a_bad_block_is_named_when_the_scenario_loads(bad):
    with pytest.raises(ValueError, match=next(iter(bad))):
        validate_scenario(_scenario(**bad))


def test_a_block_that_is_not_a_mapping_is_refused():
    with pytest.raises(ValueError, match="file:"):
        validate_scenario({**_scenario(), "file": 10})


def test_only_the_file_backend_takes_the_options(tmp_path, recwarn):
    cfg = TxConfig(fs=FS, freq_hz=0.0)
    opt = FileOptions(cnr_db=10)
    assert make_sink("file", cfg, str(tmp_path / "a.iq"), opt).options == opt
    assert not recwarn.list
    with pytest.warns(UserWarning, match="backend=file only"):
        assert isinstance(make_sink("null", cfg, file_options=opt), NullSink)


# ------------------------------------- CLI ------------------------------------
def test_gen_takes_every_option(tmp_path, frame, capsys):
    out, want = tmp_path / "a.iq", tmp_path / "b.iq"
    assert cli.main(["--lang", "en", "gen", "--seconds", "0.03", "--cnr-db", "-3",
                     "--cnr-bw-hz", "18e6", "--cfo-hz", "-50e3", "--drift-hz-s", "1e3",
                     "--seed", "9", "--out", str(out)]) == 0
    write_iq(str(want), frame, FS, FileOptions(-3.0, 18e6, -50e3, 1e3, 0.03, 9))
    assert out.read_bytes() == want.read_bytes()
    said = capsys.readouterr().out
    assert "CNR -3 dB in 18 MHz" in said and "-50 kHz" in said and "0.03 s" in said


def test_gen_refuses_a_bad_value_in_words(tmp_path, capsys):
    assert cli.main(["--lang", "en", "gen", "--cnr-bw-hz", "0", "--out", str(tmp_path / "a")]) == 1
    assert "cnr_bw_hz" in capsys.readouterr().err


def test_tx_flags_override_the_scenario_key_by_key(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text("type: static\nsignal: {deviation_pp_hz: 6.0e6}\n"
                    "static: {freq_mhz: 5800, hold_s: 0.01}\n"
                    "file: {cnr_db: 5, seed: 3}\n", encoding="utf-8")
    out, want = tmp_path / "tx.iq", tmp_path / "b.iq"
    frame = to_int16_iq(generate_frame_iq("color_bars", PAL50, FS, 6e6).iq)
    for flags, opt in (([], FileOptions(cnr_db=5, seed=3)),
                       (["--cnr-db", "6"], FileOptions(cnr_db=6, seed=3))):
        assert cli.main(["tx", "--backend", "file", "--scenario", str(path),
                         "--out", str(out), *flags]) == 0
        write_iq(str(want), frame, FS, opt)
        assert out.read_bytes() == want.read_bytes()


def test_the_flags_are_refused_where_they_could_not_apply(capsys):
    """A run on air with --cnr-db would be clean and look as if it were not."""
    assert cli.main(["--lang", "en", "tx", "--backend", "null", "--freq-mhz", "5800",
                     "--cnr-db", "10", "--duration", "0.01"]) == 1
    assert "--cnr-db" in capsys.readouterr().err


@pytest.mark.parametrize("value, want", [("-50e3", -50e3), ("-5E-1", -0.5),
                                         ("-.5", -0.5), ("-30", -30.0)])
def test_a_negative_number_in_any_notation_is_a_value_not_an_option(value, want):
    """argparse before 3.13 took "-50e3" for the start of another option, so
    `--cfo-hz -50e3` failed with "expected one argument" on Python 3.11/3.12 —
    the versions setup.sh and setup.bat prefer."""
    args = cli.build_parser().parse_args(["gen", "--cfo-hz", value, "--out", "x.iq"])
    assert args.cfo_hz == want


def test_a_mistyped_option_is_still_refused():
    """Only tokens that begin with a digit after the minus are numbers."""
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["gen", "--cfo-hz", "--seed", "1"])
