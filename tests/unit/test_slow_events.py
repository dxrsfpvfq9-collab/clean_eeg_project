import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import slow_events as se  # noqa: E402
from scipy.signal import welch  # noqa: E402

FS = 256
SITES = ['FP1', 'FP2', 'F7', 'F3', 'FZ', 'F4', 'F8', 'T3', 'C3', 'CZ', 'C4', 'T4', 'T5', 'P3', 'PZ', 'P4', 'T6', 'O1', 'O2']


def recording(seconds=120, slow_amp=0.0, alpha_amp=8.0, burst=None, blink=None, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(seconds * FS) / FS
    sigs = {}
    for s in SITES:
        x = np.cumsum(rng.standard_normal(len(t))) * 0.35           # 1/f-like background
        x = x - np.convolve(x, np.ones(FS) / FS, "same")
        x += rng.standard_normal(len(t)) * 2
        if s in ("O1", "O2", "P3", "P4", "PZ"):
            x += alpha_amp * np.sin(2 * np.pi * 10 * t + rng.uniform(0, 6))
            x += slow_amp * np.sin(2 * np.pi * 4.25 * t)
        if burst and s not in se.EYE:
            m = (t >= burst[0]) & (t < burst[1])
            x[m] += 45 * np.sin(2 * np.pi * 3.5 * t[m])
        if blink and s in ("FP1", "FP2"):
            m = (t >= blink[0]) & (t < blink[1])
            x[m] += 150 * np.sin(2 * np.pi * 3.5 * t[m])
        sigs[s] = x
    return sigs


def cp_of(sigs):
    out = {}
    for s, x in sigs.items():
        f, p = welch(x, fs=FS, nperseg=4 * FS, average="median")
        out[s] = {"_f": f, "_spec": p}
    return out


def res_of(sigs):
    b, dur = se.bursts(sigs, FS)
    tot = sum(x["t1"] - x["t0"] for x in b)
    return dict(rhythm=se.slow_rhythm(cp_of(sigs)), bursts=b, burst_s=tot, dur=dur, burst_s_per_10min=600 * tot / dur)


def test_alpha_only_recording_has_no_slow_rhythm_and_no_bursts():
    r = res_of(recording())
    assert r["rhythm"]["prom"] < se.RHYTHM_PROM["EC"] and not r["rhythm"]["dominant"]
    assert r["bursts"] == [] and se.calls(r, "EC") == (False, False)


def test_sharp_4_hz_rhythm_is_found_and_is_dominant():
    r = res_of(recording(slow_amp=14.0, alpha_amp=3.0))
    rh = r["rhythm"]
    assert abs(rh["hz"] - 4.25) <= 0.25 and rh["prom"] >= se.RHYTHM_PROM["EC"] and rh["dominant"]
    assert rh["sites"][0] in ("O1", "O2", "P3", "P4", "PZ")
    assert se.calls(r, "EC")[0]


def test_a_five_second_burst_is_found_at_its_time():
    r = res_of(recording(burst=(60.0, 65.0)))
    assert len(r["bursts"]) == 1
    b = r["bursts"][0]
    assert abs(b["t0"] - 60) < 1.0 and abs(b["t1"] - 65) < 1.0 and abs(b["hz"] - 3.5) <= 0.5
    assert se.calls(r, "EC")[1]


def test_slow_waves_led_by_the_frontal_poles_are_not_a_burst():
    r = res_of(recording(blink=(60.0, 65.0)))
    assert r["bursts"] == []
