"""Mu rhythm search over the stored cascades. Reads <store>/component_scan.npz + sources.db.

A mu candidate is an ACCEPTED component with its scalp maximum at C3 or C4, a clear 8-13 Hz peak,
and an arch (wicket) wave shape: a beta harmonic at twice the peak, phase-locked to it, and one
extremum sharper than the other. Occipital alpha (max at O1/O2) is the control group.
Prints ids only.   py research/validation_2026/mu_search.py [--plot N]
"""
import argparse, os, sqlite3
import numpy as np
ST = r"C:\BrainPanel\source_db"


def load():
    z = np.load(os.path.join(ST, "component_scan.npz"))
    X = {k: z["X"][:, i].astype(float) for i, k in enumerate(z["cols"])}
    con = sqlite3.connect(os.path.join(ST, "sources.db"))
    meta = {(s, r): t for s, r, *t in con.execute(
        "SELECT study_id, rank, pct, accept, line, max_site, lobe, region, ba, side FROM components")}
    st = {s: t for s, *t in con.execute("SELECT id, cond, age, client, rec_start FROM studies")}
    return z, X, meta, st


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--plot", type=int, default=0)
    a = ap.parse_args()
    z, X, meta, st = load()
    n = len(z["study"])
    site = np.array([str(meta.get((s, int(r)), (0, 0, 0, ""))[3]) for s, r in zip(z["study"], z["rank"])])
    acc = np.array([bool(meta.get((s, int(r)), (0, 0))[1]) for s, r in zip(z["study"], z["rank"])])
    pct = np.array([meta.get((s, int(r)), (np.nan,))[0] for s, r in zip(z["study"], z["rank"])], dtype=float)
    alpha = acc & (X["a_ratio"] >= 4.0) & (X["a_hz"] >= 8.0) & (X["a_hz"] <= 13.0) & (X["top10"] < 0.40)
    cen = alpha & np.isin(site, ["C3", "C4"])
    occ = alpha & np.isin(site, ["O1", "O2"])
    print("alpha-peaked accepted components: central (C3/C4) %d in %d studies; occipital (O1/O2) %d in %d studies"
          % (cen.sum(), len(set(z["study"][cen])), occ.sum(), len(set(z["study"][occ]))))
    for k in ("h_ratio", "bic", "asym", "a_hz"):
        c, o = X[k][cen], X[k][occ]
        c, o = c[np.isfinite(c)], o[np.isfinite(o)]
        print(f"  {k:8s} central median {np.median(c):.2f} (q75 {np.percentile(c, 75):.2f}, q95 {np.percentile(c, 95):.2f})"
              f" | occipital median {np.median(o):.2f} (q75 {np.percentile(o, 75):.2f}, q95 {np.percentile(o, 95):.2f})")
    # wicket: thresholds at the occipital 90th percentile of each shape measure
    th = {k: np.nanpercentile(X[k][occ], 90) for k in ("h_ratio", "bic", "asym")}
    print("  occipital 90th percentiles:", {k: round(float(v), 2) for k, v in th.items()})
    n_hit = (X["h_ratio"] > th["h_ratio"]).astype(int) + (X["bic"] > th["bic"]) + (X["asym"] > th["asym"])
    for grp, name in ((cen, "central"), (occ, "occipital")):
        print(f"  {name}: {100 * (n_hit[grp] >= 2).mean():.0f}% pass two of three shape tests, {100 * (n_hit[grp] == 3).mean():.0f}% all three")
    mu = cen & (n_hit >= 2)
    studies = sorted(set(z["study"][mu]))
    clients = {st[s][2] for s in studies if s in st}
    print(f"mu candidates: {mu.sum()} components, {len(studies)} studies, {len(clients)} clients")
    for c in ("EC", "EO"):
        tot = sum(1 for s in st if st[s][0] == c)
        print(f"  {c}: {sum(1 for s in studies if st.get(s, ('',))[0] == c)} of {tot} studies")
    # same client: is it there in more than one recording?
    by = {}
    for s in studies:
        by.setdefault(st[s][2], []).append(s)
    rep = {c: v for c, v in by.items() if len(v) > 1}
    both = sum(1 for v in rep.values() if {st[s][0] for s in v} >= {"EC", "EO"})
    print(f"  clients with a candidate in 2+ recordings: {len(rep)}; in both EC and EO: {both}")
    score = np.where(mu, np.nan_to_num(X["bic"]) / th["bic"] + np.nan_to_num(X["h_ratio"]) / th["h_ratio"] + np.nan_to_num(X["asym"]) / th["asym"], -1)
    top = np.argsort(score)[::-1][:max(a.plot, 15)]
    print("top candidates: study rank site pct Hz peak/slope harmonic bicoh asym cond age")
    for i in top:
        s, r = z["study"][i], int(z["rank"][i]); m = meta[(s, r)]
        print(f"  {s} #{r:<2d} {m[3]:3s} {pct[i]:5.1f}% {X['a_hz'][i]:5.2f} Hz x{X['a_ratio'][i]:5.1f} h {X['h_ratio'][i]:4.1f} bic {X['bic'][i]:.2f} asym {X['asym'][i]:.2f}"
              f"  {st[s][0]} {st[s][1]} | {m[4]} / {m[5]} BA {m[6]}")
    if a.plot:
        import matplotlib; matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from scipy.signal import welch, butter, sosfiltfilt
        out = os.path.join(ST, "pdf", "mu"); os.makedirs(out, exist_ok=True)
        fig, axes = plt.subplots(a.plot, 2, figsize=(11, 1.6 * a.plot), gridspec_kw=dict(width_ratios=[3.2, 1]))
        for row, i in enumerate(top[:a.plot]):
            s, r, k = z["study"][i], int(z["rank"][i]), int(z["orig"][i]); m = meta[(s, r)]
            x = np.load(os.path.join(ST, "npz", s + ".sources.npz"))["sources"][k].astype(float)
            hz = X["a_hz"][i]
            nb = sosfiltfilt(butter(4, [hz - 2, hz + 2], btype="band", fs=256, output="sos"), x)
            w = 768
            e = np.convolve(nb ** 2, np.ones(w) / w, mode="valid")
            j = int(np.argmax(e)); seg = x[j:j + w]
            if abs(seg.min()) > abs(seg.max()):      # arches up, for reading
                seg = -seg
            ax = axes[row, 0]; ax.plot(np.arange(w) / 256, seg, "k", lw=0.7); ax.set_yticks([]); ax.set_xlim(0, 3)
            ax.set_title(f"{s}  component {r}  max {m[3]}  {pct[i]:.1f}%  {hz:.1f} Hz  {st[s][0]} age {st[s][1]}   ({m[5]}, BA {m[6]})", fontsize=7, loc="left")
            f, p = welch(x, fs=256, nperseg=1024); ax = axes[row, 1]
            mm = (f >= 2) & (f <= 40)
            ax.semilogy(f[mm], p[mm], "k", lw=0.8); ax.set_xlim(2, 40); ax.axvline(hz, color="r", lw=0.5); ax.axvline(2 * hz, color="r", lw=0.5, ls=":"); ax.set_yticks([])
            if row < a.plot - 1:
                axes[row, 0].set_xticklabels([]); axes[row, 1].set_xticklabels([])
        axes[-1, 0].set_xlabel("seconds (strongest 3 s of the rhythm)"); axes[-1, 1].set_xlabel("Hz")
        fig.tight_layout(); p = os.path.join(out, "mu_candidates.png"); fig.savefig(p, dpi=110); print("wrote", p)


if __name__ == "__main__":
    main()
