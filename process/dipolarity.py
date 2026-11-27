"""How well does a dipole explain an ICA component's scalp map?

A component that is one compact patch of cortex projects to the scalp like a single current
dipole (or, for a source that is mirrored across the midline, a symmetric pair). A component made
of movement, a loose electrode or muscle generally does not. The usual figure of merit is the
RESIDUAL VARIANCE of the best dipole fit: the share of the map the dipole leaves unexplained
(Delorme et al. 2012 call a component "near-dipolar" under 15% with one dipole).

`residual_variance(mixing, sites)` returns, per component, the single-dipole and the
symmetric-pair figure, as fractions. Maps and leadfield are average-referenced over the sites
they share, so the recording reference does not matter.

CAVEAT that belongs next to every number from here: with only 19 sites a dipole has 6 free
parameters against 18 degrees of freedom, so maps that are NOT brain can fit fairly well (a single
frontal-polar electrode pop sits near a shallow dipole, and eye movement is truly dipolar). Low
residual variance is necessary for a brain source, not proof of one. The symmetric pair has 12
parameters and fits almost anything; it is reported, never used as evidence by itself.

Head model: models/dipole_leadfield_1020.npz (tools/build_dipole_leadfield.py) -- four-shell
sphere, 10 mm grid. numpy only at run time.
"""
import os

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PATH = os.path.join(_ROOT, "models", "dipole_leadfield_1020.npz")
NEAR_DIPOLAR = 0.15
_cache = {}


def _model():
    if "m" not in _cache:
        z = np.load(_PATH)
        L = z["leadfield"].astype(float)
        pos = z["pos_mm"].astype(float)
        sites = [str(s) for s in z["sites"]]
        mirror = np.array([int(np.argmin(np.sum((pos - p * [-1, 1, 1]) ** 2, axis=1))) for p in pos])
        _cache["m"] = (L, pos, sites, mirror)
    return _cache["m"]


def _bases(rows):
    """Orthonormal bases of the leadfield restricted to `rows` (tuple of site indices)."""
    key = ("b", rows)
    if key not in _cache:
        L, pos, _, mirror = _model()
        Lr = L[list(rows)]
        Lr = Lr - Lr.mean(axis=0, keepdims=True)
        n = len(pos)
        one = [np.linalg.qr(Lr[:, 3 * v:3 * v + 3])[0] for v in range(n)]
        two = []
        for v in range(n):
            w = mirror[v]
            if w == v:
                two.append(one[v])
            else:
                u, s, _ = np.linalg.svd(np.hstack([Lr[:, 3 * v:3 * v + 3], Lr[:, 3 * w:3 * w + 3]]),
                                        full_matrices=False)
                two.append(u[:, s > s[0] * 1e-6])
        _cache[key] = (one, two)
    return _cache[key]


def residual_variance(mixing, sites):
    """mixing: (n_sites, n_comp), rows named by `sites` (any order, extras ignored).

    Returns (rv_one, rv_pair, pos_mm): fractions in 0..1 per component and the best single
    dipole's position. Components whose map is all zero get 1.0.
    """
    _, pos, model_sites, _ = _model()
    names = [str(s).upper() for s in sites]
    rows = tuple(i for i, s in enumerate(model_sites) if s in names)
    if len(rows) < 12:
        raise ValueError("too few 10-20 sites for a dipole fit: %d" % len(rows))
    pick = [names.index(model_sites[i]) for i in rows]
    M = np.asarray(mixing, dtype=float)[pick]
    M = M - M.mean(axis=0, keepdims=True)
    tot = np.sum(M ** 2, axis=0)
    one, two = _bases(rows)
    e1 = np.array([np.sum((q.T @ M) ** 2, axis=0) for q in one])      # (n_points, n_comp)
    e2 = np.array([np.sum((q.T @ M) ** 2, axis=0) for q in two])
    with np.errstate(divide="ignore", invalid="ignore"):
        rv1 = np.where(tot > 0, 1.0 - e1.max(axis=0) / tot, 1.0)
        rv2 = np.where(tot > 0, 1.0 - e2.max(axis=0) / tot, 1.0)
    return np.clip(rv1, 0, 1), np.clip(rv2, 0, 1), pos[e1.argmax(axis=0)]


ONE_SITE = 0.70      # share of the (average-referenced) map at its largest site
KINDS = ("Dipole", "One site", "No fit")


def classify(mixing, sites):
    """Per component: is the scalp map a plausible single cortical source?

    "Dipole"    one dipole explains >= 85% of the map and the map is not a single electrode
    "One site"  >= 70% of the map sits at one electrode: an electrode, not a source. (Such a
                map fits a shallow dipole under that electrode almost perfectly -- median
                misfit 2% -- which is why the fit alone cannot be the test.)
    "No fit"    one dipole leaves >= 15% unexplained: diffuse or patchy (movement, muscle,
                mixtures, or a truly two-sided source)
    Both cuts are judgement on 656 components from 33 studies, not fitted to an outcome: there
    the "Dipole" class (47% of components) carried the most alpha and the least 20-45 Hz, and
    averaged 7.8% of the signal each against 2-3% for the others.

    Returns dict(rv_one, rv_pair, one_site, kind) -- arrays per component, kind as strings.
    """
    rv1, rv2, _ = residual_variance(mixing, sites)
    names = [str(s).upper() for s in sites]
    scalp = [i for i, s in enumerate(names) if s in _model()[2]]
    M = np.asarray(mixing, dtype=float)[scalp]
    M = M - M.mean(axis=0, keepdims=True)
    tot = np.sum(M ** 2, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        one = np.where(tot > 0, (M ** 2).max(axis=0) / tot, 1.0)
    kind = np.where(one >= ONE_SITE, "One site", np.where(rv1 < NEAR_DIPOLAR, "Dipole", "No fit"))
    return dict(rv_one=rv1, rv_pair=rv2, one_site=one, kind=kind)
