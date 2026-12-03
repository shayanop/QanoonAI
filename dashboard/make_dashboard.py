"""Step 4 dashboard: the four versions side by side on score, tokens, speed and wrong citations.

    python dashboard/make_dashboard.py --group G10                  # dev and test
    python dashboard/make_dashboard.py --group G10MOCK --splits dev  # try it on mock runs

One PNG per split (dashboard/dashboard_<split>.png): bars are the mean over the seeds found, error bars
are the min-max range over seeds, n = number of seeds. Versions with no results are left out instead of
drawn as 0. The secret test has no answers, so its runs have no score: for that split the panels that
need answers are marked n/a and tokens/latency are computed from the .pred.jsonl files.
"""
import argparse
import json
import sys
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ["M0+A0", "M1+A0", "M0+A2", "M1+A2"]
COLORS = {"M0+A0": "#9e9e9e", "M1+A0": "#4c78a8", "M0+A2": "#f58518", "M1+A2": "#54a24b"}
METRICS = [("score", "Composite score (0-100)"), ("tokens_per_turn", "Tokens per turn"),
           ("latency_p50_ms", "Latency p50 (ms)"), ("caught_rate", "Turns blocked by cite_check (ungrounded citation)"),
           ("invalid_json_rate", "Replies that were not valid JSON (E8)"), ("abstain_rate", "Turns answered 'I am not sure'")]
RATES = {"caught_rate", "invalid_json_rate", "abstain_rate"}


def from_preds(pred_fp: Path) -> dict:
    """Per-turn numbers every run has, with or without gold answers (the secret test has none)."""
    rows = [json.loads(l) for l in pred_fp.read_text(encoding="utf-8").splitlines() if l.strip()] if pred_fp.exists() else []
    if not rows:
        return {}
    lat = sorted(r["latency_ms"] for r in rows)
    return {"tokens_per_turn": mean(r["tokens_in"] + r["tokens_out"] for r in rows), "latency_p50_ms": lat[len(lat) // 2],
            "invalid_json_rate": mean(0 if r["answer"].get("parse_ok", True) else 1 for r in rows),
            "abstain_rate": mean(1 if r["answer"].get("abstain") else 0 for r in rows)}


def caught_rate(run_id: str):
    """Share of turns where the citation monitor found an ungrounded citation and blocked the answer (from the
    cite_check spans). The results' ungrounded_rate is measured AFTER the monitor, so it hides what was caught."""
    fp = ROOT / "traces" / f"{run_id}.jsonl"
    if not fp.exists():
        return None
    flags = [json.loads(l)["attributes"].get("n_ungrounded", 0) for l in fp.read_text(encoding="utf-8").splitlines()
             if '"name": "cite_check"' in l]
    return mean(1 if n else 0 for n in flags) if flags else None


def estimated_scores(group: str) -> dict:
    """Secret test has no answers: use scripts/estimate_scores.py (172 corpus-checkable sessions), if available."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from estimate_scores import estimate
        return estimate(group)[0]
    except Exception as e:  # e.g. secret_test_questions.jsonl not present
        print(f"(no estimated score: {e})")
        return {}


def load(group: str, split: str) -> tuple[dict[str, list[dict]], bool, bool]:
    runs, mock, estimated = {}, False, False
    est = estimated_scores(group) if split == "test" else {}
    for c in CONFIGS:
        for fp in sorted((ROOT / "results").glob(f"{group}_{c}_{split}_s*.json")):
            m = json.loads(fp.read_text())
            mock |= "MOCK" in m.get("warning", "")
            s = {**from_preds(fp.with_name(fp.name[:-5] + ".pred.jsonl")), **(m.get("summary") or {})}
            if "score" not in s and m.get("seed") in est.get(c, {}):
                s["score"] = est[c][m["seed"]]["score"]
                estimated = True
            cr = caught_rate(m.get("run_id", ""))
            if cr is not None:
                s["caught_rate"] = cr
            if s:
                runs.setdefault(c, []).append(s)
    return runs, mock, estimated


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--group", default="G10")
    p.add_argument("--splits", nargs="+", default=["dev", "test"])
    a = p.parse_args()
    for split in a.splits:
        runs, mock, estimated = load(a.group, split)
        if not runs:
            print(f"no results for {a.group} {split}; skipped")
            continue
        fig, axes = plt.subplots(2, 3, figsize=(15, 7.5))
        for ax, (key, title) in zip(axes.flat, METRICS):
            cfgs = [c for c in CONFIGS if c in runs and all(key in s for s in runs[c])]
            if key == "score" and estimated:
                title = "Composite score, ESTIMATED\n(172 corpus-checkable sessions)"
            ax.set_title(title, fontsize=11)
            ax.yaxis.grid(True, linestyle="--", alpha=0.4)
            if not cfgs:
                why = "no answers for this split" if key == "score" else "no trace files in traces/"
                ax.text(0.5, 0.5, f"n/a ({why})", ha="center", va="center", transform=ax.transAxes)
                ax.set_xticks([])
                continue
            vals = [[s[key] for s in runs[c]] for c in cfgs]
            means = [mean(v) for v in vals]
            err = [[m - min(v) for m, v in zip(means, vals)], [max(v) - m for m, v in zip(means, vals)]]
            bars = ax.bar(cfgs, means, yerr=err, capsize=5, color=[COLORS[c] for c in cfgs])
            for b, m, v in zip(bars, means, vals):
                label = f"{m:.1%}" if key in RATES else f"{m:.0f}" if m >= 100 else f"{m:.2f}"
                ax.annotate(f"{label}\nn={len(v)}", (b.get_x() + b.get_width() / 2, b.get_height()),
                            ha="center", va="bottom", fontsize=8, xytext=(0, 2), textcoords="offset points")
            ax.margins(y=0.25)
        title = f"QanoonArena - {a.group} ({split})"
        if mock:
            title += "   MOCK BACKEND - not valid for submission"
        fig.suptitle(title, fontsize=13, color="red" if mock else "black")
        fig.tight_layout(rect=[0, 0, 1, 0.95])
        out = ROOT / "dashboard" / f"dashboard_{split}.png"
        fig.savefig(out, dpi=150)
        plt.close(fig)
        print("saved", out)


if __name__ == "__main__":
    main()
