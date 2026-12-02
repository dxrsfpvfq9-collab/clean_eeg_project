# CLAUDE.md — Project guide for Claude Code

This is `clean_eeg_project 2025`, an EEG analysis pipeline that generates
the **BrainML (Machine Learning) Brain Panel Report** PDF. Owned by
Stress Therapy Solutions / BrainMaster Technologies.

## What it does

Reads a 19/20-channel EDF file, runs Butterworth band-power filtering and
ICA decomposition (montage 6, "ICALE"), computes 48 EEG quality metrics,
compares each against a reference database (`EC_191.out_file.icale.xlsx`,
192-file population), and generates a 3-page PDF report:

- **Page 1** — metrics table with color-coded bars and z-scores
- **Page 2** — plain-English findings summary
- **Page 3** — clinical paragraph + raw EEG waveforms + FFT power spectrum
  with per-channel peak-frequency legend and alpha-peak rails

## Entry points

| Command | Mode |
|---|---|
| `py module61.py` (via `run.bat`) | Directory + GUI mode. Production uses this. |
| `py module7.py "<path-to-edf>"` | Single-file unattended mode. Hardcoded `selstring[6]=1`, `selstring[8]=1`. Used by `tomwatchdog.py`. |
| `py tomwatchdog_serialized.py [<watch dir>]` | Serialized watcher used on the servers: one study at a time, waits for each upload to finish writing, 25-min kill, and runs the panel then the cascade as **two passes**. Defaults to production's watch dir; the dev server needs its own passed in. |
| `py tomwatchdog.py` | Original file-watcher daemon. Monitors `c:/inetpub/wwwroot/EEGScreening/Source/Practitioners` (hardcoded), spawns `module7.py` for each new EDF. |
| `py test_imagecascade.py "<path-to-edf>"` | One-off helper that mirrors module7 but also enables the IMG cascade output (`selstring[12]=1`). See "IMG cascade output mode" below. |
| `py test_plts.py "<path-to-edf>"` | One-off helper that mirrors module7 but also enables the PLTS multi-page artifact-traces output (`selstring[7]=1`). See "PLTS output mode" below. |
| `py test_discriminant.py "<path-to-edf>"` | One-off helper that mirrors module7 but also enables the discriminant variant of the report (`selstring[13]=1`). See "Discriminant report mode" below. |
| `py run_cascade.py "<path-to-edf>"` | **Cascade only** (`selstring[12]=1`, `[8]=0`) — no report. Second pass of the server flow; the watchdog runs it after `module7.py`. |
| `py batch_imagecascade.py "<folder>"` | Renders IMG cascades over a folder, newest-first and resumable (`--redo`, `--list`). Needs a live desktop. |
| `py tools/epoch_reject_report.py "<edf-or-folder>"` | **Report only.** Prints which 10 s epochs an "any bad channel rejects the epoch" rule would drop. Changes nothing. See "Epoch screening" below. |
| `py tools/compare_studies.py prepost\|eceo "<A>" "<B>"` | **Prototype.** Two studies of one client → `<B>.prepost.pdf` or `<B>.eceo.pdf`. Reads the rendered panels/cascades (+ EDFs). See "Study comparison" below. |
| `py tools/source_summary.py "<edf>"` | **Prototype.** One-page source summary of a cascade → `<edf>.sources.pdf`. Needs the `.sources.npz` sidecar. See "Source summary" below. |
| `py tools/edf_report.py "<edf>" [--age N] [--cond EC\|EO]` | **Prototype.** EDF Analysis Report: age-adjusted headline tiles, head maps, findings (+ source pages if a `.sources.npz` exists) → `<edf>.edfreport.pdf`. See "EDF Analysis Report" below. |
| `py tools/edfreport_watchdog.py [--detach\|--status\|--stop] [--make PATH --all --force] [--since DATE]` | Watches the Dropbox QA folder and writes `<edf>.edfreport.pdf` beside every NEW EDF. See "Report watchdog" below. |
| `py tools/directed_coherence.py <sidecar.npz> [--roi]` / `--build` | Directed coherence (iCoh, gPDC) between brain sources or fixed regions; `--build` fills the `dcoh_*` tables. See "Directed coherence" below. |
| `py tools/freeze_models.py` | Writes the report's frozen reference, `models/edf_report_models.json`, from the source database. See "Frozen models" below. |
| `py tools/coupling_norms.py` | Rebuilds the age norms for source coupling (tables + `COUPLING_NORMS.md`), about 1 min. See "Coupling norms" below. |
| `py tools/source_batch.py [--pdf]` | Builds the **source database** over the QA corpus, newest first, resumable. Sidecar-only ICA pass per study (~25 s, no windows), store `C:\BrainPanel\source_db`. See "Source database" below and `docs/BRAINVIEW_ROADMAP.md`. |

Output PDF lands next to the source EDF as `<name>.icale.rep.pdf`.

## Running tests

```
py -m pytest -v
```

15 tests in `tests/unit/` — smoke tests, tfcfilter sanity checks and the
de-identification rules. ~1s runtime.

## Sample EDFs

`C:\BrainPanel\edf file samples\` holds 7 EDFs used for verification:
- `raw_130399.edf` through `raw_693371.edf` — small/medium recordings
- `STLE qEEG 03.001.01 AGE 10 EC.edf` — eyes-closed reference
- `STLE qEEG 04.001.01 AGE 10 EO.edf` — eyes-open
- Plus matching `.icale.rep.pdf` outputs from the production server
  (filename ends in `.rep1.pdf`) for visual reference

The Dropbox folder `c:/Users/tcollura/Dropbox/STS EEG Quality Assurance
Reviews/` holds additional reference PDFs from production (e.g.
the `.icale.rep.pdf` of QA study C (02.000.02, age 74, EC)).

## IMG cascade output mode

A secondary output, separate from the standard `.icale.rep.pdf` 3-page
report. Produces a multi-page PDF dedicated to ICA-component inspection:
overview heatmap + summary table + one component-pair per ICA component
(component-viewer page followed by source-localization brain-view page).

**How to enable:**

- GUI: tick the **IMG** checkbox in the `module61.py` selection dialog
  (corresponds to `selstring[12] = 1`).
- Headless: `py test_imagecascade.py "<path-to-edf>"` — mirrors the
  `module7.py` setup but adds `selstring[12] = 1`.

**Output:** `<edfname>.imagecascade.pdf` next to the source EDF. The
overview PNG `<edfname>.ica.png` is also left behind as a side artifact.

**Pre-ICA line filter (cascade default):** for the IMG cascade output
only (`selstring[12] == 1`), `edftotextbynameplotproc.py` applies an
anti-line filter to the ICA input (`myvisualsigs`) before FastICA:
`lp50 notch60` (zero-phase 4-pole 50 Hz low-pass + 60 Hz IIR notch).
Strong 60 Hz interference otherwise leaks through the 1.5–45 Hz visual
bandpass (only ~-10 dB at 60 Hz on a single-pass 4-pole) and FastICA
spends real components on it — verified up to ~34% of variance in 3–8
spurious "60 Hz brain sources" (mislabeled *Accept* with fake
localizations) on line-contaminated recordings; 0% and unchanged on
clean ones. The **standard report / metrics path (production module7,
no cascade) stays UNFILTERED**, so the EC_191 reference DB and all
z-scores are unaffected. Override with the `CLEANEEG_PREICA` env var
(tokens: `lp40`/`lp45`/`lp50`/`notch60`, space-separated; `off` disables
even for cascades). `CLEANEEG_ICADEBUG=1` prints per-component peak
frequency + 60 Hz power fraction after ICA (`CLEANEEG_ICADEBUG_EXIT=1`
also stops right after ICA — a fast, headless A/B of filter options with
no render).

**Server before/after check (2026-10-16, QA study F, EC, age 37).** The
2026-10-12 (unfiltered) and 2026-10-15 (filtered) server cascades of one
study were compared. Before, the largest component (25.6%, CZ) was the
central alpha source with mains folded in: FFT peak `60.0 (line)`. After,
the same source (same topography, cingulate BA 23) is 19.7% at 9.3 Hz —
the ~6% difference was the line. All 20 components match one-to-one with
identical FFT peaks and the same five Machine rejects (T3, T4, FP1, F7,
F8). Things that DO change and are not errors:

- **45–55 Hz roll-off** on every cascade FFT and waterfall (the lp50).
  Harmless on alpha; a muscle component will look less high-frequency
  than it is — the one real trade-off.
- **Neighbour-region localization shifts** on 5 small components (e.g.
  T3-max reject moved postcentral BA 40 → superior temporal BA 21, now
  matching its scalp max). Expected when the unmixing changes slightly.
- **Sign flips.** ICA polarity is arbitrary, so a component's mixing bars
  and head map can invert between runs, and the overview heatmap's colour
  balance shifts — `imshow` there has no `vmin`/`vmax`, so white is not
  zero. Display only; do not read old-vs-new colour as a change.

**Verification hazard:** because the filter is gated on `selstring[12]`, a
dev cascade run and a dev panel-only run of the same EDF disagree on ~40
of 48 metrics. When comparing dev output against production, always
compare panel-mode against panel-mode.

**On the servers: cascade pass only (live on both servers since 2026-10-13).**
The two-pass flow makes this safe. `module7.py` (panel) ships with
`selstring[12]=0` and stays unfiltered; only `run_cascade.py` sets it, so
only the cascade's ICA is filtered. The cost is that the cascade no longer
shows the exact decomposition the panel's artifact rejection used.
`CLEANEEG_PREICA=off` on the server restores the match. Never enable the
cascade inside the panel pass: that filters the panel and moves ~39 of 48
z-scores.

**Two-pass server flow (panel first).** `module7.py` now ships to the servers
with `selstring[12] = 0`, so it writes ONLY the brain panel — seconds, not
minutes. `tomwatchdog_serialized.py` then runs `run_cascade.py` as a separate
process to add the cascade. Two reasons:

- The practitioner gets the panel immediately instead of after the whole
  cascade render (measured: panel 6 s, cascade 66 s on a short sample; a
  full-length study is minutes for the cascade).
- Isolation. The try/except around the cascade block only catches PYTHON
  exceptions; a native abort (VTK/OpenGL) kills the process outright. In one
  pass that destroyed the panel. In two, the panel is already on disk.

Cost is one extra ICA + metrics pass. FastICA is seeded, so the cascade pass
reproduces the decomposition the panel was built from — verified: all 48 metrics
identical between a one-pass and a two-pass run of the same EDF. Set
`CASCADE_PASS = False` in the watchdog for panel-only processing.

**Brain pages no longer need OpenGL (default renderer).** `dummy_brain` now
calls `process/brain_render.py`: the fsaverage pial surface is rasterised by a
numpy z-buffer (geometry built once per process, ~6 s; ~1 s per component
after) and drawn with matplotlib Agg — six cortical views (L/R lateral, L/R
medial, dorsal, ventral), three orthogonal slices through the peak voxel with
pial/white outlines and the dipole arrow, and an info column. The display
threshold is adaptive (87th percentile of voxel CSD, floor 50% of peak),
because on real components half the grid is often >= 50% of peak. Surfaces
are read directly (mne.read_surface needs nibabel, not installed). Display
only — same voxel CSD, same returned region string, no metric change.
`CLEANEEG_BRAIN_RENDER=vtk` restores the old PyVista page, to which the
paragraphs below still apply.

**The VTK brain page needs OpenGL — `CLEANEEG_NO_BRAIN=1` omits them.** Each
component's source-localization page renders via PyVista/VTK, which needs an
OpenGL 3.2+ context. The AWS servers have no GPU and an RDP session exposes
only the GDI driver (GL 1.1), so VTK fails
(`failed to get valid pixel format`, `GLEW could not be initialized`) and
**aborts the process** — a native crash Python cannot trap, which takes the
brain panel down with it. This had never surfaced before because the brain page
runs only in cascade mode, disabled on the servers since Dec 2024.

Set `CLEANEEG_NO_BRAIN=1` (env var, read in `Montage_6.py` at the top of the
cascade block) to skip `dummy_brain` entirely: the cascade becomes overview +
summary table + ONE page per component instead of two, and the table's
Lobe/Region/Area columns read `n/a`. Verified on `raw_130399`: 40 pages -> 21,
identical panel PDF, `dummy_brain` never entered. Default is unset, so machines
with real OpenGL keep full cascades — do not set it on a workstation.

The placeholder is the string `"n/a"`, not `""`, because the table parsing does
`item.split()[0]` and `item.split()[-1]`, which raise on an empty string.

The alternative (software OpenGL via Mesa llvmpipe, keeping the brain pages) is
written up in `deploy/server-2026-09/MESA_OPENGL.md`; it was not pursued once
the no-brain cascade proved sufficient.

**A cascade failure no longer costs the panel** — but only for PYTHON
exceptions. The `selstring[12]` block is wrapped in try/except: it prints the
traceback plus `*** IMAGE CASCADE FAILED ***`, destroys any orphaned Tk window,
and continues to the report. A native crash (VTK above) still kills everything,
which is why the brain pages must be skipped rather than allowed to fail.

**Page layout** (sorted by component % descending — largest contributor
first, and **renumbered** so the largest is component 1; see "Component
renumbering" below):

1. Overview — ICA mixing-matrix heatmap (left) + stacked component traces
   (right). Red X markers flag machine-detected artifact components.
2. Summary table — Comp #, %, Max Site, RSI, Machine, User, Lobe, Region,
   Brodmann Area, FFT Peak. One row per component, Comp # running 1..n
   against strictly descending %.
3..end — for each component, a component-viewer page (waveforms, FFT,
   ribbon, Periodicity, etc.) followed by a brain source-localization page.

**Component renumbering (magnitude order).** Components are numbered by
size everywhere — mixing matrix, stacked traces, cascade page titles,
summary table, the "Machine Selected" readout, and the interactive
selector's button grid. Largest is 1.

Display only. The arrays keep FastICA's ordering, so the reconstruction
(`ica_components[:, compint] = 0`) and every metric are untouched —
verified by a panel-only before/after on `QA study B (EC)`, identical
on all 48 rows. `icabutton[]` stays keyed by the ORIGINAL index because
`icabutton[orig-1]` is looked up in five places (`Montage_6` ~200/227 and
`icabutton_callback`, `Component_selector` ~258/284); only the label and
the pack order change.

**This reverses the earlier convention** of keeping FastICA's numbers in
the labels. A report issued before this change numbers the same study's
components differently, so old and new cascades for one recording cannot
be cross-referenced by component number. Reports in the Dropbox QA folder
predate it unless re-rendered.

The summary table used to recompute its own sort order from `percs` while
the heatmap sorted from the mixing matrix. Both now use one `order`
computed once near the top of `montage_6` — with visible numbering, any
drift between the two would be a contradiction rather than an invisible
quirk.

**Periodicity panel (replaces Cepstrum).** Each component-viewer page
carries a panel titled *Periodicity* where the Cepstrum used to be. The
template-correlation strip already detects "signature events" — rising
edges of the thresholded correlation with a 35-sample refractory, drawn
as the red dots. Their times across the whole recording form a point
process, and its spectrum says whether the signature **recurs**
rhythmically or at random.

This is the rhythm of the RECURRENCE, not the component's own carrier: a
10 Hz component can throw its signature every ~820 ms. The panel prints a
verdict (RHYTHMIC/random), the mean recurrence interval ±1 SD, and the
event count. `SD/mean ≈ 1` is exponential intervals, i.e. random timing —
a free cross-check on the verdict.

Three things the implementation must keep (each was a measured failure):

- **Subtract the rate only where detection was possible.** Each epoch's
  correlation is `2560-len(template)+1` = 2391 samples inside a 2560
  slot; subtracting a global mean assigns that dead zone a constant
  negative value — a square wave that puts a 0.1 Hz comb through the
  display band. Cost 7 false "rhythmic" calls in 40 random trains.
- **The null is refractory-matched, not Poisson.** The 35-sample
  refractory by itself suppresses low frequencies and humps the spectrum
  near 1/refractory, so a Poisson reference reads that bias as rhythm.
  200 surrogates carry the same event count and the same refractory,
  seeded (`PP_SEED = 0`) so the verdict reproduces run to run.
- **The threshold is study-wise, not per component.** 1% per component
  across 19 components fires on ~19% of studies. The `alpha/n` quantile
  is beyond what 200 draws resolve, so the surrogate maxima get a Gumbel
  fit (the max over many bins is asymptotically Gumbel); checked against
  2000 true surrogates at n=600, the fit from 200 gives 2.28 vs an
  empirical 2.19.

`pp_spectrum`/`pp_surrogate` are module level on purpose — as closures
they captured the caller's locals and formed reference cycles, and the
cascade creates and destroys a `tk.Tk()` root per component. The train is
decimated by `PP_BIN = 4` before the FFT, which costs nothing in 0–8 Hz
(the record length is unchanged) and cut 200 surrogates from 1.03 s to
0.29 s. Lives in both `files/dummy_gui.py` (cascade) and
`files/Component_selector.py` (interactive review) — keep them in sync.

The old cepstrum block was display-only: its downstream wavelet consumers
in `Component_selector.py` sit inside a `'''` string and never ran, and
the table's RSI column comes from `find_suspect_ica_components`.

**Production:** cascades run on BOTH servers since the 2026-09 update
(dev 2026-10-02, production 2026-10-08) — two-pass, offscreen, brain pages
on. See `deploy/server-2026-09/DEPLOYED.md`. Before that, production was on
the December-2024 broken state (`fig.savefig(icaeditfilename, ...)`
commented out in `files/Montage_6.py`, so IMG mode raised
`FileNotFoundError: ... .ica.png`); `backup-2026-09` on the server holds it.

**Line-noise marking (display only).** The summary table's FFT Peak reads
e.g. `60.0 (line)` for any component peaking at 59–61 Hz, with a footnote
that it is mains interference and its Lobe/Region/Area mean nothing. Once
the cascade-pass pre-ICA filter is live this should rarely fire, but it
stays as the fallback (and for `CLEANEEG_PREICA=off` runs). Auto
page-break is suspended for the footnote: 20 rows already end near FPDF's
190 mm break.

**Known limitation — windows flash on screen:** during cascade rendering
a fullscreen Tk window flashes briefly for each component (~19 flashes
per EDF on a 19-channel recording). This is because `save_gui_screenshot`
(`files/create_report_pdf.py`) uses `ImageGrab.grab(bbox=...)` which only
captures visible screen pixels. Attempted headless capture via Win32
`PrintWindow` + off-screen positioning was reverted: PrintWindow captures
Tk-native widgets correctly but misses the bitmap blits matplotlib makes
into its own `tk.PhotoImage`, leaving the per-component pages mostly
blank. A composite approach (PrintWindow for Tk widgets + per-figure
Agg-render-and-paste) is feasible but was not pursued.

## Cascade epoch selection and valid dipole sources (dev only, 2026-11-27)

**Why.** Across the 1,692 stored cascades (`research/validation_2026/component_scan.py`,
`component_waste.py`) a median 7 of 20 components and 48% of the signal go to artifact: machine
rejects 5.8 components / 39%, plus 2.2 accepted components / 12% whose power comes from a tenth of
the recording (movement, pops). In 35% of studies over half the signal sits in such transient
components (EO 44%, EC 30%). The machine reject rule (`find_suspect_ica_components`) reads only the
scalp map, so it never rejects these.

**Epoch selection** (`process/epoch_select.py`, cascade pass only, `selstring[12]==1`). The ICA input
(electrode space, already band-passed and line-filtered) is cut into 2 s pieces; a piece is left out
of the FIT when any scalp site swings > 200 uV from the piece median or its RMS is > 4x that site's
median piece. `ica.fit(kept)` then `ica.transform(all)`: nothing is deleted. Never more than half is
left out (cleanest half kept). When nothing is left out the old `fit_transform` runs, so clean
recordings are unchanged to the bit. `CLEANEEG_EPOCHSEL=off` disables. The panel pass never takes
the branch: raw_130399 before/after, all 48 values and z identical.

- Rule chosen on 33 studies across the artifact range (seven rules): signal in transient components
  45% -> 8%, in near-dipolar components 66% -> 88%, for 5.9% of the recording left out (median 1.3%).
  Judging Fp1/Fp2 too matters (8% vs 18% transient); padding and a 300 uV cut are worse.
- **Pages use a second mask** that does not judge Fp1/Fp2, and drop whole 10 s epochs
  (`excise_epochs`): a left-out stretch held 150-6000x the variance of the rest on one study, so one
  such epoch owned every FFT average (every peak read 2-3 Hz). With Fp judged, eyes-open studies lost
  up to 80% of their 10 s epochs to blinks; with the second mask at most 42%, mean 10%.
- This is NOT `process/epoch_reject.py` (raw uV, report only). That one counts steady 60 Hz; this
  one judges what ICA sees, where mains is already filtered.

**Valid dipole sources** (`process/dipolarity.py`, head model `models/dipole_leadfield_1020.npz`
from `tools/build_dipole_leadfield.py`: four-shell sphere, 10 mm grid, numpy only at run time).
Each map is classed **Dipole** (one dipole leaves < 15% unexplained and < 70% of the map is at one
site), **One site** (an electrode), or **No fit**. The cascade table has a Source column for every
component; component and brain pages are drawn only for the Dipole class
(`CLEANEEG_CASCADE_ALL=1` restores all pages). Machine/User decisions are unchanged. Caveats:
both cuts are judgement (656 components, 33 studies), not fitted; with 19 sites a single-electrode
map fits a shallow dipole at 2% misfit, which is why the one-site test exists; eye movement is a
true dipole, so "Dipole" does not mean brain; a two-sided source can read No fit.

**Sidecar** gains `mixing`, `sites`, `fit_keep`, `rv_one`, `rv_pair`, `one_site`, `source_kind`.
`source_summary.load` then counts only Dipole-class accepted components and measures coupling on
the fitted stretches. Not on the servers.

**Rebuilt 2026-11-27/28.** The source database (1,691 ok studies; 19 errors and 14 unusable as before;
17 stale rows whose EDF had moved are marked `moved`), `reference_ranges`, `source_norms`,
`coupling_norms`, the wave-shape cut-offs and the frozen models (`2026-11-28.ee9552d6`, NOT committed
yet) now all come from the new decompositions. Before: `sources.db.before-epoch-selection`,
`source_db_npz_before-epoch-selection`, `edf_report_models.old-decomposition.json` in the store.
Old vs new models on the same 16 recent studies: tile z within 0.18 (they are EDF-only), source
verdict percentile within about 20, coupling percentile median 16 / max 49 apart (3 of 16 changed
the coupling row), clinical summary findings identical. Source typicality against the doctor moved
up in EC (clinical abnormality 0.48 -> 0.61-0.63, PDR slowing 0.67 -> 0.76, drowsiness ~0.5 -> 0.65;
EO still ~0.5); the numbers under "Source typicality" and "Coupling norms" below predate this.

**Example, client 1428 EC (2026.11.17 folder).** Old cascade: four rejects 74%, every FFT peak
2-3 Hz, all 20 components with 98-100% of their power in a tenth of the recording. New: 13% of
pieces left out, 26 pages instead of 42, 12 Dipole sources, and two central sources (C4 10.7 Hz,
C3 11.2 Hz) that were not there before.

**Mu rhythm** (`research/validation_2026/mu_search.py`, on the stored old cascades). Accepted,
max at C3/C4, 8-13 Hz peak >= 4x the 1/f slope, plus two of three arch-shape tests (beta harmonic at
2f, f-2f bicoherence, peak/trough sharpness asymmetry) above the occipital-alpha 90th percentile:
320 components in 253 of 1,692 studies, 136 clients; EC 126, EO 122 studies; 31 clients have one in
both EC and EO. Central alpha passes 20% of the time against 7% for occipital. The best is one
9-year-old, C4 9.5 Hz with a 19 Hz harmonic, postcentral BA 2, in both the EC and EO recordings.
Not verified against the doctor's wording, and reactivity to movement cannot be tested here.

**FUTURE WORK -- the ICA seed.** The pipeline uses `random_state=0`. First look
(`research/validation_2026/ica_seed_check.py`, 33 studies, seeds 1-4 against 0, epoch selection on,
same component = scalp-map |r| >= 0.95): 83% of components reproduce, carrying 86% of the signal on
average (median 93%), but 10 of 33 studies are under 80% and one is 23%; one study hit the
1000-iteration limit without converging. So for a minority the decomposition is one of several
equally good answers. To evaluate: which components are unstable (small ones? a rotating pair in a
shared subspace?), whether instability tracks recording length or rank, and a remedy -- several
seeds with clustering (ICASSO-style) keeping only components that recur, or picking the run with the
most signal in Dipole-class components. Any change of seed in the PANEL pass moves the metrics and
needs EC_191 rebuilt; in the cascade pass it is free.

**Rhythm shapes page** (`tools/rhythm_morphology.py`, last page of the EDF Analysis Report when a
sidecar with `sources` exists; first piece of the event recogniser). For each accepted, Dipole-class
component >= 1% with a rhythm (peak >= 4x the 1/f slope; outside 8-13 Hz also >= 2x its own flanks,
which removes the broad 25-30 Hz muscle humps that otherwise filled the page): scalp map, strongest
3 s, spectrum, shape (arch-shaped = two of three tests, see "Mu rhythm" above; only tested in
8-13 Hz) and time course (share of time the envelope is over twice its median, burst length).
8-13 Hz rhythms come first, central before posterior. Names ONE pattern: mu = central (C3/C4)
8-13 Hz, Probable at two shape tests, Possible at one. The cover gets a "Rhythm shapes" row that
is never counted as a result that stands out. The page states that epileptiform discharges, sleep
spindles and K complexes are not assessed. The shape cut-offs are the occipital 90th percentiles,
re-derived on the rebuilt database (2.58 / 0.46 / 0.28; were 2.54 / 0.45 / 0.27 on the old cascades).
On the rebuilt components the mu search finds 192 components in 160 studies, 94 clients. `component_scan.py` imports its feature
functions from here. Client 1428: EO "Mu: probable" (C4, 2 of 3), EC "Mu: possible" (both sides).

**Clinical EEG Summary** (`tools/clinical_summary.py`; `edf_report.py --clinical <pdf>`; the watchdog
writes it beside the EDF as `<name>.summary.pdf`). One page, no new measurement: it reads the EDF
measures and per-site z maps, the Brain Panel groups, the ICA sources, rhythm shapes and
connectivity, and orders them as a clinical reading -- likely relevant findings (each with its
evidence and "commonly seen with"), of uncertain significance, normal or benign, what limits the
reading, and NOT assessed (epileptiform discharges, spindles, K complexes, reactivity, activation
procedures; a normal summary says it does not exclude a seizure disorder). Rules are fixed
thresholds listed in the module docstring (PDR slow by age z OR under 8 Hz at age 8+; focal slowing
from homologous-pair differences; diffuse needs 6+ sites over 3+ regions, else it is named by
region; posterior alpha amplitude under half the other side; excess fast; sparse alpha; drowsiness
from the model). None is fitted to an outcome or validated.
First check against three doctor's reviews (2026.11.17 folder): the age-35 client agrees (PDR
10.8 Hz against the reader's 10-11, drowsiness, no abnormality). The age-17 client: summary reports
frontal theta excess, the reader noted drowsiness and no abnormality (the summary does name
drowsiness as the commonest explanation, but its own drowsiness row said no). The age-8 client: the
reader noted drowsiness, no established PDR and occasional 4-5 Hz slowing; the summary found
nothing -- intermittent slowing is invisible to whole-recording averages. Of the 14 recent
recordings 11 have no main finding, 4 of them because no age was given.

**Slow rhythms and bursts** (`tools/slow_events.py`, 2026-12-02; cover row, measures-page findings and
Clinical Summary findings; EDF only, no ICA). Built after an age-8 study (2026.11.17 folder) whose reader
pictured bursts of 3.5 Hz slowing and found no clear background rhythm, while the report and summary
said normal and "resting rhythm 12.8 Hz, fast for age". The EC recording has a sustained 4.2 Hz peak
12-22x its neighbours at Pz/Cz/T5 (27% of posterior power all ten minutes, halved with eyes open), and
the production cascade had 9 of 14 accepted components peaking at 3.5-4.2 Hz. Missed because the peak
finder looks only at 7-13 Hz and fits its slope on 2-7 Hz, the peak straddles the 4 Hz band edge,
band shares were typical for referred children, and a 5 s burst cannot move an average.
- `slow_rhythm`: tallest point of the mean posterior spectrum in 3-6 Hz over its flanks (`prom`), and
  whether it outweighs every alpha peak (`dominant`). Flag: EC prom >= 4 and dominant (1.4% of 866 EC
  studies); EO prom >= 6 (1.1% of 749; a dominant slow peak is ordinary with eyes open, 43% at age 4-12).
- `bursts`: 2.5-6 Hz envelope over the non-eye sites >= 3x its median for >= 1 s, rhythmic (band >= half
  of 1-30 Hz power), not led by Fp1/Fp2/F7/F8, under 300 uV. Flag at >= 3 s per 10 min (2.4% EC, 2.5% EO);
  fewer seconds is a "brief burst" line under uncertain significance (any burst: 9% EC, 5% EO). The
  strongest flagged burst is drawn on the summary.
- Summary rules added: when the slow rhythm is the main rhythm the 7-13 Hz peak is NOT listed as the
  posterior dominant rhythm; panel Alpha Peak and EDF peak >= 2 Hz apart = "frequency uncertain", never
  normal (3% of EC, 9% of EO panels).
- **Not validated, and the first check is negative** (`research/validation_2026/slow_events_scan.py`,
  store `slow_events.npz`): against a crude "reader's background text mentions slowing" label (54 of
  870), 0 of 16 flagged EC studies and 1 of 25 EO were reader-slow; AUC prom 0.36, burst seconds 0.51;
  prom against `pdr_slow` 0.20 (a slow alpha at 7 Hz raises the upper flank, so it LOWERS prom). So the
  flags are prompts to look, worded that way and coloured amber, and they do not catch what readers
  usually call slowing. What the other 15 flagged studies are (artifact? rhythmic midline theta?) has
  not been looked at. The rhythm-shapes page still fits its slope through 4 Hz and has the same blind spot.

**Report watchdog** (`tools/edfreport_watchdog.py`). Polls the QA folder every 60 s. The FIRST run only
notes every EDF already there (state in `<store>\watchdog\state.json`, full paths, so it stays in the
store); after that an unseen EDF gets a sidecar-only ICA pass on a private copy and then
`edf_report.py`, the PDF moved beside the EDF once complete. Never overwrites a report; waits for
the file to stop changing; gives up after 3 failed tries; falls back to an EDF-only report when
the ICA pass fails. A panel that arrives after the report is not picked up (delete the report to
have it rebuilt). `--since DATE` goes back; `--list` shows what a pass would do. It does not add
studies to the source database.
- `--detach` starts a copy through WMI with no window and no parent, so it outlives the terminal, the
  Claude session and the GUI; `--status`, `--stop`. One copy at a time (`watchdog.lock`, pid in
  `watchdog.pid`). It does NOT come back after a reboot: nothing is installed in Task Scheduler.
- `--make <folder or .edf> [--force] [--all]`: manual command. `--force` replaces existing EDF reports.
  `--all` also writes the Brain Panel (`module7.py`) and the image cascade (`run_cascade.py`) where
  they are MISSING, on a private copy that keeps the EDF's file name, copying only the PDFs back.
  An existing panel or cascade is never replaced, even with `--force`: those in the QA folders are
  the production server's. The cascade draws on the screen, so the machine cannot be used meanwhile.
  Checked on raw_130399: panel 7 s, cascade 77 s, report 15 s. The automatic watch does reports only.
- `tools/edfreport_watchdog_gui.py` (desktop icon "EDF Report Watchdog"): Activity tab (running or
  not, last look, the log with masked names, double-click opens the report) and Folders tab (browse
  the QA folders with real file names; per EDF whether a panel, cascade and report exist; Process
  this folder = `--make --all`, EDF reports only, Rebuild EDF reports, the same for selected
  studies; open report / panel / cascade / Explorer). Manual jobs run one at a time.

**Directed coherence** (`tools/directed_coherence.py`, prototype 2026-11-27; a Directed Connectivity
page and a cover row are in the EDF Analysis Report, ICA-source version only, never counted as a
result that stands out; tables filled 2026-11-28 for 1,633 studies, both methods). iCoh and gPDC as in Pascual-Marqui 2014 / the BrainMaster dCoh manual, from one
MVAR model (128 Hz, order 10) of all components >= 1%, artifact components included as conditioning
signals; flows reported between accepted Dipole-class sources only, per band (delta/theta/alpha/
beta), with region labels (`coupling_norms.region`) and tables `dcoh_edges`, `dcoh_study`,
`dcoh_nodes` (`--build`, skips old-style sidecars). Significant = above a circular-shift family-wise
threshold AND >= 0.05. Lessons: (1) downsample with an FIR (`resample_poly`); an IIR decimator or
plain subsampling created a false indirect flow of 0.13-0.49 in a simulated chain. (2) The
surrogate threshold alone is far too low on long recordings (0.001-0.005). (3) Flows OUT of a
sharply resonant source are fragile: its own Abar_jj is near zero at the peak, and a simulated
chain 0->1->2 still shows a false 0->2 of 0.01-0.07. (4) Between ICA components the flows are
small: 818 pairs from 11 studies, median 0.006, 95th percentile 0.03-0.05, maximum 0.16; the
largest are between posterior alpha sources and run both ways.

**Two versions, compared** (`research/validation_2026/dcoh_compare.py`, 38 rebuilt studies).
`analyze` = between ICA sources; `analyze_roi` (`--roi`) = between ten fixed regions (L/R frontal,
central, temporal, parietal, occipital) of the artifact-cleaned EEG: each region's signal is the
first principal component of its sLORETA current density, i.e. a weighted sum of the non-artifact
components (needs 11+ of them: 30 of 38 studies). Tables carry a `method` column (ica / roi).
- Regions give LARGE numbers (median iCoh 0.09, 90th percentile 0.57, 63% of pairs >= 0.05) against
  ICA's small ones (0.005, 0.03, 3%).
- **About half of the region "flow" is leakage.** With every component circularly shifted before
  the regions are formed (so no flow exists) the regions still read a median 0.051 against 0.106
  real, and that null pattern predicts the real one (Spearman 0.42). Zero-lag overlap between
  regions: median |r| 0.24. The module's own surrogate threshold shifts the REGION signals, which
  removes the overlap too, so it cannot see this; for regions it is not a valid null.
- Split halves of one recording agree for both (r over pairs 0.75-0.87 ICA, 0.82-0.91 regions;
  the clearest directions keep their sign 89-100%), but for regions that includes the stable
  leakage, so it does not settle the choice. Only one same-condition repeat pair was available.
- NEXT: for regions store the excess over the scrambled-component null per pair, then judge both
  on repeat recordings (the rebuild is complete and both methods are stored).

**FUTURE WORK -- EEG event recogniser and event database.** Recognise what a neurologist reads
from morphology, scalp distribution and waxing/waning: epileptiform abnormalities first, then sleep
spindles, K complexes, mu and benign variants, with every detection stored in the database. Plan,
reusable pieces and known obstacles: `docs/BRAINVIEW_ROADMAP.md` section 5.

## PLTS output mode

A secondary output, separate from the standard `.icale.rep.pdf` 3-page
report. Produces a multi-page PDF that walks through the recording in
fixed-length time windows (`length` samples per page, default 2560 =
10 s), showing for each window:

- 19 EEG waveforms across the top, one per channel
- Per-channel power square, 13-band power bars, and entropy bar to the
  right of each waveform
- A multi-channel ribbon visualization
- An `Art:` wax/wane fill for total artifact density across channels
- 13 per-band wax/wane fills (LoD, D, T, A1, A, A2, LoB, B, HiB, G,
  HiG, 60Hz) with comodulation ellipses to their right
- An FFT power spectrum panel with per-channel peak-frequency labels
  (Alpha1, Alpha, Alpha2)

A 10-minute recording produces ~60 pages.

**How to enable:**

- GUI: tick the **PLTS** checkbox in the `module61.py` selection dialog
  (corresponds to `selstring[7] = 1`).
- Headless: `py test_plts.py "<path-to-edf>"` — mirrors the
  `module7.py` setup but adds `selstring[7] = 1`.

**Output:** `<edfname>.ica.plts.pdf` (note: `.ica.` not `.icale.` —
under montage 6, `Montage_6.py` internally calls `setup_electrode_names`
with montage=4 which yields the `.ica.plts.pdf` suffix; this is a
quirk, not a bug).

**Per-page autoscaling:** the original hand-tuned multipliers (`bar_mult=5`,
`bar_mult_powers=1.5`, `/100`, `/1000`, etc.) were calibrated for some
unknown reference and produced bars that overflowed their strips by
3-5× on high-artifact channels, and a black `Art:` wax/wane fill that
smeared upward into the EEG-waveform area. As of this commit, each
page pre-computes max values across all channels and bands, then scales
so the maximum fits within its allowed dimension. Relative magnitudes
between bands and channels are preserved.

**Peak-frequency column layout:** the FFT panel writes per-channel
labels and the Alpha1 / Alpha / Alpha2 peak values in stacked columns.
Originally the value columns sat 200 px to the right of the channel
label, which collided with wider labels like `ICA C19:`. Columns are
now 400+ px right with clear separation.

**Production parity:** the autoscale + column-layout changes are
display-only; numerical metrics are unchanged. The `draw_*` functions
in `plot/plot_svc.py` gained new optional scale parameters that
default to `1.0` (identity), so any other caller without the new args
gets unchanged output. Production has not been touched.

## Discriminant report mode

A drop-in alternate Brain Panel report (3 pages, same layout as the
standard `.icale.rep.pdf`) that adds a **Likelihood of Findings** block
to the lower half of page 2 — below the existing red/green Findings
sentences. Implements the six weighted-count discriminant functions
from Collura et al. (2026), Table 4 / Appendix B Figure B7:

- Clinical Abnormality (89% sens / 76% spec)
- Drowsiness (93% sens / 79% spec)
- Artifact (92% sens / 83% spec)
- Paroxysmal / Epileptiform (94% sens / 88% spec)
- PDR Frequency Abnormality (95% sens / 84% spec)
- EEG Quality Concern (94% sens / 88% spec)

Each category score = weighted sum of out-of-bounds (|z| >= 2) row
counts across the five Brain Panel groups (Std/Global, PDR, Focal,
Diffuse, State Shift) plus the total OOB count. Risk bands are
proportionally scaled per category from the paper's Clinical
Abnormality bands (0-2 / 3-4 / 5-7 / 8+) by `cat_max_score / 77`, so
each detector's bands span the same fraction-of-max range — the
per-category bands appear in the report's Bands column. Phenotypes
rows (11-16) contribute only to the Total count — Table 4 of the
paper does not assign them a per-group weight.

**How to enable:**

- Headless: `py test_discriminant.py "<path-to-edf>"` — mirrors the
  `module7.py` setup but adds `selstring[13] = 1`.
- Both the standard and discriminant reports are produced when
  `selstring[8] = 1` and `selstring[13] = 1` are both set
  (`test_discriminant.py` sets both for side-by-side comparison).

**Output:** `<edfname>.icale.disc.rep.pdf` next to the source EDF.

**Files:**

- `process/discriminant.py` — group index ranges, per-category weights,
  risk-band thresholds; pure-Python with no rendering dependencies.
- `files/create_report_pdf_discriminant.py` — sibling of
  `files/create_report_pdf.py`. Pages 1 and 3 use identical layout;
  page 2 has the new block. The two writers share the
  `allocate_data_5x19` helper imported from the original module.

The new writer is only triggered when `selstring[13] = 1`. The
standard GUI and production flows are unaffected; the standard
`.icale.rep.pdf` is still produced when `selstring[8] = 1` (the
production default).

## Epoch screening (report-only, not wired in)

`process/epoch_reject.py` scores every 10 s epoch of every channel on four
tests — **flat** (dead electrode), **excursion** (peak deviation from the
epoch median), **rms_outlier** (epoch RMS vs that channel's own median,
so it is scale-free) and **line60** (58–62 Hz share of 1–80 Hz power) —
and rejects an epoch if any channel trips any test.

**Nothing imports it outside its own CLI, and the pipeline is unchanged.**
That is deliberate. Dropping epochs changes `numpages` and every
aggregate, and EC_191 was built from 192 files with no rejection, so
acting on this in the metrics path invalidates every z-score until that
database is rebuilt. Acting on it at the ICA input is worse: montage 6
rebuilds the report signals *from* the decomposition, the same trap that
kept the pre-ICA line filter out of the 2026-09 deployment.

**It judges `mysigs`** — raw electrode space in µV. It has to: by the time
the artifact detectors run, `myfilteredsigs` has been replaced by ICA
components (`edftotextbynameplotproc.py` ~509) and rescaled by
`10/stdmeas` (~567), so neither its amplitudes nor its channel identities
mean what they say; and `myvisualsigs` is bandpassed 1.5–45 Hz, which
deletes the 60 Hz a bad contact announces itself with.

**There is no existing per-epoch artifact signal to reuse.**
`has_artifact[chanindex,:]` is assigned `detect_artifact`'s per-sample
mask and then immediately overwritten on the next line by `detect_rms`,
which returns a **scalar** — so every row is a constant equal to that
channel's whole-recording RMS and the mask is discarded
(`edftotextbynameplotproc.py:645-646`). EC_191 was built with that
behaviour, so it is the same kind of load-bearing quirk as
`detect_band_with_rms`: do not "fix" it without rebuilding the DB.

**Measured on the 1,845-file QAR corpus** (94,993 epochs): 40.6% of
epochs would be rejected, median 18% per file — but bimodal, with 25.5%
of studies untouched and 18.2% losing 90–100%. Two findings explain that:

- 531 files (28.8%) have a channel bad in more than half their epochs.
  Excluding them the median falls to **6.2%** — the destruction is a
  *channel* problem being handled as an *epoch* problem, so channel-level
  exclusion belongs before any epoch rule.
- On eyes-open studies the trippers are Fp1/Fp2 in near-equal counts.
  That is blink signature, physiological, and already removed downstream
  by `find_suspect_ica_components`.

The CLI reads with `mne.io.read_raw_edf(..., encoding='latin1')` × 1e6,
matching the pipeline. Note `pyedflib` refuses several of these EDFs as
non-compliant; the pipeline only opens with pyedflib when `selstring[8]`
and `[12]` are both unset, so report and cascade modes never hit it.

## Study comparison (prototype, `tools/compare_studies.py`)

Reads finished outputs, recomputes nothing through the pipeline: panels via
`research/validation_2026/panel_parser.py`, cascade tables via
`cascade_extract.py`, EDF headers for recording time (A/B ordered by it).
Studies are named by any of `.edf` / `.icale.rep.pdf` / `.imagecascade.pdf`.

- **prepost** — 3 pages: OOB counts per group and the six discriminant scores
  A→B, the cascade component make-up before/after (stems at each component's
  FFT peak), all 48 z-scores A→B, and the panel's own high/low sentences for
  rows that resolved or went out of range (read from `create_report_pdf.py`
  with `ast`, not copied). `|Δ|z|| >= 1` is a display convention: panel
  test-retest variability has not been measured.
- **eceo** — 2 pages: alpha blocking. **The index comes from the EDFs**
  (median-Welch posterior O1/O2/P3/P4 power in EC peak ±2 Hz, left and right
  separately), not the panel. The panel's PDR rows are `abs(|alpha| − fixed
  threshold)` on a signal already rescaled by `10/stdmeas`, so an EO/EC ratio
  of them is not a reactivity percentage. No z-scores (EC_191 is eyes-closed).
  The cascade page headlines posterior-max alpha sources EC→EO.

**Which panel rows track blocking** (`research/validation_2026/eceo_pdr_validation.py`,
147 same-session QA pairs, Spearman vs log EO/EC EDF alpha power): only PDR
Burst Width (falls, rho 0.39), Fractal Dimension (rises, 0.33), PDR Magnitude
(falls, 0.22) and PDR Synchrony (rises, 0.22). Every other row, including PDR
Max Amplitude, Max Post., Sinusoidal, Symmetry, Alpha Speed and Alpha Peak, has
|rho| <= 0.14. Cascade posterior alpha does better (0.61). Cross-validated
(10-fold ridge): panel PDR rows alone rho 0.40 and robust-vs-not 56% (base
rate 57%) — **not a substitute for the cascade or the EDF**; cascade 0.58/71%,
cascade + PDR rows 0.65/74%. The report therefore shows the four rows with
their expected direction and a count of how many agree with the EDF; <= 1 of 4
is a soft prompt (17% of robust pairs, 59% of paradoxical). **PDR Moment 1 is
the same number as PDR Magnitude** — identical in all 294 QA recordings — so
it is not counted separately. Median EDF attenuation across the 147 pairs was
62% (IQR 29–80%), 12% paradoxical.

Guards: warns and excludes Global STD when either panel shows 1000 (pre-fix);
warns when all values are identical (same recording reprocessed — common in
the QA folder, where `.reviewed` re-runs share a base name), on version or
condition mismatch, and on EC/EO sessions more than 2 h apart.

## Source summary (prototype, `tools/source_summary.py`)

One page in place of the 20-40 cascade pages: a cortex with each accepted
component's sLORETA core coloured by its FFT-peak band (delta/theta/alpha/
beta/gamma), a variance bar (brain sources vs removed artifact), and one table
row per accepted source (%, band, side + gyrus, Brodmann area + a textbook
"typically involved in" line from `BA_FUNCTION`).

**Input is a sidecar, not the PDF.** The cascade's brain pages are raster
images, so peak coordinates cannot be read back. The cascade block in
`files/Montage_6.py` now also writes `<edf>.sources.npz` (voxel grid, per-
component voxel CSD, peak xyz + labels, %, FFT peak, max site, machine/user
decision, display `order`, de-identified label; ~0.5 MB). Arrays are in
FastICA order; `order` maps display rank -> original index. Written inside the
cascade try-block in its own try, display only. Cascades rendered before this
change have no sidecar and must be re-run. Not on the servers (they run the
`deploy/server-2026-09` set).

Painting choices: only components >= 2% (`MIN_DRAW_PCT`) are drawn, and only
their core (95th voxel percentile, floor 70% of peak) -- the cascade pages'
87th-percentile threshold, unioned over ~15 sources, paints the whole cortex.
Where cores overlap, the larger component (alpha x %) wins. 59-61 Hz
components count as artifact regardless of the Accept/Reject decision.

**Nodes (option 1).** A component's sLORETA map often has several peaks (a
zero-lag network ICA kept as one component, or a bilateral source). Secondary
local maxima count as nodes only if >= 70% of peak, >= 25 mm from a stronger
node, AND the map dips below 75% of their value on the line between them
(`NODE_*`). Distance alone was tried first: 19-channel sLORETA is ripply and
it split one blob into 5-11 "nodes". Peak labels are fragile for the same
reason -- e.g. a "cingulate" component whose premotor maximum is 0.98 of it.

**Page 2: networks (option 2).** Needs `sources` (component time courses,
256 Hz) in the sidecar -- adds ~10-18 MB per study. Per band (theta/alpha/
beta): log Hilbert envelopes in 1 s bins, **partial** Spearman r between the
accepted components >= 1%, holding all other accepted AND the rejected
(artifact) components constant; family-wise 5% threshold from 500
circular-shift surrogates (seed 0); groups by average linkage cut at that
threshold. Plain correlation was tried first and is useless: nearly every
pair r 0.2-0.6 (a whole-recording vigilance/amplitude/artifact factor), so
the groups swallowed everything. Each group's %-weighted map, and each single
component, is scored against approximate DMN / salience / executive-control
node centres (15 mm spheres, match = >= 2x chance) -- a placeholder for a
real atlas (Yeo 7-network). Caveat printed on the page: eye artifacts
localize to orbitofrontal/anterior insula, i.e. onto salience nodes, so a
delta-band "salience" match is suspect. Not validated beyond QA study F EC/EO.

## Source database (`tools/source_batch.py`)

`CLEANEEG_SIDECAR_ONLY=1` (read in `Montage_6.py` at the top of the cascade
block) writes ONLY `<edf>.sources.npz`: no component pages, brain pages, PDF or
Tk windows. The per-component numbers come from `process/source_sidecar.py`,
which repeats `dummy_gui`'s arithmetic exactly, quirks included (the i=0 epoch
wraps to the last 2560 samples). Verified on QA study F (EC): every sidecar
array identical to the full on-screen cascade's, 21 s instead of minutes.
It runs through `run_cascade.py`, so it is the cascade decomposition (pre-ICA
line filter on), and `run_cascade` exits 1 ("CASCADE MISSING") by design.

The batch copies each EDF to `<store>/work` first, so nothing is written next
to the Dropbox originals and their production panels are never overwritten (a
dev cascade-mode panel would differ on ~40 of 48 rows). The store holds paths
with patient names, hence outside the repo and Dropbox; studies are keyed by a
path hash, clients by a hash of the EDF patient field. Tables: studies,
components, nodes, edges, groups, study_features, panel (48 values + z from
the existing production panel). `--features-only` re-analyses stored sidecars.
First full run started 2026-10-29 (1,709 EDFs, ~12 h).

Statuses: `ok`, `error` (pipeline failed; `--errors-only` retries them beside
a running batch), `unusable` (`check_usable`: more than half the channels flat,
SD < 0.01 uV, or under 30 s -- the pipeline "succeeds" on all-constant HR-channel
exports and stores garbage; `--check-unusable` re-checks stored studies).

**Electrode-space power** (`tools/edf_power.py`, tables `chan_power` +
`edf_features`). Per 10-20 site: absolute (uV^2) and relative (% of 1-45 Hz)
delta/theta/alpha/beta(13-21)/hibeta/gamma, theta/beta, alpha peak (7-13 Hz max
>= 1.5x flanks, else NULL), 58-62 Hz share. Straight from the EDF, read as the
pipeline reads it, median Welch over 4 s -- no ICA, no rejection, so it is
independent of the cascade and of the panel's `10/stdmeas` rescaling. New
batch runs fill it; `--edf-power` back-fills stored ok studies (~3 s each).

**Reference ranges** (`tools/reference_ranges.py [--pdf]`, tables `ref_models`
+ `ref_z`). Per feature (edf_features, study_features, per-site chan_power) and
condition (EC/EO): mean = cubic in log(age), SD = linear in log(age) from
|residual|, after a transform (log for power/ratios, logit for %, none for Hz),
two passes trimming |z| > 4. Fit on ONE study per client (earliest), ages 3-90;
every ok study gets z and an age-adjusted percentile (rank among the fit
residuals, honest on zero-heavy features). A **screening population**, not
norms: z = 2 means unusual for referred clients that age. First fit 2026-11-03:
EC 437 / EO 445 clients, 458 models. Re-run after any feature change (~8 s).
PAF returns NULL when the 7-13 Hz maximum sits on the window edge -- otherwise
eyes-open PAFs piled up at 7.1 Hz (theta rising into the window).

**Doctor's-Report labels** (`tools/label_join.py`, tables `labels` +
`report_pdr`; results in `research/validation_2026/out/SOURCE_DB_LABEL_JOIN.md`).
Matches reports with `cascade_label_join_2026.find_report`, labels with
`labels.all_labels`, plus `pdr_slow`: the same rule as `pdr_freq_abnorm` but
with an **alpha-anchored** frequency (`pdr_hz_alpha`). `labels.parse_pdr_hz`
(and `dr_report_parser._label_pdr_freq`) take the first "X-Y Hz" range
anywhere in the background text, which in 42 reports is the "5-7 Hz theta
range seen in the frontal" sentence -- read as PDR 5 Hz. EC positives 71 -> 15;
reader vs EDF alpha peak rho 0.37 -> 0.60, median |diff| 0.45 Hz; EDF PAF z
vs `pdr_slow` AUC 0.16 (i.e. 0.84 inverted). `labels.py` itself is NOT changed,
so the 2026 validation study's `pdr_freq_abnorm` still carries the bug.
861 of 1,676 ok studies labelled (448 reports).

**Source typicality** (`tools/source_norms.py`, tables `source_typ` +
`source_atyp`; results `research/validation_2026/out/SOURCE_TYPICALITY.md`).
Each accepted component -> a cell (lobe of peak x side x band; 40 cells),
**regressed on age** per cell and condition over one study per client. Shares
are mostly zero, so two parts: logistic prev(age) of having the source, then
log(share) mean and SD by age among those who do. Per cell: z, prevalence at
that age, flag rare (>= 2%, < 5% have it) / strong (>= 2%, tail <= 1%) / absent
(< 0.5%, >= 90% have it). Study verdict = share-weighted surprise, log regressed
on age and ranked (`atyp_pctile`; >= 95 unusual). Stored studies are scored by
models fitted without their own client (5 folds by client); `typicality()` refits
when the client is in the reference. Calibration (out-of-client): source z mean
~0, SD 1.0-1.2 in every age band; verdict vs age rho 0.00; 5% at >= 95 overall.
**44% of studies still carry at least one flagged cell** (72% EC age 65+), so
one red source alone is common; use the verdict for the study. Replaced an 80
nearest-age window, whose peers stretched at the age extremes (rho 0.97 with the
new verdict, but only 62 of 113 studies flagged by either were flagged by both).
Earlier lessons: a 95th-percentile per-cell line over 40 cells flagged 82% of
studies; an UNWEIGHTED surprise sum called a study typical whose two largest
sources (58%) were extreme. The source page (`page_sources(..., typ)`, used by
`edf_report`) gets a "For age" column (z and % who have one), a red ring on
flagged sources on the map, the verdict line and expected-but-absent cells.
**Against the doctor's comments:** clinical abnormality AUC 0.48/0.54, drowsiness
~0.5, paroxysmal 0.40/0.60 (9-11 positives); reader-confirmed PDR slowing EC 0.67
(CI 0.52-0.79; unusual % 0.71), EO 0.56 -- 14 positives each, with less
right-parietal alpha source (cell AUC 0.37).

**Coupling norms** (`tools/coupling_norms.py`, tables `coupling_typ` +
`coupling_links`; results `research/validation_2026/out/COUPLING_NORMS.md`). The
network page's amplitude-envelope coupling against age. Raw r is not comparable
between recordings: r and the family-wise threshold both move with component count
and length (rho with pairs -0.23..-0.54). r/thr made it worse (-0.6), so **band
strength** = log RMS(r), regressed on age + log(pairs) + log(thr) (rho then ~0), per
band and condition, ranked. **Link** = |r| >= thr; each pair -> region x region x
band (165 types), logistic chance of a link in that direction by age + log(pairs);
*uncommon* = under 1%. No per-link z: links are selected for being extreme.
Out-of-client (5 folds); `coupling_typicality()` refits without the client on each
report. **Caveats:** strength z SD is 1.2-1.3 (heavy tails), so read the percentile,
not z; about 9% of studies are >= 95th and 11% <= 5th in at least one of 3 bands; 33%
EC / 21% EO have an uncommon link. **Against the doctor's comments nothing dependable**:
clinical abnormality 0.42-0.57, drowsiness 0.44-0.53, uncommon links 0.43-0.56; the
stray results (paroxysmal EC theta 0.24, PDR slow EC beta 0.31 and EO theta 0.69) rest
on 9-14 positives across 24 tests and do not agree between conditions.

**Drowsiness** (`tools/vigilance_features.py`, table `vigil_features`;
`tools/drowsiness_model.py [--detail]`; results
`research/validation_2026/out/DROWSINESS_MODEL.md`). Whole-recording averages cannot
see an event in time, so features are per 4 s epoch: true time moments, posterior alpha
dropout, theta/alpha trend and spread, anterior alpha shift, alpha-peak drift, slow eye
movement, blinks, spindle-band bursts. The doctor's comment is per report: identical for
EC and EO in 346 of 346 sessions, so an EO file is often labelled from EC drowsiness.
CV by client, age always in the model (age alone 0.57). EC: panel moments 0.59, all 48
panel rows 0.63, EDF power 0.67, time-resolved 0.68, **EDF power + time-resolved 0.71
(CI 0.66-0.76)**; EO best 0.66. Top score third 73% reader-drowsy, bottom 34% (EC);
wording-based: described vs none 0.74. Small panels chosen inside folds: 0.68 EC with
6 features (late_ta, alpha_iqr, ta_sd, ant_late, slope_ta, drop_frac). On the report only
as a soft cover row, eyes-closed only (`drowsy_note`, fitted without the client, never
counted as a result that stands out): "Possible" = top third of out-of-client scores.
Checked as a report calls it on 148 random labelled EC studies: AUC 0.72, 30% flagged,
reader noted drowsiness in 76% of "Possible" vs 46% of "No clear signs" -- so "no clear
signs" does not rule it out. An earlier n=60 draw read 0.82: sampling noise.

**Non-EEG channels are dropped at read** (`edftotextbynameplotproc.py`, right
after `read_raw_edf`). An `HR` (heart-rate) channel used to stop the montage
sort with `'HR' is not in list` -- no panel, on the servers too (those studies
have no production `.icale.rep.pdf`). Dropped = labels matching NONE of the
label loop's substring tokens (`_MAP_TOKENS`) and not already a montage name,
so every file that ran before drops nothing: verified on raw_130399, all 48
values and z identical, and no successful batch study logged a drop. Match
like the loop does (substring, upper-cased): an exact-match first version
dropped `Fz`/`Cz`/`Pz` and broke 3 studies until it was corrected. Dev only;
the servers' deploy set does not have it.

## EDF Analysis Report (prototype, `tools/edf_report.py`)

**Frozen models** (`tools/freeze_models.py`, `tools/report_models.py`). The report scores
from `models/edf_report_models.json`, so it needs no database (the store's paths carry names)
and no refit, and the same EDF gives the same report. JSON only: coefficients, counts and
201-point quantile tables, no per-study rows; the build refuses to write if a study id or client
hash from the database appears in it. The version is printed on the cover and measures page.
The drowsiness model is plain numpy (`apply_note`), checked against sklearn at build. A frozen
model cannot leave a client out, so test accuracy with `--refit`. On the newest 100: tile z
identical (`--refit` does not refit the ref_models either), drowsiness call the same in 35 of 37,
source and coupling percentiles within 2 on average. Re-run after any change to the features.

**Assessment on the newest 100 studies, 2026-11-05** (results
`research/validation_2026/out/REPORT_ASSESSMENT_100.md`, scripts
`research/validation_2026/report_assessment/`). All 100 ran, ~25 s each. Known problems:
- **No age: 27 of 100** (425 of 1,676 in the corpus): the cover compares nothing. The age comes
  only from the file name; the doctor's reports and most EDF headers do not state it either.
- **The slow-alpha flag** disagreed with the doctor's stated frequency in 13 of 14 EC studies; fixed,
  see "Posterior alpha peak" below.
- **Flags do not repeat:** 40 same-condition repeat pairs (17 clients, same age and folder, <= 90
  days): tile r 0.15-0.53; of 23 tile flags in either recording, 5 were in both.
- **The headline count does not track the doctor:** 639 labelled studies, AUC 0.46-0.61 for clinical
  abnormality, drowsiness, paroxysmal and PDR slowing. The drowsiness row is the exception (0.72).
- **The quality grade does not match the doctor's artifact wording,** and 35 of 72 findings
  on the newest 100 have no association text (most often high resting rhythm).

**Posterior alpha peak** (`edf_power.posterior_peak`, tiles and `edf_features.paf_post`; changed
2026-11-05; scripts in `research/validation_2026/report_assessment/`). Was the mean over posterior
sites of each site's 7-13 Hz maximum. Now the mean posterior spectrum with its 1/f slope removed
(fit on 2-7 and 14-30 Hz), tallest local maximum at least 1.5x over the slope, one-bin spikes passed
over. The per-site `chan_power.paf` keeps the old rule. The 16 EC studies with a peak under 8 Hz and
the doctor at 9+ Hz, plotted: 9 had a weak or broad bump or only a shoulder on the slope (now 3 no
peak, 4 moved up, 2 unchanged). 7, from 3 clients, had a tall sharp peak at every site. One client's
4 were a one-bin spike at exactly 8.0 Hz with a 16 Hz harmonic; passing over it gives 9.2-10.0 Hz,
next to the doctor's 9.5, so that 8 Hz is probably not brain. The other 3 (7.5-7.8 Hz, 2 clients)
are not one-bin and stay low; unexplained. Mains sits near 60 Hz and the rate is 256 in all 16, so
the rate is not mislabelled. **Do not filter
on peak width:** a 0.75 Hz test moved 36 studies away from the doctor and 14 towards, because real
alpha is often that narrow. Tuned on half the clients; on the other half, EC peak under 8 Hz 13 -> 5
(doctor 9+ 9 -> 3), rho 0.54 -> 0.64; EO 16 -> 6 (14 -> 2), rho 0.21 -> 0.34. Repeats (40 pairs): r 0.45
-> 0.54, median difference 0.55 -> 0.31 Hz. Cost: no peak in 16% -> 22% of EO (EC 5% -> 6%). Whole
corpus, EC flag z <= -2 with a stated frequency: within 1 Hz of the doctor 1 of 14 -> 6 of 10; it still
catches only 3 of 14 doctor-slow, whose peaks are mostly not low for the referred population. The
panel-row rhos printed on the cross-check page predate this. After changing the rule: rewrite
`edf_features.paf_post`, run `tools/reference_ranges.py`, then `tools/freeze_models.py`.

**Report changes after reading the 100 (2026-11-05).** Panel discriminant likelihoods appear only with
`--internal`: they read High on 44-57 of 95 reports per category, often against the cover, and do not
track the doctor. The brain share is ICA variance, not time, and is worded so. Under 50% (`BRAIN_LOW`)
adds a sentence that the source results are less certain; under 25% (`BRAIN_MIN`) also drops the source
verdict, coupling and the networks page. Both cuts are judgement, not fitted. It was tried in the
quality grade and taken out: half of the 100 stopped being Good, and at under 25% the doctor used heavy
artifact words in 1 of 13 (share vs those words AUC 0.59). `SLOW_CORE`/`SLOW_JOINS`: slowed
rhythm, theta/beta, frontal and widespread theta count as one result, since a rhythm under 8 Hz raises
them together; the rows still show each. `--summary` keeps `n_raw` (ungrouped) and `assoc` (all).

**Cover page** (`page_cover`, page 1): the same scores in plain words, a headline count,
and "What these findings have been seen with" (`ASSOCIATIONS`). The associations are
written from general textbook / review knowledge and await clinician review. Wording is
deliberately "seen in association with", never "consistent with" or a diagnosis.
The measures page below is now page 2.

Page 1 from the EDF alone (`edf_power`, no ICA, a few seconds), scored against
the `ref_models` in the source database for the client's age and condition
(both from the file name, or `--age`/`--cond`; no condition -> EC reference with
a note). Seven tiles: posterior alpha peak, theta/beta at Cz, posterior relative
alpha, frontal theta, F4/F3 alpha asymmetry, 21-30 Hz, and a quality grade
(missing/flat sites, 21-45 Hz > 15%, 60 Hz > 50% -- below that mains is noted only, it is outside every 1-45 Hz measure). Each tile: value, z,
age-adjusted percentile, the 2-SD range for that age. Head maps: per-site z of
relative delta/theta/alpha/beta (mne topomap, +/-3). Findings: every tile at
|z| >= 2 in plain language with what the label join found the feature tracks,
plus any band at |z| >= 2 on >= 4 sites (frontal-only high delta gets an
eye-movement caveat). Pages 2-3: `source_summary`'s source + network pages
when `<edf>.sources.npz` (or `--sidecar`) exists. The footer states the
reference is a screening population, not norms. For an EDF inside the Dropbox
QA corpus the PDF goes to `<store>\pdf\<id>.edfreport.pdf`, never next to it.

**Brain Panel cross-check page** (page 2 when a production `.icale.rep.pdf`
sits next to the EDF, or `--panel`). Read with `panel_parser`, nothing
recomputed. Out-of-range rows by group; four panel-row / EDF-feature pairs with
an agreement reading (both high/low, "(one) borderline" when the other leans
the same way at |z| >= 1.5, panel only, EDF only, CONFLICT); a note that the
panel is adult/EC-referenced when a child or EO study is flagged by the panel
only; the six discriminant likelihoods with their QA-corpus AUC.

**Panel vs EDF vs sources** (`tools/panel_crosscheck.py` ->
`research/validation_2026/out/PANEL_CROSSCHECK.md`; 481 studies, EC 334 / EO
147). Overlap: EDF PAF ~ panel Alpha Peak rho 0.74 (same Hz, median diff 0.0),
cascade dominant posterior Hz ~ Alpha Peak 0.67, posterior relative alpha ~
PDR Burst Width 0.55, theta/beta ~ Alpha Speed -0.37..-0.44; F4/F3 asymmetry
and the network shares have no panel counterpart (|rho| <= 0.2). Against the
doctor (10x5-fold, grouped by client): PDR slowing 0.76 panel / 0.75 EDF /
0.70 sources, drowsiness best 0.62 (panel + EDF), clinical abnormality ~0.55
from everything, paroxysmal noise (11 positives). **The published discriminants
applied as-is: 0.55 / 0.53 / 0.43 / 0.33** (clinical, PDR, drowsiness,
paroxysmal) -- printed on the page beside each likelihood. With 17-21
positives the single EDF alpha-peak z (AUC 0.84 for PDR slowing, EC) beats
every fitted multivariate model.

## Production reference

`C:\BrainPanel\CleanEEGProject - production\` is a separate snapshot of
this codebase as it ran on the production server **before 2026-10-08**:
every `.py` file byte-identical to `d4f522c` (initial commit baseline).

**Since 2026-10-08 the servers run the `deploy/server-2026-09/staged` set**
(plus `staged-optional/process/detect_artifact.py`) under
`tomwatchdog_serialized.py` — see `deploy/server-2026-09/DEPLOYED.md`. That
set is built from production source with only the Global STD fix, the
cascade path and log quieting; it is NOT the dev tree (no PLTS,
discriminant, page-3 legend or pre-ICA filter). Both servers use
`C:\app\MyCleanEEG\CleanEEGProject`. **Production has no `py` launcher**:
run `c:\users\tcollura\appdata\local\programs\python\python312\python`.

**Patient names are masked on both outputs** (servers since 2026-10-13).
`files/deidentify.py`: `deidentify_label` for the cascade title,
`panel_label` for the panel's "Name:" line on all three pages — the whole
base name is masked, then the 30-character tail kept so page 1 still fits
before Date. Any purely alphabetic word not in `KNOWN_TERMS` becomes `#`, and
so does any 3+ letter run inside a word with digits (a name glued to a year or
case number used to pass whole; fixed in dev 2026-11-03, NOT yet on the
servers, whose staged copy still leaks it); a
new technical term in file names needs adding there or it gets masked. The
watchdog log still carries full paths (`SHORT NAME:`, file names) — it stays
on the server. Cite studies in docs and commits by neutral label (`QA study
A..E`), never by name.

There's also `C:\BrainPanel\CleanEEGProject - development\` as a third
copy.

## Critical environment dependency: numpy 2.0 int32 vs int64

Production runs Python **3.12** with numpy <2.0. Dev runs Python **3.13**
with numpy 2.1.3.

**Why this matters:** `np.arange(0, n, 1)` in numpy <2.0 on Windows
defaults to **int32**. In numpy ≥ 2.0 it defaults to **int64**.

Inside `process/detect_artifact.py` functions `detect_drowsiness` (line
~783) and `detect_moments` (line ~796), the term `x_values**2` reaches
~2.5×10¹⁰ for a 10-min recording at 256 Hz. That **overflows int32 at
i=46341**. The EC_191 reference database was built from int32-overflow
values — its means and stds depend on the wrap-around arithmetic.

Both functions force `dtype=np.int32` explicitly with explanatory
comments. **Do not remove these pins** unless you also rebuild the
reference DB. Removing the pin gives "correct" arithmetic but produces
Moment 3 values 50-130× larger than the reference expects, making
z-scores meaningless on those rows.

## Other quirks worth knowing

- **`Global STD = 1000.00`** — FIXED in dev and on both servers
  (production since 2026-10-08; first study read 2.52). Panels issued
  before that still show 1000. Cause: sklearn >= 1.3 changed `FastICA`'s default
  whitening to `unit-variance`, forcing every ICA source to std 1; after
  the ×1000 reconstruction scaling (`edftotextbynameplotproc.py:425`)
  `np.std(myfilteredsigs[:])` therefore always lands at 1000, z ~2642.
  EC_191 was built under the pre-1.3 default (arbitrary source variance)
  where the metric sits near 2.5. Pinning `whiten="arbitrary-variance"`
  restores it and touches nothing else — 47/48 metrics unchanged.
  See `deploy/server-2026-09/` for the production port.
- **`detect_band_with_rms`** in `process/detect_artifact.py` returns
  `artifact_mask = abs(abs_signal - threshold)` — a *float array of
  distances*, NOT a boolean mask. This is the input contract that ~15
  downstream functions depend on. Looks like a bug, isn't. Same for
  `rms_signal = sqrt(std(...))` on the line above — looks wrong but
  feeds visualization only and the downstream code is calibrated to it.
- **Many `numsamples`-shaped arrays use `for i in range(...)` then
  `np.arange(2560*(i-1), 2560*i)`** — this is potentially off-by-one when
  i=0 (gives `range(-2560, 0)`, wrapping to the tail of the array). Not
  yet investigated.
- **`PDR FFT Width` is structurally broken** but the z-score is still
  internally consistent against the reference DB. `detect_pdr_freq_epoch`
  in `process/detect_artifact.py` looks for FFT bins within an absolute
  `tolerance = 80` of the half-peak amplitude to find FWHM crossings.
  For sharp eyes-closed alpha peaks (amplitudes 5000-10000), the
  spectrum transitions through `half_peak` between adjacent bins
  without either landing within ±80 — `indexes` ends up empty, both
  edge variables default to 0, and the function returns `0`. For flat
  eyes-open spectra, many bins across 0-65 Hz satisfy the tolerance,
  so the detector picks edges far from the true peak and returns
  unphysically wide values (9+ Hz). The EC_191 reference DB was built
  from the same algorithm across 192 files, so the z-score is
  statistically valid against *that distribution* but the underlying
  metric is not physically meaningful. Same family of bug as the
  `detect_band_with_rms` "input contract" above. Display-only;
  `mymetricsa[index, 16]` has no downstream consumers.
- **matplotlib differs by machine, and the SERVERS are newer than dev.**
  This workstation has 3.9.2; the dev AWS server has >= 3.10, where
  `plt.cm.get_cmap` (deprecated 3.7) is **removed**. That crashed the first
  server cascade at `dummy_gui.py:874`. Use `plt.get_cmap(name)`, which works
  on every version in play. Note this inverts the old assumption under
  "Substituting a single file into production" that production runs OLDER
  matplotlib than dev — do not rely on that. Anything exercised only in the
  cascade path is untested against 3.10 until it runs on a server.
- **A cascade failure no longer costs the panel.** The `selstring[12]` block in
  `Montage_6.py` is wrapped in try/except: it prints the traceback plus
  `*** IMAGE CASCADE FAILED ***`, destroys any orphaned Tk window, and lets the
  run continue to the report. Before this, any error inside cascade rendering
  exited `module7` with rc=1 and no `.icale.rep.pdf` at all — the cascade runs
  inside `montage_6`, well before the report is written.
- **A selected console freezes the watchdog's children.** Windows conhost
  QuickEdit pauses console output while text is selected; `_emit`'s print then
  blocks, the relay stops draining the child's pipe, and the panel/cascade
  freezes mid-print at 0% CPU with no error (dev server 2026-10-02, 10+ min,
  released by Esc). `tomwatchdog_serialized.py` now clears QuickEdit on its own
  console at startup (`_disable_quickedit`). That alone was not enough — Ctrl+A
  still selects, and froze it again the same day — so `_emit` no longer prints:
  it queues to a console-writer thread (bounded, 20000 lines; overflow dropped
  from the console only and reported, never from the log). A paused console now
  stalls nothing. Copy log text from `logs\watchdog-*.log`, not the console.
- **ICA IS deterministic.** `FastICA(..., random_state=0)` has been set
  since the `d4f522c` baseline, so re-running the same EDF on the same
  code reproduces the same metrics. Verified 2026-09-10: a dev re-run of
  `QA study A (EC)` reproduced the production server's panel on 47 of
  48 metrics to printed precision (the 48th being the Global STD fix).
  An earlier note here claimed the seed was unset — it was wrong.

## Architecture map

```
module7.py / module61.py        (entry points)
    │
    ├─ edftotextbycommandplotproc.py   (module7 mode)
    └─ edftotextbydirectoryplotproc.py (module61 GUI mode)
              │
              ▼
         edftotextbynameplotproc.py    (the workhorse — 1000 lines)
              │
              ├─ process/tfcfilters.py        (Butterworth filter bank, fs=256 hardcoded)
              ├─ process/detect_artifact.py   (40+ band detectors + ICA component screening)
              ├─ files/file_svc.py            (Excel report generation via openpyxl)
              ├─ plot/plot_svc.py             (matplotlib EEG waveform + FFT plotting)
              ├─ files/Montage_6.py           (ICA orchestration; calls dummy_gui/dummy_brain)
              │       ├─ files/Component_selector.py  (Tk component review)
              │       └─ process/Source_Localization.py  (PyVista 3D brain — used by montage 6)
              └─ files/create_report_pdf.py   (3-page PDF via reportlab + matplotlib PNG embeds)
```

## Files that should NOT be re-added to git

Stale duplicates from Dropbox sync conflicts and old manual backups,
removed in commit `8a9ca7b`. The `.gitignore` pattern `*conflicted copy*`
blocks Dropbox from re-introducing them. If you ever see one of these
appear, it's a sync mishap, not real code:

- `files/Montage_6 (Tom Collura's conflicted copy 2024-04-26).py`
- `files/edftotextbynameplotproc (Tom Collura's conflicted copy ...).py`
- `files/file_svc (Tom Collura's conflicted copy 2024-04-26).py`
- `process/detect_artifact (Tom Collura's conflicted copy ...).py`
- `files/create_report_pdf - Copy.py` / `... - Copy (2).py` / `... (3).py`

To recover content from one: `git show d4f522c:"<path>" > recovered.py`.

## Open issues (informational, not blocking)

- **PDR Burst Width sometimes NaN** — happened on `raw_136896` and
  `raw_277778`. Upstream root cause not traced; current code generally
  produces a real value once the artifact_mask contract is intact.
- **Off-by-one risk** in `range(0,n)` + `np.arange(2560*(i-1), 2560*i)`
  patterns across `detect_artifact.py` and `Montage_6.py`.
- **Hardcoded paths**: `tomwatchdog.py:54` watches `c:/inetpub/...`;
  `edftotextbycommandplotproc.py:38` uses `EC_191.out_file.icale.xlsx`.
  Anyone running on a different machine needs these to exist locally.

## Substituting a single file into production

When making a small fix to a single module:
1. Back up the production file first (e.g. `cp foo.py foo.py.bak`).
2. Confirm `diff` against the dev copy shows only your intended change.
3. Run one verification EDF through `module61.py` on production.
4. Page 1 metrics should be identical to the previous run on the same
   EDF (numerical regressions show up immediately).
5. Page 3 layout may differ — production uses older matplotlib which
   renders text positioning differently from dev's matplotlib.
