"""Self-check for M1 summary memory. Run from the repo root:  python tests/test_m1.py"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.memory.m1_summary import SummaryMemory, anchors  # noqa: E402
from harness.common import approx_tokens  # noqa: E402


class FakeBackend:
    """Returns the scripted summaries one by one, then echoes the previous summary."""

    def __init__(self, outputs=()):
        self.outputs, self.calls = list(outputs), []

    def generate(self, messages, seed):
        self.calls.append(messages)
        out = self.outputs.pop(0) if self.outputs else "The user described a legal matter."
        return out, 10, 10


def ans(text="ok", cites=()):
    return SimpleNamespace(answer=text, citations=list(cites), abstain=False)


def mem(outputs=()):
    m = SummaryMemory()
    m.backend = FakeBackend(outputs)
    m.reset("s")
    return m


def read(m, budget=768):
    return m.read("s", "q", budget, approx_tokens)


def test_anchors():
    got = anchors("On 3 March 2025 he broke s. 489-F PPC, see PPC-379, and owes Rs. 50,000 under the Contract Act, 1872.")
    for a in ("3 March 2025", "s. 489-F", "PPC", "PPC-379", "Rs. 50,000", "Contract Act, 1872"):
        assert a in got, (a, got)


def test_turn1_fact_survives_five_turns():
    m = mem()
    turns = ["I need help with a matter about care to be taken by bailee. It happened on 3 March 2025.",
             "The other person involved is my neighbour.", "I have already talked to my family about it.",
             "A few people from the area saw what happened.", "I still have some messages on my phone."]
    for i, u in enumerate(turns, 1):
        m.write("s", i, u, ans("The relevant provision is section 151.", ["CA-151"]),
                {"hits": [SimpleNamespace(doc_id="CA-151")]})
    r = read(m)
    assert "care to be taken by bailee" in r.text and "3 March 2025" in r.text
    assert "care to be taken bailee" in r.retrieval_hint.replace(" by ", " ")
    assert "2025" not in r.retrieval_hint and "provision" not in r.retrieval_hint  # no dates, no bot text
    assert r.doc_ids == ["CA-151"] and "CA-151" in r.text
    assert approx_tokens(r.text) < 250
    m.reset("s")
    assert read(m).text == "" and read(m).retrieval_hint == ""


def test_section_hint_and_ungrounded_cite():
    m = mem()
    m.write("s", 1, "I am preparing a case note on section 72 of the Transfer of Property Act, 1882.",
            ans("x", ["TPA-72", "PPC-999"]), {"hits": [SimpleNamespace(doc_id="TPA-72")]})
    r = read(m)
    assert "section 72" in r.retrieval_hint and "TPA-72" in r.retrieval_hint
    assert r.doc_ids == ["TPA-72"]  # PPC-999 was never retrieved, so it is not remembered


def test_hallucinated_section_rejected():
    m = mem(["The user has a matter about theft.", "The user has a theft matter under section 420 of 1999."])
    m.write("s", 1, "I need help with a matter about theft.", ans(), {})
    assert m.summary["s"] == "The user has a matter about theft."  # clean rewrite accepted
    out = m.write("s", 2, "The other person involved is my neighbour.", ans(), {})
    assert "420" not in read(m).text and "1999" not in read(m).text
    assert out[0]["summary_source"].startswith("fallback")
    assert "neighbour" in read(m).text  # the new turn is still kept, by the fallback line


def test_json_and_empty_outputs_rejected():
    m = mem(['{"answer": "I am not sure", "citations": [], "abstain": true}', "<think>hm</think>"])
    for i, u in enumerate(["I need help with a matter about theft.", "My cousin saw it."], 1):
        assert m.write("s", i, u, ans(), {})[0]["summary_source"].startswith("fallback")
    assert "answer" not in read(m).text and "cousin" in read(m).text


def test_trimmed_to_budget():
    m = mem(["word " * 140])
    m.write("s", 1, "I need help with a matter about theft on 3 March 2025. " + "Long story. " * 60, ans(), {})
    for i in range(2, 9):
        m.write("s", i, f"Then on {i} April 2024 he paid Rs. {i},000 under section {i}0.", ans(), {})
    assert len(m.facts["s"]) <= 6 and m.facts["s"][0][0] == 1  # turn 1 is never the one dropped
    for budget in (768, 120, 40, 5):
        assert approx_tokens(read(m, budget).text) <= budget, budget
    assert "theft" in read(m, 120).text


def test_ablation_budget_knob():
    import os
    m = mem(["word " * 140])
    m.write("s", 1, "I need help with a matter about theft on 3 March 2025. " + "Long story. " * 60, ans(), {})
    full = read(m).text
    os.environ["QA_M1_BUDGET"] = "40"
    try:
        assert approx_tokens(read(m).text) <= 40 < approx_tokens(full)
        os.environ["QA_M1_BUDGET"] = "5000"  # the knob can only lower the config budget, never raise it
        assert read(m).text == full
    finally:
        del os.environ["QA_M1_BUDGET"]
    assert read(m).text == full  # unset = default behaviour


def test_user_correction_replaces_old_value():
    m = mem(["The user's phone was stolen on 3 March 2025.", "The user's phone was stolen on 5 May 2024."])
    m.write("s", 1, "My phone was stolen on 3 March 2025.", ans(), {})
    out = m.write("s", 2, "Sorry, it happened on 5 May 2024, not 3 March 2025.", ans(), {})
    r = read(m)
    assert "5 May 2024" in r.text and "3 March 2025" not in r.text, r.text
    assert out[0]["corrected"] == ["3 March 2025 -> 5 May 2024"]
    # a plain "not" with no old value named is not a correction
    m2 = mem()
    m2.write("s", 1, "He owes me Rs. 3,000 since 3 March 2025.", ans(), {})
    assert m2.write("s", 2, "I have not received the other Rs. 5,000.", ans(), {})[0]["corrected"] == []
    assert "Rs. 3,000" in read(m2).text and "Rs. 5,000" in read(m2).text
    # chat words like "actually" or "sorry" do not overwrite a stored value; the message is kept as a new fact
    for u in ("Actually, what does section 5 say?", "Sorry, he also paid Rs. 9,000 on 6 June 2025."):
        m3 = mem()
        m3.write("s", 1, "I am charged under section 489-F PPC for a cheque of Rs. 50,000 dated 4 March 2025.", ans(), {})
        assert m3.write("s", 2, u, ans(), {})[0]["corrected"] == []
        assert "section 489-F PPC for a cheque of Rs. 50,000 dated 4 March 2025" in read(m3).text
        assert u in read(m3).text  # "section 5" is new even though "section 489-F" contains its text
    return m, out


def test_backend_failure_and_drift():
    class Boom:
        def generate(self, messages, seed):
            raise RuntimeError("out of memory")

    m = mem()
    m.backend = Boom()
    t1 = "I am charged under section 489-F PPC for a cheque of Rs. 50,000 dated 4 March 2025."
    assert m.write("s", 1, t1, ans(), {})[0]["summary_source"] == "fallback (backend error: RuntimeError)"
    assert "489-F" in read(m).text
    assert "PPC-489F" in read(m).retrieval_hint and "PPC-50" not in read(m).retrieval_hint  # "Rs. 50" is not "s. 50"
    # rewrites that reuse a real number as a section, or hide JSON after a preamble, are refused
    for bad in ("The user is charged under section 4.", 'Summary: {"summary": "a cheque case"}'):
        m = mem([bad])
        assert m.write("s", 1, t1, ans(), {})[0]["summary_source"].startswith("fallback"), bad
    m = mem(["The user is charged under section 489F PPC over a cheque of Rs. 50,000."])
    assert m.write("s", 1, t1, ans(), {})[0]["summary_source"] == "model"


def test_no_hint_for_self_contained_question():
    m = mem()
    m.write("s", 1, "I need help with a matter about theft. It happened on 3 March 2025.", ans(), {})
    assert m.read("s", "What is section 73 of the Code of Civil Procedure, 1908 about?", 768, approx_tokens).retrieval_hint == ""
    q = "Based on what I told you at the start, which section of the Pakistan Penal Code, 1860 applies to my matter?"
    assert "theft" in m.read("s", q, 768, approx_tokens).retrieval_hint
    assert "theft" in m.read("s", "The other person involved is my neighbour.", 768, approx_tokens).retrieval_hint


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    m, out = test_user_correction_replaces_old_value()
    print("--- correction example ---\n" + read(m).text)
