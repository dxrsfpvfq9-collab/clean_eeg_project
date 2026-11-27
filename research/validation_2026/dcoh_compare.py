"""Directed coherence: ICA sources versus fixed regions of the cleaned EEG.

Three checks on the studies that already have new-style sidecars:
  null      every component circularly shifted by its own offset BEFORE the regions are formed, so
            no flow between components exists. Whatever the region version still reports is
            leakage (overlapping regions), not flow.
  halves    first half versus second half of the recording: do the same flows come back?
  repeats   two recordings of one client in the same condition, where the store has them.
Ids only.   py research/validation_2026/dcoh_compare.py [--limit N]
"""
import argparse, os, sqlite3, sys
import numpy as np
from scipy.stats import spearmanr
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
import directed_coherence as dc
ST = r"C:\BrainPanel\source_db"
BANDS = [b for b, _, _ in dc.BANDS]


def offdiag(m):
    return m[~np.eye(len(m), dtype=bool)]


def roi_null(npz, seed=0):
    """Region flows after destroying every relation between components."""
    z = np.load(npz, allow_pickle=True)
    got = dc.roi_signals(npz)
    if got is None:
        return None
    # rebuild the region signals from shifted components: same weights, same spectra
    rng = np.random.default_rng(seed)
    src = z["sources"].astype(np.float32)
    T = src.shape[1]
    sh = np.stack([np.roll(src[k], int(rng.integers(T // 10, T - T // 10))) for k in range(len(src))])
    tmp = os.path.join(os.environ.get("TEMP", "."), "dcoh_null.npz")
    np.savez(tmp, **{k: (sh if k == "sources" else z[k]) for k in z.files})
    r = dc.analyze_roi(tmp, n_surr=0)
    os.remove(tmp)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    con = sqlite3.connect(os.path.join(ST, "sources.db"))
    rows = con.execute("SELECT id, client, cond, rec_start FROM studies WHERE status='ok' AND processed_at >= '2026-11-27' "
                       "ORDER BY rec_start DESC").fetchall()
    meta = {r[0]: r[1:] for r in rows}
    ids = [r[0] for r in rows][:a.limit]
    full = {"ica": {}, "roi": {}}
    null_ratio, null_med, real_med, leak = [], [], [], []
    half = {"ica": {b: [] for b in BANDS}, "roi": {b: [] for b in BANDS}}
    half_dir = {"ica": {b: [] for b in BANDS}, "roi": {b: [] for b in BANDS}}
    for n, sid in enumerate(ids):
        p = os.path.join(ST, "npz", sid + ".sources.npz")
        try:
            for m, fn in (("ica", dc.analyze), ("roi", dc.analyze_roi)):
                r = fn(p, n_surr=0)
                if r is None:
                    continue
                full[m][sid] = r
                h0, h1 = fn(p, n_surr=0, part=0), fn(p, n_surr=0, part=1)
                if h0 is None or h1 is None:
                    continue
                for b in BANDS:
                    x, y = h0["bands"][b]["icoh"], h1["bands"][b]["icoh"]
                    if len(x) >= 4:
                        half[m][b].append(spearmanr(offdiag(x), offdiag(y))[0])
                        dx, dy = offdiag(x - x.T), offdiag(y - y.T)        # direction: i<-j minus j<-i
                        big = np.abs(dx) >= np.percentile(np.abs(dx), 75)  # the clearest directions of half 1
                        half_dir[m][b].append(float(np.mean(np.sign(dx[big]) == np.sign(dy[big]))))
            if sid in full["roi"]:
                nl = roi_null(p)
                rr = full["roi"][sid]
                real = np.concatenate([offdiag(rr["bands"][b]["icoh"]) for b in BANDS])
                nul = np.concatenate([offdiag(nl["bands"][b]["icoh"]) for b in BANDS])
                real_med.append(np.median(real)); null_med.append(np.median(nul)); leak.append(rr["leak"])
                null_ratio.append(spearmanr(real, nul)[0])
        except Exception as exc:
            print(sid, "error", type(exc).__name__, exc)
        if n % 10 == 0:
            print(n, len(ids), flush=True)
    print(f"\nstudies: ica {len(full['ica'])}, regions {len(full['roi'])} (regions need 11+ non-artifact components)")
    for m in ("ica", "roi"):
        v = np.concatenate([offdiag(r["bands"][b]["icoh"]) for r in full[m].values() for b in BANDS])
        print(f"{m}: iCoh over all pairs and bands: median {np.median(v):.3f}, 90th {np.percentile(v, 90):.3f}, 99th {np.percentile(v, 99):.3f}; "
              f"share of pairs >= 0.05: {100 * np.mean(v >= 0.05):.0f}%")
    if real_med:
        print(f"\nNULL (components scrambled, so no flow exists), {len(real_med)} studies:")
        print(f"  regions, real data: median iCoh {np.median(real_med):.3f}; scrambled: {np.median(null_med):.3f}")
        print(f"  the scrambled pattern predicts the real pattern: Spearman r median {np.median(null_ratio):.2f}")
        print(f"  zero-lag overlap between regions (median |r|): {np.median(leak):.2f}")
    print("\nHALVES: same flows in both halves? (Spearman r over pairs, median over studies) and, for the clearest quarter of "
          "directions in the first half, the share that keep their direction in the second (50% = chance)")
    for m in ("ica", "roi"):
        print(f"  {m}: " + "  ".join(f"{b} r {np.nanmedian(half[m][b]):.2f} dir {100 * np.nanmedian(half_dir[m][b]):.0f}%" for b in BANDS)
              + f"  (n {len(half[m]['Alpha'])})")
    # repeats: same client and condition, both analysed. Regions compare pair by pair; ICA by region pair.
    by = {}
    for sid in full["roi"]:
        by.setdefault((meta[sid][0], meta[sid][1]), []).append(sid)
    pairs = [(v[0], v[1]) for v in by.values() if len(v) >= 2]
    print(f"\nREPEATS (same client and condition): {len(pairs)} pairs with the region version")
    for b in BANDS:
        rs = [spearmanr(offdiag(full["roi"][x]["bands"][b]["icoh"]), offdiag(full["roi"][y]["bands"][b]["icoh"]))[0] for x, y in pairs]
        if rs:
            print(f"  regions {b}: r median {np.median(rs):.2f}")


if __name__ == "__main__":
    main()
