"""M1: rolling-summary memory (Group G10).

Per session we keep three things:
  facts   : user messages kept word for word when they open the conversation or carry a
            legal "anchor" (section, Act, date, year, doc id, amount) not stored yet.
  summary : a short narrative rewritten by the backbone model after every turn.
  cited   : document ids the bot cited in earlier turns and had really seen.

Loss guard : anchors are found with regexes and their message is stored verbatim, so a
             bad rewrite cannot lose a date or a section number.
Drift guard: a rewrite is rejected (and a plain fallback line used instead) when it is
             empty, JSON-shaped, too long, or contains a number, section, doc id or Act
             name that is not in the conversation it was given, or when the model call fails.
Retrieved documents and graph state are never stored.
"""
from __future__ import annotations

import os
import re

from .base import Memory, MemoryRead, fit_to_budget

ACTS = {
    "pakistan penal code": "PPC", "code of civil procedure": "CPC", "contract act": "CA",
    "limitation act": "LA", "specific relief act": "SRA", "transfer of property act": "TPA",
    "arms act": "AA",
}
_CODES = "PPC|CPC|CA|LA|SRA|TPA|AA"
_MONTH = "January|February|March|April|May|June|July|August|September|October|November|December"
_NAMES = "|".join(ACTS)
ANCHORS = {  # kind -> regex; date, section and money are the kinds a user correction can replace
    "date": re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTH}),?\s+\d{{4}}\b|\b(?:{_MONTH})\s+\d{{1,2}},?\s+\d{{4}}\b"
                       r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b", re.I),
    "section": re.compile(r"\b(?:sections?|sec\.?|s\.|u/s)\s*\d+(?:-?[A-Za-z]{1,2})?\b", re.I),
    "money": re.compile(r"(?:\bRs\.?|\bPKR|\brupees)\s*[\d,]+(?:\.\d+)?(?:\s*(?:lakh|lac|crore|million|thousand))?"
                        r"|\b[\d,]+\s*(?:rupees|lakh|lac|crore)\b", re.I),
    "act": re.compile(rf"\b(?:{_NAMES})\b(?:,?\s*\d{{4}})?", re.I),
    "code": re.compile(rf"\b(?:{_CODES})\b"),
    "doc_id": re.compile(rf"\b(?:{_CODES})-\d+[A-Z]*\b|\bSHC-\d+\b"),
    "year": re.compile(r"\b(?:1[89]|20)\d\d\b"),
}
_SEC_NUM = re.compile(r"\b(?:sections?|sec\.?|s\.|u/s)\s*(\d+(?:-?[A-Za-z]{1,2})?)\b", re.I)
_BACKREF = re.compile(r"\b(told you|said (?:earlier|before|at)|at the start|earlier|mentioned|"
                      r"th(?:is|at|e same) (?:section|act|case|provision)|my matter)\b", re.I)
_CORRECTION = re.compile(r"\b(correction|i meant|my mistake|mistaken)\b", re.I)
_NEGATION = r"\b(?:not|rather than|instead of)\s+(?:\w+\s+){0,2}"  # must be followed by the old value
# ponytail: fixed stoplist of chat filler for the retrieval hint; swap for idf weighting if it misfires
_FILLER = set(
    "i me my we our us you your am is it need help want with about matter case issue problem happened "
    "happen please preparing prepare note on have had has been do did does not tell told know would like "
    "can could should this that these those there here some also just so but if then when what which who "
    "how why".split()
)

MAX_FACTS = 6          # key-fact lines kept per session
FACT_CHARS = 300       # a key fact is clipped to this many characters
SUMMARY_WORDS = 150    # target given to the model, and the cap for the fallback summary
SUMMARY_HARD_WORDS = 220   # a model rewrite longer than this is rejected
HINT_WORDS = 40

SUMMARY_SYSTEM = f"""You keep the running summary of a conversation between a user and a legal research assistant for Pakistani law.
Rewrite the summary so that it also covers the new turn.
Rules:
- Keep every date, section number, Act name, party name and amount exactly as written.
- Add nothing that is not in the previous summary or the new turn. Do not answer the user's question.
- If the user corrects an earlier fact, replace the old value with the new one.
- Say "the assistant said" for anything that comes from the assistant.
- Stay under {SUMMARY_WORDS} words. Plain text only: no JSON, no lists, no headings."""


def anchors(text: str, kinds=None) -> list[str]:
    """Legally important strings in text, in order, without duplicates."""
    out = []
    for kind, rx in ANCHORS.items():
        if kinds is None or kind in kinds:
            for m in rx.finditer(text):
                if m.group(0).lower() not in (a.lower() for a in out):
                    out.append(m.group(0))
    return out


def _has(text: str, a: str) -> bool:
    """a occurs in text as a whole value: 'section 4' is not in 'section 489-F'."""
    return bool(re.search(r"(?<!\w)" + re.escape(a) + r"(?![\w-]|,\d)", text, re.I))


def _clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3].rsplit(" ", 1)[0] + "..."


def _numbers(text: str) -> set[str]:
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)  # list markers are not facts
    text = re.sub(r"(\d)-([A-Za-z]{1,2})\b", r"\1\2", text)  # 489-F and 489F are the same
    return {n.lower() for n in re.findall(r"\d+[A-Za-z]*", text.replace(",", ""))}


class SummaryMemory(Memory):
    code = "M1"
    backend = None
    seed = 13

    def __init__(self):
        self.summary: dict[str, str] = {}
        self.facts: dict[str, list[tuple[int, str]]] = {}
        self.cited: dict[str, list[str]] = {}

    def reset(self, session_id):
        self.summary[session_id] = ""
        self.facts[session_id] = []
        self.cited[session_id] = []

    # ------------------------------------------------------------------ read
    def read(self, session_id, query, budget_tokens, count_tokens) -> MemoryRead:
        cap = int(os.environ.get("QA_M1_BUDGET", "0"))  # memory ablation only; unset/0 = config budget
        if cap:
            budget_tokens = min(budget_tokens, cap)
        facts = self.facts.get(session_id, [])
        summary = self.summary.get(session_id, "")
        cited = self.cited.get(session_id, [])
        if not facts and not summary:
            return MemoryRead()

        # key facts first (turn 1 before the rest, then newest), then cited ids, then summary lines
        lines, used = [], 0
        fact_lines = [f"- (turn {t}) {f}" for t, f in facts]
        if fact_lines:
            head, rest = fact_lines[0], fact_lines[1:]
            used = count_tokens(head) + 1
            tail = fit_to_budget(rest, budget_tokens - used, count_tokens) if rest else ""
            lines = ["User's facts, word for word (later lines override earlier ones):", head]
            lines += tail.split("\n") if tail else []
        if cited:
            lines.append("Assistant cited earlier: " + ", ".join(cited[-8:]))
        used = count_tokens("\n".join(lines)) + 1 if lines else 0
        if summary:
            s = fit_to_budget(["Summary:"] + summary.split("\n"), budget_tokens - used, count_tokens)
            if s:
                lines.append(s)
        text = "\n".join(lines)
        while text and count_tokens(text) > budget_tokens:  # last resort: one line is over budget
            text = text[: int(len(text) * 0.9)]

        doc_ids = [c for c in cited[-8:] if c in text]
        # a question that names its own section and does not point back needs no help from old turns
        # (naming only an Act is not enough: "is that allowed under the Contract Act?" still points back)
        own = anchors(query, {"section", "doc_id"}) and not _BACKREF.search(query)
        items = [{"kind": "key_fact", "turn": t, "text": f} for t, f in facts]
        items.append({"kind": "summary", "text": summary})
        return MemoryRead(text=text, doc_ids=doc_ids, items=items, retrieval_hint="" if own else self._hint(facts))

    @staticmethod
    def _hint(facts) -> str:
        """Topic words of the key facts (said twice, to outweigh the question's own filler
        words in BM25) plus the doc id a 'section N of Act X' statement points at."""
        words, ids = [], []
        ordered = facts[:1] + facts[:0:-1]  # turn 1, then newest first
        for _, f in ordered:
            f = re.sub(r"(\d)-([A-Za-z]{1,2})\b", r"\1\2", f)  # 489-F -> 489F, as the corpus writes it
            codes = [c for name, c in ACTS.items() if name in f.lower()] + ANCHORS["code"].findall(f)
            ids += [f"{c}-{n.upper()}" for n in _SEC_NUM.findall(f) for c in codes]
            f = ANCHORS["money"].sub(" ", ANCHORS["date"].sub(" ", f))  # these only pull in unrelated judgments
            w = [x for x in re.findall(r"[A-Za-z0-9][\w'\-]*", f) if x.lower() not in _FILLER]
            if words and len(words) + len(w) > HINT_WORDS:
                break
            words += w[:HINT_WORDS]
        return " ".join(words * 2 + list(dict.fromkeys(ids)))

    # ------------------------------------------------------------------ write
    def write(self, session_id, turn, user_msg, answer, state):
        facts = self.facts.setdefault(session_id, [])
        cited = self.cited.setdefault(session_id, [])
        prev = self.summary.get(session_id, "")

        # 1. a correction replaces the old value everywhere it is stored
        replaced = self._apply_correction(session_id, user_msg)
        prev = self.summary.get(session_id, "")

        # 2. loss guard: store the message verbatim if it holds an anchor the key facts lack
        held = " ".join(f for _, f in facts)
        old_values = [old.lower() for old, _ in replaced]  # and the year inside an old date
        missing = [a for a in anchors(user_msg) if not _has(held, a) and not any(a.lower() in o for o in old_values)]
        asks_back = "?" in user_msg and _BACKREF.search(user_msg)
        stored = bool(turn == 1 or (missing and not asks_back))
        if stored:
            fact = _clip(user_msg, FACT_CHARS)
            cut = [a for a in anchors(user_msg) if not _has(fact, a)]
            if cut:
                fact += " | " + ", ".join(cut)
            facts.append((turn, fact))
            while len(facts) > MAX_FACTS:
                facts.pop(1)  # oldest first, but never turn 1

        # 3. rewrite the summary with the model; fall back to a plain line if the guard rejects it
        bot = _clip(getattr(answer, "answer", "") or "", 300)
        cites = list(getattr(answer, "citations", []) or [])
        new, reason = "", "no backend"
        if self.backend is not None:
            user = (f"PREVIOUS SUMMARY:\n{prev or '(none yet)'}\n\nNEW TURN {turn}:\nUser: {user_msg}\n"
                    f"Assistant: {bot} (cited: {', '.join(cites) or 'nothing'})\n\nUPDATED SUMMARY:")
            try:
                raw = self.backend.generate(
                    [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}], self.seed)[0]
                new = re.sub(r"<think>.*?(?:</think>|$)", "", raw or "", flags=re.S)
                new = re.sub(r"^\s*```\w*\s*|\s*```\s*$", "", new.strip()).strip()
                source = " ".join([prev, held, user_msg, bot, " ".join(cites), str(turn)])
                reason = self._reject(new, source)
            except Exception as e:  # a failed summary call must not lose the turn
                reason = f"backend error: {type(e).__name__}"
        if reason:
            line = "" if stored else f"User (turn {turn}): {_clip(user_msg, 200)}"
            kept = [x for x in prev.split("\n") if x] + ([line] if line else [])
            while len(kept) > 1 and len(" ".join(kept).split()) > SUMMARY_WORDS:
                kept.pop(0)
            new = "\n".join(kept)
        self.summary[session_id] = new

        # 4. remember cited ids, but only documents the bot had really seen this turn
        seen = {h.doc_id for h in state.get("hits") or []} | set(state.get("memory_ids") or [])
        seen_base = {s.split("@")[0] for s in seen}
        for c in cites:
            if (c in seen or c.split("@")[0] in seen_base) and c not in cited:
                cited.append(c)

        return [{"turn": turn, "key_fact_stored": stored, "key_facts": [f for _, f in facts],
                 "summary_source": f"fallback ({reason})" if reason else "model",
                 "summary": new, "corrected": [f"{o} -> {n}" for o, n in replaced], "cited": list(cited)}]

    @staticmethod
    def _reject(new: str, source: str) -> str:
        """Drift guard. Returns the reason the rewrite is refused, or '' if it is accepted."""
        if not new:
            return "empty"
        if "{" in new or '"answer"' in new:
            return "json"
        if len(new.split()) > SUMMARY_HARD_WORDS:
            return "too long"
        extra = _numbers(new) - _numbers(source)
        if extra:
            return "number not in conversation: " + ", ".join(sorted(extra))
        def secs(t):
            return {n.replace("-", "").lower() for n in _SEC_NUM.findall(t)}
        # a section number must have been a section number or a doc id before, not a day or an amount
        extra = secs(new) - secs(source) - {n.lower() for n in re.findall(r"-(\d+[A-Za-z]*)\b", source)}
        if extra:
            return "section not in conversation: " + ", ".join(sorted(extra))
        src = source.lower()
        for kind in ("doc_id", "act"):
            for a in anchors(new, {kind}):
                name = re.sub(r",?\s*\d{4}$", "", a).lower()
                if name not in src:
                    return f"{kind} not in conversation: {a}"
        return ""

    def _apply_correction(self, session_id: str, user_msg: str) -> list[tuple[str, str]]:
        """'It was 5 May 2024, not 3 March 2025' or 'Correction: it was 5 May 2024': swap the
        old value for the new one in the key facts and the summary. Only when exactly one old
        and one new value of a kind can be identified: the old one must follow not / rather
        than / instead of, or the message must say correction / I meant / my mistake. Anything
        less clear is left to the model and the verbatim line."""
        facts = self.facts.get(session_id, [])
        strong = bool(_CORRECTION.search(user_msg))
        held = " ".join(f for _, f in facts)
        done = []
        for kind in ("date", "section", "money"):
            in_msg = anchors(user_msg, {kind})
            new = [a for a in in_msg if not _has(held, a)]
            named = [a for a in in_msg if _has(held, a)]
            negated = [a for a in named if re.search(_NEGATION + re.escape(a), user_msg, re.I)]
            in_held = anchors(held, {kind})
            old = negated if len(negated) == 1 else [] if not strong else named if len(named) == 1 else in_held
            if len(new) == 1 and len(old) == 1:
                rx = re.compile(r"(?<!\w)" + re.escape(old[0]) + r"(?![\w-]|,\d)", re.I)
                facts[:] = [(t, rx.sub(new[0], f)) for t, f in facts]  # in place: write() holds this list
                self.summary[session_id] = rx.sub(new[0], self.summary.get(session_id, ""))
                done.append((old[0], new[0]))
        return done
