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


sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
from rhythm_morphology import COLS, aperiodic_fit, features, peak_over, wave_shape   # noqa: E402,F401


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
