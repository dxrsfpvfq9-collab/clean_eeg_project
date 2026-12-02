import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools"))
import clinical_summary as cs  # noqa: E402

SITES = ['FP1', 'FP2', 'F7', 'F3', 'FZ', 'F4', 'F8', 'T3', 'C3', 'CZ', 'C4', 'T4', 'T5', 'P3', 'PZ', 'P4', 'T6', 'O1', 'O2']


def ctx(age=40, cond="EC", paf=10.0, paf_z=0.0, z=None, abs_alpha=None, **summary):
    z = z or {}
    cp = {s: {"abs_alpha": (abs_alpha or {}).get(s, 10.0)} for s in SITES}
    tiles = {"paf_post": {"value": paf, "z": paf_z}} if paf is not None and age is not None else {}
    return dict(label="x", age=age, cond=cond, rec="2026-01-01", cp=cp, panel=None, morph=None, dcoh=None,
                values={"paf_post": paf}, summary=dict(tiles=tiles, **summary),
                site_z={c: {s: z.get((c, s), 0.0) for s in SITES} for c in ("rel_delta", "rel_theta", "rel_alpha", "rel_beta")})


def keys(c):
    return [f["key"] for f in cs.findings(c)["main"]]


def test_normal_recording_has_no_findings_and_says_what_was_not_assessed():
    c = ctx()
    assert keys(c) == []
    txt, _, _ = cs.bottom_line(cs.findings(c), c)
    assert "epileptiform" in txt.lower()


def test_slow_pdr_by_age_z_or_by_the_8_hz_rule():
    assert keys(ctx(paf=8.4, paf_z=-2.3)) == ["pdr_slow"]
    assert keys(ctx(paf=7.6, paf_z=-0.4)) == ["pdr_slow"]          # typical for referred clients, still under 8 Hz
    assert keys(ctx(age=5, paf=7.6, paf_z=0.0)) == []              # a young child: 8 Hz rule does not apply
    assert keys(ctx(paf=None)) == ["no_pdr"]
    assert keys(ctx(paf=None, cond="EO")) == []


def test_focal_slowing_needs_a_side_difference_and_ignores_lone_f7_delta():
    assert keys(ctx(z={("rel_theta", "T3"): 3.0})) == ["focal"]
    assert keys(ctx(z={("rel_theta", "T3"): 3.0, ("rel_theta", "T4"): 2.5})) == []
    assert keys(ctx(z={("rel_delta", "F7"): 3.5})) == []           # lateral eye movement


def test_frontal_theta_is_not_called_diffuse():
    front = {("rel_theta", s): 2.5 for s in ("FP1", "FP2", "F7", "F3", "FZ", "F4", "F8")}
    f = cs.findings(ctx(z=front))["main"]
    assert [x["key"] for x in f] == ["frontal_slow"] and f[0]["title"].startswith("Frontal")
    wide = {("rel_theta", s): 2.5 for s in ("F3", "F4", "C3", "C4", "T3", "T4", "P3", "P4")}
    assert keys(ctx(z=wide)) == ["diffuse"]


def test_alpha_amplitude_asymmetry_uses_the_half_rule_eyes_closed_only():
    lop = {"O1": 40.0, "O2": 9.0}                                  # amplitude ratio 2.1
    assert keys(ctx(abs_alpha=lop)) == ["asym"]
    assert keys(ctx(abs_alpha=lop, cond="EO")) == []
    assert keys(ctx(abs_alpha={"O1": 20.0, "O2": 10.0})) == []     # 1.4: within the rule


def test_no_age_is_stated_as_a_limit():
    f = cs.findings(ctx(age=None))
    assert any(t.startswith("NO AGE") for t in f["limits"])


def _slow(prom=1.5, dominant=False, bursts=()):
    b = [dict(t0=a, t1=e, hz=3.5, ratio=7.0, share=0.7, sites=["PZ", "CZ", "P4"]) for a, e in bursts]
    tot = sum(x["t1"] - x["t0"] for x in b)
    return dict(rhythm=dict(prom=prom, hz=4.25, dominant=dominant, dominant_hz=4.25 if dominant else 10.0,
                            sites=["PZ", "CZ", "P3", "T6"], amp_uv=12.0, site_prom=prom, share=0.22),
                bursts=b, burst_s=tot, dur=600.0, burst_s_per_10min=tot, path="")


def test_a_sharp_slow_main_rhythm_is_a_finding_and_the_alpha_peak_is_not_called_normal():
    c = ctx(age=8, paf=12.8, paf_z=3.7)
    c["slow"] = _slow(prom=8.4, dominant=True, bursts=[(246.6, 251.2)])
    f = cs.findings(c)
    assert [x["key"] for x in f["main"]] == ["slow_rhythm", "slow_bursts"]
    assert not any("Posterior dominant rhythm" in t for t in f["normal"])
    assert not any("No focal or diffuse slowing" in t for t in f["normal"])


def test_a_brief_burst_is_only_a_prompt():
    c = ctx()
    c["slow"] = _slow(bursts=[(530.0, 531.6)])
    f = cs.findings(c)
    assert f["main"] == [] and [x["key"] for x in f["minor"]] == ["slow_brief"]


def test_panel_and_edf_disagreeing_on_the_rhythm_is_never_normal():
    c = ctx(paf=12.8, paf_z=1.0)
    names = ["x"] * 48
    names[5] = "Alpha Peak"
    vals = [1.0] * 48
    vals[5] = 7.2
    z = [0.0] * 48
    z[5] = -2.5
    c["panel"] = dict(names=names, values=vals, z=z)
    f = cs.findings(c)
    assert [x["key"] for x in f["main"]] == ["pdr_conflict"]
    assert not any("Posterior dominant rhythm" in t for t in f["normal"])
