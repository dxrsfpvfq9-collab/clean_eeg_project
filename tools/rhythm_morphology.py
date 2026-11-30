"""Rhythm morphology: what each brain rhythm in a recording LOOKS like, not just how much there is.

First piece of the event recogniser planned in docs/BRAINVIEW_ROADMAP.md section 5. For every
accepted component of the cascade with a clear rhythm it reports
  * where it is on the scalp (map and maximum site) and its frequency,
  * its wave SHAPE: arch-like ("wicket") or rounded,
  * its TIME COURSE: how much of the time it is present and how long its bursts last,
and it names the one pattern that can be named from that so far: a mu rhythm (central, 8-13 Hz,
arch-shaped). Posterior and other rhythms are described, not named.

NOT here yet, and the page says so: epileptiform discharges, sleep spindles, K complexes. They are
events in electrode space and need detectors checked against a neurologist's marks.

Input is the cascade sidecar (<edf>.sources.npz). Measured on the stretches the ICA was fitted on
when the sidecar carries `fit_keep`. Scalp maps need `mixing` (sidecars from 2026-11-27 on).

Shape tests (a rhythm passes each one when it exceeds the 90th percentile of occipital alpha
components in the stored cascades -- research/validation_2026/mu_search.py, 2,534 components):
  harmonic   power at twice the peak against its own flanks        > 2.54
  locking    bicoherence between the peak and twice the peak       > 0.45
  asymmetry  |log(sharpness of peaks / sharpness of troughs)|      > 0.27
Arch-shaped = two of three. Central alpha passes that 20% of the time, occipital alpha 7%.
The cut-offs come from the pre-epoch-selection cascades; re-derive them after a database rebuild.
"""
import os

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt, welch

FS = 256.0
SHAPE_CUT = dict(h_ratio=2.58, bic=0.46, asym=0.28)
MIN_PEAK = 4.0          # peak over the 1/f slope to call it a rhythm
MIN_PCT = 1.0           # smallest component described, % of signal
MAX_ROWS = 6
MIN_PROM = 2.0          # outside 8-13 Hz: peak over the median of its flanks 2-4 Hz away
CENTRAL = ("C3", "C4")
POSTERIOR = ("O1", "O2", "P3", "P4", "PZ", "T5", "T6")
COLS = ["delta", "theta", "alpha", "beta", "hibeta", "slope", "pk_hz", "pk_ratio", "top10",
        "a_hz", "a_ratio", "h_ratio", "asym", "bic"]


def aperiodic_fit(f, p, lo=2.0, hi=45.0):
    """Robust log-log line under the spectrum: passes that drop the bins above the line."""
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
    best = (np.nan, 1.0)
    for i in np.where((f >= lo) & (f <= hi))[0]:
        if ratio[i] > ratio[i - 1] and ratio[i] >= ratio[i + 1] and ratio[i] > best[1]:
            best = (float(f[i]), float(ratio[i]))
    return best


def prominence(f, p, hz):
    """Peak power at hz against the median of its flanks 2-4 Hz either side."""
    c = p[(f >= hz - 0.75) & (f <= hz + 0.75)].max()
    fl = np.r_[p[(f >= max(hz - 4.0, 1.5)) & (f < hz - 2.0)], p[(f > hz + 2.0) & (f <= hz + 4.0)]]
    return float(c / np.median(fl)) if len(fl) else 0.0


def wave_shape(x, hz):
    """Arch-shape measures on the strongest third of 1 s windows of the rhythm at `hz`.

    asym: |log(sharpness of one extremum / the other)| -- 0 for a sinusoid, larger for an arch
    (the sign is dropped: ICA polarity is arbitrary).  bic: phase coupling between hz and 2*hz
    (0..1), which a non-sinusoidal wave has and two unrelated rhythms do not.
    """
    lo, hi = max(hz - 2.0, 4.0), hz + 2.0
    nb = sosfiltfilt(butter(4, [lo, hi], btype="band", fs=FS, output="sos"), x)
    wide = sosfiltfilt(butter(4, [max(hz - 4.0, 2.0), min(3.0 * hz, 45.0)], btype="band", fs=FS,
                              output="sos"), x)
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
        off = np.arange(-2, 3)              # the wide-band extremum near the narrow-band one
        seg = wide[ix[:, None] + off[None, :]] * sgn
        j = ix + off[seg.argmax(axis=1)]
        return float(np.mean(sgn * (2 * wide[j] - wide[j - w] - wide[j + w]) / 2))

    sp, st_ = sharp(pk, 1.0), sharp(tr, -1.0)
    asym = abs(np.log(sp / st_)) if sp and st_ and sp > 0 and st_ > 0 else np.nan
    L = 512                                 # bicoherence at (hz, hz) over 2 s windows
    m = len(x) // L
    X = np.fft.rfft(x[:m * L].reshape(m, L) * np.hanning(L), axis=1)
    k = int(round(hz * L / FS))
    if 2 * k >= X.shape[1] or m < 8:
        return asym, np.nan
    num = np.abs(np.mean(X[:, k] * X[:, k] * np.conj(X[:, 2 * k])))
    den = np.sqrt(np.mean(np.abs(X[:, k] * X[:, k]) ** 2) * np.mean(np.abs(X[:, 2 * k]) ** 2))
    return asym, float(num / den) if den > 0 else np.nan


def features(x):
    """The component_scan feature row for one time course (see COLS)."""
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


def time_course(x, hz):
    """Waxing and waning of the rhythm at `hz`: share of time in bursts (envelope over twice its
    median), median burst length in seconds, and the strongest 3 s (start sample)."""
    nb = sosfiltfilt(butter(4, [max(hz - 2.0, 2.0), hz + 2.0], btype="band", fs=FS, output="sos"), x)
    env = np.abs(hilbert(nb))
    k = int(FS * 0.2)
    env = np.convolve(env, np.ones(k) / k, mode="same")
    on = env > 2.0 * np.median(env)
    edges = np.diff(np.r_[0, on.astype(int), 0])
    lens = (np.where(edges < 0)[0] - np.where(edges > 0)[0]) / FS
    lens = lens[lens >= 0.3]
    w = int(3 * FS)
    e = np.convolve(nb ** 2, np.ones(w) / w, mode="valid")
    return dict(burst_frac=float(on.mean()), burst_s=float(np.median(lens)) if len(lens) else 0.0,
                n_bursts=int(len(lens)), best=int(np.argmax(e)) if len(e) else 0)


def analyze(npz):
    """Sidecar -> dict(rhythms=[...], mu=..., label=..., kept=...). Rhythms largest first."""
    z = np.load(npz, allow_pickle=True)
    if "sources" not in z.files:
        return None
    src = z["sources"]
    keep = z["fit_keep"][:src.shape[1]] if "fit_keep" in z.files else np.ones(src.shape[1], bool)
    kinds = [str(k) for k in z["source_kind"]] if "source_kind" in z.files else None
    mixing = z["mixing"] if "mixing" in z.files else None
    sites = [str(s) for s in z["sites"]] if "sites" in z.files else None
    out = []
    for rank, k in enumerate((int(i) for i in z["order"]), 1):
        hz_tab = float(z["fft_peak"][k])
        if str(z["user"][k]) != "Accept" or 59.0 <= hz_tab <= 61.0 or float(z["pct"][k]) < MIN_PCT:
            continue
        if kinds is not None and kinds[k] != "Dipole":
            continue
        x = src[k, :len(keep)].astype(float)[keep]
        if len(x) < 30 * FS or not np.isfinite(x).all() or x.std() == 0:
            continue
        ft = dict(zip(COLS, features(x)))
        # the rhythm described: the 8-13 Hz peak when there is a clear one, else the tallest
        hz, ratio = (ft["a_hz"], ft["a_ratio"]) if ft["a_ratio"] >= MIN_PEAK else (ft["pk_hz"], ft["pk_ratio"])
        if not np.isfinite(hz) or ratio < MIN_PEAK or ft["top10"] >= 0.40:
            continue
        f, p = welch(x, fs=FS, nperseg=1024)
        if not (8.0 <= hz <= 13.0) and prominence(f, p, hz) < MIN_PROM:
            continue                                     # a broad hump (muscle, filter edge), not a rhythm
        alpha = 8.0 <= hz <= 13.0 and ft["a_ratio"] >= MIN_PEAK
        tests = {q: bool(np.isfinite(ft[q]) and ft[q] > SHAPE_CUT[q]) for q in SHAPE_CUT} if alpha else {}
        n_pass = sum(tests.values())
        site = str(z["max_site"][k]).upper()
        tc = time_course(x, hz)
        seg = x[tc["best"]:tc["best"] + int(3 * FS)]
        if len(seg) and abs(seg.min()) > abs(seg.max()):
            seg = -seg                                   # arches up, for reading
        out.append(dict(rank=rank, site=site, pct=float(z["pct"][k]), hz=float(hz), ratio=float(ratio),
                        alpha=alpha, tests=tests, n_pass=n_pass, arch=alpha and n_pass >= 2,
                        region=str(z["peak_label"][k][1]), seg=seg, spec=(f, p), tc=tc,
                        map=None if mixing is None else mixing[:, k].astype(float), sites=sites,
                        where="central" if site in CENTRAL else "posterior" if site in POSTERIOR else "other"))
    # 8-13 Hz rhythms first (central, then posterior, then other), each group by peak height
    grp = {"central": 0, "posterior": 1, "other": 2}
    out.sort(key=lambda r: (not r["alpha"], grp[r["where"]], -r["ratio"]))
    cen = [r for r in out if r["where"] == "central" and r["alpha"]]
    mu = None
    if cen:
        best = max(cen, key=lambda r: (r["n_pass"], r["ratio"]))
        side = {"C3": "left", "C4": "right"}
        sides = sorted({side[r["site"]] for r in cen if r["n_pass"] >= max(best["n_pass"], 1)} or {side[best["site"]]})
        mu = dict(call="Probable" if best["n_pass"] >= 2 else "Possible" if best["n_pass"] == 1 else "Not arch-shaped",
                  sides=sides, hz=best["hz"], n=len(cen), n_pass=best["n_pass"])
    return dict(rhythms=out, mu=mu, label=str(z["label"]), kept=float(keep.mean()), has_maps=mixing is not None)


def cover_row(res):
    """(text, status, colour) for the report cover, or None with nothing to say."""
    if res is None or not res["rhythms"]:
        return None
    mu = res["mu"]
    if mu and mu["call"] in ("Probable", "Possible"):
        where = "on both sides" if len(mu["sides"]) == 2 else "on the " + mu["sides"][0]
        txt = (f"A central rhythm at {mu['hz']:.1f} cycles per second {where} "
               + ("has the arch shape of a mu rhythm, a normal rhythm of the movement areas."
                  if mu["call"] == "Probable" else
                  "may be a mu rhythm, a normal rhythm of the movement areas; its arch shape is weak."))
        return txt, "Mu: " + mu["call"].lower(), "#555"
    n_arch = sum(r["arch"] for r in res["rhythms"])
    return ("The shape and timing of each rhythm found." + (f" {n_arch} arch-shaped." if n_arch else ""),
            "No mu seen", "#555")


def _shape_words(r):
    if not r["alpha"]:
        return "shape not tested (outside 8-13 Hz)"
    names = dict(h_ratio="harmonic", bic="locking", asym="asymmetry")
    passed = [names[q] for q, ok in r["tests"].items() if ok]
    head = "arch-shaped" if r["arch"] else "rounded"
    return f"{head}, {r['n_pass']} of 3 tests" + (" (" + ", ".join(passed) + ")" if passed else "")


def page_morphology(res, pdf):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(11.69, 8.27), dpi=150, facecolor="white")
    fig.text(0.03, 0.965, "Rhythm Shapes", fontsize=17, fontweight="bold", color="#1a1a1a", va="center")
    fig.text(0.03, 0.932, res["label"].replace("BMrICA: ", "")[:70] + "    ·    wave shape, place and time course of "
             "each brain rhythm found by the ICA image cascade", fontsize=9.5, color="#444", va="center")
    rows = res["rhythms"][:MAX_ROWS]
    info = None
    if res["has_maps"] and rows:
        try:
            import mne
            from process.dipolarity import _model
            model_sites = _model()[2]
            mne_name = {'T3': 'T7', 'T4': 'T8', 'T5': 'P7', 'T6': 'P8', 'FP1': 'Fp1', 'FP2': 'Fp2',
                        'FZ': 'Fz', 'CZ': 'Cz', 'PZ': 'Pz'}
            use = [s for s in model_sites if s in [x.upper() for x in rows[0]["sites"]]]
            info = mne.create_info([mne_name.get(s, s) for s in use], 256, "eeg")
            info.set_montage("standard_1020")
        except Exception as exc:                     # no mne: page without maps
            print("rhythm maps unavailable:", exc)
            info = None
    top, h = 0.885, 0.118
    if not rows:
        fig.text(0.03, 0.80, "No component had a clear, steady rhythm to describe.", fontsize=11, color="#444")
    for i, r in enumerate(rows):
        y = top - (i + 1) * h
        if info is not None and r["map"] is not None:
            import mne
            names = [s.upper() for s in r["sites"]]
            v = np.array([r["map"][names.index(s)] for s in use])
            v = v - v.mean()
            if abs(v.min()) > abs(v.max()):
                v = -v
            ax = fig.add_axes([0.025, y + 0.008, 0.075, h - 0.02])
            lim = np.abs(v).max() or 1.0
            mne.viz.plot_topomap(v, info, axes=ax, show=False, cmap="RdBu_r", vlim=(-lim, lim), contours=0,
                                 sensors=False)
        ax = fig.add_axes([0.115, y + 0.012, 0.40, h - 0.035])
        ax.plot(np.arange(len(r["seg"])) / FS, r["seg"], color="#111", lw=0.7)
        ax.set_xlim(0, 3); ax.set_yticks([]); ax.tick_params(labelsize=6, length=2)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        if i < len(rows) - 1:
            ax.set_xticklabels([])
        else:
            ax.set_xlabel("seconds (the strongest 3 s of the rhythm)", fontsize=7)
        ax = fig.add_axes([0.535, y + 0.012, 0.115, h - 0.035])
        f, p = r["spec"]
        m = (f >= 2) & (f <= 40)
        ax.semilogy(f[m], p[m], color="#111", lw=0.8)
        ax.axvline(r["hz"], color="#c62828", lw=0.6); ax.axvline(2 * r["hz"], color="#c62828", lw=0.6, ls=":")
        ax.set_yticks([]); ax.set_yticks([], minor=True); ax.set_xlim(2, 40); ax.tick_params(labelsize=6, length=2)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        if i < len(rows) - 1:
            ax.set_xticklabels([])
        else:
            ax.set_xlabel("Hz (dotted: twice the peak)", fontsize=7)
        tx = 0.662
        name = {"central": "Central rhythm", "posterior": "Posterior rhythm", "other": "Rhythm"}[r["where"]]
        fig.text(tx, y + h - 0.030, f"{name} at {r['site']}, {r['hz']:.1f} Hz", fontsize=9.5, fontweight="bold",
                 color="#1a1a1a")
        fig.text(tx, y + h - 0.052, f"component {r['rank']}  ·  {r['pct']:.1f}% of the signal  ·  {r['region']}",
                 fontsize=7.5, color="#555")
        fig.text(tx, y + h - 0.072, "Shape: " + _shape_words(r), fontsize=8,
                 color="#c62828" if r["arch"] else "#333")
        tc = r["tc"]
        fig.text(tx, y + h - 0.092, f"Time course: in bursts {100 * tc['burst_frac']:.0f}% of the time"
                 + (f", about {tc['burst_s']:.1f} s each ({tc['n_bursts']})" if tc["n_bursts"] else ""),
                 fontsize=8, color="#333")
    # --- named patterns
    y0 = 0.145
    fig.text(0.03, y0, "Named patterns", fontsize=11, fontweight="bold", color="#1a1a1a")
    mu = res["mu"]
    if mu is None:
        mu_txt = "Mu rhythm: no central 8-13 Hz rhythm was found."
    elif mu["call"] == "Not arch-shaped":
        mu_txt = (f"Mu rhythm: a central rhythm at {mu['hz']:.1f} Hz was found but it is rounded, not arch-shaped; "
                  "not called mu.")
    else:
        where = "both sides" if len(mu["sides"]) == 2 else "the " + mu["sides"][0]
        mu_txt = (f"Mu rhythm: {mu['call'].upper()}. Central rhythm at {mu['hz']:.1f} Hz on {where}, "
                  f"{mu['n_pass']} of 3 arch-shape tests. Mu is a normal rhythm of the movement areas; it stays with "
                  "eyes open and stops when the opposite hand moves, which this recording cannot test.")
    import textwrap
    fig.text(0.03, y0 - 0.020, chr(10).join(textwrap.wrap(mu_txt, 175)), fontsize=8.5, color="#222", va="top",
             linespacing=1.3)
    fig.text(0.03, y0 - 0.074, "Not assessed in this version: epileptiform discharges (spikes, sharp waves), sleep "
             "spindles, K complexes. Nothing on this page speaks to whether they are present.",
             fontsize=8.5, color="#b26a00")
    more = len(res["rhythms"]) - len(rows)
    fig.text(0.03, 0.030, "Arch-shaped = at least two of: a harmonic at twice the peak, phase-locking to it, one side of "
             "the wave sharper than the other, each beyond what 9 in 10 posterior alpha rhythms show. Bursts = the "
             "rhythm over twice its usual size." + (f"  {more} smaller rhythm(s) not shown." if more > 0 else "")
             + (f"  Measured on the {100 * res['kept']:.0f}% of the recording used for the ICA." if res["kept"] < 1 else ""),
             fontsize=6.5, color="#666", wrap=True)
    pdf.savefig(fig)
    plt.close(fig)
