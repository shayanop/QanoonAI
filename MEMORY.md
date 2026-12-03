# MEMORY.md: Group G10, memory type M1 (rolling summary)

Code: `agent/memory/m1_summary.py`. Self-check: `python tests/test_m1.py`. Switched off with `--memory M0` (nothing else changes).

## 1. What M1 stores
One plain-text **summary per session**, rewritten after every turn by the same backbone model and run seed. It ends with a line `Topic: <current legal subject>`, for example `Topic: section 54 of the Contract Act, 1872`. Alongside it, M1 keeps the set of **confirmed document ids**: ids the user typed, that retrieval returned that turn, and that are still in the summary. `reset()` clears both.

## 2. Rules
| Question | Rule |
| --- | --- |
| What is written, and when? | After **every** turn the model gets the previous summary, the new user message and the bot's answer text (only if it parsed and was not an abstention, with document ids stripped), and rewrites the summary. The prompt says: keep exact dates, amounts, sections, Act and party names; carry earlier facts through unrelated turns; **apply the user's latest corrections**; attribute reported facts; never add anything absent from the input; end with the Topic line. |
| How is the topic chosen? | The **last legal reference in the user's message** if there is one, otherwise the previous topic's reference, otherwise the model's topic, otherwise the previous topic. A section the user names always beats the model's paraphrase. |
| What is never written? | Retrieved documents and scores, citation lists, prompts, raw output and graph state (they stay in traces). Document ids that appear only in the model's rewrite are deleted, so a hallucinated id can never become "remembered". An unusable rewrite (empty, JSON, or "I am not sure / I cannot summarize") is discarded: the previous summary is kept and `User reports: <message>` is appended. |
| What is read back? | The summary, clipped to the 768-token memory budget with the backend tokenizer: oldest lines are dropped first, and an oversized single line keeps its end. The Topic line is last, so it survives. `doc_ids` = confirmed ids still in the text. |
| Retrieval hint | Up to 20 words of the Topic line are added to the BM25 query, unless the new question names its own section or document id. |
| Corrections | Handled by the rewrite prompt ("apply the user's latest corrections, distinguishing a corrected fact from a separate event"). There is no rule-based replacement, so a correction is only as good as the model's rewrite (see example 2). |

## 3. Three conversations from the real runs
All three come from the secret-test traces of **M1+A0, seed 13** (`traces/G10_M1+A0_test_s13_*.jsonl`, hf backend).

**Example 1, memory working: `TST-S-0071`.** Turn 1: *"I am reading section 54 of the Contract Act, 1872 on reciprocal promises."* Turns 2–4 add unrelated details ("He is demanding that I complete my side", "We signed an agreement in 2024", "I will take the papers to my lawyer on Monday"). After turn 4 the summary reads: *"The user intends to consult their lawyer on Monday regarding the breach of reciprocal obligations under Section 54 of the Contract Act, 1872. … Topic: section 54 of the Contract Act, 1872"*. Turn 5 asks *"Has the section I mentioned been amended?"*. The topic hint puts `CA-54` first in retrieval, and the bot answers *"…amended by the Federal Laws (Revision and Declaration) Ordinance, 1981"* citing `CA-54`, which is correct. The M0 baseline on the same session had lost turn 1, retrieved only judgments, and cited `SHC-105154` (ERRORS.csv, E3).

**Example 2, a correction: `TST-S-0259`.** Turn 1: *"I lent Nadia my cello to use for a rehearsal."* Summary: *"…the loan was gratuitous, even though Nadia promised to return it…"*. Turn 2: *"Correction: Sara borrowed it. Nadia only introduced us."* The rewrite after turn 2: *"Correction: Sara borrowed the cello, and Nadia only introduced the parties. … even though Sara promised to return it afterward."* Two unrelated turns later, turn 5 asks *"Who was the bailee under the Contract Act, based on what I told you?"* and the bot answers *"Sara was the bailee"*. The same happens with a date in `TST-S-0079`: *"Correction: … the incident was on 10 May 1978, not 1968"* is rewritten into the summary as 10 May 1978 and used in later answers.

**Example 3, memory failing: `TST-S-0183`.** Turn 1: *"I have been given section 54 of the Contract Act, 1872."* Turn 2: *"My teammate has section 81 of the Transfer of Property Act, 1882."* Because the topic takes the user's **latest** legal reference, it switches to `section 81 of the Transfer of Property Act, 1882` at turn 2 and stays there. Turn 5: *"Looking only at my section, not my teammate's: has it been amended?"*. The hint pulls `TPA-81`, and the bot answers about TPA-81 (Act XX of 1929) instead of CA-54 (1981 ordinance). This is ERRORS.csv E1/E4: a wrong fact from memory. The rule that makes example 1 work (a section the user names always wins) cannot tell "my section" from "my teammate's section".

## 4. Known limits
- The summary also absorbs the bot's own legal reading (in `TST-S-0029` it keeps "an attempt to commit theft under Section 511" from the bot's first answer), which can pull later retrieval toward that section.
- One extra model call per turn: median latency on the secret test is 22.1 s per turn against 9.8 s for M0, while the answer call uses fewer tokens per turn (1,622 against 1,841), because a summary is shorter than two raw turns.
