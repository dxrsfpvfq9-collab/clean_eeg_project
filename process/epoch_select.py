"""Choose the stretches of a recording the cascade's ICA is FITTED on.

CASCADE PASS ONLY (selstring[12] == 1). The Brain Panel pass never calls this: its ICA, its
reconstruction and all 48 metrics stay as they are, so EC_191 and every z-score are untouched.
That is the same separation that makes the pre-ICA line filter safe (two-pass server flow).

Why
---
FastICA spends components on whatever carries variance. A few seconds of gross movement or an
electrode pop carry more variance than ten minutes of EEG, so they take whole components -- and
because such events are not one fixed scalp pattern, they take several. Measured on the stored
cascades (research/validation_2026/component_waste.py): a median of 7 of 20 components and 48% of
the signal go to artifact, and in a third of studies over half the signal sits in components
whose power comes from a tenth of the recording.

What
----
The ICA input (electrode space, microvolts, already band-passed 1.5-45 Hz and line-filtered) is
cut into 2 s pieces. A piece is left out of the FIT when any judged site swings more than AMP_UV
from the piece's median, or its RMS is more than RMS_K times that site's own median piece. The
unmixing learned from the rest is then applied to the WHOLE recording, so nothing is deleted:
every page still shows every second, and the left-out stretches are simply not allowed to shape
the components.

Two masks, because blinks are a special case:
  * the FIT judges every scalp site, Fp1/Fp2 included. Tried both ways on 20 studies: judging
    them leaves 10% of the signal in transient components, not judging them 24% (unselected:
    44%). Blinks under AMP_UV stay in, which is plenty for ICA to learn the blink map.
  * the PAGES (excise_epochs) use a second mask that does NOT judge Fp1/Fp2. A blink over
    200 uV in every other 10 s epoch is normal with eyes open; dropping those epochs from the
    pages cost up to 80% of an eyes-open recording, against 26% with this mask.
Ear and auxiliary sites are never judged.

Never more than MAX_DROP of the recording is left out: past that the problem is a channel or the
whole session, not an epoch, and the cleanest (1 - MAX_DROP) is used instead.

This judges the ICA INPUT on purpose, unlike process/epoch_reject.py (raw microvolts, report
only): steady mains is already filtered out of what ICA sees, so it must not cost any epochs here.
"""
import numpy as np

SEG = 512            # samples per piece (2 s at 256 Hz)
AMP_UV = 200.0       # peak deviation from the piece's median, microvolts
RMS_K = 4.0          # piece RMS this many times the site's median piece
MAX_DROP = 0.5       # never leave out more than this share
SKIP = ("A1", "A2", "AX1", "AX2")                 # not judged for the fit
SKIP_PAGES = ("FP1", "FP2") + SKIP                # not judged for the pages
LAST_KEEP = None         # the mask the current run fitted on (None = everything); set by the pipeline
LAST_KEEP_PAGES = None   # the mask its pages are drawn from


def select(x, labels, seg=SEG, amp_uv=AMP_UV, rms_k=RMS_K, max_drop=MAX_DROP, skip=SKIP):
    """x: (n_chan, n_samp) ICA input; labels: site names, row order.

    Returns (keep, info): keep is (n_samp,) bool, True where the sample is used for the fit.
    info: n_seg, n_drop, drop_frac, capped, by_site {label: pieces that site tripped}.
    A trailing partial piece is always kept.
    """
    x = np.asarray(x, dtype=float)
    n, T = x.shape
    m = T // seg
    keep = np.ones(T, bool)
    info = dict(n_seg=int(m), n_drop=0, drop_frac=0.0, capped=False, by_site={})
    judged = np.array([str(l).upper() not in skip for l in labels])
    if m < 4 or not judged.any():
        return keep, info
    e = x[:, :m * seg].reshape(n, m, seg)
    med = np.median(e, axis=2, keepdims=True)
    amp = np.abs(e - med).max(axis=2)
    rms = np.sqrt(((e - med) ** 2).mean(axis=2))
    base = np.median(rms, axis=1, keepdims=True)
    ratio = rms / np.where(base > 0, base, 1.0)
    trip = ((amp > amp_uv) | (ratio > rms_k)) & judged[:, None]
    bad = trip.any(axis=0)
    if bad.mean() > max_drop:
        # keep the cleanest share by the worst judged site's relative RMS
        score = np.where(judged[:, None], ratio, 0.0).max(axis=0)
        cut = np.sort(score)[int(np.ceil(m * (1.0 - max_drop))) - 1]
        bad = score > cut
        info["capped"] = True
    for i in np.where(bad)[0]:
        keep[i * seg:(i + 1) * seg] = False
    info.update(n_drop=int(bad.sum()), drop_frac=float(bad.mean()),
                by_site={str(labels[c]): int(trip[c].sum()) for c in range(n) if trip[c].any()})
    return keep, info


MIN_EPOCHS = 6       # fewer clean 10 s epochs than this: show everything instead


def excise_epochs(sigs, keep, numsamples, length=2560, min_epochs=MIN_EPOCHS):
    """The time courses the cascade pages are DRAWN from: whole 10 s epochs only, and only
    those in which every sample was used for the fit.

    The component pages average spectra, ribbons and event trains over 10 s epochs. A left-out
    stretch can carry hundreds of times the variance of the rest (measured: 150-6000x on one
    study), so a single such epoch would own every average and every "FFT peak" would read
    2-3 Hz. Dropping the whole epoch keeps each page an honest picture of the data the
    components were learned from, with no joins inside an epoch.

    Returns (sigs_out, numsamples_out, n_out, n_epochs). With too few clean epochs the input
    comes back unchanged and n_out is 0.
    """
    numsamples = int(numsamples)
    n_ep = numsamples // length
    if keep is None or n_ep < 1:
        return sigs, numsamples, 0, n_ep
    k = np.asarray(keep[:n_ep * length], bool).reshape(n_ep, length).all(axis=1)
    if k.all() or k.sum() < min_epochs:
        return sigs, numsamples, 0, n_ep
    cols = np.concatenate([np.arange(i * length, (i + 1) * length) for i in np.where(k)[0]])
    return np.asarray(sigs)[:, cols], int(len(cols)), int((~k).sum()), n_ep
