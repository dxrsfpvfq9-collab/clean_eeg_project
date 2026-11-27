"""How much of each stored cascade is spent on artifact? Reads <store>/component_scan.npz + sources.db."""
import os, sqlite3
import numpy as np
ST = r"C:\BrainPanel\source_db"
z = np.load(os.path.join(ST, "component_scan.npz"))
X = {k: z["X"][:, i] for i, k in enumerate(z["cols"])}
con = sqlite3.connect(os.path.join(ST, "sources.db"))
meta = {(s, r): (p, a, l, site) for s, r, p, a, l, site in con.execute("SELECT study_id, rank, pct, accept, line, max_site FROM components")}
cond = dict(con.execute("SELECT id, cond FROM studies"))
m = np.array([meta.get((s, int(r)), (np.nan, 0, 0, "")) [:3] for s, r in zip(z["study"], z["rank"])], dtype=float)
pct, acc, line = m[:, 0], m[:, 1] > 0, m[:, 2] > 0
ok = np.isfinite(pct)
trans = X["top10"] > 0.40                       # a tenth of the recording holds > 40% of its power
muscle = (X["hibeta"] > 0.50) & ~line
slow = (X["delta"] > 0.50) & ~(X["pk_ratio"] >= 2.5)
reject = ~acc & ~line
kinds = [("mains (59-61 Hz)", line), ("machine reject (map)", reject & ~line),
         ("accepted but transient", acc & ~line & trans),
         ("accepted, muscle-like", acc & ~line & ~trans & muscle),
         ("accepted, slow with no rhythm", acc & ~line & ~trans & ~muscle & slow)]
waste = np.zeros(len(pct), bool)
studies = sorted(set(z["study"][ok]))
idx = {s: i for i, s in enumerate(studies)}
si = np.array([idx.get(s, -1) for s in z["study"]])
n_st = len(studies)
print(f"{n_st} studies, {ok.sum()} components")
print(f"{'kind':32s} {'comps/study':>11s} {'% of signal':>12s} {'studies with any':>17s}")
for name, k in kinds:
    k = k & ok; waste |= k
    cnt = np.bincount(si[k], minlength=n_st); share = np.bincount(si[k], weights=pct[k], minlength=n_st)
    print(f"{name:32s} {cnt.mean():11.1f} {share.mean():11.1f}% {100 * (cnt > 0).mean():16.0f}%")
cnt = np.bincount(si[waste], minlength=n_st); share = np.bincount(si[waste], weights=pct[waste], minlength=n_st)
tr = np.bincount(si[trans & ok], weights=pct[trans & ok], minlength=n_st)
print(f"{'ALL of the above':32s} {cnt.mean():11.1f} {share.mean():11.1f}%")
print("per study, components spent on artifact: median %d, quartiles %d-%d; share of signal median %.0f%%, quartiles %.0f-%.0f%%"
      % (np.median(cnt), *np.percentile(cnt, [25, 75]), np.median(share), *np.percentile(share, [25, 75])))
print("studies with over half the signal in such components: %.0f%%; over half in TRANSIENT components (any decision): %.0f%%"
      % (100 * (share > 50).mean(), 100 * (tr > 50).mean()))
for c in ("EC", "EO"):
    mk = np.array([cond.get(s) == c for s in studies])
    print(c, "n", mk.sum(), "wasted comps mean %.1f, signal %.0f%%, transient signal %.0f%%" % (cnt[mk].mean(), share[mk].mean(), tr[mk].mean()))
