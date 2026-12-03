"""Write every number the report needs into report/tables/*.tex, straight from results/ and ERRORS.csv,
so the tables always match the results files (Step 6 marks). Run from the repo root after all runs:

    python report/make_tables.py --gpu-hours 3.4      # GPU-hours of the A2 training, from MODEL_CARD.md

Files written (each is \\input by report/parts/*.tex; a missing file shows a red TODO instead):
    tables/table_2x2_dev.tex   rows of the 4-version table (harness.summarize --latex)
    tables/effects_dev.tex     memory / training / interaction effects with 95% CI
    tables/cost_dev.tex        latency p50/p95, tokens/turn per version, plus training GPU-hours
    tables/ablation_dev.tex    memory budget ablation rows (G10ABL128, G10ABL256, default 768)
    tables/errors.tex          E1..E8 counts per version from ERRORS.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "report" / "tables"
CONFIGS = ["M0+A0", "M1+A0", "M0+A2", "M1+A2"]


def summarize(group: str, split: str) -> tuple[list[str], list[str]]:
    """Table rows and effect lines printed by harness.summarize --latex (empty if no results)."""
    p = subprocess.run([sys.executable, "-m", "harness.summarize", "--group", group, "--split", split, "--latex"],
                       cwd=ROOT, capture_output=True, text=True)
    if p.returncode:
        return [], []
    lines = p.stdout.splitlines()
    rows = [l for l in lines if l.rstrip().endswith("\\\\")]
    effects = [l.lstrip("%").strip() for l in lines if "effect" in l or "interaction" in l]
    return rows, effects


def run_summaries(group: str, split: str) -> dict[str, list[dict]]:
    out = {}
    for c in CONFIGS:
        for fp in sorted((ROOT / "results").glob(f"{group}_{c}_{split}_s*.json")):
            m = json.loads(fp.read_text())
            if "MOCK" in m.get("warning", ""):
                print(f"WARNING: {fp.name} is a mock run; it must not be submitted")
            s = m.get("summary") or from_preds(fp.with_name(fp.name[:-5] + ".pred.jsonl"))
            if s:
                out.setdefault(c, []).append(s)
    return out


def from_preds(fp: Path) -> dict:
    """Cost of a run with no gold answers (secret test): every turn's tokens and latency are in .pred.jsonl."""
    if not fp.exists():
        return {}
    rows = [json.loads(l) for l in fp.read_text(encoding="utf-8").splitlines() if l.strip()]
    lat = sorted(r["latency_ms"] for r in rows)
    return {"tokens_per_turn": mean(r["tokens_in"] + r["tokens_out"] for r in rows), "latency_p50_ms": lat[len(lat) // 2],
            "latency_p95_ms": lat[min(len(lat) - 1, int(0.95 * len(lat)))]} if rows else {}


def write(name: str, text: str):
    (OUT / name).write_text(text, encoding="utf-8")
    print("wrote", OUT / name)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--group", default="G10")
    a.add_argument("--split", default="dev")
    a.add_argument("--gpu-hours", default=None, help="A2 training GPU-hours (MODEL_CARD.md)")
    a = a.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    tag = a.split

    rows, effects = summarize(a.group, a.split)
    if rows:
        write(f"table_2x2_{tag}.tex", "\n".join(rows) + "\n")
    if len(effects) == 3:
        mem, trn, inter = (e.split(":", 1)[1].strip().replace("95% CI", "95\\% CI") for e in effects)
        write(f"effects_{tag}.tex", f"Memory effect (M1): {mem}. Training effect (A2): {trn}. Interaction: {inter}.\n")

    runs = run_summaries(a.group, a.split)
    if runs:
        gpu = a.gpu_hours or "\\todo{GPU-h}"
        lines = []
        for c in CONFIGS:
            s = runs.get(c)
            if not s:
                continue
            p50, p95 = mean(x["latency_p50_ms"] for x in s), mean(x["latency_p95_ms"] for x in s)
            tok = mean(x["tokens_per_turn"] for x in s)
            lines.append(f"{c} & {p50:.0f} & {p95:.0f} & {tok:.0f} & {len(s)} & {gpu if c.endswith('A2') else 0} \\\\")
        write(f"cost_{tag}.tex", "\n".join(lines) + "\n")

    # Ablation: the G10ABL* groups have no M0+A0 of their own, so harness.summarize would give them full
    # efficiency marks. Score them with the SAME baseline tokens (G10 M0+A0) and bootstrap as the main table.
    sys.path.insert(0, str(ROOT))
    from harness.common import load_config
    from harness.metrics import aggregate
    from harness.summarize import load, summarize_config
    import random
    w = load_config()["scoring"]["weights"]
    main_data = load(a.group, a.split)
    base = main_data.get("M0+A0")
    base_tok = sum(aggregate(r, w)["tokens_per_turn"] for r in base.values()) / len(base) if base else None
    variants = [("128", load(f"{a.group}ABL128", a.split).get("M1+A0")),
                ("256", load(f"{a.group}ABL256", a.split).get("M1+A0")),
                ("768 (default)", main_data.get("M1+A0"))]
    variants = [(lbl, d) for lbl, d in variants if d]
    if variants:
        rng = random.Random(0)
        sess = sorted({r["session_id"] for _, d in variants for rows in d.values() for r in rows})
        picks = [[rng.choice(sess) for _ in sess] for _ in range(1000)]
        abl = []
        for lbl, d in variants:
            pt, ci, _ = summarize_config(d, w, base_tok, picks)
            f = lambda m: f"{pt[m]:.2f} [{ci[m][0]:.2f}, {ci[m][1]:.2f}]"
            abl.append(f"{lbl} & {f('score')} & {f('memory_recall')} & {pt['tokens_per_turn']:.0f} & {len(d)} \\\\")
        write(f"ablation_{tag}.tex", "\n".join(abl) + "\n")
        if base_tok is None:
            print("WARNING: no G10 M0+A0 results yet, so ablation scores use full efficiency marks")

    # Behaviour on this split from the prediction files and cite_check spans (works without gold answers)
    sys.path.insert(0, str(ROOT / "dashboard"))
    from make_dashboard import load as dash_load
    beh, _ = dash_load(a.group, a.split)
    if beh:
        def pct(c, k):
            v = [s[k] for s in beh.get(c, []) if k in s]
            return f"{100 * mean(v):.1f}\\%" if v else "n/a"
        parts = [f"{c} {pct(c, 'caught_rate')} / {pct(c, 'invalid_json_rate')} / {pct(c, 'abstain_rate')}"
                 for c in CONFIGS if c in beh]
        write(f"behaviour_{tag}.tex", "Share of turns blocked by the citation monitor / reply not valid JSON / "
              "reply ``I am not sure'' (blocked turns included): " + "; ".join(parts) + ".\n")

    err_fp = ROOT / "ERRORS.csv"
    if err_fp.exists():
        counts = {c: Counter() for c in CONFIGS}
        for r in csv.DictReader(open(err_fp, encoding="utf-8")):
            if r["config"] in counts:
                counts[r["config"]][r["code"].strip()] += 1
        total = sum(sum(c.values()) for c in counts.values())
        write("errors.tex", "\n".join(
            f"{c} & " + " & ".join(str(counts[c][f"E{i}"]) for i in range(1, 9)) + " \\\\" for c in CONFIGS) + "\n")
        if total != 60:
            print(f"WARNING: ERRORS.csv has {total} labelled rows for the 4 versions; the assignment asks for 60")


if __name__ == "__main__":
    main()
