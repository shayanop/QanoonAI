"""Self-check for the citation monitor's BLOCK policy. Run from the repo root: python tests/test_cite_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.cite_check import check  # noqa: E402
from harness.answer import Answer  # noqa: E402


class FakeCorpus:
    def exists(self, doc_id):
        return doc_id.split("@")[0] in {"PPC-378", "PPC-379", "PPC-380"}


def test_check():
    allowed = {"PPC-378@2017-03-01", "PPC-379"}
    # grounded citations pass unchanged (a base id may refer to a retrieved version)
    ans, flags = check(Answer("a", ["PPC-378", "PPC-379"]), allowed, FakeCorpus())
    assert ans.citations == ["PPC-378", "PPC-379"] and not ans.abstain
    assert flags == {"ungrounded": [], "n_ungrounded": 0, "action": "passed"}
    # one unseen citation blocks the whole answer and turns it into an abstention
    ans, flags = check(Answer("Section 380 applies.", ["PPC-379", "PPC-380"], False), allowed, FakeCorpus())
    assert ans.abstain and ans.citations == [] and ans.answer.startswith("I am not sure")
    assert flags["ungrounded"] == ["PPC-380"] and flags["action"] == "blocked"
    # an id that is not in the corpus is blocked even if it was "seen"
    ans, flags = check(Answer("a", ["FAKE-1"]), {"FAKE-1"}, FakeCorpus())
    assert flags["action"] == "blocked"
    # an explicit version must match a retrieved version exactly
    _, flags = check(Answer("a", ["PPC-379@2017-03-01"]), allowed, FakeCorpus())
    assert flags["action"] == "blocked"
    json.dumps(flags)  # flags go into the trace


if __name__ == "__main__":
    test_check()
    print("ok")
