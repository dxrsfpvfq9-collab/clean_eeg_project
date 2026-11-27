"""Watch the STS QA Reviews folder and write an EDF Analysis Report for every NEW EDF.

    py tools/edfreport_watchdog.py                 watch forever (Ctrl+C to stop)
    py tools/edfreport_watchdog.py --once          one pass, then exit
    py tools/edfreport_watchdog.py --since 2026-11-20   also do EDFs modified on or after that date
    py tools/edfreport_watchdog.py --list          show what a pass would do, write nothing

The report lands beside the EDF as <edf name>.edfreport.pdf, like the panel and the cascade.

What counts as new
------------------
The first run only takes stock: every EDF already in the folder is remembered and NOT processed
(1,700+ of them; use --since to go back). After that, an EDF is new when it was not seen before.
An EDF that already has an .edfreport.pdf beside it is never touched: nothing is overwritten.

For each new EDF, one at a time
-------------------------------
  1. wait until Dropbox has finished writing it (same size and time on two looks, STABLE_S apart);
  2. copy it to <store>/work and run the cascade's ICA pass there with CLEANEEG_SIDECAR_ONLY=1
     (about 25 s, no windows, nothing written beside the original) to get the source sidecar;
  3. run tools/edf_report.py on the original EDF with that sidecar. The Brain Panel beside the
     EDF is used when it is there; if it arrives later the report is NOT rebuilt (delete the
     report and the watchdog writes it again on the next pass).
If the ICA pass fails the report is still written, from the EDF alone (no source pages).

Privacy: the console and the log show a short id and the masked label only. The state file and
the log hold full paths, so they live in the store (outside the repo and Dropbox).

It does not add studies to the source database; run tools/source_batch.py for that.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from files.deidentify import deidentify_label      # noqa: E402

DEFAULT_ROOT = r"C:\Users\tcollura\Dropbox\STS EEG Quality Assurance Reviews"
DEFAULT_STORE = r"C:\BrainPanel\source_db"
POLL_S = 60           # seconds between looks at the folder
STABLE_S = 20         # an EDF must not change for this long before it is read
SIDECAR_TIMEOUT = 900
REPORT_TIMEOUT = 600
MAX_TRIES = 3         # give up on an EDF after this many failed reports


def sid_of(path):
    return hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:12]


def find_edfs(root):
    out = []
    for d, _dirs, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".edf"):
                out.append(os.path.join(d, f))
    return out


def report_path(edf):
    return os.path.splitext(edf)[0] + ".edfreport.pdf"


class Watch:
    def __init__(self, root, store, python="py"):
        self.root, self.store, self.python = root, store, python
        self.dir = os.path.join(store, "watchdog")
        os.makedirs(self.dir, exist_ok=True)
        os.makedirs(os.path.join(store, "work"), exist_ok=True)
        self.state_file = os.path.join(self.dir, "state.json")
        self.log_file = os.path.join(self.dir, "watchdog.log")
        self.state = {"seen": {}, "tries": {}}
        self.first_run = not os.path.exists(self.state_file)
        if not self.first_run:
            with open(self.state_file, encoding="utf-8") as fh:
                self.state.update(json.load(fh))

    # ------------------------------------------------------------------ bookkeeping
    def save(self):
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_file)

    def log(self, sid, msg, path=None):
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"{stamp} {sid} {msg}", flush=True)
        with open(self.log_file, "a", encoding="utf-8") as fh:        # full path: stays in the store
            fh.write(f"{stamp} {sid} {msg}" + (f" | {path}" if path else "") + "\n")

    def take_stock(self):
        """First run: remember everything that is already there."""
        edfs = find_edfs(self.root)
        for p in edfs:
            self.state["seen"][os.path.normcase(p)] = "baseline"
        self.save()
        self.log("-" * 12, f"first run: {len(edfs)} EDFs already in the folder were noted and left alone")

    def pending(self, since=None):
        """EDFs to process now: not seen before (or modified since `since`), no report beside them,
        not given up on."""
        out = []
        for p in find_edfs(self.root):
            key = os.path.normcase(p)
            if os.path.exists(report_path(p)):
                self.state["seen"].setdefault(key, "has report")
                continue
            if self.state["tries"].get(key, 0) >= MAX_TRIES:
                continue
            known = self.state["seen"].get(key)
            recent = since is not None and dt.date.fromtimestamp(os.path.getmtime(p)) >= since
            if known in (None, "pending") or (recent and known != "done"):
                out.append(p)
        return sorted(out, key=os.path.getmtime)

    @staticmethod
    def stable(path):
        try:
            a = os.stat(path)
            time.sleep(STABLE_S)
            b = os.stat(path)
        except OSError:
            return False
        if (a.st_size, a.st_mtime) != (b.st_size, b.st_mtime) or b.st_size < 4096:
            return False
        try:                      # Dropbox holds a lock while it writes
            with open(path, "rb") as fh:
                fh.read(256)
        except OSError:
            return False
        return True

    # ------------------------------------------------------------------ work
    def sidecar(self, edf, sid):
        """ICA pass on a private copy -> path of the sidecar, or None."""
        work = os.path.join(self.store, "work", "wd_" + sid)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        keep = os.path.join(self.dir, sid + ".sources.npz")
        try:
            copy = os.path.join(work, sid + ".edf")
            shutil.copy2(edf, copy)
            env = dict(os.environ, CLEANEEG_SIDECAR_ONLY="1", PYTHONIOENCODING="utf-8")
            subprocess.run([self.python, "run_cascade.py", copy], cwd=ROOT, env=env, timeout=SIDECAR_TIMEOUT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            made = os.path.join(work, sid + ".sources.npz")
            if os.path.exists(made):
                shutil.move(made, keep)
                return keep
        except (subprocess.TimeoutExpired, OSError) as exc:
            self.log(sid, f"source pass failed: {type(exc).__name__}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return None

    def process(self, edf):
        key, sid = os.path.normcase(edf), sid_of(edf)
        label = deidentify_label(os.path.basename(edf))
        out = report_path(edf)
        if os.path.exists(out):                       # appeared while we waited: leave it
            self.state["seen"][key] = "has report"
            return
        t0 = time.time()
        self.log(sid, f"new EDF: {label}", edf)
        side = self.sidecar(edf, sid)
        if side is None:
            self.log(sid, "no source sidecar; writing the report from the EDF alone")
        tmp = os.path.join(self.dir, sid + ".edfreport.pdf")
        cmd = [self.python, os.path.join(ROOT, "tools", "edf_report.py"), edf, "--out", tmp]
        if side:
            cmd += ["--sidecar", side]
        try:
            r = subprocess.run(cmd, cwd=ROOT, timeout=REPORT_TIMEOUT, capture_output=True, text=True,
                               errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            ok = r.returncode == 0 and os.path.exists(tmp)
            err = (r.stderr.strip().splitlines() or [""])[-1].split(":")[0] if not ok else ""
        except subprocess.TimeoutExpired:
            ok, err = False, "timeout"
        if ok and not os.path.exists(out):            # written elsewhere first, so Dropbox never
            shutil.move(tmp, out)                     # syncs a half-written PDF
            self.state["seen"][key] = "done"
            self.state["tries"].pop(key, None)
            self.log(sid, f"report written beside the EDF ({time.time() - t0:.0f} s"
                          + ("" if side else ", no source pages") + ")")
        else:
            n = self.state["tries"].get(key, 0) + 1
            self.state["tries"][key] = n
            self.state["seen"][key] = "pending"
            self.log(sid, f"report FAILED ({err}); try {n} of {MAX_TRIES}")
            if os.path.exists(tmp):
                os.remove(tmp)
        if side and os.path.exists(side):
            os.remove(side)
        self.save()

    def one_pass(self, since=None, dry=False):
        todo = self.pending(since)
        if dry:
            print(f"{len(todo)} EDF(s) would be processed")
            for p in todo:
                print("  ", sid_of(p), deidentify_label(os.path.basename(p)))
            return 0
        n = 0
        for p in todo:
            if not os.path.exists(p):
                continue
            if not self.stable(p):
                self.state["seen"][os.path.normcase(p)] = "pending"      # still arriving: next pass
                continue
            self.process(p)
            n += 1
        self.save()
        return n


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root", nargs="?", default=DEFAULT_ROOT)
    ap.add_argument("--store", default=DEFAULT_STORE)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--since", help="YYYY-MM-DD: also process EDFs modified on or after this date")
    ap.add_argument("--poll", type=int, default=POLL_S)
    a = ap.parse_args()
    since = dt.date.fromisoformat(a.since) if a.since else None
    w = Watch(a.root, a.store)
    if not os.path.isdir(a.root):
        sys.exit("folder not found: " + a.root)
    if w.first_run and not a.list:
        w.take_stock()
        if since is None and a.once:
            return
    if a.list:
        if w.first_run and since is None:
            print("first run: every EDF now in the folder would be noted and left alone")
            return
        w.one_pass(since, dry=True)
        return
    print(f"watching {a.root}\nlog: {w.log_file}\nCtrl+C to stop", flush=True)
    try:
        while True:
            w.one_pass(since)
            since = None                      # --since applies to the first pass only
            if a.once:
                break
            time.sleep(a.poll)
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()
