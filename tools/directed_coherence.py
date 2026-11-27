"""Directed (causal) coherence between the brain sources of a recording.

Implements the two measures of Pascual-Marqui et al. 2014 (arXiv:1402.4887), the same two the
BrainMaster dCoh module computes on ROI time series:

  iCoh   isolated effective coherence  -- flow j -> i with every other path cut
  gPDC   generalized partial directed coherence (Baccala & Sameshima) -- the share of j's outflow
         that goes to i

Both come from one multivariate autoregressive (MVAR) model of all sources together,
    x(t) = sum_k A_k x(t-k) + e(t),        S = cov(e),
    Abar(f) = I - sum_k A_k exp(-i 2 pi f k / fs),
    iCoh[i<-j](f) = (|Abar_ij|^2 / S_ii) / (|Abar_ij|^2 / S_ii + |Abar_jj|^2 / S_jj)
    gPDC[i<-j](f) = (|Abar_ij| / sqrt(S_ii)) / sqrt(sum_m |Abar_mj|^2 / S_mm)
Both lie in 0..1, are unaffected by the scale of any signal, and are NOT symmetric: i<-j and
j<-i are different numbers. That asymmetry is the point.

"Likely brain locations" here are the cascade's ICA components that pass as valid dipole sources
(accepted, Dipole class), each with its sLORETA peak. ICA sources are instantaneously independent
by construction, so what an MVAR model finds between them is lagged influence, not volume
conduction -- the reason to run it on sources and not on electrodes. Rejected (artifact)
components stay in the model as extra signals, so a blink that drives two brain sources is not
read as one driving the other; only brain-to-brain flows are reported.

Settings (fixed, so that numbers compare across recordings): sources are decimated to 128 Hz, and
the model order is 10 (78 ms of memory), inside the 7-9+ range the literature and the dCoh manual
use at this rate. Measured on the stretches the ICA was fitted on; a lag never spans a gap.

Significance: each source is circularly shifted by its own random offset, which keeps every
source's spectrum and destroys every relation between sources; the model is refitted 100 times and
the 95th percentile of the largest band value over all pairs is the family-wise threshold per
band. A flow is "significant" above it AND above MIN_ICOH. The floor is needed: on long
recordings the surrogate threshold falls to 0.001-0.005, while a simulated chain with no such
path still shows false flows of 0.01-0.05 out of a strongly resonant source (its own Abar_jj is
near zero at its peak, so the ratio is fragile there). 0.05 is also the 95th percentile of all
source pairs in the first real studies: most pairs of ICA sources show almost no directed flow.

    py tools/directed_coherence.py <sidecar.npz>          print the flows of one study
    py tools/directed_coherence.py --build [--limit N]    fill the source database (see SCHEMA)
"""
import argparse
import os
import sqlite3
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
DEFAULT_STORE = r"C:\BrainPanel\source_db"

FS_IN = 256.0
DECIM = 2                 # -> 128 Hz
ORDER = 10                # lags at 128 Hz
BANDS = (("Delta", 1.5, 4.0), ("Theta", 4.0, 8.0), ("Alpha", 8.0, 13.0), ("Beta", 13.0, 30.0))
FREQS = np.arange(1.5, 30.01, 0.5)
N_SURR, SURR_SEED, FWE = 100, 0, 0.05
MIN_PCT = 1.0             # smallest component used as a node, % of signal
MAX_NODES = 24
MIN_SECONDS = 60.0
MIN_ICOH = 0.05           # smallest flow reported, whatever the surrogates say (see below)
VERSION = "dcoh-2"
METHODS = ("ica", "roi")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dcoh_edges (
  study_id TEXT, method TEXT, band TEXT, src_rank INTEGER, dst_rank INTEGER, src_region TEXT, dst_region TEXT,
  icoh REAL, gpdc REAL, icoh_peak_hz REAL, sig INTEGER,
  PRIMARY KEY (study_id, method, band, src_rank, dst_rank));
CREATE TABLE IF NOT EXISTS dcoh_study (
  study_id TEXT, method TEXT, band TEXT, n_nodes INTEGER, n_sig INTEGER, thr_icoh REAL, mean_icoh REAL,
  max_icoh REAL, post_to_ant REAL, ant_to_post REAL, l_to_r REAL, r_to_l REAL,
  top_src_region TEXT, top_dst_region TEXT, seconds REAL, leak REAL, version TEXT,
  PRIMARY KEY (study_id, method, band));
CREATE TABLE IF NOT EXISTS dcoh_nodes (
  study_id TEXT, method TEXT, band TEXT, rank INTEGER, region TEXT, outflow REAL, inflow REAL,
  PRIMARY KEY (study_id, method, band, rank));
"""


# ----------------------------------------------------------------------------- model
def lag_rows(valid, order):
    """Indices t whose `order` predecessors are all valid and contiguous."""
    v = np.asarray(valid, bool).astype(int)
    c = np.cumsum(np.r_[0, v])
    t = np.arange(order, len(v))
    return t[(c[t + 1] - c[t - order]) == order + 1]


def fit_mvar(x, order=ORDER, rows=None):
    """Least-squares MVAR. x: (n, T). Returns A (order, n, n) with A[k-1][i, j] = j(t-k) -> i(t),
    and the residual covariance S (n, n)."""
    n, T = x.shape
    if rows is None:
        rows = np.arange(order, T)
    Z = np.concatenate([x[:, rows - k].T for k in range(1, order + 1)], axis=1)   # (m, n*order)
    Y = x[:, rows].T
    G = Z.T @ Z
    G.flat[::G.shape[0] + 1] += 1e-8 * np.trace(G) / G.shape[0]
    B = np.linalg.solve(G, Z.T @ Y)                                                # (n*order, n)
    E = Y - Z @ B
    S = (E.T @ E) / max(len(rows) - n * order, 1)
    A = B.T.reshape(n, order, n).transpose(1, 0, 2)
    return A, S


def abar(A, freqs, fs):
    """Abar(f) = I - sum_k A_k exp(-i 2 pi f k / fs): (n_freq, n, n)."""
    order, n, _ = A.shape
    k = np.arange(1, order + 1)
    ph = np.exp(-2j * np.pi * np.outer(freqs, k) / fs)                             # (F, order)
    return np.eye(n)[None] - np.einsum("fk,kij->fij", ph, A)


def icoh_gpdc(A, S, freqs, fs):
    """(icoh, gpdc), each (n_freq, n, n) with [f, i, j] = flow j -> i. Diagonals are zero."""
    Ab = np.abs(abar(A, freqs, fs)) ** 2
    s = np.clip(np.diag(S), 1e-30, None)
    w = Ab / s[None, :, None]                                   # |Abar_ij|^2 / S_ii
    diag = np.einsum("fjj->fj", w)                              # |Abar_jj|^2 / S_jj
    ic = w / (w + diag[:, None, :])
    gp = np.sqrt(w / w.sum(axis=1, keepdims=True))
    idx = np.arange(A.shape[1])
    ic[:, idx, idx] = 0.0
    gp[:, idx, idx] = 0.0
    return ic, gp


def band_mean(m, freqs):
    """(n_freq, n, n) -> {band: (n, n)}"""
    return {b: m[(freqs >= lo) & (freqs < hi)].mean(axis=0) for b, lo, hi in BANDS}


def prepare(src, keep=None):
    """256 Hz sources -> z-scored 128 Hz series and the regression rows that never span a gap."""
    from scipy.signal import resample_poly
    src = np.asarray(src, dtype=float)
    T = src.shape[1]
    keep = np.ones(T, bool) if keep is None else np.asarray(keep[:T], bool)
    # FIR polyphase resampling. An IIR decimator (scipy.signal.decimate) or plain subsampling
    # distorts the lag structure enough to create indirect flows that are not there (simulated
    # chain 0->1->2: false 0->2 of 0.13 and 0.49, against 0.008 with this).
    x = resample_poly(np.where(keep[None, :], src[:, :len(keep)], 0.0), 1, DECIM, axis=1)
    valid = keep[:len(keep) // DECIM * DECIM].reshape(-1, DECIM).all(axis=1)
    valid = np.r_[valid, np.zeros(x.shape[1] - len(valid), bool)][:x.shape[1]]
    # a decimation filter smears a gap's zeros a little way into the kept data: trim the edges
    edge = np.convolve((~valid).astype(float), np.ones(2 * 12 + 1), mode="same") > 0
    valid &= ~edge
    mu = x[:, valid].mean(axis=1, keepdims=True)
    sd = x[:, valid].std(axis=1, keepdims=True)
    x = (x - mu) / np.where(sd > 0, sd, 1.0)
    return x, valid


def analyze_sources(src, keep=None, order=ORDER, n_surr=N_SURR, seed=SURR_SEED):
    """All sources (n, T at 256 Hz) -> dict(icoh, gpdc: {band: (n, n)}, thr: {band: float},
    peak_hz (n, n), seconds). [i, j] is the flow j -> i."""
    x, valid = prepare(src, keep)
    fs = FS_IN / DECIM
    rows = lag_rows(valid, order)
    seconds = len(rows) / fs
    if seconds < MIN_SECONDS or x.shape[0] < 2:
        return None
    A, S = fit_mvar(x, order, rows)
    ic, gp = icoh_gpdc(A, S, FREQS, fs)
    out = dict(icoh=band_mean(ic, FREQS), gpdc=band_mean(gp, FREQS), peak_hz=FREQS[ic.argmax(axis=0)],
               seconds=seconds, spectrum=ic)
    rng = np.random.default_rng(seed)
    T = x.shape[1]
    mx = {b: [] for b, _, _ in BANDS}
    mxg = {b: [] for b, _, _ in BANDS}
    for _ in range(n_surr):
        xs = np.stack([np.roll(x[i], int(rng.integers(T // 10, T - T // 10))) for i in range(x.shape[0])])
        As, Ss = fit_mvar(xs, order, rows)
        ics, gps = icoh_gpdc(As, Ss, FREQS, fs)
        for (b, v), (_, g) in zip(band_mean(ics, FREQS).items(), band_mean(gps, FREQS).items()):
            mx[b].append(v.max())
            mxg[b].append(g.max())
    out["thr"] = {b: float(np.quantile(v, 1 - FWE)) if v else float("nan") for b, v in mx.items()}
    out["thr_gpdc"] = {b: float(np.quantile(v, 1 - FWE)) if v else float("nan") for b, v in mxg.items()}
    return out


# ----------------------------------------------------------------------------- one study
def analyze(npz, n_surr=N_SURR, part=None):
    """Sidecar -> dict(nodes, bands, ...) with flows between accepted sources only, or None."""
    import source_summary as ss
    from coupling_norms import region
    data = ss.load(npz)
    if data["sources"] is None:
        return None
    comps = data["comps"]
    tot = sum(c["pct"] for c in comps) or 1.0
    use = [c for c in comps if 100 * c["pct"] / tot >= MIN_PCT][:MAX_NODES]
    brain = [k for k, c in enumerate(use) if c["accept"]]
    if len(brain) < 2:
        return None
    z = np.load(npz, allow_pickle=True)
    src = z["sources"][[c["idx"] for c in use]]
    keep = z["fit_keep"][:src.shape[1]] if "fit_keep" in z.files else np.ones(src.shape[1], bool)
    res = analyze_sources(src, _part(keep, part), n_surr=n_surr)
    if res is None:
        return None
    nodes = [dict(rank=use[k]["rank"], site=use[k]["site"], pct=100 * use[k]["pct"] / tot, hz=use[k]["hz"],
                  lobe=use[k]["lobe"], region_name=use[k]["region"], x=float(use[k]["xyz"][0]),
                  y=float(use[k]["xyz"][1]), region=region(use[k]["lobe"], float(use[k]["xyz"][0])))
             for k in brain]
    ix = np.ix_(brain, brain)
    bands = {}
    for b, _, _ in BANDS:
        ic, gp = res["icoh"][b][ix], res["gpdc"][b][ix]
        bands[b] = dict(icoh=ic, gpdc=gp, thr=res["thr"][b], sig=ic > max(res["thr"][b], MIN_ICOH))
    return dict(nodes=nodes, bands=bands, peak_hz=res["peak_hz"][ix], seconds=res["seconds"],
                n_model=len(use), leak=None, label=data["label"])


# ----------------------------------------------------------------------------- fixed regions
ROI_NAMES = ("L frontal", "R frontal", "L central", "R central", "L temporal", "R temporal",
             "L parietal", "R parietal", "L occipital", "R occipital")
_roi_cache = {}


def roi_tables():
    """sLORETA rows per region: (transfer matrix, {name: (row indices, centroid xyz)}, site order).
    Central = precentral + postcentral gyri (taken out of frontal and parietal). Midline voxels
    (x = 0) and limbic / sub-lobar voxels are left out: 19 sites do not resolve them."""
    if "r" not in _roi_cache:
        sys.path.insert(0, ROOT)
        from process.source_sidecar import DISC_ORDER, _tables
        tmat, loc = _tables()
        xyz = loc[:, 0:3].astype(float)
        lobe, gyrus = loc[:, 3], loc[:, 4]
        central = np.isin(gyrus, ("Precentral Gyrus", "Postcentral Gyrus"))
        kind = np.where(central, "central", np.where(lobe == "Frontal Lobe", "frontal", np.where(
            lobe == "Temporal Lobe", "temporal", np.where(lobe == "Parietal Lobe", "parietal", np.where(
                lobe == "Occipital Lobe", "occipital", "")))))
        out = {}
        for name in ROI_NAMES:
            side, k = name.split()
            v = np.where((kind == k) & ((xyz[:, 0] < 0) if side == "L" else (xyz[:, 0] > 0)))[0]
            rows = (3 * v[:, None] + np.arange(3)[None, :]).ravel()
            out[name] = (rows, xyz[v].mean(axis=0))
        _roi_cache["r"] = (tmat, out, DISC_ORDER[:19])
    return _roi_cache["r"]


def roi_signals(npz):
    """Artifact-cleaned EEG projected to the fixed regions.

    The cleaned EEG is the sum of the components that are not artifact (accepted, not mains, not a
    single-electrode map). Each region's signal is the first principal component of its sLORETA
    current density, which makes it a weighted sum of those components. Returns
    (signals (10, T), keep, rank, leak): leak is the median |correlation| between region signals at
    zero lag -- with 19 sites the regions overlap, and that number says how much. None when fewer
    components are left than regions + 1 (the model would be singular)."""
    z = np.load(npz, allow_pickle=True)
    if "mixing" not in z.files or "sources" not in z.files:
        return None
    tmat, rois, order19 = roi_tables()
    sites = [str(x).upper() for x in z["sites"]]
    if any(x not in sites for x in order19):
        return None
    kinds = [str(k) for k in z["source_kind"]] if "source_kind" in z.files else ["Dipole"] * len(z["pct"])
    brain = [k for k in range(len(z["pct"])) if str(z["user"][k]) == "Accept"
             and not (59.0 <= float(z["fft_peak"][k]) <= 61.0) and kinds[k] != "One site"]
    if len(brain) < len(ROI_NAMES) + 1:
        return None
    M = z["mixing"].astype(float)[[sites.index(x) for x in order19]][:, brain]       # (19, r)
    S = z["sources"][brain].astype(float)
    keep = z["fit_keep"][:S.shape[1]] if "fit_keep" in z.files else np.ones(S.shape[1], bool)
    C = np.cov(S[:, :len(keep)][:, keep])
    L = np.linalg.cholesky(C + 1e-12 * np.trace(C) * np.eye(len(C)))
    W = []
    for name in ROI_NAMES:
        G = tmat[rois[name][0]] @ M                                              # (3nv, r)
        u = np.linalg.svd(G @ L, full_matrices=False)[0]                         # principal direction
        W.append(u[:, 0] @ G)                                                    # weights on components
    X = np.array(W) @ S
    r = np.corrcoef(X[:, :len(keep)][:, keep])
    leak = float(np.median(np.abs(r[np.triu_indices(len(r), 1)])))
    return X, keep, len(brain), leak


def analyze_roi(npz, n_surr=N_SURR, part=None):
    """Directed coherence between the fixed regions. Same result shape as analyze()."""
    got = roi_signals(npz)
    if got is None:
        return None
    X, keep, rank, leak = got
    res = analyze_sources(X, _part(keep, part), n_surr=n_surr)
    if res is None:
        return None
    rois = roi_tables()[1]
    nodes = [dict(rank=k + 1, site="", pct=None, hz=None, region=name, x=float(rois[name][1][0]),
                  y=float(rois[name][1][1])) for k, name in enumerate(ROI_NAMES)]
    bands = {b: dict(icoh=res["icoh"][b], gpdc=res["gpdc"][b], thr=res["thr"][b],
                     sig=res["icoh"][b] > max(res["thr"][b], MIN_ICOH)) for b, _, _ in BANDS}
    return dict(nodes=nodes, bands=bands, peak_hz=res["peak_hz"], seconds=res["seconds"], n_model=rank,
                leak=leak, label=str(np.load(npz, allow_pickle=True)["label"]))


def _part(keep, part):
    """Restrict a keep mask to the first (0) or second (1) half of the kept samples."""
    if part is None:
        return keep
    keep = np.asarray(keep, bool).copy()
    idx = np.where(keep)[0]
    half = idx[len(idx) // 2]
    if part == 0:
        keep[half:] = False
    else:
        keep[:half] = False
    return keep


def summarize(res, band):
    """Study-level numbers for one band: counts, and the balance of flow along the two axes of the
    head (mean iCoh over all pairs whose sources are > 20 mm apart on that axis)."""
    b, nodes = res["bands"][band], res["nodes"]
    ic, sig = b["icoh"], b["sig"]
    n = len(nodes)
    off = ~np.eye(n, dtype=bool)
    y = np.array([nd["y"] for nd in nodes]); x = np.array([nd["x"] for nd in nodes])
    dy = y[:, None] - y[None, :]                       # destination minus source, front positive
    dx = x[:, None] - x[None, :]                       # right positive
    def mean(mask):
        m = mask & off
        return float(ic[m].mean()) if m.any() else None
    j, i = np.unravel_index(np.argmax(np.where(off, ic, -1)), ic.shape)[::-1]
    return dict(n_nodes=n, n_sig=int((sig & off).sum()), thr=b["thr"], mean_icoh=float(ic[off].mean()),
                max_icoh=float(ic[off].max()), post_to_ant=mean(dy > 20), ant_to_post=mean(dy < -20),
                l_to_r=mean(dx > 20), r_to_l=mean(dx < -20),
                top=(nodes[j], nodes[i], float(ic[i, j])),
                outflow=[float(ic[:, k][off[:, k]].sum()) for k in range(n)],
                inflow=[float(ic[k, :][off[k, :]].sum()) for k in range(n)])


def store(con, sid, res, method):
    for t in ("dcoh_edges", "dcoh_study", "dcoh_nodes"):
        con.execute(f"DELETE FROM {t} WHERE study_id=? AND method=?", (sid, method))
    nodes = res["nodes"]
    for band, b in res["bands"].items():
        s = summarize(res, band)
        con.executemany("INSERT INTO dcoh_edges VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (sid, method, band, nodes[j]["rank"], nodes[i]["rank"], nodes[j]["region"], nodes[i]["region"],
             float(b["icoh"][i, j]), float(b["gpdc"][i, j]), float(res["peak_hz"][i, j]), int(b["sig"][i, j]))
            for i in range(len(nodes)) for j in range(len(nodes)) if i != j])
        con.execute("INSERT INTO dcoh_study VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            sid, method, band, s["n_nodes"], s["n_sig"], s["thr"], s["mean_icoh"], s["max_icoh"], s["post_to_ant"],
            s["ant_to_post"], s["l_to_r"], s["r_to_l"], s["top"][0]["region"], s["top"][1]["region"],
            res["seconds"], res.get("leak"), VERSION))
        con.executemany("INSERT INTO dcoh_nodes VALUES (?,?,?,?,?,?,?)", [
            (sid, method, band, nd["rank"], nd["region"], s["outflow"][k], s["inflow"][k]) for k, nd in enumerate(nodes)])


def build(store_dir, limit=0, redo=False):
    con = sqlite3.connect(os.path.join(store_dir, "sources.db"), timeout=60)
    con.executescript(SCHEMA)
    have = set() if redo else {r[0] for r in con.execute("SELECT DISTINCT study_id FROM dcoh_study WHERE version=?", (VERSION,))}
    ids = [r[0] for r in con.execute("SELECT id FROM studies WHERE status='ok' ORDER BY rec_start DESC")]
    todo = [s for s in ids if s not in have]
    if limit:
        todo = todo[:limit]
    print(f"{len(ids)} ok studies, {len(have)} already have directed coherence, {len(todo)} to do")
    n_ok = n_skip = 0
    for k, sid in enumerate(todo, 1):
        p = os.path.join(store_dir, "npz", sid + ".sources.npz")
        try:
            z = np.load(p, allow_pickle=True)
            if "source_kind" not in z.files:           # an old-style sidecar: wait for the rebuild
                n_skip += 1
                continue
            res = {"ica": analyze(p), "roi": analyze_roi(p)}
        except Exception as exc:
            print(f"[{k}/{len(todo)}] {sid} error {type(exc).__name__}: {exc}", flush=True)
            continue
        if res["ica"] is None and res["roi"] is None:
            n_skip += 1
            continue
        msg = []
        for m in METHODS:
            if res[m] is not None:
                store(con, sid, res[m], m)
                a = summarize(res[m], "Alpha")
                msg.append(f"{m}: {a['n_sig']} alpha flows, max {a['max_icoh']:.2f}")
        con.commit()
        n_ok += 1
        print(f"[{k}/{len(todo)}] {sid} " + " | ".join(msg), flush=True)
    print(f"stored {n_ok}; skipped {n_skip} (old-style sidecar, too few sources or too short)")


# ----------------------------------------------------------------------------- report page
BAND_COL = {"Delta": "#7b3294", "Theta": "#0072b2", "Alpha": "#009e73", "Beta": "#d55e00"}


def flows(res, band=None, top=None):
    """Significant flows, largest first: (iCoh, band, source node, destination node, gPDC, reverse)."""
    out = []
    for b in ([band] if band else list(res["bands"])):
        bb, nodes = res["bands"][b], res["nodes"]
        for i in range(len(nodes)):
            for j in range(len(nodes)):
                if i != j and bb["sig"][i, j]:
                    out.append((float(bb["icoh"][i, j]), b, nodes[j], nodes[i], float(bb["gpdc"][i, j]),
                                float(bb["icoh"][j, i])))
    out.sort(key=lambda t: -t[0])
    return out[:top] if top else out


def cover_row(res):
    """(text, status, colour) for the report cover, or None."""
    if res is None:
        return None
    fl = flows(res)
    if not fl:
        return ("No directed flow between brain sources reached the reporting level.", "None found", "#555")
    v, b, sj, si, _g, rev = fl[0]
    both = " (and back)" if rev >= MIN_ICOH else ""
    n_pairs = len({(f[2]["rank"], f[3]["rank"]) for f in fl})
    return (f"{n_pairs} directed flow{'s' if n_pairs != 1 else ''} between brain sources. Strongest: "
            f"{sj['region'] or sj['site']} to {si['region'] or si['site']}{both}, {b.lower()}.",
            f"{n_pairs} flow{'s' if n_pairs != 1 else ''}", "#555")


def page_connectivity(res, pdf):
    """One landscape page: per band a top view of the head with an arrow per significant flow,
    and a table of the strongest flows."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, FancyArrowPatch
    fig = plt.figure(figsize=(11.69, 8.27), dpi=150, facecolor="white")
    fig.text(0.03, 0.965, "Directed Connectivity", fontsize=17, fontweight="bold", color="#1a1a1a", va="center")
    fig.text(0.03, 0.932, res["label"].replace("BMrICA: ", "")[:70] + "    \u00b7    which brain sources lead and which "
             "follow (isolated effective coherence, iCoh)", fontsize=9.5, color="#444", va="center")
    nodes = res["nodes"]
    for k, band in enumerate(res["bands"]):
        ax = fig.add_axes([0.03 + k * 0.24, 0.50, 0.22, 0.39])
        ax.set_xlim(-105, 105); ax.set_ylim(-125, 105); ax.set_aspect("equal"); ax.axis("off")
        ax.add_patch(Circle((0, -15), 88, fill=False, color="#999", lw=1.0))
        ax.plot([-8, 0, 8], [72, 84, 72], color="#999", lw=1.0)                    # nose
        fl = flows(res, band, top=10)
        ax.set_title(f"{band}: {len(flows(res, band))} flow(s)", fontsize=10, color=BAND_COL[band], fontweight="bold")
        for v, _b, sj, si, _g, _rev in fl:
            ax.add_patch(FancyArrowPatch((sj["x"], sj["y"]), (si["x"], si["y"]), arrowstyle="-|>", mutation_scale=9,
                                         lw=0.6 + 9 * v, color=BAND_COL[band], alpha=0.75, shrinkA=5, shrinkB=5,
                                         connectionstyle="arc3,rad=0.18"))
        for nd in nodes:
            ax.plot(nd["x"], nd["y"], "o", ms=5, color="#222", zorder=5)
            ax.text(nd["x"], nd["y"] + 6, nd["site"] or nd["region"], fontsize=6, ha="center", color="#222", zorder=6)
    fig.text(0.03, 0.485, "Head seen from above, nose up. A dot is a brain source at its estimated place; an arrow "
             "points from the source that leads to the one that follows; thicker = stronger.", fontsize=7.5, color="#555")
    fl = flows(res, top=12)
    y = 0.445
    fig.text(0.03, y, "Strongest flows", fontsize=11, fontweight="bold", color="#1a1a1a")
    heads = [(0.03, "Band"), (0.10, "From"), (0.38, "To"), (0.66, "iCoh"), (0.72, "gPDC"), (0.78, "Back"), (0.84, "Reading")]
    y -= 0.027
    for x, t in heads:
        fig.text(x, y, t, fontsize=8, fontweight="bold", color="#444")
    if not fl:
        fig.text(0.03, y - 0.03, "No flow between brain sources reached the reporting level "
                 f"(iCoh of at least {MIN_ICOH:g} and above chance).", fontsize=9, color="#444")
    for v, b, sj, si, g, rev in fl:
        y -= 0.0235
        name = lambda nd: f"#{nd['rank']} {nd['site']}  {nd['region'] or ''}  ({nd['region_name']})"[:46]
        reading = "both ways" if rev >= 0.6 * v else "mostly one way" if rev >= 0.3 * v else "one way"
        for x, t in ((0.03, b), (0.10, name(sj)), (0.38, name(si)), (0.66, f"{v:.2f}"), (0.72, f"{g:.2f}"),
                     (0.78, f"{rev:.2f}"), (0.84, reading)):
            fig.text(x, y, t, fontsize=7.8, color=BAND_COL[b] if x == 0.03 else "#222")
    fig.text(0.03, 0.040, "\n".join((
        f"iCoh (0 to 1): how much one source's past helps predict another, with every other path cut. Measured between the "
        f"{len(nodes)} brain sources of the ICA cascade,",
        f"with {res['n_model'] - len(nodes)} artifact component(s) held in the model; {res['seconds']:.0f} s of recording. "
        f"Shown: flows of at least {MIN_ICOH:g} that also exceed chance (shuffled timing). gPDC: the share of the sender's outflow.",
        "Flows between separate ICA sources are small by nature, and a flow out of a very strong rhythm can be overstated. "
        "Descriptive only: no reference range exists yet, and none of this is a diagnosis.")),
        fontsize=6.8, color="#666", va="bottom", linespacing=1.35)
    pdf.savefig(fig)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("npz", nargs="?")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--store", default=DEFAULT_STORE)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--roi", action="store_true", help="fixed regions of the cleaned EEG, not ICA sources")
    a = ap.parse_args()
    if a.build:
        return build(a.store, a.limit, a.redo)
    res = analyze_roi(a.npz) if a.roi else analyze(a.npz)
    if res is None:
        print("no directed coherence: too few accepted sources, too short, or no time courses")
        return
    print(f"{len(res['nodes'])} {'regions' if a.roi else 'brain sources'}, {res['n_model']} signals behind them; "
          f"{res['seconds']:.0f} s used"
          + (f"; zero-lag overlap between regions (median |r|) {res['leak']:.2f}" if res.get("leak") is not None else ""))
    for band in res["bands"]:
        s = summarize(res, band)
        b = res["bands"][band]
        print(f"\n{band}: threshold {b['thr']:.3f}, {s['n_sig']} significant flows, "
              f"back-to-front {s['post_to_ant'] or 0:.3f} vs front-to-back {s['ant_to_post'] or 0:.3f}")
        flows = sorted(((b["icoh"][i, j], j, i) for i in range(len(res["nodes"])) for j in range(len(res["nodes"]))
                        if i != j and b["sig"][i, j]), reverse=True)[:8]
        for v, j, i in flows:
            sj, si = res["nodes"][j], res["nodes"][i]
            name = (f"{sj['region']} -> {si['region']}" if a.roi else
                    f"#{sj['rank']} {sj['site']} ({sj['region']}) -> #{si['rank']} {si['site']} ({si['region']})")
            print(f"   {name}  iCoh {v:.3f}  gPDC {b['gpdc'][i, j]:.3f}  reverse iCoh {b['icoh'][j, i]:.3f}")

if __name__ == "__main__":
    main()
