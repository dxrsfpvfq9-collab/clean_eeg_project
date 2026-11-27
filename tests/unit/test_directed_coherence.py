import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import directed_coherence as dc  # noqa: E402


def _chain(seconds=300, seed=0, gap=None):
    """Three 256 Hz signals: 0 is a 10 Hz rhythm, 0 -> 1 (lag 31 ms), 1 -> 2 (lag 31 ms), nothing back.
    Signal 3 is an unrelated 10 Hz rhythm."""
    rng = np.random.default_rng(seed)
    n = seconds * 256
    e = rng.normal(size=(4, n))
    x = np.zeros((4, n))
    r, w = 0.97, 2 * np.pi * 10 / 256
    for t in range(16, n):
        x[0, t] = 2 * r * np.cos(w) * x[0, t - 1] - r * r * x[0, t - 2] + e[0, t]
        x[3, t] = 2 * r * np.cos(w) * x[3, t - 1] - r * r * x[3, t - 2] + e[3, t]
        x[1, t] = 0.5 * x[1, t - 1] + 0.25 * x[0, t - 8] + e[1, t]
        x[2, t] = 0.5 * x[2, t - 1] + 0.6 * x[1, t - 8] + e[2, t]
    return x


def test_direction_and_no_indirect_path():
    res = dc.analyze_sources(_chain(), n_surr=20)
    a, thr = res["icoh"]["Alpha"], max(res["thr"]["Alpha"], dc.MIN_ICOH)
    assert a[1, 0] > thr and a[2, 1] > thr                 # 0 -> 1 and 1 -> 2 are found
    assert a[0, 1] < thr and a[1, 2] < thr                 # and not the reverse
    assert a[2, 0] < 0.1 and a[2, 0] < 0.2 * a[2, 1]       # 0 -> 2 only through 1: iCoh leaves (most of) it out
    assert a[3].max() < thr and a[:, 3].max() < thr        # the unrelated rhythm connects to nothing
    assert a[1, 0] > 5 * a[0, 1]


def test_scale_of_a_signal_does_not_matter():
    x = _chain(seconds=120)
    y = x * np.array([[1.0], [50.0], [0.01], [3.0]])
    a = dc.analyze_sources(x, n_surr=0)
    b = dc.analyze_sources(y, n_surr=0)
    for m in ("icoh", "gpdc"):
        assert np.allclose(a[m]["Alpha"], b[m]["Alpha"], atol=1e-6)


def test_gpdc_outflow_shares_square_to_at_most_one():
    A, S = dc.fit_mvar(dc.prepare(_chain(seconds=120))[0])
    ic, gp = dc.icoh_gpdc(A, S, dc.FREQS, 128.0)
    assert ((gp ** 2).sum(axis=1) <= 1 + 1e-9).all() and (ic >= 0).all() and (ic <= 1).all()


def test_a_lag_never_spans_a_gap():
    valid = np.ones(100, bool)
    valid[40:50] = False
    rows = dc.lag_rows(valid, 5)
    assert rows.min() == 5 and 39 in rows and 55 in rows
    assert not any(40 <= t <= 54 for t in rows)


def test_left_out_stretch_is_ignored():
    x = _chain(seconds=200)
    keep = np.ones(x.shape[1], bool)
    keep[256 * 60:256 * 80] = False
    x[:, ~keep] = 1e4 * np.random.default_rng(1).normal(size=(4, int((~keep).sum())))   # junk, all correlated-free
    res = dc.analyze_sources(x, keep, n_surr=20)
    a, thr = res["icoh"]["Alpha"], max(res["thr"]["Alpha"], dc.MIN_ICOH)
    assert a[1, 0] > thr and a[0, 1] < thr
    # the indirect path 0 -> 2 is not zero out of a sharply resonant source (a known weakness of
    # the ratio); it must stay far under the real flows
    assert a[2, 0] < 0.1 and a[2, 0] < 0.2 * a[2, 1]


def test_flows_and_cover_row_report_only_significant_pairs():
    n = 3
    ic = np.array([[0, .01, .02], [.30, 0, .01], [.02, .20, 0]])
    sig = ic >= dc.MIN_ICOH
    nodes = [dict(rank=k + 1, site=s, region=r, region_name="g", x=0.0, y=10.0 * k) for k, (s, r) in
             enumerate((("O1", "L occipital"), ("PZ", "L parietal"), ("FZ", "L frontal")))]
    res = dict(nodes=nodes, bands={"Alpha": dict(icoh=ic, gpdc=ic, thr=0.01, sig=sig)}, n_model=4, seconds=300.0, label="x")
    fl = dc.flows(res)
    assert [(f[2]["site"], f[3]["site"]) for f in fl] == [("O1", "PZ"), ("PZ", "FZ")]
    txt, status, _ = dc.cover_row(res)
    assert status == "2 flows" and "L occipital to L parietal" in txt
    res["bands"]["Alpha"]["sig"] = np.zeros((n, n), bool)
    assert dc.cover_row(res)[1] == "None found"
