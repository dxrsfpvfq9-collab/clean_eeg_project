"""First look at how much the cascade's ICA depends on FastICA's seed (the pipeline uses 0).

Reads ICA inputs dumped with CLEANEEG_ICAIN_DUMP (a folder of <id>.npz). For each, fits with
seeds 0..4, epoch selection on, and matches every seed-0 component to its best partner in the
other run by |correlation| of scalp maps (one-to-one).   py ica_seed_check.py <folder>
"""
import glob, os, sys, warnings
import numpy as np
from scipy.optimize import linear_sum_assignment
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from sklearn.decomposition import FastICA
from process.epoch_select import select
from process.dipolarity import classify


def fit(x, keep, seed):
    ica = FastICA(n_components=x.shape[0], max_iter=1000, random_state=seed, whiten="arbitrary-variance")
    ica.fit(x.T[keep])
    return ica.mixing_, ica.n_iter_


def main(folder):
    tot = []
    for p in sorted(glob.glob(os.path.join(folder, "*.npz"))):
        z = np.load(p); x = z["x"].astype(float); lab = [str(l).upper() for l in z["labels"]]
        keep, _ = select(x, lab)
        A0, it0 = fit(x, keep, 0)
        pct = 100 * (A0 ** 2).sum(0) / (A0 ** 2).sum()
        dip = classify(A0, lab)["kind"] == "Dipole"
        n = A0.shape[1]
        same, same_d, share = [], [], []
        for s in (1, 2, 3, 4):
            A, _ = fit(x, keep, s)
            c = np.abs(np.corrcoef(A0.T, A.T)[:n, n:])
            r, k = linear_sum_assignment(-c)
            m = c[r, k] >= 0.95
            same.append(m.mean()); same_d.append(m[dip].mean() if dip.any() else np.nan); share.append(pct[m].sum())
        tot.append((np.mean(same), np.nanmean(same_d), np.mean(share), np.min(share), it0))
        print(os.path.basename(p)[:12], "same component (map r >= .95): %3.0f%% of all, %3.0f%% of dipole class; signal in them %3.0f%% (worst seed %3.0f%%); iterations %d"
              % (100 * tot[-1][0], 100 * tot[-1][1], tot[-1][2], tot[-1][3], it0), flush=True)
    t = np.array(tot)
    print("\n%d studies: components reproduced across seeds, mean %.0f%% (dipole class %.0f%%); signal in reproduced components mean %.0f%%, median %.0f%%;"
          " studies under 80%%: %d; studies hitting the 1000-iteration limit: %d"
          % (len(t), 100 * t[:, 0].mean(), 100 * np.nanmean(t[:, 1]), t[:, 2].mean(), np.median(t[:, 2]), (t[:, 2] < 80).sum(), (t[:, 4] >= 1000).sum()))


if __name__ == "__main__":
    main(sys.argv[1])
