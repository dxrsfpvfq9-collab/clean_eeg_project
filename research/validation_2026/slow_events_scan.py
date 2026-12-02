"""Slow rhythm and slow bursts (tools/slow_events.py) over the source database, against the
doctor's wording. Writes <store>/slow_events.npz (study ids only) and prints the rates used to
set the report cut-offs.

    py research/validation_2026/slow_events_scan.py [--analyze-only] [--workers 10]
"""
import argparse
import os
import re
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "tools"))
sys.path.insert(0, HERE)
ST = r"C:\BrainPanel\source_db"
CORPUS = r"C:\Users\tcollura\Dropbox\STS EEG Quality Assurance Reviews"
OUT = os.path.join(ST, "slow_events.npz")
COLS = ("prom", "hz", "dominant", "site_prom", "share", "n_bursts", "burst_s10", "max_ratio", "dur")


def one(job):
    sid, path = job
    try:
        import warnings
        warnings.simplefilter("ignore")
        import mne
        mne.set_log_level("ERROR")
        import slow_events
        r = slow_events.analyze(path)
        rh = r["rhythm"] or {}
        return sid, [rh.get("prom", np.nan), rh.get("hz", np.nan), float(rh.get("dominant", 0)), rh.get("site_prom", np.nan),
                     rh.get("share", np.nan), len(r["bursts"]), r["burst_s_per_10min"],
                     max((b["ratio"] for b in r["bursts"]), default=0.0), r["dur"]]
    except Exception:
        return sid, None


def slow_text(bg):
    """1 when the reader's background text reports slowing, 0 when it does not, None without text."""
    if not bg:
        return None
    t = bg.lower()
    if not re.search(r"slow", t):
        return 0
    if re.search(r"\bno\b[^.]{0,40}slow|without[^.]{0,30}slow|absence of[^.]{0,30}slow", t) and len(re.findall(r"slow", t)) == 1:
        return 0
    return 1


def text_labels(con):
    import dr_report_parser as P
    from cascade_label_join_2026 import find_report
    cache, out = {}, {}
    for sid, rel in con.execute("SELECT id, rel_path FROM studies WHERE status='ok'"):
        path = os.path.join(CORPUS, rel)
        rp, ov = find_report(os.path.dirname(path), os.path.basename(path)[:-4])
        if not rp or ov < 1:
            continue
        if rp not in cache:
            try:
                cache[rp] = P.parse_report(rp)
            except Exception:
                cache[rp] = None
        rep = cache[rp]
        if rep and rep.get("valid"):
            v = slow_text(rep.get("background"))
            if v is not None:
                out[sid] = v
    return out


def auc(x, y):
    x, y = np.asarray(x, float), np.asarray(y, bool)
    ok = np.isfinite(x)
    x, y = x[ok], y[ok]
    if y.sum() == 0 or (~y).sum() == 0:
        return float("nan")
    r = np.argsort(np.argsort(x)) + 1.0
    for v in np.unique(x):
        m = x == v
        r[m] = r[m].mean()
    return float((r[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analyze-only", action="store_true")
    ap.add_argument("--workers", type=int, default=10)
    a = ap.parse_args()
    con = sqlite3.connect(os.path.join(ST, "sources.db"))
    meta = {r[0]: r[1:] for r in con.execute("SELECT id, cond, age, client, rel_path FROM studies WHERE status='ok'")}
    if not a.analyze_only:
        jobs = [(s, os.path.join(CORPUS, m[3])) for s, m in meta.items() if os.path.exists(os.path.join(CORPUS, m[3]))]
        ids, rows = [], []
        with ProcessPoolExecutor(a.workers) as ex:
            for k, (sid, row) in enumerate(ex.map(one, jobs, chunksize=4), 1):
                if row is not None:
                    ids.append(sid)
                    rows.append(row)
                if k % 200 == 0:
                    print(k, len(jobs), flush=True)
        np.savez(OUT, ids=np.array(ids), X=np.array(rows, float), cols=np.array(COLS))
        print("wrote", OUT, len(ids))
    z = np.load(OUT)
    ids = [str(i) for i in z["ids"]]
    X = {c: z["X"][:, k] for k, c in enumerate(COLS)}
    cond = np.array([meta[i][0] if i in meta else "" for i in ids])
    age = np.array([(meta[i][1] if i in meta and meta[i][1] is not None else np.nan) for i in ids], float)
    txt = text_labels(con)
    lab = {}
    for sid, outc, val in con.execute("SELECT study_id, outcome, value FROM labels"):
        lab.setdefault(outc, {})[sid] = val
    lab["slow_text"] = txt
    print(f"reader text available for {len(txt)} studies; slowing mentioned in {sum(txt.values())}")
    for c in ("EC", "EO"):
        m = cond == c
        kid = m & (age >= 4) & (age <= 12)
        print(f"\n== {c}: {m.sum()} studies")
        for k in ("prom", "site_prom", "burst_s10"):
            v = X[k][m]
            print(f"  {k:10s} median {np.nanmedian(v):.2f}  p90 {np.nanpercentile(v, 90):.2f}  p95 {np.nanpercentile(v, 95):.2f}  p99 {np.nanpercentile(v, 99):.2f}"
                  f" | age 4-12 (n {kid.sum()}): p90 {np.nanpercentile(X[k][kid], 90):.2f} p95 {np.nanpercentile(X[k][kid], 95):.2f}")
        print(f"  dominant slow peak: {100 * X['dominant'][m].mean():.0f}% (age 4-12 {100 * X['dominant'][kid].mean():.0f}%, 13+ {100 * X['dominant'][m & (age >= 13)].mean():.0f}%)"
              f" | any burst: {100 * (X['n_bursts'][m] > 0).mean():.0f}%")
        for outc in ("slow_text", "clinical_abnorm", "drowsiness", "pdr_slow", "paroxysmal"):
            y = np.array([lab.get(outc, {}).get(i, -1) for i in ids])
            ok = m & (y >= 0)
            if ok.sum() < 20:
                continue
            yy = y[ok] == 1
            print(f"  {outc:16s} n {ok.sum():4d} pos {yy.sum():4d} | AUC prom {auc(X['prom'][ok], yy):.2f}  site_prom {auc(X['site_prom'][ok], yy):.2f}"
                  f"  burst_s {auc(X['burst_s10'][ok], yy):.2f}")
        y = np.array([txt.get(i, -1) for i in ids])
        ok = m & (y >= 0)
        print("  candidate rules -> share of studies flagged; of those flagged, share where the reader mentions slowing (base %.0f%%)" % (100 * (y[ok] == 1).mean()))
        for name, rule in (
                [(f"prom >= {t} & dominant", (X["prom"] >= t) & (X["dominant"] > 0)) for t in (3, 4, 5, 6)] +
                [(f"prom >= {t}", X["prom"] >= t) for t in (4, 6, 8)] +
                [(f"burst s/10min >= {t}", X["burst_s10"] >= t) for t in (1, 3, 6, 12)] +
                [("prom>=4&dominant OR burst>=3", ((X["prom"] >= 4) & (X["dominant"] > 0)) | (X["burst_s10"] >= 3))]):
            f = rule & ok
            print(f"    {name:30s} flagged {100 * rule[m].mean():5.1f}% of all | labelled flagged {f.sum():4d}: reader slowing {100 * (y[f] == 1).mean() if f.sum() else float('nan'):5.1f}%"
                  f" | catches {100 * (f & (y == 1)).sum() / max((ok & (y == 1)).sum(), 1):4.1f}% of reader-slowing")


if __name__ == "__main__":
    main()
