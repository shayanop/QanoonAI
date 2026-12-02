"""Runtime citation monitor (Step 4, item 2).

The agent calls check() in the cite_check node, after generation and before memory_write.
`allowed_ids` holds every document id the bot saw this turn (retrieved + memory).

Policy (G10): DROP. A citation is ungrounded when it does not exist in the corpus, or
is not among the documents the bot saw this turn (ids compared without the @version
part). Ungrounded citations are removed; the answer text and the abstain flag are kept.

Before that test a citation is normalised: a "#chunk" suffix is cut, and an "@version"
that the corpus does not have is cut too ("PPC-378@2017-03-01" becomes "PPC-378").
metrics.same_citation gives credit for such a citation, so dropping it would lose
citation recall, while leaving it would count as ungrounded.

Why drop: metrics.score_turn counts every ungrounded citation and citation precision
penalises wrong ones, so dropping can only help both. Blocking would turn a possibly
correct answer into an abstention, which costs accuracy and abstain precision.
Flagging alone would leave the penalty in place.

The flags are written to the cite_check span of every trace.
"""
from __future__ import annotations

from dataclasses import replace


def check(answer, allowed_ids: set[str], corpus) -> tuple[object, dict]:
    allowed_base = {a.split("@")[0] for a in allowed_ids}
    kept, ungrounded, normalised = [], [], []
    for c in answer.citations:
        fixed = c.split("#")[0]
        if not corpus.exists(fixed):
            fixed = fixed.split("@")[0]
        # same test as harness/metrics.py score_turn
        if not corpus.exists(fixed) or fixed.split("@")[0] not in allowed_base:
            ungrounded.append(c)
            continue
        if fixed != c:
            normalised.append(c)
        if fixed not in kept:
            kept.append(fixed)
    if kept != answer.citations:
        answer = replace(answer, citations=kept)
    flags = {
        "ungrounded": ungrounded,
        "n_ungrounded": len(ungrounded),
        "normalised": normalised,
        "action": "dropped" if ungrounded else "normalised" if normalised else "none",
    }
    return answer, flags
