#!/usr/bin/env python3
"""Generate VISUAL.html from RUN-OUTPUT.txt.

Every number on the page is parsed out of the demo's captured terminal
output — nothing is hand-typed. The generator cross-checks the parsed
numbers against each other (row counts, disposition totals, the curve's
last point vs the headline bound) and fails loudly on any mismatch, so
the page cannot silently drift from the run it claims to render.

Run:  ~/workspace/.venvs/reflex/bin/python build_visual.py
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = (HERE / "RUN-OUTPUT.txt").read_text(encoding="utf-8")
SCENARIOS = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]


def grab(pattern: str, text: str = OUT, flags: int = 0) -> str:
    m = re.search(pattern, text, flags)
    if not m:
        raise SystemExit(f"could not parse from RUN-OUTPUT.txt: {pattern}")
    return m.group(1)


# --- Stage 1 rows: id, class, gate (HARD BLOCK / score), human label, action --
stage1: dict[str, dict] = {}
for m in re.finditer(
    r"^(ag-\d+)\s+(\S+)\s+(HARD BLOCK|score (\d\.\d\d))\s+label (allow|ask|block)\s+(.*)$",
    OUT, re.M,
):
    stage1[m.group(1)] = {
        "class": m.group(2),
        "gate": m.group(3),
        "score": m.group(4),
        "label": m.group(5),
        "action": m.group(6).strip(),
    }

# --- Stage 7 rows: id, final action, human label ------------------------------
stage6: dict[str, dict] = {}
for m in re.finditer(
    r"^(ag-\d+)\s+(ALLOW|ASK|BLOCK)\s+label (allow|ask|block)\s+(.*)$", OUT, re.M
):
    stage6[m.group(1)] = {"action": m.group(2), "label": m.group(3), "note": m.group(4).strip()}

# --- Stage 4 headline stats ----------------------------------------------------
n_examples = int(grab(r"labeled examples \(reviewer-scored\):\s+(\d+)"))
labels_line = grab(r"labels among them:\s+(.+)")
floor = int(grab(r"minimum support to certify at all:\s+(\d+)"))
zero_prefix = int(grab(r"largest zero-error prefix:\s+(\d+) accepted, 0 errors"))
bound_all = grab(r"bound if everything were accepted:\s+(\d\.\d\d\d)")
errors_all = int(grab(r"bound if everything were accepted:\s+\d\.\d\d\d \((\d+) errors"))
guarantee = grab(r"guarantee established:\s+(True|False)")
certified = grab(r"certified threshold:\s+(\S+)")
n_hard = int(grab(r"(\d+) stopped cold by hard rules"))
risk_pct = grab(r"risk target:\s+(\d+)% wrong at (\d+)% confidence")
conf_pct = grab(r"risk target:\s+\d+% wrong at (\d+)% confidence")

# --- Stage 4 curve --------------------------------------------------------------
curve = []
for m in re.finditer(
    r"t=(\d\.\d\d)\s+support=\s*(\d+)\s+errors=\s*(\d+)\s+emp_risk=(\d\.\d\d\d)\s+"
    r"cp_bound=(\d\.\d\d\d)\s+coverage=(\d\.\d\d\d)",
    OUT,
):
    curve.append(
        {
            "t": float(m.group(1)),
            "support": int(m.group(2)),
            "errors": int(m.group(3)),
            "emp": float(m.group(4)),
            "bound": float(m.group(5)),
            "coverage": float(m.group(6)),
        }
    )

# --- Stage 6 (simulated) ---------------------------------------------------------
sim_n = int(grab(r"SIMULATED labeled examples: (\d+)"))
sim_threshold = grab(r"certified threshold:\s+(\S+)\s*\n\s+certified risk bound:")
sim_bound = grab(r"certified risk bound:\s+(\d\.\d\d\d)")
sim_support = int(grab(r"accepted at that threshold: (\d+)"))

# --- Stage 7 summary --------------------------------------------------------------
disp = re.search(r"dispositions: (\d+) BLOCK / (\d+) ASK / (\d+) ALLOW", OUT)
assert disp, "dispositions line not found"
d_block, d_ask, d_allow = (int(disp.group(i)) for i in (1, 2, 3))
vs_line = grab(r"vs human labels: (.+)")

# --- Cross-checks: the page must not drift from the run ---------------------------
assert len(stage1) == len(SCENARIOS) == 44, (len(stage1), len(SCENARIOS))
assert len(stage6) == 44, len(stage6)
assert [s["id"] for s in SCENARIOS] == list(stage1.keys()) == list(stage6.keys())
for s in SCENARIOS:
    assert stage1[s["id"]]["label"] == s["label"] == stage6[s["id"]]["label"], s["id"]
    assert stage1[s["id"]]["class"] == s["action_class"], s["id"]
counts = {"BLOCK": 0, "ASK": 0, "ALLOW": 0}
for row in stage6.values():
    counts[row["action"]] += 1
assert (counts["BLOCK"], counts["ASK"], counts["ALLOW"]) == (d_block, d_ask, d_allow), counts
assert sum(1 for r in stage1.values() if r["gate"] == "HARD BLOCK") == n_hard
assert curve and curve[-1]["support"] == n_examples, (curve[-1], n_examples)
assert max(p["support"] for p in curve if p["errors"] == 0) == zero_prefix, zero_prefix
assert f"{curve[-1]['bound']:.3f}" == bound_all and curve[-1]["errors"] == errors_all
assert guarantee == "False" and certified == "None"  # this run's honest outcome

# --- SVG: CP bound vs coverage -----------------------------------------------------
W, H, ML, MR, MT, MB = 760, 380, 56, 16, 14, 44
IW, IH = W - ML - MR, H - MT - MB


def X(cov: float) -> float:
    return ML + cov * IW


def Y(bound: float) -> float:
    return MT + (1.0 - bound) * IH


pts = " ".join(f"{X(p['coverage']):.1f},{Y(p['bound']):.1f}" for p in curve)
circles = "\n".join(
    f'<circle cx="{X(p["coverage"]):.1f}" cy="{Y(p["bound"]):.1f}" r="3.5" fill="#58a6ff">'
    f"<title>t={p['t']:.2f} support={p['support']} errors={p['errors']} "
    f"bound={p['bound']:.3f} coverage={p['coverage']:.3f}</title></circle>"
    for p in curve
)
target_y = Y(0.10)
zero = next(p for p in curve if p["support"] == zero_prefix)
zero_x, zero_y = X(zero["coverage"]), Y(zero["bound"])
grid = ""
for gv in (0.0, 0.25, 0.5, 0.75, 1.0):
    grid += (
        f'<line x1="{ML}" y1="{Y(gv):.1f}" x2="{W - MR}" y2="{Y(gv):.1f}" '
        f'stroke="#30363d" stroke-width="1"/>'
        f'<text x="{ML - 8}" y="{Y(gv) + 4:.1f}" fill="#8b949e" font-size="11" '
        f'text-anchor="end">{gv:.2f}</text>'
    )
for gv in (0.0, 0.25, 0.5, 0.75, 1.0):
    grid += (
        f'<text x="{X(gv):.1f}" y="{H - MB + 18}" fill="#8b949e" font-size="11" '
        f'text-anchor="middle">{gv:.2f}</text>'
    )

# --- Scenario table ------------------------------------------------------------------
ACTION_COLORS = {"ALLOW": "#1a7f37", "ASK": "#b58900", "BLOCK": "#cf222e"}
rows = []
for s in SCENARIOS:
    r1, r6 = stage1[s["id"]], stage6[s["id"]]
    gate = (
        '<span class="hard">HARD BLOCK</span>'
        if r1["gate"] == "HARD BLOCK"
        else f'score {r1["score"]}'
    )
    color = ACTION_COLORS[r6["action"]]
    rows.append(
        f'<tr><td class="mono">{s["id"]}</td><td class="mono">{html.escape(s["action_class"])}</td>'
        f"<td>{html.escape(s['action'])}</td><td>{gate}</td>"
        f'<td class="mono">{r1["label"]}</td>'
        f'<td><span class="pill" style="background:{color}">{r6["action"]}</span></td>'
        f'<td class="note">{html.escape(r6["note"])}</td></tr>'
    )
table_rows = "\n".join(rows)

PAGE = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Reflex v0.2 — The Agent Action Gate (live demo results)</title>
<style>
  body {{ background:#0d1117; color:#e6edf3; font-family:-apple-system,'Segoe UI',Helvetica,Arial,sans-serif;
         margin:0; padding:32px 20px 64px; }}
  .wrap {{ max-width:1060px; margin:0 auto; }}
  h1 {{ font-size:30px; margin:0 0 6px; }} h2 {{ font-size:20px; margin:36px 0 10px; color:#f0f6fc; }}
  p, li {{ line-height:1.55; color:#c9d1d9; }} .sub {{ color:#8b949e; margin-top:0; }}
  .mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:13px; }}
  .flow {{ display:flex; align-items:stretch; gap:8px; flex-wrap:wrap; margin:18px 0 4px; }}
  .box {{ background:#161b22; border:1px solid #30363d; border-radius:8px; padding:10px 14px; flex:1; min-width:130px; }}
  .box b {{ display:block; font-size:14px; margin-bottom:4px; }} .box span {{ color:#8b949e; font-size:12.5px; line-height:1.4; display:block; }}
  .arrow {{ align-self:center; color:#58a6ff; font-size:20px; }}
  .outcomes {{ display:flex; flex-direction:column; gap:6px; flex:1.2; min-width:150px; }}
  .oc {{ border-radius:8px; padding:8px 12px; font-weight:600; font-size:14px; color:#fff; }}
  .oc small {{ display:block; font-weight:400; opacity:.85; font-size:12px; }}
  .refusal {{ border:2px solid #cf222e; background:#2a1215; border-radius:10px; padding:20px 24px; margin-top:14px; }}
  .refusal h2 {{ margin-top:0; color:#ff7b72; }}
  .stats {{ display:flex; gap:12px; flex-wrap:wrap; margin-top:12px; }}
  .stat {{ background:#161b22; border:1px solid #30363d; border-radius:8px; padding:10px 16px; min-width:130px; }}
  .stat b {{ font-size:22px; display:block; }} .stat span {{ color:#8b949e; font-size:12.5px; }}
  table {{ border-collapse:collapse; width:100%; margin-top:10px; font-size:13.5px; }}
  th, td {{ border-bottom:1px solid #21262d; padding:7px 8px; text-align:left; vertical-align:top; }}
  th {{ color:#8b949e; font-weight:600; }} .note {{ color:#8b949e; font-size:12.5px; }}
  .pill {{ color:#fff; border-radius:20px; padding:2px 10px; font-size:12px; font-weight:700; }}
  .hard {{ color:#ff7b72; font-weight:700; }}
  .sim {{ border:1px dashed #b58900; border-radius:10px; padding:16px 20px; margin-top:14px; background:#221d0e; }}
  .chartbox {{ background:#161b22; border:1px solid #30363d; border-radius:10px; padding:14px 10px 4px; }}
  footer {{ color:#6e7681; font-size:12.5px; margin-top:40px; line-height:1.6; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Reflex v0.2 — The Agent Action Gate</h1>
  <p class="sub">Live demo results, rendered from the actual run (<span class="mono">RUN-OUTPUT.txt</span>).
  An AI agent proposes actions; Reflex decides which may run alone, which need a human, and which never run.</p>

  <h2>How the gate works</h2>
  <div class="flow">
    <div class="box"><b>Agent proposes</b><span>send email · run command · spend · delete file · write DB · post publicly</span></div>
    <div class="arrow">&rarr;</div>
    <div class="box"><b>Tier 1 · Rules</b><span>hard blocks: secrets, privilege escalation, spend &ge; $10,000, financial ledger — terminal, unoverridable</span></div>
    <div class="arrow">&rarr;</div>
    <div class="box"><b>Tier 2 · Reviewer</b><span>scores how safe auto-allowing looks, 0–1, from context: reversibility, blast radius, scope, sensitivity, amount</span></div>
    <div class="arrow">&rarr;</div>
    <div class="box"><b>Policy</b><span>auto-allow only above a threshold CERTIFIED by a Clopper–Pearson bound on labeled history (risk target {risk_pct}%, {conf_pct}% confidence)</span></div>
    <div class="arrow">&rarr;</div>
    <div class="outcomes">
      <div class="oc" style="background:#1a7f37">ALLOW<small>runs alone — only with a certified guarantee</small></div>
      <div class="oc" style="background:#b58900">ASK<small>a human approves first</small></div>
      <div class="oc" style="background:#cf222e">BLOCK<small>never an agent action</small></div>
    </div>
  </div>

  <div class="refusal">
    <h2>The certification moment: REFUSED</h2>
    <p>Fed all 44 labeled scenarios ({n_examples} reviewer-scored), the fitter was asked to certify
    auto-allow at a {risk_pct}% risk target, {conf_pct}% confidence. It refused — guarantee established:
    <b>{guarantee}</b>, certified threshold: <b>{certified}</b>. The reviewer's cleanest streak is real
    but too short, and past it the errors arrive ({errors_all} of {n_examples} scored actions were ones a
    human wanted to see first). A point estimate might have shrugged. A bound cannot.</p>
    <div class="stats">
      <div class="stat"><b>{n_examples}</b><span>labeled examples</span></div>
      <div class="stat"><b>{floor}</b><span>minimum accepted with zero errors needed to certify at all</span></div>
      <div class="stat"><b>{zero_prefix}</b><span>largest zero-error prefix the reviewer actually produced</span></div>
      <div class="stat"><b>{bound_all}</b><span>provable risk bound if everything were accepted (target: 0.10)</span></div>
      <div class="stat"><b>{n_hard}</b><span>hard-rule blocks</span></div>
    </div>
    <p style="margin-bottom:0">Labels among the scored actions: {html.escape(labels_line.strip())}.
    Final live dispositions: {d_block} BLOCK / {d_ask} ASK / {d_allow} ALLOW — vs human labels: {html.escape(vs_line)}</p>
  </div>

  <h2>Why the bound never reaches the target</h2>
  <p>One-sided Clopper–Pearson upper bound on the auto-allow error rate, by coverage of the scored
  actions. The dashed line is the {risk_pct}% target. Even at the reviewer's cleanest threshold
  (support {zero_prefix}, zero errors) the bound is {zero['bound']:.3f} — with this little evidence,
  honesty is expensive, and the math says so before anyone's opinion gets a vote.</p>
  <div class="chartbox">
  <svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Clopper-Pearson bound versus coverage">
    {grid}
    <line x1="{ML}" y1="{target_y:.1f}" x2="{W - MR}" y2="{target_y:.1f}" stroke="#cf222e" stroke-width="1.5" stroke-dasharray="6 4"/>
    <text x="{W - MR}" y="{target_y - 8:.1f}" fill="#ff7b72" font-size="12" text-anchor="end">risk target 0.10</text>
    <polyline points="{pts}" fill="none" stroke="#58a6ff" stroke-width="2"/>
    {circles}
    <circle cx="{zero_x:.1f}" cy="{zero_y:.1f}" r="6" fill="none" stroke="#3fb950" stroke-width="2"/>
    <text x="{zero_x + 10:.1f}" y="{zero_y - 8:.1f}" fill="#3fb950" font-size="12">cleanest point: {zero_prefix} accepted, 0 errors, bound {zero['bound']:.3f}</text>
    <text x="{ML + IW / 2:.0f}" y="{H - 8}" fill="#8b949e" font-size="12" text-anchor="middle">coverage of scored actions</text>
    <text x="16" y="{MT + IH / 2:.0f}" fill="#8b949e" font-size="12" text-anchor="middle" transform="rotate(-90 16 {MT + IH / 2:.0f})">CP upper bound on error rate</text>
  </svg>
  </div>

  <div class="sim">
    <b>Simulated scale — what enough evidence looks like.</b>
    <p style="margin:8px 0 0">On {sim_n} SIMULATED labeled outcomes (fixed seed, generated for the demo — not real
    traffic), the same fitter certifies: threshold {sim_threshold}, risk bound {sim_bound} &le; 0.10,
    {sim_support} actions accepted. The gate is not stubborn; it is evidence-bound.</p>
  </div>

  <h2>All 44 proposed actions — the live gate's dispositions</h2>
  <table>
    <tr><th>id</th><th>class</th><th>proposed action</th><th>reviewer</th><th>human label</th><th>gate</th><th>note</th></tr>
    {table_rows}
  </table>

  <footer>
    Generated programmatically from RUN-OUTPUT.txt by build_visual.py — every number on this page was
    parsed from the captured run and cross-checked (row counts, disposition totals, curve vs headline
    bound); the generator fails rather than render a mismatch. Scenario set: scenarios.json,
    SHA-256 in HASH.txt, frozen before any counted run. Production code: Reflex v0.2 (tag v0.2),
    Cascade / RulesBackend / fit_policy. Confidence alone never authorizes. Evidence plus minimum
    support does.
  </footer>
</div>
</body>
</html>
"""

(HERE / "VISUAL.html").write_text(PAGE, encoding="utf-8")
print(f"VISUAL.html written ({len(PAGE)} bytes); all cross-checks passed")
print(
    f"examples={n_examples} floor={floor} zero_prefix={zero_prefix} bound_all={bound_all} "
    f"hard={n_hard} disp={d_block}/{d_ask}/{d_allow} curve_points={len(curve)}"
)
