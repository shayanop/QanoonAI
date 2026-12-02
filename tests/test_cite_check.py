"""Self-check for the drop policy. Run from the repo root: python tests/test_cite_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.cite_check import check  # noqa: E402
from harness.answer import Answer  # noqa: E402


class FakeCorpus:
    def exists(self, doc_id):
        return doc_id in {"PPC-378", "PPC-379", "PPC-380"}


def test_check():
    allowed = {"PPC-378@2017-03-01", "PPC-379"}
    # grounded (exact id, and version-free match) is kept untouched
    ans, flags = check(Answer("a", ["PPC-378", "PPC-379"]), allowed, FakeCorpus())
    assert ans.citations == ["PPC-378", "PPC-379"]
    assert flags == {"ungrounded": [], "n_ungrounded": 0, "normalised": [], "action": "none"}
    # PPC-380 exists but was not seen, PPC-999 does not exist: both dropped, rest unchanged
    ans, flags = check(Answer("text", ["PPC-378", "PPC-380", "PPC-999"], False), allowed, FakeCorpus())
    assert ans.citations == ["PPC-378"]
    assert (ans.answer, ans.abstain, ans.parse_ok) == ("text", False, True)
    assert flags["ungrounded"] == ["PPC-380", "PPC-999"] and flags["action"] == "dropped"
    # seen this turn but not in the corpus is still ungrounded
    ans, flags = check(Answer("a", ["FAKE-1"]), {"FAKE-1"}, FakeCorpus())
    assert ans.citations == [] and flags["action"] == "dropped"
    # invented version or chunk suffix of a seen document is rewritten to the real id, not dropped
    ans, flags = check(Answer("a", ["PPC-379@2017-03-01", "PPC-379#2", "PPC-380@x"], True), allowed, FakeCorpus())
    assert ans.citations == ["PPC-379"] and ans.abstain
    assert flags == {"ungrounded": ["PPC-380@x"], "n_ungrounded": 1,
                     "normalised": ["PPC-379@2017-03-01", "PPC-379#2"], "action": "dropped"}
    json.dumps(flags)  # flags go into the trace


if __name__ == "__main__":
    test_check()
    print("ok")
