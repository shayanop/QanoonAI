# MODEL_CARD.md: Group G10, training type A2 (QLoRA SFT, then DPO)

> **Action needed before submission:** upload `G10_A2/adapters/a2/` (from `G10_Kaggle_A2_Training_Output.zip`) to a Hugging Face repo or a Google Drive folder that anyone with the link can open, and paste the link in the first row below. The instructor loads the adapter to re-run 10% of our answers.

## Adapter
| Item | Value |
| --- | --- |
| **Download link for graders** | **https://www.kaggle.com/code/i220854muhammadmomin/g10-a2-recovery/output** |
| Training notebook output (Kaggle) | https://www.kaggle.com/code/i220854muhammadmomin/g10-a2-recovery/output (holds `G10_A2/adapters/a2/`; the notebook must be public for graders to open it) |
| Base model | `Qwen/Qwen3-4B-Instruct-2507` (from `harness/config.yaml`) |
| Method | 4-bit NF4 QLoRA SFT (A1), then DPO starting from A1 with a frozen copy of A1 as the reference |
| `adapter_hash` in the run manifests | `5c627d574065` (every A2 result file in `results/`) |
| SHA-256 of `adapter_model.safetensors` | `458c6edcc1a18884ba2132482a7185a7a212b82a103cbc4750ec094d47177bbb` |
| Full training archive | `G10_Kaggle_A2_Training_Output.zip` (254 MB: A1 and A2 adapters, loss plots, `training_run.json`, `kaggle_recovery.log`). Kept outside git, which rejects files over 100 MB. |

## Training data
| Item | Value |
| --- | --- |
| Source | `python -m harness.build_sft_data` on `harness/data/train.jsonl` |
| SFT examples | **1,851** (limit 2,000) |
| Preference pairs (A2) | **1,851**, of which **187** are abstention turns. Built by `scripts/build_dpo_data.py` (the same code is in section 5 of the notebook) |
| Leakage check | `OK: no overlap with evaluation questions.` for `data_sft.jsonl` and `data_dpo.jsonl` (the notebook runs `harness.leakage_check` on both before training) |
| Length | Long prompts are fitted into 2,048 tokens by trimming the DOCUMENTS block only; the system prompt, memory, question and reply are kept. The longest prepared pair is 2,031 tokens. |

**How the rejected answers are made.** Each pair reuses one training prompt; `chosen` is the reference answer.
- **Answerable turn:** `rejected` is the chosen answer with one gold citation swapped for a decoy, keeping the wording. Decoys come first from the documents shown in the prompt, ranked by same-Act section proximity and then by word overlap with the question. If the prompt has none, a BM25 search of the corpus is used, then the whole corpus. Every gold base id (and its versions) is excluded.
- **Abstention turn:** `rejected` is a confident reply claiming the best-ranked decoy governs the issue; `chosen` stays "I am not sure".

## Settings (match `harness/config.yaml`)
| Setting | Value |
| --- | --- |
| Quantisation | NF4, double quantisation, FP16 compute |
| Epochs | 2 (SFT), 1 (DPO, as in the starter notebook) |
| LoRA r / alpha / dropout | 16 / 32 / 0.05 |
| Learning rate | 0.0002 (SFT), 0.00005 (DPO) |
| DPO beta | 0.1 |
| Max sequence length | 2,048 |
| Seed | 13 |

## Cost
| Item | Value |
| --- | --- |
| GPU | 1 × Tesla T4 (Kaggle) |
| Wall clock | SFT 437.9 min; DPO 567.3 min in checkpointed segments, including reference scoring (Kaggle's session limit stopped one segment; the recovery notebook resumed from step 50 and finished step 232) |
| GPU-hours | **16.75** |

## Training curves
![SFT training loss](report/figures/sft_loss.png)

![DPO reward margin](report/figures/dpo_margin.png)

The DPO log (`kaggle_recovery.log`) shows the preference task was **too easy**. From mid-training, preference accuracy is 1.0, loss about 0.0001 and the reward margin about 14–15. The rejected answers had log-probability near −180 against about −9 for the chosen ones. The model separated the pairs almost immediately, so DPO taught it to avoid our decoy patterns more than to choose the right citation.

## Results
**Practice set (100 conversations):** not run. The 3-seed practice-set evaluations were not completed, so there is no score, accuracy or citation F1 for M0+A2.

**Estimated score on the secret test.** `scripts/estimate_scores.py` scores the 172 sessions whose answer the corpus fixes (88 T5, 54 T4, 20 T3, 10 T1) with the harness's own scoring code. M0+A0 gets 50.7 ± 2.3 and **M0+A2 48.0 ± 1.2** (3 seeds each); with memory, M1+A0 gets 93.2 (1 seed) and M1+A2 73.2 ± 0.8 (2 seeds). This is an estimate on a subset that favours memory and refusal questions, not the official score.

**Secret test (371 conversations, 931 turns per run, 3 seeds each; no public answers):**

| Version | Tokens/turn | Latency p50 | Citation blocked by cite_check | Reply not valid JSON | "I am not sure" | "I am not sure" excluding blocked turns (seed 13) |
| --- | --- | --- | --- | --- | --- | --- |
| M0+A0 | 1,841 | 9.8 s | 4.0% | 0.3% | 41.6% | 37.8% |
| M0+A2 | 1,716 | 7.7 s | 32.5% | 4.8% | 67.2% | 33.9% |

A2 is shorter and faster, and without the blocked turns it refuses slightly *less* than the base model. But it cites a document it was not shown on about a third of turns, and our blocking citation monitor turns each of those into "I am not sure. I could not verify all cited sources…". It also drops the JSON wrapper on about one turn in twenty, mostly on refusals and amendment answers (227 of the 4,655 A2 secret-test replies; 80 of them start "I am not sure. The documents…" and 40 "Yes. The most recent amendment note…").

## Known failure cases
Verified against the traces; all are rows of `ERRORS.csv`.

| Run | Session, turn | Code | What happened |
| --- | --- | --- | --- |
| M0+A2, seed 13 | `TST-T3-0045`, 2 | E5 | Cited `LA-118`, which does not exist in the corpus; the monitor blocked the answer. |
| M1+A2, seed 13 | `TST-T3-0044`, 2 | E5 | Cited `PA-364`, an id of an Act that is not in the corpus; blocked. |
| M0+A2, seed 13 | `TST-S-0171`, 4 | E8 | Answered in plain text ("Yes. The text of section 113 of the Transfer of Property Act…") with no JSON object. |
| M1+A2, seed 13 | `TST-S-0151`, 5 | E2 | Cited the right section `PPC-438` but gave 1860; its latest amendment is the Law Reforms Ordinance, 1972. |
