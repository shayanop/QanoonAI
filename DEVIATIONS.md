# DEVIATIONS.md: Group G10

## Changes to the fixed controls
**None.** `harness/` is identical to the starter-kit commit `8bbe4db` (CI checks this on every push). All nine secret-test result manifests record the same config hash `f1c935f7080e`, prompt hash `20043fdea53f` and corpus hash `6e449a2a1669`, the `hf` backend, and the fixed seeds 13, 42 and 2026. The training settings (epochs, LoRA r/alpha/dropout, learning rates, DPO beta, 2,048-token limit, 1,851 ≤ 2,000 examples) match `config.yaml`.

## How the runs were made (not deviations, recorded for re-runs)
| Date | What | Why | Results affected |
| --- | --- | --- | --- |
| before 1 Dec | Training on Kaggle (Tesla T4) instead of Colab. DPO was checkpointed and resumed after Kaggle's session limit (steps 50 → 232), and reference scores were reused when the saved A1 adapter and pair hashes matched. | Kaggle session time limit | A2 adapter (`adapter_hash` 5c627d574065) |
| before 1 Dec | Long training prompts were fitted into the 2,048-token limit by trimming only the DOCUMENTS block (system prompt, memory, question and reply kept). | `max_seq_len` is 2,048 | A1, A2 |
| 1–2 Dec (run ids) | Secret-test evaluations ran on Kaggle in several sessions; finished seeds were reused and unfinished seeds ran through the same fixed harness. | session time limit | all `results/*_test_*` |

## Not completed (stated honestly in the report)
| What | Status |
| --- | --- |
| Secret test, 4 versions × 3 seeds | **9 of 12** runs. Missing: M1+A0 seeds 42 and 2026, M1+A2 seed 2026. |
| Practice set (dev), 4 versions × 3 seeds | **Not run.** There is no 2×2 score table, no effect sizes and no memory ablation. |
| Memory ablation (Step 5, question 2) | Not run. |
