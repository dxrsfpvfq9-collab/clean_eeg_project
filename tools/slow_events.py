"""Slow rhythms and slow bursts, straight from the EDF.

Why this exists. An age-8 study (2026.11.17 folder) had a sustained 4.2 Hz rhythm standing 12-22x
over its neighbouring frequencies at Pz/Cz/T5 with eyes closed, and the bursts of 3.5 Hz slowing
the reader pictured. The EDF Analysis Report called it normal, for four reasons this module answers:
  - the posterior peak finder looks only at 7-13 Hz (and fits its 1/f slope on 2-7 Hz, which
    absorbs a 4 Hz peak), so it reported a small 12.8 Hz bump as the resting rhythm;
  - a 4.2 Hz peak is split between the 1-4 and 4-8 Hz bands, so neither band stood out;
  - band percentages were typical for referred children; what was unusual was how SHARP the peak is;
  - five seconds of slowing in ten minutes cannot move a whole-recording average.

Two measures, no ICA:
  slow_rhythm(cp)   the tallest point of the mean posterior spectrum (O1 O2 P3 P4 Pz) in 3-6 Hz,
                    as a multiple of its flanks (median of 2-2.75 and 6.5-7.5 Hz): `prom`. `dominant`
                    = the frequency-weighted maximum over 3-13 Hz lies under 6 Hz, i.e. the slow
                    peak, not alpha, is the main rhythm.
  bursts(sigs, fs)  2.5-6 Hz envelope averaged over the sites outside Fp1/Fp2/F7/F8, smoothed 0.5 s;
                    a burst is >= 1 s over 3x the recording's median. Kept only when it is a
                    rhythm (the band holds >= half of the burst's 1-30 Hz power), not led by the
                    frontal-polar sites (eye movement) and under 300 uV (gross movement).

Cut-offs (RHYTHM_*, BURST_*) are set from the database, see CLAUDE.md "Slow rhythms and bursts".

    py tools/slow_events.py <edf>
"""
import os
import sys

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt, welch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import edf_power  # noqa: E402

POST = ("O1", "O2", "P3", "P4", "PZ")
EYE = ("FP1", "FP2", "F7", "F8")
BAND = (2.5, 6.0)
BURST_K = 3.0            # envelope over this many times the recording's median
BURST_MIN_S = 1.0
BURST_SHARE = 0.5        # of the burst's 1-30 Hz power inside BAND
BURST_MAX_UV = 300.0
# report cut-offs, by condition (prominence of the slow peak; seconds of slow bursts per 10 min)
RHYTHM_PROM = {"EC": 4.0, "EO": 6.0}
BURST_S_PER_10MIN = {"EC": 3.0, "EO": 3.0}


def prominence(f, p):
    """(prom, hz) of the tallest point in 3-6 Hz against its flanks."""
    m = (f >= 3) & (f <= 6)
    base = np.median(np.r_[p[(f >= 2) & (f < 2.75)], p[(f > 6.5) & (f <= 7.5)]])
    j = int(np.argmax(p[m]))
    return (float(p[m][j] / base) if base > 0 else float("nan")), float(f[m][j])


def slow_rhythm(cp):
    """dict(prom, hz, dominant, sites) from edf_power.chan_power(), or None without posterior sites."""
    post = [s for s in POST if s in cp]
    if not post:
        return None
    f = cp[post[0]]["_f"]
    p = np.mean([cp[s]["_spec"] for s in post], axis=0)
    prom, hz = prominence(f, p)
    m = (f >= 3) & (f <= 13)
    dom = float(f[m][np.argmax(p[m] * f[m])])
    near = (f >= hz - 0.5) & (f <= hz + 0.5)
    amp = {s: float(np.sqrt(cp[s]["_spec"][near].sum() * (f[1] - f[0]))) for s in cp}
    per = {s: prominence(f, cp[s]["_spec"])[0] for s in cp}
    top = sorted(amp, key=amp.get, reverse=True)[:4]
    share = float(p[near].sum() / p[(f >= 1) & (f <= 45)].sum())
    return dict(prom=prom, hz=hz, dominant=dom < 6.0, dominant_hz=dom, sites=top, amp_uv=amp[top[0]],
                site_prom=max(per.values()), share=share)


def read(path):
    """({site: signal in uV}, fs), read as the pipeline reads it."""
    from epoch_reject_report import read_edf
    sigs, labels, fs = read_edf(path, 64)
    out = {}
    for x, lab in zip(sigs, labels):
        s = edf_power.site_of(lab)
        if s in edf_power.SITES and s not in out and x.std() >= 0.01:
            out[s] = x - np.mean(x)
    return out, fs


def bursts(sigs, fs):
    """List of dict(t0, t1, hz, ratio, sites, share), strongest first, and the recording length (s)."""
    use = [s for s in sigs if s not in EYE]
    n = min(len(v) for v in sigs.values()) if sigs else 0
    if len(use) < 6 or n < 30 * fs:
        return [], n / fs
    sos = butter(4, BAND, btype="band", fs=fs, output="sos")
    X = np.array([sigs[s][:n] for s in use])
    B = sosfiltfilt(sos, X, axis=1)
    env = np.abs(hilbert(B, axis=1)).mean(0)
    k = int(0.5 * fs)
    env = np.convolve(env, np.ones(k) / k, "same")
    med = float(np.median(env))
    if med <= 0:
        return [], n / fs
    on = env > BURST_K * med
    d = np.diff(on.astype(int))
    st, en = list(np.where(d == 1)[0] + 1), list(np.where(d == -1)[0] + 1)
    if on[0]:
        st = [0] + st
    if on[-1]:
        en = en + [n]
    spans = []
    for s, e in zip(st, en):                            # join pieces under half a second apart
        if spans and s - spans[-1][1] < 0.5 * fs:
            spans[-1][1] = e
        else:
            spans.append([s, e])
    out = []
    eye = [s for s in EYE if s in sigs]
    for s, e in spans:
        if (e - s) / fs < BURST_MIN_S:
            continue
        seg = X[:, s:e]
        if np.abs(seg).max() > BURST_MAX_UV:
            continue
        ff, P = welch(seg, fs, nperseg=min(seg.shape[1], int(2 * fs)))
        inb = (ff >= BAND[0]) & (ff <= BAND[1])
        share = float(P[:, inb].sum() / max(P[:, (ff >= 1) & (ff <= 30)].sum(), 1e-12))
        if share < BURST_SHARE:
            continue
        amp = {u: float(np.sqrt(P[i, inb].sum() * (ff[1] - ff[0]))) for i, u in enumerate(use)}
        if eye:
            _, Pe = welch(np.array([sigs[u][s:e] for u in eye]), fs, nperseg=min(e - s, int(2 * fs)))
            if np.sqrt(Pe[:, inb].sum(1).max() * (ff[1] - ff[0])) > 1.5 * max(amp.values()):
                continue                                # led by the eyes
        m = (ff >= 2) & (ff <= 7)
        out.append(dict(t0=s / fs, t1=e / fs, hz=float(ff[m][np.argmax(P[:, m].mean(0))]),
                        ratio=float(env[s:e].max() / med), share=share,
                        sites=sorted(amp, key=amp.get, reverse=True)[:4]))
    out.sort(key=lambda b: -b["ratio"])
    return out, n / fs


def analyze(path, cp=None):
    cp = cp or edf_power.chan_power(path)
    sigs, fs = read(path)
    b, dur = bursts(sigs, fs)
    tot = sum(x["t1"] - x["t0"] for x in b)
    return dict(rhythm=slow_rhythm(cp), bursts=b, burst_s=tot, dur=dur,
                burst_s_per_10min=600.0 * tot / dur if dur else 0.0, path=path)


def calls(res, cond):
    """(rhythm_flag, burst_flag) by the report cut-offs."""
    c = "EO" if cond == "EO" else "EC"
    r = res.get("rhythm")
    return (bool(r and np.isfinite(r["prom"]) and r["prom"] >= RHYTHM_PROM[c] and (r["dominant"] or c == "EO")),
            bool(res["bursts"] and res["burst_s_per_10min"] >= BURST_S_PER_10MIN[c]))


def draw_burst(ax, res, burst, sites=("F3", "F4", "C3", "C4", "P3", "P4", "O1", "O2", "T5", "T6", "FZ", "CZ", "PZ")):
    """Ten seconds of tracing around one burst, 1-30 Hz, the burst shaded."""
    sigs, fs = read(res["path"])
    mid = (burst["t0"] + burst["t1"]) / 2
    n = min(len(v) for v in sigs.values())
    a = int(max(0, min(mid - 5, n / fs - 10)) * fs)
    b = min(n, a + int(10 * fs))
    sos = butter(4, [1, 30], btype="band", fs=fs, output="sos")
    use = [s for s in sites if s in sigs]
    t = np.arange(a, b) / fs
    step = 90.0
    for k, s in enumerate(use):
        ax.plot(t, sosfiltfilt(sos, sigs[s])[a:b] - k * step, color="#222", lw=0.5)
    ax.axvspan(burst["t0"], burst["t1"], color="#f2c94c", alpha=0.28, lw=0)
    ax.set_yticks([-k * step for k in range(len(use))])
    ax.set_yticklabels(use, fontsize=6.5)
    ax.set_ylim(-(len(use) - 0.3) * step, 0.9 * step)
    ax.set_xlim(t[0], t[-1])
    ax.tick_params(axis="x", labelsize=6.5, length=2)
    ax.tick_params(axis="y", length=0)
    ax.plot([t[-1] - 0.15] * 2, [0.2 * step, 0.2 * step + 50], color="#b3261e", lw=1.2)
    ax.text(t[-1] - 0.22, 0.2 * step + 25, "50 uV", fontsize=6, color="#b3261e", ha="right", va="center")
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.set_xlabel("seconds from the start of the recording (linked-ears reference, 1-30 Hz)", fontsize=6.5)


if __name__ == "__main__":
    r = analyze(sys.argv[1])
    rh = r["rhythm"]
    if rh:
        print(f"slow peak {rh['hz']:.2f} Hz, {rh['prom']:.1f}x its flanks, dominant {rh['dominant']} "
              f"({rh['dominant_hz']:.2f} Hz), largest at {', '.join(rh['sites'])}, {100 * rh['share']:.0f}% of posterior power")
    print(f"{len(r['bursts'])} slow burst(s), {r['burst_s']:.1f} s in {r['dur']:.0f} s")
    for b in r["bursts"][:10]:
        print(f"  {b['t0']:7.1f}-{b['t1']:7.1f} s  {b['hz']:.1f} Hz  {b['ratio']:.1f}x  {', '.join(b['sites'])}")
