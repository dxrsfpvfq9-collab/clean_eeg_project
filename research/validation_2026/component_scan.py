"""Per-component time-course features for every stored cascade (source database sidecars).

Two questions, one pass over <store>/npz:
  1. How many components are spent on artifact? (machine rejects, mains, and ACCEPTED components
     that are transient, muscle-like or slow with no rhythm.)
  2. Is there a mu rhythm? (central 8-13 Hz component with an arch / wicket wave shape.)

Writes <store>/component_scan.npz (one row per component, study ids only). Nothing is recomputed
through the pipeline; the stored `sources` are the cascade's own component time courses.

    py research/validation_2026/component_scan.py [--limit N]
"""
import argparse
import os
import sqlite3
import sys

import numpy as np
from scipy.signal import butter, sosfiltfilt, welch

ST = r"C:\BrainPanel\source_db"
FS = 256.0


def aperiodic_fit(f, p, lo=2.0, hi=45.0):
    """Robust log-log line under the spectrum: two passes, dropping bins above the line."""
    m = (f >= lo) & (f <= hi) & (p > 0)
    x, y = np.log10(f[m]), np.log10(p[m])
    keep = np.ones(len(x), bool)
    for _ in range(3):
        b = np.polyfit(x[keep], y[keep], 1)
        r = y - np.polyval(b, x)
        keep = r < np.percentile(r[keep], 60)
        if keep.sum() < 8:
            break
    return b


def peak_over(f, p, b, lo, hi):
    """Tallest local maximum of spectrum / line in [lo, hi]: (Hz, ratio) or (nan, 1)."""
    ratio = p / (10 ** np.polyval(b, np.log10(np.maximum(f, 1e-6))))
    idx = np.where((f >= lo) & (f <= hi))[0]
    best = (np.nan, 1.0)
    for i in idx:
        if ratio[i] > ratio[i - 1] and ratio[i] >= ratio[i + 1] and ratio[i] > best[1]:
            best = (float(f[i]), float(ratio[i]))
    return best


def wave_shape(x, hz):
    """Arch-shape measures on the strongest third of 1 s windows of rhythm at `hz`.

    asym: |log(sharpness of one extremum / the other)| -- 0 for a sinusoid, larger for an arch
    (sign is dropped: ICA polarity is arbitrary).  bic: phase coupling between hz and 2*hz
    (0..1), which a non-sinusoidal wave has and two unrelated rhythms do not.
    """
    lo, hi = max(hz - 2.0, 4.0), hz + 2.0
    nb = sosfiltfilt(butter(4, [lo, hi], btype="band", fs=FS, output="sos"), x)
    wide = sosfiltfilt(butter(4, [max(hz - 4.0, 2.0), min(3.0 * hz, 45.0)], btype="band", fs=FS, output="sos"), x)
    n = len(x) // 256
    pw = (nb[:n * 256].reshape(n, 256) ** 2).mean(axis=1)
    strong = np.zeros(len(x), bool)
    for i in np.argsort(pw)[-max(n // 3, 5):]:
        strong[i * 256:(i + 1) * 256] = True
    d = np.diff(np.sign(np.diff(nb)))
    pk = np.where(d < 0)[0] + 1
    tr = np.where(d > 0)[0] + 1
    w = 4                                   # ~16 ms either side
    def sharp(ix, sgn):
        ix = ix[(ix > w + 2) & (ix < len(x) - w - 2) & strong[np.clip(ix, 0, len(x) - 1)]]
        if len(ix) < 30:
            return np.nan
        # the wide-band extremum near the narrow-band one
        off = np.arange(-2, 3)
        seg = wide[ix[:, None] + off[None, :]] * sgn
        j = ix + off[seg.argmax(axis=1)]
        return float(np.mean(sgn * (2 * wide[j] - wide[j - w] - wide[j + w]) / 2))
    sp, st_ = sharp(pk, 1.0), sharp(tr, -1.0)
    asym = abs(np.log(sp / st_)) if sp and st_ and sp > 0 and st_ > 0 else np.nan
    # bicoherence at (hz, hz) over 2 s windows
    L = 512
    m = len(x) // L
    X = np.fft.rfft(x[:m * L].reshape(m, L) * np.hanning(L), axis=1)
    k = int(round(hz * L / FS))
    if 2 * k >= X.shape[1] or m < 8:
        return asym, np.nan
    num = np.abs(np.mean(X[:, k] * X[:, k] * np.conj(X[:, 2 * k])))
    den = np.sqrt(np.mean(np.abs(X[:, k] * X[:, k]) ** 2) * np.mean(np.abs(X[:, 2 * k]) ** 2))
    return asym, float(num / den) if den > 0 else np.nan


def features(x):
    f, p = welch(x, fs=FS, nperseg=1024)
    band = lambda a, b: p[(f >= a) & (f < b)].sum()
    tot = band(1.5, 45.0) or 1e-30
    b = aperiodic_fit(f, p)
    hz, ratio = peak_over(f, p, b, 4.0, 30.0)
    seg = x[:len(x) // 512 * 512].reshape(-1, 512)
    v = np.sort((seg ** 2).mean(axis=1))[::-1]
    top10 = v[:max(len(v) // 10, 1)].sum() / (v.sum() or 1e-30)
    a_hz, a_ratio = peak_over(f, p, b, 7.5, 13.5)
    h_ratio, asym, bic = np.nan, np.nan, np.nan
    if a_ratio >= 2.0:
        # harmonic: power at 2f against its own flanks (2-4 Hz either side), not the fitted line
        c = p[(f >= 2 * a_hz - 1.0) & (f <= 2 * a_hz + 1.0)].max()
        fl = np.r_[p[(f >= 2 * a_hz - 4.0) & (f < 2 * a_hz - 2.0)], p[(f > 2 * a_hz + 2.0) & (f <= 2 * a_hz + 4.0)]]
        h_ratio = float(c / np.median(fl)) if len(fl) else np.nan
        asym, bic = wave_shape(x, a_hz)
    return [band(1.5, 4) / tot, band(4, 8) / tot, band(8, 13) / tot, band(13, 20) / tot, band(20, 45) / tot,
            b[0], hz, ratio, top10, a_hz, a_ratio, h_ratio, asym, bic]


COLS = ["delta", "theta", "alpha", "beta", "hibeta", "slope", "pk_hz", "pk_ratio", "top10",
        "a_hz", "a_ratio", "h_ratio", "asym", "bic"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    con = sqlite3.connect(os.path.join(ST, "sources.db"))
    ids = [r[0] for r in con.execute("SELECT id FROM studies WHERE status='ok' ORDER BY rec_start DESC")]
    if a.limit:
        ids = ids[:a.limit]
    sid, rank, orig, rows = [], [], [], []
    for n, s in enumerate(ids):
        p = os.path.join(ST, "npz", s + ".sources.npz")
        if not os.path.exists(p):
            continue
        try:
            z = np.load(p, allow_pickle=True)
            src, order = z["sources"], z["order"]
        except Exception as e:
            print(s, "unreadable", type(e).__name__); continue
        if src is None or src.ndim != 2:
            continue
        for r, k in enumerate(order):
            x = src[int(k)].astype(float)
            if not np.isfinite(x).all() or x.std() == 0:
                continue
            sid.append(s); rank.append(r + 1); orig.append(int(k)); rows.append(features(x))
        if n % 100 == 0:
            print(n, len(ids), flush=True)
    np.savez(os.path.join(ST, "component_scan.npz"), study=np.array(sid), rank=np.array(rank),
             orig=np.array(orig), X=np.array(rows, dtype=np.float32), cols=np.array(COLS))
    print("components", len(rows))


if __name__ == "__main__":
    sys.exit(main())
