"""A window onto the EDF report watchdog (tools/edfreport_watchdog.py) and the QA folders.

Activity tab   whether the background watchdog is running, when it last looked at the QA folder,
               and its log (each new EDF and whether its report was written). Start / Stop control
               the detached copy. Closing this window does NOT stop the watchdog.
Folders tab    browse the STS EEG Quality Assurance Reviews folders. For the selected folder: every
               EDF with what exists beside it (Brain Panel, image cascade, EDF report), and manual
               commands -- Process this folder (Brain Panel + image cascade + EDF report, each
               where missing; existing panels and cascades are never replaced), EDF reports only,
               rebuild EDF reports, the same for selected studies, open a report / panel /
               cascade, open the folder in Explorer.

    pyw tools/edfreport_watchdog_gui.py        (or the "EDF Report Watchdog" desktop icon)

Manual commands run tools/edfreport_watchdog.py --make in the background, one job at a time; their
progress shows on the Activity tab and in the Report column. The Activity tab shows names masked,
as the log does. The Folders tab shows the real file names: it is a file browser on this computer.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import edfreport_watchdog as wd          # noqa: E402

STORE = wd.DEFAULT_STORE
QA = wd.DEFAULT_ROOT
DIR = os.path.join(STORE, "watchdog")
LOG = os.path.join(DIR, "watchdog.log")
BEAT = os.path.join(DIR, "heartbeat.json")
REFRESH_MS = 2000
NO_WINDOW = 0x08000000                   # CREATE_NO_WINDOW: no console flash from helper commands
PYTHON = sys.executable.replace("pythonw.exe", "python.exe")
SCRIPT = os.path.join(HERE, "edfreport_watchdog.py")


def _run(args):
    return subprocess.run(args, capture_output=True, text=True, creationflags=NO_WINDOW)


def running_pid():
    try:
        with open(os.path.join(DIR, "watchdog.pid")) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return None
    out = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]).stdout
    return pid if str(pid) in out and "py" in out.lower() else None


def read_log(limit=500):
    """[(time, id, message, path or None)], newest first."""
    try:
        with open(LOG, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-limit:]
    except OSError:
        return []
    rows, paths = [], {}
    for ln in lines:
        head, _, path = ln.rstrip("\n").partition(" | ")
        parts = head.split(" ", 3)
        if len(parts) < 4:
            continue
        if path:
            paths[parts[2]] = path
        rows.append((parts[0] + " " + parts[1], parts[2], parts[3], paths.get(parts[2])))
    return rows[::-1]


def beside(edf, suffix):
    """Path of <edf stem><suffix> if it exists (the panel also under its prefix-less name)."""
    if suffix == ".icale.rep.pdf":
        return wd.panel_path(edf)
    p = os.path.splitext(edf)[0] + suffix
    return p if os.path.exists(p) else None


class App:
    def __init__(self, root):
        self.root = root
        root.title("EDF Report Watchdog")
        root.geometry("1040x620")
        root.minsize(760, 420)
        self.job = None                   # the running manual command (Popen), one at a time
        self.queue = []                   # commands waiting: (description, args)

        top = ttk.Frame(root, padding=(12, 10, 12, 6))
        top.pack(fill="x")
        self.dot = tk.Canvas(top, width=18, height=18, highlightthickness=0)
        self.dot.pack(side="left")
        self.status = ttk.Label(top, text="", font=("Segoe UI", 12, "bold"))
        self.status.pack(side="left", padx=(6, 18))
        self.btn = ttk.Button(top, text="Start", width=10, command=self.toggle)
        self.btn.pack(side="left")
        self.jobmsg = ttk.Label(top, text="", foreground="#8a5a00")
        self.jobmsg.pack(side="left", padx=18)
        ttk.Button(top, text="Open QA folder", command=lambda: os.startfile(QA)).pack(side="right")

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.tab_act = ttk.Frame(self.nb)
        self.tab_fold = ttk.Frame(self.nb)
        self.nb.add(self.tab_act, text="  Activity  ")
        self.nb.add(self.tab_fold, text="  Folders  ")
        self.build_activity(self.tab_act)
        self.build_folders(self.tab_fold)

        self.foot = ttk.Label(root, padding=(12, 2, 12, 8), foreground="#666",
                              text="Closing this window does not stop the watchdog.")
        self.foot.pack(fill="x")
        self.paths, self.shown = {}, None
        self.refresh()

    # ================================================================== activity tab
    def build_activity(self, f):
        info = ttk.Frame(f, padding=(6, 8, 6, 6))
        info.pack(fill="x")
        self.beat = ttk.Label(info, text="", foreground="#444")
        self.beat.pack(side="left")
        ttk.Button(info, text="Open log", command=lambda: os.path.exists(LOG) and os.startfile(LOG)).pack(side="right")
        self.counts = ttk.Label(info, text="", foreground="#444")
        self.counts.pack(side="right", padx=12)
        mid = ttk.Frame(f, padding=(6, 0, 6, 6))
        mid.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(mid, columns=("time", "id", "what"), show="headings", selectmode="browse")
        for c, t, w in (("time", "Time", 150), ("id", "Id", 110), ("what", "Activity (double-click to open the report)", 660)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "what"))
        self.tree.tag_configure("ok", foreground="#1b6e2a")
        self.tree.tag_configure("fail", foreground="#b3261e")
        self.tree.tag_configure("note", foreground="#666")
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self.open_logged_report)

    def open_logged_report(self, _event=None):
        sel = self.tree.selection()
        path = self.paths.get(sel[0]) if sel else None
        rep = wd.report_path(path) if path else None
        if rep and os.path.exists(rep):
            os.startfile(rep)
        else:
            self.say("No report file for that line (not written yet, or the EDF has moved).")

    # ================================================================== folders tab
    def build_folders(self, f):
        pane = ttk.Panedwindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True, padx=6, pady=6)
        left = ttk.Frame(pane)
        right = ttk.Frame(pane)
        pane.add(left, weight=1)
        pane.add(right, weight=3)

        ttk.Label(left, text="Folders (newest name first)", foreground="#444").pack(anchor="w", pady=(0, 3))
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.dirs = ttk.Treeview(lf, show="tree", selectmode="browse")
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.dirs.yview)
        self.dirs.configure(yscrollcommand=sb.set)
        self.dirs.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.dirpath = {}
        self.add_dirs("", QA)
        self.dirs.bind("<<TreeviewOpen>>", self.expand_dir)
        self.dirs.bind("<<TreeviewSelect>>", lambda e: self.show_folder())

        self.folder_lbl = ttk.Label(right, text="Select a folder", font=("Segoe UI", 10, "bold"))
        self.folder_lbl.pack(anchor="w")
        self.folder_sum = ttk.Label(right, text="", foreground="#444")
        self.folder_sum.pack(anchor="w", pady=(0, 4))
        rf = ttk.Frame(right)
        rf.pack(fill="both", expand=True)
        cols = ("file", "panel", "cascade", "report")
        self.files = ttk.Treeview(rf, columns=cols, show="headings", selectmode="extended")
        for c, t, w, a in (("file", "EDF", 420, "w"), ("panel", "Panel", 60, "center"), ("cascade", "Cascade", 70, "center"),
                           ("report", "EDF report", 150, "w")):
            self.files.heading(c, text=t)
            self.files.column(c, width=w, anchor=a, stretch=(c == "file"))
        self.files.tag_configure("missing", foreground="#8a5a00")
        sb2 = ttk.Scrollbar(rf, orient="vertical", command=self.files.yview)
        self.files.configure(yscrollcommand=sb2.set)
        self.files.pack(side="left", fill="both", expand=True)
        sb2.pack(side="right", fill="y")
        self.files.bind("<Double-1>", lambda e: self.open_beside(".edfreport.pdf"))
        self.edf_of = {}

        b1 = ttk.Frame(right, padding=(0, 6, 0, 0))
        b1.pack(fill="x")
        ttk.Label(b1, text="This folder:", width=12).pack(side="left")
        ttk.Button(b1, text="Process this folder", command=lambda: self.make_folder(False, True)).pack(side="left", padx=2)
        ttk.Button(b1, text="EDF reports only", command=lambda: self.make_folder(False, False)).pack(side="left", padx=2)
        ttk.Button(b1, text="Rebuild EDF reports", command=lambda: self.make_folder(True, False)).pack(side="left", padx=2)
        self.sub = tk.BooleanVar(value=False)
        ttk.Checkbutton(b1, text="include subfolders", variable=self.sub, command=self.show_folder).pack(side="left", padx=8)
        ttk.Button(b1, text="Open in Explorer", command=self.open_folder).pack(side="right", padx=2)
        ttk.Button(b1, text="Refresh", command=self.show_folder).pack(side="right", padx=2)
        b2 = ttk.Frame(right, padding=(0, 4, 0, 0))
        b2.pack(fill="x")
        ttk.Label(b2, text="Selected:", width=12).pack(side="left")
        ttk.Button(b2, text="Process (all three)", command=lambda: self.make_selected(True)).pack(side="left", padx=2)
        ttk.Button(b2, text="Make / rebuild EDF report", command=lambda: self.make_selected(False)).pack(side="left", padx=2)
        ttk.Button(b2, text="Open summary", command=lambda: self.open_beside(".summary.pdf")).pack(side="left", padx=2)
        ttk.Button(b2, text="Open report", command=lambda: self.open_beside(".edfreport.pdf")).pack(side="left", padx=2)
        ttk.Button(b2, text="Open panel", command=lambda: self.open_beside(".icale.rep.pdf")).pack(side="left", padx=2)
        ttk.Button(b2, text="Open cascade", command=lambda: self.open_beside(".imagecascade.pdf")).pack(side="left", padx=2)

    def add_dirs(self, parent, path):
        try:
            subs = sorted((d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d))), reverse=True)
        except OSError:
            subs = []
        for d in subs:
            full = os.path.join(path, d)
            iid = self.dirs.insert(parent, "end", text=d)
            self.dirpath[iid] = full
            try:
                if any(os.path.isdir(os.path.join(full, x)) for x in os.listdir(full)):
                    self.dirs.insert(iid, "end", text="...")          # placeholder until opened
            except OSError:
                pass

    def expand_dir(self, _event=None):
        iid = self.dirs.focus()
        kids = self.dirs.get_children(iid)
        if len(kids) == 1 and self.dirs.item(kids[0], "text") == "..." and kids[0] not in self.dirpath:
            self.dirs.delete(kids[0])
            self.add_dirs(iid, self.dirpath[iid])

    def folder(self):
        sel = self.dirs.selection()
        return self.dirpath.get(sel[0]) if sel else None

    def folder_edfs(self):
        d = self.folder()
        if not d:
            return []
        if self.sub.get():
            return sorted(wd.find_edfs(d))
        try:
            return sorted(os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(".edf"))
        except OSError:
            return []

    def show_folder(self):
        d = self.folder()
        keep = {self.edf_of.get(i) for i in self.files.selection()}
        self.files.delete(*self.files.get_children())
        self.edf_of = {}
        if not d:
            return
        edfs = self.folder_edfs()
        n_rep = 0
        for e in edfs:
            rep = beside(e, ".edfreport.pdf")
            n_rep += bool(rep)
            when = dt.datetime.fromtimestamp(os.path.getmtime(rep)).strftime("%Y-%m-%d %H:%M") if rep else "none"
            name = os.path.relpath(e, d) if self.sub.get() else os.path.basename(e)
            iid = self.files.insert("", "end", values=(name, "yes" if beside(e, ".icale.rep.pdf") else "-",
                                                      "yes" if beside(e, ".imagecascade.pdf") else "-", when),
                                    tags=(() if rep else ("missing",)))
            self.edf_of[iid] = e
            if e in keep:
                self.files.selection_add(iid)
        self.folder_lbl.configure(text=os.path.relpath(d, QA))
        self.folder_sum.configure(text=f"{len(edfs)} EDF(s), {n_rep} with a report, {len(edfs) - n_rep} without")

    def selected_edfs(self):
        return [self.edf_of[i] for i in self.files.selection() if i in self.edf_of]

    def open_beside(self, suffix):
        sel = self.selected_edfs()
        if not sel:
            return self.say("Select a study first.")
        p = beside(sel[0], suffix)
        if p:
            os.startfile(p)
        else:
            self.say("That file does not exist for the selected study.")

    def open_folder(self):
        if self.folder():
            os.startfile(self.folder())

    # ------------------------------------------------------------------ manual commands
    def make_folder(self, force, full):
        """Process this folder = panel + cascade + EDF report, each where missing. The other two
        buttons touch the EDF report only."""
        d = self.folder()
        if not d:
            return self.say("Select a folder first.")
        edfs = self.folder_edfs()
        no_rep = [e for e in edfs if not beside(e, ".edfreport.pdf")]
        no_pan = [e for e in edfs if not beside(e, ".icale.rep.pdf")]
        no_cas = [e for e in edfs if not beside(e, ".imagecascade.pdf")]
        if full:
            todo = [e for e in edfs if e in no_rep or e in no_pan or e in no_cas]
            what = (f"write what is missing for {len(todo)} of {len(edfs)} studies:\n\n"
                    f"    Brain Panel:      {len(no_pan)}\n    image cascade:  {len(no_cas)}\n    EDF report:       {len(no_rep)}\n\n"
                    "Existing files are kept as they are.")
            if no_cas:
                what += (f"\n\nThe {len(no_cas)} image cascade(s) draw on the screen and take a few minutes each: "
                         "leave the computer alone until they finish.")
        elif force:
            todo = edfs
            what = f"rebuild {len(todo)} EDF report(s), replacing the existing ones. Panels and cascades are not touched."
        else:
            todo = no_rep
            what = f"make {len(todo)} missing EDF report(s), about half a minute each."
        if not todo:
            return self.say("Nothing to do: nothing is missing in this folder.")
        if not messagebox.askokcancel("EDF Report Watchdog", f"{os.path.relpath(d, QA)}\n\nThis will {what}\n\nContinue?"):
            return
        self.enqueue(f"{os.path.basename(d)}: {len(todo)} study(ies)", todo, force, full)

    def make_selected(self, full=False):
        sel = self.selected_edfs()
        if not sel:
            return self.say("Select one or more studies first (Ctrl or Shift for several).")
        if full:
            n_cas = sum(1 for e in sel if not beside(e, ".imagecascade.pdf"))
            msg = (f"Write what is missing (Brain Panel, image cascade, EDF report) for the {len(sel)} selected. "
                   "Existing files are kept." + (f"\n\n{n_cas} image cascade(s) will draw on the screen for a few minutes each."
                                                 if n_cas else ""))
            if not messagebox.askokcancel("EDF Report Watchdog", msg + "\n\nContinue?"):
                return
            return self.enqueue(f"{len(sel)} selected study(ies)", sel, False, True)
        have = [e for e in sel if beside(e, ".edfreport.pdf")]
        if have and not messagebox.askokcancel("EDF Report Watchdog", f"{len(have)} of the {len(sel)} selected already have an "
                                               "EDF report, which will be replaced. Continue?"):
            return
        self.enqueue(f"{len(sel)} selected EDF report(s)", sel, True, False)

    def enqueue(self, desc, edfs, force, full=False):
        self.queue.append((desc, [PYTHON, SCRIPT, "--make"] + edfs + (["--force"] if force else []) + (["--all"] if full else [])))
        self.say(f"Queued: {desc}. Progress shows on the Activity tab.")
        self.pump()

    def pump(self):
        if self.job is not None and self.job[1].poll() is None:
            return
        if self.job is not None:
            self.job = None
            self.show_folder()
        if self.queue:
            desc, args = self.queue.pop(0)
            self.job = (desc, subprocess.Popen(args, cwd=os.path.dirname(HERE), creationflags=NO_WINDOW,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    # ================================================================== shared
    def say(self, text):
        self.foot.configure(text=text[:160])

    def toggle(self):
        self.btn.configure(state="disabled")
        r = _run([PYTHON, SCRIPT, "--stop" if running_pid() else "--detach"])
        self.say((r.stdout.strip().splitlines() or r.stderr.strip().splitlines() or [""])[0])
        self.root.after(800, lambda: self.btn.configure(state="normal"))

    def refresh(self):
        pid = running_pid()
        self.dot.delete("all")
        self.dot.create_oval(3, 3, 15, 15, fill="#2e9e44" if pid else "#b3261e", outline="")
        self.status.configure(text=f"Watchdog running (pid {pid})" if pid else "Watchdog not running")
        self.btn.configure(text="Stop" if pid else "Start")
        was = self.job is not None
        self.pump()
        if self.job is not None:
            self.jobmsg.configure(text=f"Working on {self.job[0]}" + (f"  (+{len(self.queue)} queued)" if self.queue else ""))
            if self.nb.index("current") == 1:
                self.show_folder()                        # the Report column fills in as they finish
        else:
            self.jobmsg.configure(text="")
            if was:
                self.say("Manual command finished.")
        try:
            with open(BEAT) as fh:
                b = json.load(fh)
            ago = (dt.datetime.now() - dt.datetime.fromisoformat(b["time"])).total_seconds()
            when = f"{ago:.0f} s ago" if ago < 120 else f"{ago / 60:.0f} min ago" if ago < 7200 else b["time"][:16].replace("T", " ")
            self.beat.configure(text=f"Last look at the folder: {when}   ·   EDFs known: {b.get('known', '?')}"
                                     f"   ·   waiting: {b.get('pending', 0)}")
        except (OSError, ValueError, KeyError):
            self.beat.configure(text="Last look at the folder: not yet recorded")
        rows = read_log()
        today = dt.date.today().isoformat()
        done = [r for r in rows if "report written" in r[2]]
        fail = [r for r in rows if "FAILED" in r[2]]
        self.counts.configure(text=f"Reports written today: {sum(r[0].startswith(today) for r in done)}"
                                   f"   ·   failed: {len(fail)}")
        key = (len(rows), rows[0] if rows else None)
        if key != self.shown:
            self.shown = key
            self.tree.delete(*self.tree.get_children())
            self.paths = {}
            for when, sid, msg, path in rows:
                tag = "ok" if "report written" in msg else "fail" if "FAILED" in msg or "failed" in msg else \
                      "note" if sid.startswith("-") else ""
                iid = self.tree.insert("", "end", values=(when, "" if sid.startswith("-") else sid, msg), tags=(tag,))
                if path:
                    self.paths[iid] = path
        self.root.after(REFRESH_MS, self.refresh)


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
