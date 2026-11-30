"""Watch the STS QA Reviews folder and write an EDF Analysis Report for every NEW EDF.

    py tools/edfreport_watchdog.py                 watch forever (Ctrl+C to stop)
    py tools/edfreport_watchdog.py --once          one pass, then exit
    py tools/edfreport_watchdog.py --since 2026-11-20   also do EDFs modified on or after that date
    py tools/edfreport_watchdog.py --list          show what a pass would do, write nothing
    py tools/edfreport_watchdog.py --detach        start it in the background, on its own: it keeps
                                                   running after this window or session is closed
    py tools/edfreport_watchdog.py --status        is a background copy running?
    py tools/edfreport_watchdog.py --stop          stop the background copy
    py tools/edfreport_watchdog.py --make <folder or .edf> [...] [--force] [--all]
                                                   make the reports for those now (a folder means
                                                   every EDF in it and below); --force also
                                                   replaces EDF reports that already exist;
                                                   --all also writes the Brain Panel and the image
                                                   cascade where they are MISSING (see below)
    pyw tools/edfreport_watchdog_gui.py            a window: status, activity, and a folder browser
                                                   with the same manual commands

Only one copy runs at a time (a lock file in <store>/watchdog). A detached copy does not come
back after a restart of the computer; run --detach again, or add it to Task Scheduler.

The report lands beside the EDF as <edf name>.edfreport.pdf, like the panel and the cascade, and
with it the one-page Clinical EEG Summary, <edf name>.summary.pdf (tools/clinical_summary.py).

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

--all (manual only; the automatic watch never does this)
-----------------------------------------------------
Works on a private copy that keeps the EDF's own file name (the panel and the cascade print it,
masked) and copies only the finished PDFs back:
  * Brain Panel  <name>.icale.rep.pdf    module7.py, about 10-60 s
  * image cascade <name>.imagecascade.pdf run_cascade.py, minutes; it draws on the screen and
    captures it, so the computer cannot be used while it runs, and it needs a logged-in desktop
An existing panel or cascade is NEVER replaced, not even with --force: those in the QA folders
came from the production server, and a dev-tree panel is not guaranteed identical to it.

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
PANEL_TIMEOUT = 1500
CASCADE_TIMEOUT = 1800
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


def summary_path(edf):
    """The one-page Clinical EEG Summary written with every report."""
    return os.path.splitext(edf)[0] + ".summary.pdf"


def cascade_path(edf):
    p = os.path.splitext(edf)[0] + ".imagecascade.pdf"
    return p if os.path.exists(p) else None


def panel_path(edf):
    """The Brain Panel beside an EDF, or None. Some uploads carry a prefix on the EDF that the
    panel's name lacks ("<site id> <name>.edf" beside "<name>.icale.rep.pdf"), so the name
    without its first word is tried too."""
    d, b = os.path.split(edf)
    stem = os.path.splitext(b)[0]
    for s_ in (stem, stem.split(" ", 1)[1] if " " in stem else stem):
        p = os.path.join(d, s_ + ".icale.rep.pdf")
        if os.path.exists(p):
            return p
    return None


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

    def beat(self, pending=0):
        """Heartbeat for the GUI: when the folder was last looked at."""
        try:
            with open(os.path.join(self.dir, "heartbeat.json"), "w") as fh:
                json.dump({"time": dt.datetime.now().isoformat(timespec="seconds"),
                           "known": len(self.state["seen"]), "pending": pending}, fh)
        except OSError:
            pass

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

    def panel_and_cascade(self, edf, sid):
        """--all: write the Brain Panel and the image cascade where missing. Returns the cascade's
        sidecar when it rendered one (so the report does not need its own ICA pass), else None."""
        need_panel, need_casc = panel_path(edf) is None, cascade_path(edf) is None
        if not (need_panel or need_casc):
            return None
        work = os.path.join(self.store, "work", "wdall_" + sid)
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        stem = os.path.splitext(os.path.basename(edf))[0]
        copy = os.path.join(work, stem + ".edf")              # same name: both outputs print it
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        env.pop("CLEANEEG_SIDECAR_ONLY", None)
        side = None
        try:
            shutil.copy2(edf, copy)
            for need, script, suffix, limit, what in (
                    (need_panel, "module7.py", ".icale.rep.pdf", PANEL_TIMEOUT, "Brain Panel"),
                    (need_casc, "run_cascade.py", ".imagecascade.pdf", CASCADE_TIMEOUT, "image cascade")):
                if not need:
                    continue
                t0 = time.time()
                try:
                    subprocess.run([self.python, script, copy], cwd=ROOT, env=env, timeout=limit,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except subprocess.TimeoutExpired:
                    self.log(sid, f"{what} timed out")
                    continue
                made, dst = os.path.join(work, stem + suffix), os.path.splitext(edf)[0] + suffix
                if os.path.exists(made) and not os.path.exists(dst):
                    shutil.copy2(made, dst)
                    self.log(sid, f"{what} written beside the EDF ({time.time() - t0:.0f} s)")
                elif not os.path.exists(made):
                    self.log(sid, f"{what} FAILED (no file produced)")
            made = os.path.join(work, stem + ".sources.npz")
            if os.path.exists(made):
                side = os.path.join(self.dir, sid + ".sources.npz")
                shutil.move(made, side)
        except OSError as exc:
            self.log(sid, f"panel / cascade step failed: {type(exc).__name__}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return side

    def process(self, edf, force=False, full=False):
        key, sid = os.path.normcase(edf), sid_of(edf)
        label = deidentify_label(os.path.basename(edf))
        out = report_path(edf)
        side = None
        if full:
            if panel_path(edf) is None or cascade_path(edf) is None:
                self.log(sid, f"panel / cascade: {label}", edf)
            side = self.panel_and_cascade(edf, sid)
        if os.path.exists(out) and not force:         # appeared while we waited: leave it
            self.state["seen"][key] = "has report"
            if side and os.path.exists(side):
                os.remove(side)
            self.save()
            return
        t0 = time.time()
        self.log(sid, f"{'rebuilding' if force and os.path.exists(out) else 'new EDF'}: {label}", edf)
        side = side or self.sidecar(edf, sid)
        if side is None:
            self.log(sid, "no source sidecar; writing the report from the EDF alone")
        tmp = os.path.join(self.dir, sid + ".edfreport.pdf")
        tmp_s = os.path.join(self.dir, sid + ".summary.pdf")
        cmd = [self.python, os.path.join(ROOT, "tools", "edf_report.py"), edf, "--out", tmp, "--clinical", tmp_s]
        if side:
            cmd += ["--sidecar", side]
        if panel_path(edf):
            cmd += ["--panel", panel_path(edf)]
        try:
            r = subprocess.run(cmd, cwd=ROOT, timeout=REPORT_TIMEOUT, capture_output=True, text=True,
                               errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            ok = r.returncode == 0 and os.path.exists(tmp)
            err = (r.stderr.strip().splitlines() or [""])[-1].split(":")[0] if not ok else ""
        except subprocess.TimeoutExpired:
            ok, err = False, "timeout"
        if ok and (force or not os.path.exists(out)):  # written elsewhere first, so Dropbox never
            try:                                      # syncs a half-written PDF
                os.replace(tmp, out) if os.path.splitdrive(tmp)[0] == os.path.splitdrive(out)[0] else shutil.copy2(tmp, out)
            except OSError:                           # the old report is open in a viewer
                ok = False
                err = "the existing report is open in another program"
        if ok and os.path.exists(tmp_s) and (force or not os.path.exists(summary_path(edf))):
            try:                                      # the one-page clinical summary rides along
                shutil.copy2(tmp_s, summary_path(edf))
            except OSError:
                self.log(sid, "clinical summary not replaced (open in another program)")
        if os.path.exists(tmp_s):
            os.remove(tmp_s)
        if ok and os.path.exists(out) and (force or self.state["seen"].get(key) != "done"):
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

    def make(self, targets, force=False, full=False):
        """Manual command: reports for these EDFs / every EDF under these folders, now."""
        edfs = []
        for t in targets:
            edfs += sorted(find_edfs(t)) if os.path.isdir(t) else [t] if t.lower().endswith(".edf") and os.path.exists(t) else []
        todo = [e for e in edfs if force or not os.path.exists(report_path(e))
                or (full and (panel_path(e) is None or cascade_path(e) is None))]
        self.log("-" * 12, f"manual: {len(todo)} of {len(edfs)} EDF(s) to do" + (" (replacing existing EDF reports)" if force else "")
                 + (" (with Brain Panel and image cascade where missing)" if full else ""))
        for e in todo:
            self.state["tries"].pop(os.path.normcase(e), None)
            self.process(e, force=force, full=full)
        self.log("-" * 12, "manual: finished")
        return len(todo)

    def one_pass(self, since=None, dry=False):
        todo = self.pending(since)
        if dry:
            print(f"{len(todo)} EDF(s) would be processed")
            for p in todo:
                print("  ", sid_of(p), deidentify_label(os.path.basename(p)))
            return 0
        n = 0
        self.beat(len(todo))
        for p in todo:
            if not os.path.exists(p):
                continue
            if not self.stable(p):
                self.state["seen"][os.path.normcase(p)] = "pending"      # still arriving: next pass
                continue
            self.process(p)
            n += 1
        self.save()
        self.beat(len(self.pending()))
        return n


def _alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out and "py" in out.lower()


def _pid(store):
    try:
        with open(os.path.join(store, "watchdog", "watchdog.pid")) as fh:
            pid = int(fh.read().strip())
        return pid if _alive(pid) else None
    except (OSError, ValueError):
        return None


def acquire_lock(store):
    """Hold <store>/watchdog/watchdog.lock for the life of this process; None if another copy has it."""
    import msvcrt
    d = os.path.join(store, "watchdog")
    os.makedirs(d, exist_ok=True)
    fh = open(os.path.join(d, "watchdog.lock"), "a+")
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return None
    with open(os.path.join(d, "watchdog.pid"), "w") as ph:
        ph.write(str(os.getpid()))
    return fh


def detach(root, store, poll):
    """Start a copy that belongs to no window and no parent, through WMI, so closing the app, the
    terminal or this session does not end it. Its console output goes to <store>/watchdog/console.log."""
    if _pid(store):
        print("already running, pid", _pid(store))
        return
    d = os.path.join(store, "watchdog")
    os.makedirs(d, exist_ok=True)
    exe = sys.executable.replace("pythonw.exe", "python.exe")
    inner = (f'"{exe}" "{os.path.abspath(__file__)}" "{root}" --store "{store}" --poll {poll} '
             f'>> "{os.path.join(d, "console.log")}" 2>&1')
    cmdline = f'cmd.exe /c "{inner}"'
    # ShowWindow = 0: no console window. A visible one invites closing it, which ends the watchdog.
    ps = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow = [uint16]0}; "
          "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{"
          "CommandLine = $env:WD_CMD; CurrentDirectory = $env:WD_CWD; ProcessStartupInformation = $si}; $r.ReturnValue")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                       env=dict(os.environ, WD_CMD=cmdline, WD_CWD=ROOT))
    if r.stdout.strip() != "0":
        sys.exit("could not start: " + (r.stdout + r.stderr).strip()[:300])
    for _ in range(40):
        time.sleep(0.5)
        if _pid(store):
            print("started in the background, pid", _pid(store))
            print("log:", os.path.join(d, "watchdog.log"))
            return
    sys.exit("started, but no running copy was found; see " + os.path.join(d, "console.log"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root", nargs="?", default=DEFAULT_ROOT)
    ap.add_argument("--store", default=DEFAULT_STORE)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--since", help="YYYY-MM-DD: also process EDFs modified on or after this date")
    ap.add_argument("--poll", type=int, default=POLL_S)
    ap.add_argument("--detach", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--make", nargs="+", metavar="PATH", help="make reports now for these EDFs or folders")
    ap.add_argument("--force", action="store_true", help="with --make: replace EDF reports that exist")
    ap.add_argument("--all", action="store_true", help="with --make: also Brain Panel and image cascade where missing")
    a = ap.parse_args()
    if a.status or a.stop:
        pid = _pid(a.store)
        if not pid:
            print("not running")
        elif a.stop:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
            print("stopped pid", pid)
        else:
            print("running, pid", pid)
        return
    if a.detach:
        return detach(a.root, a.store, a.poll)
    if a.make:
        w = Watch(a.root, a.store)
        if w.first_run:
            w.take_stock()
        w.make(a.make, a.force, a.all)
        return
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
    lock = acquire_lock(a.store)
    if lock is None:
        sys.exit("another copy of the watchdog is already running (--status, --stop)")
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
