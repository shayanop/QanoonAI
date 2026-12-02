# MEMORY.md: Group G10, memory type M1 (rolling summary)

Code: `agent/memory/m1_summary.py`. Self-check: `python tests/test_m1.py`.

## 1. What our memory stores
Three small things per session, all plain text:

- **Key facts**: a list of `(turn, text)`. Each is a user message kept word for word (clipped to 300 characters, at most 6 lines). A message becomes a key fact when it is turn 1, or when it contains an "anchor" that no key fact holds yet as a whole value (`section 4` is not held by `section 489-F`). Anchors are found with regexes: section references (`section 72`, `s. 489-F`, `u/s 302`), the seven Act names and their short codes, dates, years, document ids (`PPC-379`, `SHC-140894`) and money amounts.
- **Summary**: one narrative string, target 150 words, rewritten after every turn by the same backbone model with a dedicated summary prompt (`self.backend.generate`, same seed).
- **Cited ids**: document ids the bot cited in earlier turns and had really retrieved or read from memory that turn.

## 2. Write policy
| Question | Our rule |
| --- | --- |
| What is written to memory? | The user message as a key fact (rule in section 1), a rewritten summary, and the grounded citations of the answer. The model sees: previous summary, the new user message, the bot answer clipped to 300 characters, and its citations. |
| When is it written (every turn, only when a fact is found, ...)? | The summary and cited ids on every turn. A key fact only on turn 1 or when the message brings a new anchor. Questions that only point back ("based on what I told you at the start ...?") are not stored as key facts. |
| What is never written? (tool outputs, retrieved documents, the bot's guesses, ...) | Retrieved documents, graph state, prompts, and citations the bot had not seen that turn. The bot's answer text never enters the key facts or the retrieval hint. A rewrite is thrown away (drift guard) if it is empty, contains JSON, is over 220 words, or contains a number, section number, document id or Act name that is not in the previous summary, the key facts or the new turn (a section number must have been a section number or document id there, not a day or an amount). The same fallback is used if the summary model call raises an error. The guard cannot catch invented words that carry no number or Act name. The fallback is: previous summary plus one line `User (turn N): <message, 200 characters>`, oldest lines dropped over 150 words. |
| How is a new item scored before it is kept? (M2: relevance, recency, importance) | No score (M1). The only test is "does it carry an anchor we do not hold yet". If clipping a key fact cuts an anchor off, the anchor is appended to the line, so every anchor of a stored message stays in memory. |
| What happens when the user corrects an earlier fact? | The summary prompt tells the model to replace the old value. In addition, the old value is replaced by the new one inside the key facts and the summary when exactly one old and one new date, section or amount can be identified. The old value is the stored value that follows "not", "rather than" or "instead of" ("5 May 2024, not 3 March 2025"); or, when the message says "correction", "I meant" or "my mistake", the one stored value of that kind. Words like "actually" or "sorry" alone do not trigger a replacement, because they also open ordinary new messages. Unclear corrections are stored as a new key fact, and the header tells the bot that later lines override earlier ones. |

## 3. Read policy
| Question | Our rule |
| --- | --- |
| What is read back for a new message? | A header line, the key facts as `- (turn N) text`, one line `Assistant cited earlier: <ids>` (last 8), then `Summary:` and the summary. Typical size is 60 to 120 tokens in our mock runs, against a 768 token budget. `doc_ids` are the cited ids shown in the text. |
| How is it ordered or ranked? | Fixed order: turn 1 key fact, other key facts oldest to newest, cited ids, summary. No ranking against the query. |
| What is dropped first when it does not fit `memory_budget_tokens`? | The summary, oldest lines first (`fit_to_budget`). Then the oldest key facts other than turn 1. Turn 1 goes last; if a single line is still over budget the text is cut from the end. At write time, a 7th key fact pushes out the oldest one that is not turn 1. |
| What do we add to `retrieval_hint`, and why? | Only words from the key facts (the user's own statements): turn 1 first, then newest, at most about 40 words, with full dates, money amounts and chat filler words ("I need help with a matter about") removed, written twice, plus the document id implied by "section N of Act X" (for example `TPA-72`). The fixed BM25 retriever adds the hint to the query; "section N" triggers its section boost and the topic words match the section title. Saying the words twice stops the question's own filler from outweighing them. The hint is empty when the new question names its own section number or document id and does not point back ("this section", "what I told you", "my matter"), so a fresh self-contained question is retrieved on its own words. On the 546 T3/T4 sessions of dev and train, the gold document was ranked first in 92% of cases (top 5 in 99%) with this hint, against 81% with the raw turn 1 text and 0% with no hint. |

## 4. State versus memory
Retrieved documents, hits and scores, the built prompt, the raw model output and the citation flags stay in graph state and traces only: they are large, they can be fetched again, and storing them would turn the bot's guesses into "facts". Memory keeps only what the user said, a short summary of the conversation, and the ids of documents the bot both saw and cited.

## 5. Three example conversations
**The transcripts in examples 1 and 3 come from mock-backend runs (`--backend mock`, dev split, seed 13). They must be replaced with hf-backend traces before submission.** With the mock backend the summary rewrite is always rejected as JSON, so the summary shown is the fallback form.

### Example 1: memory working normally
`DEV-T3-0041`, gold `PPC-86`.

| Turn | User | Memory after the turn (`memory_write`) |
| --- | --- | --- |
| 1 | I need help with a matter about offence requiring a particular intent or knowledge committed by one who is intoxicated. It happened on 15 September 2025. | key fact stored (turn 1); summary empty; cited `PPC-86` |
| 2 | I have already talked to my family about it. | no new key fact; summary `User (turn 2): I have already talked to my family about it.` |
| 3 | The other person involved is my neighbour. | summary gains `User (turn 3): The other person involved is my neighbour.` |
| 4 | I still have some messages from that time on my phone. | summary gains the turn 4 line |
| 5 | Based on what I told you at the start, which section of the Pakistan Penal Code, 1860 applies to my matter? | (question, not stored as key fact) |

`memory_read` at turn 5 (114 tokens):
```
User's facts, word for word (later lines override earlier ones):
- (turn 1) I need help with a matter about offence requiring a particular intent or knowledge committed by one who is intoxicated. It happened on 15 September 2025.
Assistant cited earlier: PPC-86
Summary:
User (turn 2): I have already talked to my family about it.
User (turn 3): The other person involved is my neighbour.
User (turn 4): I still have some messages from that time on my phone.
```
Hint: `a offence requiring a particular intent or knowledge committed by one intoxicated` (twice). Retrieved: `PPC-86, PPC-85, PPC-251, PPC-250, PPC-477A`. Answer: "The relevant provision is Pakistan Penal Code, 1860, section 86 ..." citing `PPC-86` (correct). M0 on the same session retrieved nothing useful because turn 1 had left its 2-turn window.

### Example 2: the user corrects an earlier fact
From `tests/test_m1.py` (`test_user_correction_replaces_old_value`), with a scripted model.

| Turn | User | Memory after the turn |
| --- | --- | --- |
| 1 | My phone was stolen on 3 March 2025. | key fact `(turn 1) My phone was stolen on 3 March 2025.`; summary `The user's phone was stolen on 3 March 2025.` |
| 2 | Sorry, it happened on 5 May 2024, not 3 March 2025. | `corrected: 3 March 2025 -> 5 May 2024`; no new key fact, because the new date is now held |

`memory_read` after turn 2:
```
User's facts, word for word (later lines override earlier ones):
- (turn 1) My phone was stolen on 5 May 2024.
Summary:
The user's phone was stolen on 5 May 2024.
```
The old date is gone from both parts. The same test checks that "I have not received the other Rs. 5,000" is not treated as a correction of an earlier "Rs. 3,000".

### Example 3: a case where our memory still fails, and why
`DEV-T4-0074`, gold `CPC-96`.

| Turn | User | Retrieved (top 3) | Bot cited | Memory after the turn |
| --- | --- | --- | --- | --- |
| 1 | I am preparing a case note on section 96 of the Code of Civil Procedure, 1908. | TPA-96, CPC-96, PPC-96 | TPA-96 | key fact stored; cited `TPA-96` |
| 2 | I also need the exact citation for my file. | TPA-96, CPC-96, PPC-96 | TPA-96 | summary gains the turn 2 line |
| 3 | Please keep your answer short. | TPA-96, CPC-96, PPC-96 | TPA-96 | summary gains the turn 3 line |
| 4 | Has this section been amended? Which law made the most recent change, and in which year? | TPA-96, CPC-96, PPC-96 | TPA-96 | |

`memory_read` at turn 4 (75 tokens):
```
User's facts, word for word (later lines override earlier ones):
- (turn 1) I am preparing a case note on section 96 of the Code of Civil Procedure, 1908.
Assistant cited earlier: TPA-96
Summary:
User (turn 2): I also need the exact citation for my file.
User (turn 3): Please keep your answer short.
```
Why it fails: the memory did its job on the user's fact (section 96 and the Act are kept, and the hint brings `CPC-96` into the top 5 on every turn), but two things go wrong. First, the retriever's section boost applies to section 96 of every Act, and the hint cannot fully separate them, so `TPA-96` stays first. Second, the bot's wrong citation from turn 1 was a document it had really seen, so it is stored and shown as `Assistant cited earlier: TPA-96`, which can pull later answers to the wrong Act. Memory does not check that a cited document matches the Act the user named. Other known limits: the hint is not ranked against the new question, so after a change of topic a follow-up that points back ("has this section been amended?") is still steered by the turn 1 words first; a correction that names several values of the same kind is not replaced automatically; and the summary costs one extra model call per turn (latency, not prompt tokens).
