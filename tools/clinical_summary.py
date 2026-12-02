"""One-page Clinical EEG Summary: what in this recording is likely to matter to a clinician.

It adds no new measurement. It reads what the other outputs already found -- the EDF measures and
per-site maps (tools/edf_report.py), the Brain Panel, the ICA sources, the rhythm shapes and the
directed connectivity -- and puts the result in the order and the words of a clinical EEG reading:
posterior dominant rhythm, focal and diffuse slowing, asymmetry, fast activity, state, then what is
normal, what limits the reading and what was NOT assessed.

    written by edf_report.py:   py tools/edf_report.py <edf> --clinical <out.pdf>

Rules (all judgement, none fitted to an outcome; each is stated on the page as its evidence):
  PDR slow        posterior alpha peak z <= -2 for age, or under 8 Hz at age 8+ (the usual clinical
                  criterion; the age-referred z alone misses most reader-called slowing because the
                  reference is itself a referred population)
  no PDR          eyes closed and no posterior peak found
  focal slowing   a homologous pair (F3/F4, C3/C4, P3/P4, O1/O2, F7/F8, T3/T4, T5/T6) differs by
                  >= 2 z in relative delta or theta, and the higher side is itself >= 2 z.
                  F7/F8 delta alone is not counted (lateral eye movement).
  diffuse slowing relative theta >= 2 z at 6+ sites, or delta >= 2 z at 6+ sites outside
                  Fp1/Fp2/F7/F8, AND spread over 3+ of frontal / central / temporal / posterior;
                  otherwise it is named by where it is (e.g. frontal), 4 sites minimum. Seven
                  frontal sites alone were first called "diffuse", which a reader would not.
  alpha asymmetry eyes closed: posterior alpha amplitude on one side under half the other
                  (O1/O2, P3/P4 or T5/T6) -- the conventional 50% criterion
  excess fast     21-30 Hz z >= 2, or relative beta >= 2 z at 4+ sites
  low alpha       eyes closed: posterior relative alpha z <= -2
  slow rhythm     tools/slow_events.py: a sharp 3-6 Hz peak in the posterior spectrum (its cut-off by
                  condition) that is also larger than any alpha peak. When it fires, the 7-13 Hz peak
                  is NOT listed as the posterior dominant rhythm.
  slow bursts     tools/slow_events.py: seconds of 2.5-6 Hz bursts per 10 minutes over its cut-off;
                  the strongest burst is drawn on the page.
  PDR conflict    the Brain Panel's alpha peak and the EDF's differ by 2 Hz or more: the rhythm is
                  reported as uncertain, never as normal (this page once listed 12.8 Hz as a normal
                  feature while the panel read 7.2 Hz and the true main rhythm was 4.2 Hz).
Nothing here detects epileptiform discharges, and the page says so every time.
"""
import textwrap

import numpy as np

PAIRS = [("F3", "F4", "frontal"), ("C3", "C4", "central"), ("P3", "P4", "parietal"), ("O1", "O2", "occipital"),
         ("F7", "F8", "anterior temporal"), ("T3", "T4", "mid temporal"), ("T5", "T6", "posterior temporal")]
EYE_SITES = ("FP1", "FP2", "F7", "F8")
REGIONS = {"frontal": ("FP1", "FP2", "F7", "F3", "FZ", "F4", "F8"), "central": ("C3", "CZ", "C4"),
           "temporal": ("T3", "T4", "T5", "T6"), "posterior": ("P3", "PZ", "P4", "O1", "O2")}
SEEN_WITH = {
    "slow_rhythm": "a slowed background rhythm (diffuse dysfunction, medication, immaturity), drowsiness, a rhythmic "
                   "theta variant, or rhythmic movement artifact; the tracing decides which",
    "slow_bursts": "drowsiness (commonest, above all in children), hyperventilation, intermittent rhythmic slow activity; "
                   "confirm each on the tracing and exclude movement",
    "pdr_conflict": "a weak or absent posterior rhythm, or two rhythms; read the frequency from the tracing",
    "pdr_slow": "diffuse cerebral dysfunction of any cause (toxic-metabolic, medication, degenerative), drowsiness",
    "no_pdr": "drowsiness, eyes not fully closed, anxiety or tension, a low-voltage variant; also diffuse dysfunction",
    "focal": "a structural or functional lesion under that region; confirm on the raw tracing and exclude artifact",
    "diffuse": "drowsiness, sedating medication, toxic-metabolic or degenerative conditions; non-specific",
    "regional": "drowsiness or a regional disturbance; non-specific at this extent",
    "frontal_slow": "drowsiness, eye movement reaching the frontal sites, sedating medication, attention complaints",
    "asym": "a lesion on the lower-amplitude side, a skull defect on the higher side, or electrode placement",
    "fast": "benzodiazepines or barbiturates, muscle tension, anxiety or hyperarousal",
    "low_alpha": "drowsiness, anxiety or tension, older age",
    "drowsy": "a drowsy recording weakens every other finding here, slowing above all",
    "sources": "descriptive only; no clinical correlate has been established for it",
    "tbr": "drowsiness and attention problems; does not identify ADHD in an individual",
    "panel": "the panel compares with adults, eyes closed; many rows move together",
    "fasym": "a research marker of mood; not validated for clinical use",
}


def _panel_groups(panel):
    """{group label: (n out of range, size)} and the Alpha Peak row's (value, z), or (None, None)."""
    if not panel:
        return None, None
    from process.discriminant import GROUP_INDEXES, GROUP_LABEL
    z = [np.nan if v is None else v for v in panel["z"]]
    if panel["values"][1] is not None and abs(panel["values"][1] - 1000) < 1e-6:
        z[1] = np.nan                                  # the pre-fix Global STD row
    groups = {GROUP_LABEL.get(g, g.capitalize()): (int(sum(1 for i in ix if np.isfinite(z[i]) and abs(z[i]) >= 2)), len(ix))
              for g, ix in GROUP_INDEXES.items()}
    peak = None
    for i, n in enumerate(panel["names"]):
        if "alpha peak" in str(n).lower():
            peak = (panel["values"][i], panel["z"][i])
    return groups, peak


def findings(ctx):
    """ctx -> dict(main=[...], minor=[...], normal=[...], limits=[...]). Each finding is
    dict(key, title, evidence=[...], seen)."""
    S, cp, age, cond = ctx["summary"], ctx["cp"], ctx["age"], ctx["cond"]
    tiles = S.get("tiles") or {}
    sz = ctx["site_z"]                                 # {column: {site: z}}
    ec = cond != "EO"
    main, minor, normal, limits = [], [], [], []
    groups, panel_peak = _panel_groups(ctx.get("panel"))
    morph, dcoh = ctx.get("morph"), ctx.get("dcoh")

    def tile(k):
        """(value, z): the value straight from the EDF (present even without an age), z when scored."""
        v = ctx["values"].get(k)
        v = None if v is None or not np.isfinite(v) else float(v)
        return v, (tiles.get(k) or {}).get("z")

    def add(where, key, title, evidence):
        where.append(dict(key=key, title=title, evidence=[e for e in evidence if e], seen=SEEN_WITH.get(key, "")))

    # ---- slow dominant rhythm and slow bursts (straight from the EDF)
    slow = ctx.get("slow")
    slow_r = slow_b = False
    if slow:
        import slow_events
        slow_r, slow_b = slow_events.calls(slow, cond)
        rh, bu = slow["rhythm"], slow["bursts"]
        if slow_r:
            add(main, "slow_rhythm", f"Sharp slow rhythm at {rh['hz']:.1f} Hz" + (", the main rhythm of the recording" if rh["dominant"] else ""),
                [f"{rh['prom']:.1f} times its neighbouring frequencies and {100 * rh['share']:.0f}% of posterior power; largest at {', '.join(rh['sites'])}",
                 "about 1 in 70 recordings of the database has a slow peak this sharp",
                 "in the database, recordings flagged this way were NOT more often described as slow by the reader (0 of 16), so this is a prompt to look, not a finding"])
        if slow_b:
            b0 = bu[0]
            add(main, "slow_bursts", f"Intermittent slow bursts: {len(bu)} burst{'s' if len(bu) != 1 else ''}, {slow['burst_s']:.0f} s in all",
                ["; ".join(f"{b['t0']:.0f}-{b['t1']:.0f} s at {b['hz']:.1f} Hz, {b['ratio']:.0f}x background ({', '.join(b['sites'][:3])})" for b in bu[:3]),
                 f"the strongest is drawn below ({b0['t0']:.0f}-{b0['t1']:.0f} s); about 1 in 40 recordings has this much",
                 None if slow_r else "in the database, recordings flagged this way were NOT more often described as slow by the reader (0 of 16), so this is a prompt to look, not a finding"])
        elif bu:
            add(minor, "slow_brief", "Brief slow burst" + ("s" if len(bu) != 1 else "") + " to check on the tracing: "
                + "; ".join(f"{b['t0']:.0f}-{b['t1']:.0f} s at {b['hz']:.1f} Hz ({', '.join(b['sites'][:2])})" for b in bu[:3]), [])

    # ---- posterior dominant rhythm
    paf, paf_z = tile("paf_post")
    post = [r for r in (morph["rhythms"] if morph else []) if r["where"] == "posterior" and r["alpha"]]
    src_note = f"ICA posterior source at {post[0]['hz']:.1f} Hz" if post else None
    pan_note = (f"Brain Panel alpha peak {panel_peak[0]:.1f} Hz (z {panel_peak[1]:+.1f}, adult eyes-closed reference)"
                if panel_peak and panel_peak[0] is not None and panel_peak[1] is not None else None)
    if paf is None or not np.isfinite(paf):
        if ec:
            add(main, "no_pdr", "No clear posterior dominant rhythm (eyes closed)",
                ["no peak stands above the background at O1, O2, P3, P4, Pz", src_note, pan_note])
        else:
            normal.append("No posterior alpha peak with eyes open, which is expected.")
    elif slow_r and slow["rhythm"]["dominant"]:
        add(minor, "pdr_other", f"A smaller peak at {paf:.1f} Hz is also present; it is not the main rhythm", [])
    elif (panel_peak and panel_peak[0] is not None and 3 <= panel_peak[0] <= 14 and abs(panel_peak[0] - paf) >= 2.0 and not (age is not None and age >= 8 and paf < 8.0)
          and not (paf_z is not None and paf_z <= -2)):
        add(main, "pdr_conflict", f"Posterior rhythm frequency uncertain: {paf:.1f} Hz or {panel_peak[0]:.1f} Hz",
            [f"EDF analysis {paf:.1f} Hz" + (f" (z {paf_z:+.1f} for age {age})" if paf_z is not None and age is not None else ""),
             pan_note, src_note])
    else:
        slow_z = paf_z is not None and paf_z <= -2
        slow_abs = age is not None and age >= 8 and paf < 8.0
        zt = f" (z {paf_z:+.1f} for age {age})" if paf_z is not None and age is not None else ""
        if slow_z or slow_abs:
            why = " and ".join(w for w in ("under 8 Hz" if slow_abs else "", "low for age" if slow_z else "") if w)
            add(main, "pdr_slow", f"Posterior dominant rhythm slow: {paf:.1f} Hz", [f"{paf:.1f} Hz{zt}: {why}", src_note, pan_note])
        else:
            fast = paf_z is not None and paf_z >= 2
            normal.append(f"Posterior dominant rhythm {paf:.1f} Hz{zt}" + (", fast for age." if fast else ", within range."))

    # ---- focal slowing
    focal = {}
    for a, b, name in PAIRS:
        for col, band in (("rel_delta", "delta"), ("rel_theta", "theta")):
            za, zb = sz[col].get(a), sz[col].get(b)
            if za is None or zb is None:
                continue
            hi_site, hi, lo = (a, za, zb) if za >= zb else (b, zb, za)
            if hi - lo >= 2 and hi >= 2:
                if band == "delta" and a in EYE_SITES and not (sz["rel_theta"].get(hi_site, 0) >= 2):
                    continue
                focal.setdefault((("left" if hi_site == a else "right"), name), []).append(
                    f"{band} at {hi_site} z {hi:+.1f} against {b if hi_site == a else a} z {lo:+.1f}")
    for (side, name), ev in focal.items():
        add(main, "focal", f"Possible focal slowing, {side} {name}", ["; ".join(ev),
            (f"Brain Panel focal group: {groups['Focal'][0]} of {groups['Focal'][1]} rows out of range" if groups else None)])

    # ---- diffuse / regional slowing
    th = [s for s, z in sz["rel_theta"].items() if z >= 2]
    de = [s for s, z in sz["rel_delta"].items() if z >= 2 and s not in EYE_SITES]
    n_slow = max(len(th), len(de))
    tbr, tbr_z = tile("tbr_cz")
    if n_slow >= 4:
        which = "theta" if len(th) >= len(de) else "delta"
        sites = th if which == "theta" else de
        regs = [r for r, members in REGIONS.items() if any(x in members for x in sites)]
        diffuse = n_slow >= 6 and len(regs) >= 3
        frontal_only = regs == ["frontal"]
        add(main, "diffuse" if diffuse else "frontal_slow" if frontal_only else "regional",
            ("Diffuse" if diffuse else " and ".join(regs).capitalize()) + f" excess slow activity ({which})",
            [f"relative {which} at or above 2 z at {len(sites)} sites ({', '.join(sites[:8])})",
             (f"theta/beta at Cz z {tbr_z:+.1f}" if tbr_z is not None and tbr_z >= 1.5 else None),
             ("the posterior rhythm is not slow, which makes drowsiness the commonest explanation"
              if not any(x["key"] in ("pdr_slow", "no_pdr") for x in main) else None),
             (f"Brain Panel diffuse group: {groups['Diffuse'][0]} of {groups['Diffuse'][1]} rows out of range" if groups else None)])
    elif tbr_z is not None and tbr_z >= 2:
        add(minor, "tbr", f"Theta/beta ratio at Cz high for age ({tbr:.1f}, z {tbr_z:+.1f})", [])

    # ---- posterior alpha amplitude asymmetry (eyes closed)
    if ec:
        for a, b, name in (("O1", "O2", "occipital"), ("P3", "P4", "parietal"), ("T5", "T6", "posterior temporal")):
            if a in cp and b in cp and cp[a].get("abs_alpha") and cp[b].get("abs_alpha"):
                ra = float(np.sqrt(cp[a]["abs_alpha"] / cp[b]["abs_alpha"]))        # amplitude, left / right
                if ra >= 2 or ra <= 0.5:
                    low = b if ra >= 2 else a
                    add(main, "asym", f"Posterior alpha amplitude asymmetry, lower on the {'right' if low == b else 'left'}",
                        [f"{name}: alpha amplitude at {low} is {100 * min(ra, 1 / ra):.0f}% of the other side"])
                    break

    # ---- fast activity
    hb, hb_z = tile("rel_hibeta_mean")
    be = [s for s, z in sz["rel_beta"].items() if z >= 2]
    if (hb_z is not None and hb_z >= 2) or len(be) >= 4:
        muscle = "muscle" in (S.get("quality") or "")
        add(main, "fast", "Excess fast activity",
            [(f"21-30 Hz {hb:.1f}% of power (z {hb_z:+.1f})" if hb_z is not None else None),
             (f"relative beta at or above 2 z at {len(be)} sites ({', '.join(be[:8])})" if be else None),
             ("muscle activity was flagged in this recording, so some of this may not be cerebral" if muscle else None)])

    # ---- alpha amount
    ra_, ra_z = tile("rel_alpha_post")
    if ec and ra_z is not None and ra_z <= -2:
        add(main, "low_alpha", "Sparse posterior alpha for age (eyes closed)", [f"{ra_:.0f}% of posterior power (z {ra_z:+.1f})"])

    # ---- state
    dr = S.get("drowsy")
    if dr and dr.get("possible"):
        add(main, "drowsy", "Possible drowsiness during the recording",
            ["time-resolved model in the top third of scores; readers noted drowsiness in about 3 of 4 such recordings",
             (f"Brain Panel state-shift group: {groups['State Shift'][0]} of {groups['State Shift'][1]} rows out of range"
              if groups and groups.get('State Shift', (0, 1))[0] * 2 >= groups['State Shift'][1] else None)])
    elif dr and ec:
        normal.append("No clear signs of drowsiness (this does not rule it out).")

    # ---- descriptive / uncertain
    ap = S.get("atyp_pctile")
    if ap is not None and ap >= 95:
        add(minor, "sources", f"Unusual mix of ICA sources for age ({ap:.0f}th percentile)", [])
    fa, fa_z = tile("alpha_asym_f4f3")
    if fa_z is not None and abs(fa_z) >= 2:
        add(minor, "fasym", f"Frontal alpha asymmetry ({'more on the right' if fa_z > 0 else 'more on the left'}, z {fa_z:+.1f})", [])
    if groups:
        n_oob = sum(v[0] for v in groups.values())
        worst = sorted(((v[0] / v[1], k, v) for k, v in groups.items() if v[0]), reverse=True)[:3]
        txt = f"Brain Panel: {n_oob} of 48 rows out of range" + ("; " + ", ".join(f"{k} {v[0]}/{v[1]}" for _f, k, v in worst) if worst else "")
        if n_oob >= 8:
            add(minor, "panel", txt, [])
        else:
            normal.append(txt + ".")

    # ---- normal / benign
    mu = morph and morph.get("mu")
    if mu and mu["call"] in ("Probable", "Possible"):
        normal.append(f"{mu['call']} mu rhythm, {mu['hz']:.1f} Hz, {' and '.join(mu['sides'])} central: a normal variant.")
    if not any(f["key"] in ("focal", "diffuse", "regional", "frontal_slow", "slow_rhythm", "slow_bursts") for f in main):
        normal.append("No focal or diffuse slowing by the per-site measures"
                      + (", no sharp slow rhythm and no slow bursts." if slow else "."))
    if dcoh is not None:
        from directed_coherence import flows
        n = len({(f[2]["rank"], f[3]["rank"]) for f in flows(dcoh)})
        normal.append(f"Directed connectivity between sources: {n} flow(s); descriptive, no reference range.")

    # ---- limits
    if age is None:
        limits.append("NO AGE was given: nothing is compared with age, so most findings above cannot be made.")
    elif age < 4 or age > 85:
        limits.append(f"Age {age} is outside the reference (4 to 85): z-scores are extrapolated.")
    grade = S.get("grade")
    if grade and grade != "Good":
        limits.append(f"Recording quality {grade.lower()}: {S.get('quality')}.")
    bp = S.get("brain_pct")
    if bp is not None and bp < 50:
        limits.append(f"Only {bp:.0f}% of the signal was kept as brain sources; source results are uncertain.")
    if cond == "EO":
        limits.append("Eyes open: alpha measures are expected to be low; the Brain Panel reference is eyes closed.")
    if cond not in ("EC", "EO"):
        limits.append("Condition (eyes open or closed) not given; the eyes-closed reference was used.")
    if not ctx.get("panel"):
        limits.append("No Brain Panel was available for this recording.")
    limits.append("The reference is other clients referred for screening, not a healthy population: "
                  "'within range' means typical of referred clients of that age.")
    return dict(main=main, minor=minor, normal=normal, limits=limits)


def bottom_line(f, ctx):
    main = f["main"]
    if ctx["age"] is None and not main:
        return "No age was given, so the recording could not be compared with its age group.", "#555", "#f0f0f0"
    if not main:
        return ("No likely clinically relevant abnormality on the measures available. "
                "This does not exclude epileptiform activity, which is not assessed."), "#1b6e2a", "#edf5ee"
    names = [x["title"].split(":")[0].split(",")[0].lower() for x in main]
    only_state = all(x["key"] in ("drowsy", "low_alpha", "pdr_conflict", "slow_rhythm", "slow_bursts") for x in main)
    txt = (f"{len(main)} finding{'s' if len(main) != 1 else ''} for the reader to confirm on the tracing: "
           + "; ".join(names[:4]) + ("; and more" if len(names) > 4 else "") + ".")
    return txt, ("#8a5a00" if only_state else "#b3261e"), ("#fbf3e4" if only_state else "#fbeeed")


def page(pdf, ctx, stamp=None):
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    f = findings(ctx)
    fig = plt.figure(figsize=(8.5, 11))
    L, R = 0.07, 0.93
    fig.text(L, 0.955, "Clinical EEG Summary", fontsize=19, fontweight="bold", color="#1a1a1a")
    cond = {"EC": "Eyes closed", "EO": "Eyes open"}.get(ctx["cond"], "Condition not given")
    fig.text(L, 0.932, ctx["label"][:80], fontsize=9.5, color="#444")
    fig.text(L, 0.916, f"Age {ctx['age'] if ctx['age'] is not None else 'not given'}   ·   {cond}   ·   "
             f"Recorded {ctx.get('rec') or 'date unknown'}", fontsize=9.5, color="#444")
    txt, col, bg = bottom_line(f, ctx)
    lines = textwrap.wrap(txt, 92)
    h = 0.030 + 0.019 * len(lines)
    y = 0.895
    fig.patches.append(FancyBboxPatch((L, y - h), R - L, h, boxstyle="round,pad=0.004,rounding_size=0.006",
                                      transform=fig.transFigure, facecolor=bg, edgecolor="none"))
    fig.text(L + 0.012, y - 0.012, "\n".join(lines), fontsize=11, fontweight="bold", color=col, va="top", linespacing=1.35)
    y -= h + 0.028

    def head(t):
        nonlocal y
        y -= 0.012
        fig.text(L, y, t, fontsize=11.5, fontweight="bold", color="#1a1a1a")
        fig.add_artist(plt.Line2D([L, R], [y - 0.007, y - 0.007], color="#bbb", lw=0.6))
        y -= 0.020

    def para(t, size=8.6, color="#333", indent=0.0, width=118, gap=0.004, style="normal", weight="normal"):
        nonlocal y
        w = textwrap.wrap(t, int(width - indent * 130)) or [""]
        fig.text(L + indent, y, "\n".join(w), fontsize=size, color=color, va="top", linespacing=1.3, style=style, fontweight=weight)
        y -= 0.0142 * (size / 8.6) * len(w) + gap

    head("Likely clinically relevant findings")
    if not f["main"]:
        para("None by the rules used here (posterior rhythm, focal and diffuse slowing, asymmetry, fast activity, state).")
    budget = 0.40                                         # keep room for the lower sections
    for k, x in enumerate(f["main"], 1):
        if y < budget:
            para(f"... and {len(f['main']) - k + 1} more, see the full report.", color="#666")
            break
        para(f"{k}.  {x['title']}", size=9.6, color="#111", weight="bold", gap=0.002)
        for e in x["evidence"][:4]:
            para("• " + e, indent=0.022, gap=0.001)
        if x["seen"]:
            para("Commonly seen with: " + x["seen"] + ".", indent=0.022, color="#666", style="italic", size=8.2)
        y -= 0.006
    slow = ctx.get("slow")
    tight = False
    if slow and any(x["key"] == "slow_bursts" for x in f["main"]) and y > 0.50:
        try:
            import slow_events
            ax = fig.add_axes([L + 0.035, y - 0.150, R - L - 0.04, 0.150])
            slow_events.draw_burst(ax, slow, slow["bursts"][0])
            y -= 0.190
            tight = True
        except Exception as exc:                      # the picture is an extra
            print("burst tracing not drawn:", exc)
    if f["minor"]:
        y -= 0.004
        head("Of uncertain significance")
        for x in f["minor"][:(2 if tight else 4)]:
            para("• " + x["title"] + (" — " + x["seen"] + "." if x["seen"] else ""), gap=0.002)
    y -= 0.008
    head("Normal or benign features")
    for t in f["normal"][:(3 if tight else 7)] or ["None recorded."]:
        para("• " + t, gap=0.002)
    y -= 0.008
    head("What limits this reading")
    for t in (f["limits"][-1:] if tight else f["limits"][:6]):
        para("• " + t, gap=0.002, color="#8a5a00" if t.startswith("NO AGE") else "#333")
    y -= 0.008
    head("Not assessed")
    para("Epileptiform discharges (spikes, sharp waves, spike-and-wave), sleep spindles and K complexes, reactivity to "
         "eye opening, and responses to hyperventilation or photic stimulation. Nothing on this page speaks to them. "
         "A normal summary does not exclude a seizure disorder.", color="#8a5a00")
    fig.text(L, 0.045, "\n".join(textwrap.wrap(
        "Drawn from the EDF Analysis Report, the Brain Panel, the ICA sources and the rhythm and connectivity pages of this "
        "recording; no new measurement. Rules are fixed thresholds, not a trained classifier, and have not been validated "
        "against clinical outcomes. Screening information for a qualified practitioner who reads the tracing; not a diagnosis.",
        135)), fontsize=6.8, color="#666", va="bottom", linespacing=1.3)
    if stamp:
        stamp(fig)
    pdf.savefig(fig)
    plt.close(fig)
    return f
