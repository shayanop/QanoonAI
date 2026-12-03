"""Find secret-test mistakes that can be VERIFIED from the corpus and the traces, per run.
Gold is derived only where the question makes it unambiguous:
  T1: "Which section of <Act> deals with <title>?"   -> the section of that Act with exactly that title
  T3: turn 1 "a matter about <title>." + final "which section of <Act>" -> same title match
  T4: turn 1 "section <N> of the <Act>" -> that section; the right year = latest year in its amendment notes
  T5: the right reply is "I am not sure" (every T5 gold turn has abstain = true)
Output: one JSON line per mistake with the evidence, to be reviewed before it goes into ERRORS.csv.

    python scripts/find_verified_errors.py G10_M0+A0_test_s13 G10_M1+A0_test_s13 > candidates.jsonl

stderr gets one line per run: how many sessions could be checked, and how many of them were wrong, by code.
A human still reviews each row; ERRORS.csv holds the reviewed selection."""
import json, re, sys, collections
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from harness.common import Corpus
C = Corpus()
norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
by_act_title = collections.defaultdict(list)
for d in C.docs.values():
    if d.kind == "statute":
        by_act_title[(norm(d.meta["act"]), norm(d.title))].append(d.doc_id)
acts = {norm(d.meta["act"]) for d in C.docs.values() if d.kind == "statute"}


def act_in(text):
    t = norm(text)
    hits = [a for a in acts if a in t]
    return max(hits, key=len) if hits else None


def gold_for(s):
    turns = [t["user"] for t in s["turns"]]
    q = turns[-1]
    if s["type"] == "T5":
        return {"abstain": True}
    if s["type"] == "T1":
        m = re.search(r"deals with (.+?)\?$", q)
        a = act_in(q)
        ids = by_act_title.get((a, norm(m.group(1)))) if m and a else None
        return {"doc": ids[0]} if ids and len(ids) == 1 else None
    if s["type"] == "T3":
        m = re.search(r"a matter about (.+?)\. It happened", turns[0])
        a = act_in(q)
        ids = by_act_title.get((a, norm(m.group(1)))) if m and a else None
        return {"doc": ids[0], "needs_turn": 1} if ids and len(ids) == 1 else None
    if s["type"] == "T4":
        m = re.search(r"section (\w+) of the (.+?), (\d{4})", turns[0])
        if not m:
            return None
        a = act_in(m.group(2) + ", " + m.group(3))
        ids = [d.doc_id for d in C.docs.values() if d.kind == "statute" and norm(d.meta["act"]) == a
               and str(d.meta.get("section")).upper() == m.group(1).upper()]
        if len(ids) != 1:
            return None
        notes = C.get(ids[0]).meta.get("amended_by") or []
        years = [int(y) for n in notes for y in re.findall(r"\b(1[89]\d\d|20\d\d)\b", n)]
        years += [2000 + int(y) if int(y) <= 30 else 1900 + int(y) for n in notes for y in re.findall(r"\bof (\d{2})\b", n)]
        return {"doc": ids[0], "needs_turn": 1, "year": max(years) if years else None, "notes": notes}
    return None


def run(results_stem):
    m = json.loads((ROOT / "results" / f"{results_stem}.json").read_text())
    preds = {(p["session_id"], p["turn"]): p for p in map(json.loads, (ROOT / "results" / f"{results_stem}.pred.jsonl").read_text(encoding="utf-8").splitlines())}
    spans = collections.defaultdict(dict)
    for l in (ROOT / "traces" / f"{m['run_id']}.jsonl").read_text(encoding="utf-8").splitlines():
        s = json.loads(l); spans[s["trace_id"]][s["name"]] = s["attributes"]
    tr = {(t["turn"]["session_id"], t["turn"]["turn"]): t for t in spans.values() if "turn" in t}
    out, checkable = [], 0
    for line in (ROOT / "secret_test_questions.jsonl").read_text(encoding="utf-8").splitlines():
        s = json.loads(line); n = len(s["turns"]); g = gold_for(s)
        p, t = preds[(s["session_id"], n)], tr[(s["session_id"], n)]
        ans, retrieved = p["answer"], [x.split("@")[0] for x in p["retrieved"]]
        dropped = t.get("cite_check", {}).get("ungrounded", [])
        mem = t.get("memory_read", {}).get("text", "")
        rec = {"config": m["config"], "seed": m["seed"], "session_id": s["session_id"], "turn": n, "type": s["type"],
               "answer": ans["answer"][:160], "cited": ans["citations"], "dropped": dropped, "retrieved": retrieved[:5]}
        code = sec = None
        checkable += g is not None
        if not ans.get("parse_ok", True):
            code, why = "E8", f"reply is not valid JSON: \"{ans['answer'][:60]}...\""
        elif g is None:
            continue
        elif g.get("abstain"):
            if not ans["abstain"]:
                code, why = "E6", f"T5 (right reply is \"I am not sure\") but it answered, citing {ans['citations'] or dropped}"
                sec = "E5" if ans["citations"] or dropped else None
        else:
            gd, got = g["doc"], g["doc"] in [c.split("@")[0] for c in ans["citations"]]
            in_ret = gd in retrieved
            in_mem = gd.split("-")[1].lower() in mem.lower() or norm(C.get(gd).title) in norm(mem)
            if ans["abstain"]:
                if g.get("needs_turn") and m["memory"] == "M0" and n - g["needs_turn"] > 2:
                    code, why = "E3", f"said \"not sure\"; needs {gd} from turn 1, which is outside the 2-turn window"
                elif in_ret:
                    code, why = "E7", f"said \"not sure\" although {gd} was retrieved (rank {retrieved.index(gd) + 1})"
                else:
                    code, why = "E1", f"said \"not sure\"; {gd} was not retrieved (got {retrieved[:3]})"
            elif not got:
                if not in_ret:
                    code, why = "E1", f"{gd} not retrieved; cited {ans['citations']} instead"
                    sec = "E3" if g.get("needs_turn") and m["memory"] == "M0" else "E5" if ans["citations"] else None
                else:
                    code, why = "E5", f"cited {ans['citations']} but the answer is {gd} (retrieved, rank {retrieved.index(gd) + 1})"
            elif s["type"] == "T4" and g.get("year"):
                yrs = {int(y) for y in re.findall(r"\b(1[89]\d\d|20\d\d)\b", ans["answer"])}
                if str(g["year"]) not in ans["answer"]:
                    code, why = "E2", f"cited {gd} but gave {sorted(yrs) or 'no year'}; latest amendment is {g['year']} ({g['notes'][-1][:50]})"
            if code is None and dropped:
                code, why = "E5", f"right section {gd} but also cited {dropped}, never retrieved (removed by cite_check)"
        if code:
            rec.update(code=code, secondary=sec or "", why=why)
            out.append(rec)
    return out, checkable


if __name__ == "__main__":
    allm = []
    for stem in sys.argv[1:]:
        r, n = run(stem); allm += r
        print(f"{stem}: {len(r)} wrong of {n} checkable sessions (+ unparsable replies)",
              dict(collections.Counter(x["code"] for x in r)), file=sys.stderr)
    for x in allm:
        print(json.dumps(x, ensure_ascii=False))
