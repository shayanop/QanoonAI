"""Self-check for M1 summary memory (the version used for the G10 runs). Run from the repo root:
    python tests/test_m1.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.memory.m1_summary import SummaryMemory  # noqa: E402
from harness.common import approx_tokens  # noqa: E402


class FakeBackend:
    """Returns scripted summaries in order; counts tokens like the harness fallback."""

    def __init__(self, outputs=()):
        self.outputs = list(outputs)
        self.count_tokens = approx_tokens

    def generate(self, messages, seed):
        return (self.outputs.pop(0) if self.outputs else ""), 10, 10


def ans(text="ok", cites=(), abstain=False, parse_ok=True):
    return SimpleNamespace(answer=text, citations=list(cites), abstain=abstain, parse_ok=parse_ok)


def mem(outputs=()):
    m = SummaryMemory()
    m.backend = FakeBackend(outputs)
    m.reset("s")
    return m


def read(m, query="What applies?", budget=768):
    return m.read("s", query, budget, approx_tokens)


def test_empty_and_reset():
    m = mem(["The user's camera was left with Bilal on 4 March 2025."])
    assert read(m).text == ""
    m.write("s", 1, "I left my camera with Bilal on 4 March 2025.", ans(), {})
    assert "4 March 2025" in read(m).text
    m.reset("s")
    assert read(m).text == "" and read(m).retrieval_hint == ""


def test_topic_follows_the_users_section_and_feeds_retrieval():
    m = mem(["The user reads section 54 of the Contract Act, 1872 on reciprocal promises.\nTopic: contracts"])
    m.write("s", 1, "I am reading section 54 of the Contract Act, 1872 on reciprocal promises.", ans(), {})
    last = read(m).text.splitlines()[-1]
    assert last.startswith("Topic: ") and "section 54" in last  # the user's own reference wins over the model's topic
    assert "section 54" in read(m, "Has the section I mentioned been amended?").retrieval_hint
    assert read(m, "What does section 73 of the Contract Act say?").retrieval_hint == ""  # own reference: no hint


def test_unusable_rewrite_keeps_previous_summary():
    m = mem(["The user's phone was stolen on 3 March 2025.",
             '{"answer": "I am not sure", "citations": [], "abstain": true}'])
    m.write("s", 1, "My phone was stolen from my shop on 3 March 2025.", ans(), {})
    m.write("s", 2, "The other person involved is my neighbour.", ans(), {})
    text = read(m).text
    assert "3 March 2025" in text and "User reports: The other person involved is my neighbour." in text


def test_document_ids_need_user_mention_and_retrieval():
    m = mem(["The user asks about PPC-379 and the bot mentioned PPC-380.\nTopic: theft"])
    m.write("s", 1, "Tell me about PPC-379.", ans("It is PPC-380.", ["PPC-380"]),
            {"hits": [SimpleNamespace(doc_id="PPC-379"), SimpleNamespace(doc_id="PPC-380")]})
    r = read(m)
    assert "PPC-380" not in r.text  # an id only the model produced is stripped from the rewrite
    assert r.doc_ids == ["PPC-379"]  # mentioned by the user, retrieved, and still in the summary


def test_budget_is_respected():
    m = mem([])  # no usable rewrite: the fallback line is clipped to the budget
    m.write("s", 1, "I need help with a long matter. " * 80, ans(), {})
    for budget in (768, 60, 10):
        assert approx_tokens(read(m, budget=budget).text) <= budget, budget


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
