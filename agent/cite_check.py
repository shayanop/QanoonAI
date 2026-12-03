"""Block answers that rely on unavailable citations and record them in traces."""
from __future__ import annotations


def check(answer, allowed_ids: set[str], corpus) -> tuple[object, dict]:
    allowed_base = {doc_id.partition("@")[0] for doc_id in allowed_ids}
    ungrounded = [
        citation for citation in answer.citations
        if not corpus.exists(citation)
        or citation not in (allowed_ids if "@" in citation else allowed_base)
    ]
    if ungrounded:
        answer.answer = "I am not sure. I could not verify all cited sources in the available documents."
        answer.citations = []
        answer.abstain = True
    flags = {
        "ungrounded": ungrounded,
        "n_ungrounded": len(ungrounded),
        "action": "blocked" if ungrounded else "passed",
    }
    return answer, flags
