"""Build models/dipole_leadfield_1020.npz: a spherical-head leadfield for the 19 sites of the
10-20 system, used by process/dipolarity.py to ask how well ONE dipole explains a component's
scalp map. Needs mne (build time only); the file it writes is read with numpy alone.

Four-shell sphere (mne defaults), fitted to the standard_1020 positions; dipoles on a 10 mm grid
inside the innermost shell, at least 5 mm under it. Columns are x, y, z per grid point.
Re-run only if the grid or the head model should change:  py tools/build_dipole_leadfield.py
"""
import os
import sys

import numpy as np

SITES = ['FP1', 'FP2', 'F7', 'F3', 'FZ', 'F4', 'F8', 'T3', 'C3', 'CZ', 'C4', 'T4', 'T5', 'P3',
         'PZ', 'P4', 'T6', 'O1', 'O2']
MNE_NAME = {'T3': 'T7', 'T4': 'T8', 'T5': 'P7', 'T6': 'P8', 'FP1': 'Fp1', 'FP2': 'Fp2',
            'FZ': 'Fz', 'CZ': 'Cz', 'PZ': 'Pz'}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "models", "dipole_leadfield_1020.npz")


def main():
    import mne
    names = [MNE_NAME.get(s, s) for s in SITES]
    info = mne.create_info(names, 256.0, "eeg")
    info.set_montage("standard_1020")
    sphere = mne.make_sphere_model(r0="auto", head_radius="auto", info=info, verbose=False)
    src = mne.setup_volume_source_space(sphere=sphere, pos=10.0, mindist=5.0, verbose=False)
    fwd = mne.make_forward_solution(info, trans=None, src=src, bem=sphere, eeg=True, meg=False,
                                    mindist=5.0, verbose=False)
    L = fwd["sol"]["data"]                       # (19, 3 * n_points), mne's own reference
    L = L - L.mean(axis=0, keepdims=True)        # average reference
    pos = fwd["source_rr"] * 1000.0              # mm, head coordinates
    np.savez_compressed(OUT, leadfield=L.astype(np.float32), pos_mm=pos.astype(np.float32),
                        sites=np.array(SITES))
    print("wrote", OUT, L.shape, "points", len(pos))


if __name__ == "__main__":
    sys.exit(main())
