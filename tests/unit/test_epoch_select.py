import numpy as np

from process.epoch_select import SEG, excise_epochs, select
from process.dipolarity import classify, residual_variance, _model

SITES = ['FP1', 'FP2', 'F7', 'F3', 'FZ', 'F4', 'F8', 'T3', 'C3', 'CZ', 'C4', 'T4', 'T5', 'P3',
         'PZ', 'P4', 'T6', 'O1', 'O2']


def _eeg(seconds=120, seed=0):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 10, (len(SITES), seconds * 256))


def test_clean_recording_keeps_everything():
    keep, info = select(_eeg(), SITES)
    assert keep.all() and info["n_drop"] == 0


def test_movement_piece_is_left_out_and_nothing_else():
    x = _eeg()
    x[5:12, 10 * SEG + 50:10 * SEG + 300] += 600.0          # gross movement, 7 sites, ~1 s
    keep, info = select(x, SITES)
    assert info["n_drop"] == 1
    assert not keep[10 * SEG:11 * SEG].any() and keep[:10 * SEG].all() and keep[11 * SEG:].all()


def test_blink_sized_frontopolar_event_only_counts_for_the_fit():
    x = _eeg()
    x[0:2, 20 * SEG + 100:20 * SEG + 180] += 300.0          # Fp1/Fp2 only
    assert select(x, SITES)[1]["n_drop"] == 1
    assert select(x, SITES, skip=("FP1", "FP2"))[1]["n_drop"] == 0


def test_never_leaves_out_more_than_half():
    x = _eeg()
    x[:, ::2] *= 1.0
    for i in range(0, x.shape[1] // SEG, 4):                 # three of every four pieces noisy
        x[3, (i + 1) * SEG:(i + 4) * SEG] *= 30.0
    keep, info = select(x, SITES)
    assert info["capped"] and info["drop_frac"] <= 0.5


def test_excise_keeps_whole_clean_epochs_only():
    sigs = np.arange(3 * 25600, dtype=float).reshape(3, 25600)
    keep = np.ones(25600, bool)
    keep[2560 * 3 + 10:2560 * 3 + 522] = False               # one 2 s piece inside epoch 3
    out, n, n_out, n_ep = excise_epochs(sigs, keep, 25600)
    assert (n_out, n_ep, n) == (1, 10, 9 * 2560)
    assert out[0, 3 * 2560] == sigs[0, 4 * 2560]              # epoch 3 gone, epoch 4 follows
    # too few clean epochs: unchanged
    keep[:] = False
    keep[:2560 * 2] = True
    out, n, n_out, _ = excise_epochs(sigs, keep, 25600)
    assert n_out == 0 and n == 25600 and out is sigs


def test_dipole_map_fits_and_single_electrode_is_not_a_source():
    L, _, sites, _ = _model()
    rng = np.random.default_rng(1)
    v = 700                                                   # any grid point
    dip = L[:, 3 * v:3 * v + 3] @ rng.normal(size=3)
    one = np.zeros(len(sites)); one[sites.index("T3")] = 1.0
    noise = rng.normal(size=len(sites))
    c = classify(np.column_stack([dip, one, noise]), sites)
    assert c["rv_one"][0] < 1e-6 and c["kind"][0] in ("Dipole", "One site")
    assert c["kind"][1] == "One site"
    assert c["kind"][2] == "No fit"


def test_dipole_fit_ignores_reference_and_extra_sites():
    L, _, sites, _ = _model()
    dip = L[:, 3 * 300:3 * 300 + 3] @ np.array([1.0, -0.5, 0.3])
    shifted = np.r_[dip + 7.0, 123.0]                         # other reference + an ear channel
    rv, _, _ = residual_variance(shifted[:, None], list(sites) + ["A2"])
    assert rv[0] < 1e-6
