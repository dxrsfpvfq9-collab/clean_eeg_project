import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import rhythm_morphology as rm  # noqa: E402

FS = 256


def _noise(n, seed):
    rng = np.random.default_rng(seed)
    return np.cumsum(rng.normal(size=n)) * 0.02 + rng.normal(size=n) * 0.3


def _bursty(wave, seconds=240, seed=0):
    """A 10 Hz rhythm that waxes and wanes, plus background."""
    n = seconds * FS
    t = np.arange(n) / FS
    env = 1.0 + 0.8 * np.sin(2 * np.pi * 0.21 * t) * np.sin(2 * np.pi * 0.047 * t)
    return env * wave(2 * np.pi * 10.0 * t) * 2.0 + _noise(n, seed)


def test_arch_wave_passes_shape_tests_and_sinusoid_does_not():
    arch = lambda ph: np.abs(np.sin(ph / 2)) ** 3 - 0.4          # 10 Hz arches: sharp one way, round the other
    fa = dict(zip(rm.COLS, rm.features(_bursty(arch))))
    fs = dict(zip(rm.COLS, rm.features(_bursty(np.sin))))
    assert abs(fa["a_hz"] - 10.0) <= 0.5 and abs(fs["a_hz"] - 10.0) <= 0.5
    n_arch = sum(fa[q] > rm.SHAPE_CUT[q] for q in rm.SHAPE_CUT)
    n_sin = sum(fs[q] > rm.SHAPE_CUT[q] for q in rm.SHAPE_CUT if np.isfinite(fs[q]))
    assert n_arch >= 2 and n_sin == 0


def test_time_course_sees_bursts():
    n = 240 * FS
    t = np.arange(n) / FS
    gate = 0.3 + 2.7 * ((t % 5.0) < 1.0)                       # a 1 s burst every 5 s
    tc = rm.time_course(gate * np.sin(2 * np.pi * 10.0 * t) + _noise(n, 0) * 0.2, 10.0)
    assert 0.0 < tc["burst_frac"] < 0.5 and tc["n_bursts"] >= 3


def test_broad_hump_is_not_a_rhythm():
    f = np.linspace(0, 128, 513)
    hump = 1.0 / np.maximum(f, 0.5) + 0.05 * np.exp(-0.5 * ((f - 27) / 8.0) ** 2)
    peak = 1.0 / np.maximum(f, 0.5) + 0.5 * np.exp(-0.5 * ((f - 20) / 0.6) ** 2)
    assert rm.prominence(f, hump, 27.0) < rm.MIN_PROM <= rm.prominence(f, peak, 20.0)


def test_analyze_names_mu_only_for_central_arch(tmp_path):
    arch = lambda ph: np.abs(np.sin(ph / 2)) ** 3 - 0.4
    src = np.vstack([_bursty(arch, seed=1), _bursty(np.sin, seed=2), _noise(240 * FS, 3)]).astype(np.float32)
    p = tmp_path / "x.sources.npz"
    np.savez(p, sources=src, order=np.array([0, 1, 2]), fft_peak=np.array([10.0, 10.0, 3.0], np.float32),
             user=np.array(["Accept"] * 3), pct=np.array([50.0, 30.0, 20.0], np.float32),
             max_site=np.array(["C4", "O1", "FZ"]), peak_label=np.array([["a", "Postcentral Gyrus", "b"]] * 3),
             label=np.array("test"))
    res = rm.analyze(str(p))
    assert [r["site"] for r in res["rhythms"]] == ["C4", "O1"]           # the noise row is not a rhythm
    assert res["mu"]["call"] == "Probable" and res["mu"]["sides"] == ["right"]
    assert not res["rhythms"][1]["arch"]
    assert rm.cover_row(res)[1] == "Mu: probable"
