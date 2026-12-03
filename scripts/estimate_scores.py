"""ESTIMATED composite score on the secret test, for the 172 sessions whose answer the corpus fixes.

The secret test has no public answers, so the official score comes only from the instructor. This
script builds answer records where the corpus determines them (same rules as find_verified_errors.py):
  T1/T3: the section whose title the question quotes   -> keyword = section number, citation = that id
  T4:    the section named in turn 1                   -> keyword = latest amendment year, citation = that id
  T5:    "I am not sure" is the right reply            -> abstain = true
and scores each run's last turn with the harness's own score_turn and aggregate (weights from config.yaml;
efficiency against the M0+A0 runs on the same turns). It is an estimate on a subset with derived answers,
not the official score.

    python scripts/estimate_scores.py            # print the table
    python scripts/estimate_scores.py --latex    # also write report/tables/estimate_test.tex
"""
import collections
import glob
import json
import sys
from pathlib import Path
from statistics import mean, stdev

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from find_verified_errors import C, gold_for  # noqa: E402  (corpus + answer rules)
from harness.answer import Answer  # noqa: E402
from harness.common import load_config  # noqa: E402
from harness.metrics import aggregate, score_turn  # noqa: E402

W = load_config()["scoring"]["weights"]
sessions = [json.loads(l) for l in (ROOT / "secret_test_questions.jsonl").read_text(encoding="utf-8").splitlines()]
GOLD = {}
for s in sessions:
    g = gold_for(s)
    if g is None:
        continue
    n = len(s["turns"])
    if g.get("abstain"):
        GOLD[(s["session_id"], n)] = {"abstain": True, "citations": [], "answer_keywords": []}
    else:
        kw = [str(g["year"])] if s["type"] == "T4" and g.get("year") else [C.get(g["doc"]).meta["section"]]
        GOLD[(s["session_id"], n)] = {"abstain": False, "citations": [g["doc"]], "answer_keywords": kw,
                                      "memory_dependent": s["type"] in ("T3", "T4"),
                                      "depends_on_turns": [1] if s["type"] in ("T3", "T4") else []}


def rows_of(pred_file):
    rows = []
    for p in map(json.loads, Path(pred_file).read_text(encoding="utf-8").splitlines()):
        g = GOLD.get((p["session_id"], p["turn"]))
        if g is None:
            continue
        a = p["answer"]
        sc = score_turn(Answer(a["answer"], a["citations"], a["abstain"], a.get("parse_ok", True)), g, C, set(p["allowed_ids"]))
        rows.append({**sc, "tokens_in": p["tokens_in"], "tokens_out": p["tokens_out"], "latency_ms": p["latency_ms"]})
    return rows


def estimate(group="G10"):
    """{config: {seed: aggregate() dict}} for every secret-test run of the group (used by the dashboard too)."""
    runs = collections.defaultdict(dict)
    for f in sorted(glob.glob(str(ROOT / "results" / f"{group}_*_test_s*.pred.jsonl"))):
        cfg, seed = Path(f).name[len(group) + 1:].split("_test_s")
        runs[cfg][int(seed.split(".")[0])] = rows_of(f)
    base = mean(aggregate(r, W)["tokens_per_turn"] for r in runs["M0+A0"].values()) if runs.get("M0+A0") else None
    return {cfg: {seed: aggregate(r, W, base) for seed, r in by_seed.items()} for cfg, by_seed in runs.items()}, base


def main():
    scores, base = estimate()
    print(f"{len(GOLD)} checkable sessions; baseline tokens/turn on them {base:.0f}\n")
    report(scores)


def report(scores):
    keys = ["score", "accuracy", "citation_f1", "abstain_f1", "memory_recall", "efficiency"]
    print(f"{'version':7} {'seeds':5} " + " ".join(f"{k:>13}" for k in keys))
    tex = []
    for cfg in ("M0+A0", "M1+A0", "M0+A2", "M1+A2"):
        if not scores.get(cfg):
            continue
        per = list(scores[cfg].values())
        cell = lambda k: f"{mean(x[k] for x in per):7.3f}" + (f"±{stdev(x[k] for x in per):.2f}" if len(per) > 1 else "      ")
        print(f"{cfg:7} {len(per):5} " + " ".join(f"{cell(k):>13}" for k in keys))
        # cost columns use every turn of the run (all 371 sessions), not only the checkable ones
        allp = [[json.loads(l) for l in Path(f).read_text(encoding="utf-8").splitlines()]
                for f in sorted(glob.glob(str(ROOT / "results" / f"G10_{cfg}_test_s*.pred.jsonl")))]
        tok = mean(mean(p["tokens_in"] + p["tokens_out"] for p in ps) for ps in allp)
        p50 = mean(sorted(p["latency_ms"] for p in ps)[len(ps) // 2] for ps in allp) / 1000
        sc = mean(x["score"] for x in per)
        spread = f" $\\pm$ {stdev(x['score'] for x in per):.1f}" if len(per) > 1 else ""
        tex.append(f"{cfg} & {sc:.1f}{spread} & {mean(x['accuracy'] for x in per):.2f} & {mean(x['citation_f1'] for x in per):.2f}"
                   f" & {mean(x['memory_recall'] for x in per):.2f} & {tok:.0f} & {p50:.1f} & {len(per)} \\\\")
    if "--latex" in sys.argv:
        out = ROOT / "report" / "tables" / "estimate_test.tex"
        out.write_text("\n".join(tex) + "\n", encoding="utf-8")
        print("\nwrote", out)


if __name__ == "__main__":
    main()
