import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.cite_check import check
from harness.answer import Answer


def test_cite_check():
    allowed = {"PPC-302", "CPC-9"}

    clean_ans = Answer(answer="Murder is defined under PPC-302.", citations=["PPC-302"], abstain=False)
    clean_ans, clean_flags = check(clean_ans, allowed, corpus=None)
    assert clean_ans.citations == ["PPC-302"], f"Expected ['PPC-302'], got {clean_ans.citations}"
    assert clean_flags["n_ungrounded"] == 0, f"Expected 0 ungrounded, got {clean_flags}"
    assert clean_flags["ungrounded"] == []
    assert clean_flags["action"] == "none", f"Expected action 'none', got {clean_flags}"

    dirty_ans = Answer(answer="Test answer.", citations=["PPC-302", "FAKE-999"], abstain=False)
    dirty_ans, dirty_flags = check(dirty_ans, allowed, corpus=None)
    assert dirty_ans.citations == ["PPC-302"], f"Expected ['PPC-302'], got {dirty_ans.citations}"
    assert dirty_flags["n_ungrounded"] == 1, f"Expected 1 ungrounded, got {dirty_flags}"
    assert dirty_flags["ungrounded"] == ["FAKE-999"]
    assert dirty_flags["action"] == "dropped", f"Expected action 'dropped', got {dirty_flags}"

    print("test_cite_check PASSED")


if __name__ == "__main__":
    test_cite_check()
