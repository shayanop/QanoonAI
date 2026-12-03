"""Helpers for MEMORY.md examples, the annotated traces in the report, and ERRORS.csv labelling.

    # one conversation, turn by turn (memory read/write, retrieved, cited), as Markdown or LaTeX rows
    python scripts/trace_tools.py show --run "G10_M1+A0_dev_s13" --session DEV-T4-0074
    python scripts/trace_tools.py show --run "G10_M1+A0_dev_s13" --session DEV-T4-0074 --latex

    # failed turns of one version (all seeds) with a SUGGESTED error code, for you to check and copy
    python scripts/trace_tools.py candidates --run "G10_M1+A0_dev" --out errors/candidates_M1+A0.csv

The suggested code is a hint from simple rules, not a label: open each turn (show, or Langfuse),
decide the code yourself, then copy the row into errors/ERRORS_<you>.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def latest_trace(run: str) -> Path:
    files = sorted((ROOT / "traces").glob(f"{run}_*.jsonl"))
    if not files:
        sys.exit(f"no trace file traces/{run}_*.jsonl")
    return files[-1]  # newest run of that stem


def turns_of(run: str, session: str) -> list[dict]:
    by_trace = defaultdict(dict)
    for line in latest_trace(run).read_text(encoding="utf-8").splitlines():
        s = json.loads(line)
        by_trace[s["trace_id"]][s["name"]] = s["attributes"]
    turns = [t for t in by_trace.values() if t.get("turn", {}).get("session_id") == session]
    if not turns:
        sys.exit(f"session {session} not in {latest_trace(run).name}")
    return sorted(turns, key=lambda t: t["turn"]["turn"])


def tex(s: str) -> str:
    for a, b in (("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"), ("$", "\\$"), ("#", "\\#"),
                 ("_", "\\_"), ("{", "\\{"), ("}", "\\}"), ("~", "\\~{}"), ("^", "\\^{}")):
        s = s.replace(a, b)
    return s


def short(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def show(a):
    turns = turns_of(a.run, a.session)
    rows = []
    for t in turns:
        n = t["turn"]["turn"]
        user = t["turn"].get("user_msg", "")
        retrieved = ", ".join(list(dict.fromkeys(t.get("retrieve", {}).get("doc_ids") or []))[:3])  # chunks repeat ids
        cited = ", ".join((t["turn"].get("answer") or {}).get("citations") or []) or "none"
        w = (t.get("memory_write", {}).get("items") or [{}])[0]
        topic = [l for l in str(w.get("summary", "")).splitlines() if l.startswith("Topic:")]
        wrote = f"summary, {w.get('length', len(str(w.get('summary', ''))))} chars" + (f"; {topic[-1]}" if topic else "")
        rows.append((n, user, retrieved, cited, wrote))
    if a.latex:
        for n, user, retrieved, cited, _ in rows:
            print(f"{n} & {tex(short(user, 55))} & {tex(retrieved)} & {tex(cited)} \\\\")
    else:
        print("| Turn | User | Retrieved (top 3) | Bot cited | Memory after the turn |\n| --- | --- | --- | --- | --- |")
        for n, user, retrieved, cited, wrote in rows:
            print(f"| {n} | {user} | {retrieved} | {cited} | {wrote} |")
    last = turns[-1]
    mr = last.get("memory_read", {})
    print(f"\nmemory_read at turn {last['turn']['turn']} ({mr.get('mem_tokens', 0)} tokens):\n```\n{mr.get('text', '')}\n```")
    print(f"answer: {(last['turn'].get('answer') or {}).get('answer', '')}")
    print(f"cite_check: {last.get('cite_check', {})}")


def gold_turns(split: str) -> dict:
    fp = ROOT / "harness" / "data" / f"{split}.jsonl"
    out = {}
    for line in fp.read_text(encoding="utf-8").splitlines():
        s = json.loads(line)
        for i, t in enumerate(s["turns"], 1):
            if t.get("gold"):
                out[(s["session_id"], i)] = t["gold"]
    return out


def suggest(r: dict, gold: dict, pred: dict, memory: str) -> tuple[str, str]:
    """Rule-of-thumb code for a failed turn. ponytail: first matching rule wins; a human makes the call."""
    base = lambda ids: {i.split("@")[0].split("#")[0] for i in ids}
    g, retrieved = base(gold.get("citations") or []), base(pred.get("retrieved") or [])
    if r["parse_ok"] == "0":
        return "E8", "reply was not valid JSON"
    if r["abstain_expected"] == "1" and r["abstained"] == "0":
        return "E6", "answered a question it should have refused"
    if r["abstain_expected"] == "0" and r["abstained"] == "1":
        return "E7", "refused although the documents had the answer" + ("" if g <= retrieved else " (gold not retrieved)")
    if g and not g & retrieved:
        return "E1", f"gold {sorted(g)} not in retrieved {sorted(retrieved)[:5]}"
    if r["ungrounded_cites"] not in ("", "0") or (r["cite_precision"] not in ("", "1", "1.0") and r["correct"] == "1"):
        return "E5", f"cited {pred.get('answer', {}).get('citations')} vs gold {sorted(g)}"
    if r["family"] == "T4" and r["correct"] == "0":
        return "E2", "amendment question answered wrongly with the gold section retrieved"
    if gold.get("memory_dependent") and r["correct"] == "0":
        return ("E3" if memory == "M0" else "E3/E4"), f"needs turn(s) {gold.get('depends_on_turns')}; gold was retrieved"
    return "E5", f"wrong answer with gold retrieved; cited {pred.get('answer', {}).get('citations')}"


def candidates(a):
    rows_out = []
    for fp in sorted((ROOT / "results").glob(f"{a.run}_s*.csv")):
        rows = list(csv.DictReader(open(fp, encoding="utf-8")))
        if not rows:
            continue
        golds = gold_turns(rows[0]["split"])
        preds = {(p["session_id"], p["turn"]): p for p in
                 map(json.loads, fp.with_suffix(".pred.jsonl").read_text(encoding="utf-8").splitlines())}
        for r in rows:
            failed = r["correct"] == "0" or r["ungrounded_cites"] not in ("", "0") or r["parse_ok"] == "0"
            if not failed:
                continue
            key = (r["session_id"], int(r["turn"]))
            code, why = suggest(r, golds.get(key, {}), preds.get(key, {}), r["memory"])
            rows_out.append({"config": r["config"], "seed": r["seed"], "session_id": r["session_id"], "turn": r["turn"],
                             "code": code, "secondary_code": "", "note": f"SUGGESTED, check the trace: {why}"})
    if not rows_out:
        sys.exit(f"no failed turns found in results/{a.run}_s*.csv")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["config", "seed", "session_id", "turn", "code", "secondary_code", "note"])
        w.writeheader()
        w.writerows(rows_out)
    counts = defaultdict(int)
    for r in rows_out:
        counts[r["code"]] += 1
    print(f"{len(rows_out)} failed turns -> {out}   suggested: {dict(sorted(counts.items()))}")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--run", required=True, help='results stem without the time, e.g. "G10_M1+A0_dev_s13"')
    s.add_argument("--session", required=True)
    s.add_argument("--latex", action="store_true")
    c = sub.add_parser("candidates")
    c.add_argument("--run", required=True, help='e.g. "G10_M1+A0_dev" (all seeds)')
    c.add_argument("--out", required=True)
    a = p.parse_args()
    show(a) if a.cmd == "show" else candidates(a)


if __name__ == "__main__":
    main()
