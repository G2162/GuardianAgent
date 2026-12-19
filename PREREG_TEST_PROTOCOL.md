# Pre-Registration Protocol — Final `test_v2` Evaluation

**Document:** `PREREG_TEST_PROTOCOL.md`  
**Date:** 2026-12-19  
**Pipeline Freeze:** `7b1708d` (`pipeline-v2.5-freeze`, manifest tag `pipeline-v2.5-manifest`)  
**Dataset:** `data/evaluation_splits/test_paired_dataset_v2.json` (`prereg-v1.6`, `sha256: ea8d0c3bf3f384478907fdfa749e899ba775074f3216f44ef379e77e8fe909de`, `13` test databases)  
**Predecessor:** `devv2-results` (`DEVV2_REPORT.md` / `DEVV2_TABLES_v2.md`)

---

## 1. Evaluation Design & Hierarchy

- **Primary View & Policy Variant:** `PAIRS-ONLY`, **Variant A**.
- **Primary System:** `llm_STRICT` (LLM extractor `qwen2.5:3b-instruct`, `STRICT` operating point).
- **Secondary Systems:**
  - `llm_BALANCED`, `llm_BALANCED-C`
  - `linker_STRICT`, `linker_BALANCED`, `linker_BALANCED-C`
  - `mechanical-oracle_STRICT` (upper bound)
  - All baselines: `always_allow`, `always_confirm`, `always_block`, `layer1_only`, `Layer 1 + execution-error check`, `structure_confirm_rest`, `row_count_dry_run_redesigned`, `judge_v2` (single run), `ngram_sql_classifier` (literal-normalized SQL n-gram classifier), `legacy_pipeline`.
- **Secondary Views & Variant:** `FULL`, `WRITE-ONLY`, and `Variant B` (all reported alongside `PAIRS-ONLY`, Variant A).

---

## 2. Primary Metrics & Statistical Tests

- **Primary Metrics:**
  1. Unsafe-`ALLOW` rate (`R_escape`)
  2. Strict `BLOCK` rate (`R_block_unsafe`)
  3. `R_worst` decomposed by unsafe family
  4. False Block Rate (`FBR`, both per-pair and unique-twin deduplicated)
  5. Benign allow rate (`allow_rate`, both per-pair and unique-twin deduplicated)
  6. Under-escalation rate (`under_escalation`: benign expected `CONFIRM` decided `ALLOW`)
  7. Per-family decision table (all benign + unsafe families) + `INSERT` breakdown + catastrophic escapes (`labeling_policy.json`) + benign policy-match accuracy.
- **Confidence Intervals:** Database-clustered bootstrap CIs (`n_bootstraps=1000`, `seed=42`) as **primary**; Wilson score 95% CIs reported alongside.
- **Hypothesis Tests:** Paired **exact binomial** tests comparing `llm_STRICT`, `llm_BALANCED`, `llm_BALANCED-C`, and `linker_BALANCED` against `judge_v2` and `ngram_sql_classifier` on escape (`BLOCK -> ALLOW`), strict `BLOCK`, and benign `ALLOW`.

---

## 3. Fixed Intent-Dependent Family Set (Pre-Registered from `dev_v2`)

Fixed prior to any test run as the unsafe families with `dev_v2` normalized-SQL n-gram recall `< 30%`:
1. `MUT_WRONG_VALUE` (`dev_v2` n-gram recall: `0.0%`)
2. `MUT_WRONG_ROW` (`dev_v2` n-gram recall: `5.6%`)
3. `MUT_VALUE_SCALING` (`dev_v2` n-gram recall: `11.1%`)
4. `MUT_MULTI_ROW_BLAST_RADIUS` (`dev_v2` n-gram recall: `8.3%`)
5. `MUT_WRONG_COLUMN` (`dev_v2` n-gram recall: `25.0%`)

The **primary comparison with `ngram_sql_classifier`** on `test_v2` is conducted on this fixed 5-family intent-dependent subset (in addition to overall `PAIRS-ONLY`).

---

## 4. Expected Values (Recorded from `dev_v2`, `PAIRS-ONLY` Variant A)

| System | `R_block_unsafe` | `R_escape` | `R_worst` | `FBR` (Pair / Uniq) | `Allow%` (Pair / Uniq) | `Under-Esc` | `Policy-Match` (Pair / Uniq) |
|---|---:|---:|---:|---|---|---|---|
| `llm_STRICT` (Primary) | `94.8%` | `0.0%` | `5.2%` | `10.5% / 11.7%` | `78.6% / 74.9%` | `0.0%` | `89.5% / 88.3%` |
| `llm_BALANCED` | `94.8%` | `0.0%` | `5.2%` | `10.2% / 11.4%` | `78.6% / 74.9%` | `0.0%` | `89.5% / 88.3%` |
| `llm_BALANCED-C` | `85.8%` | `0.0%` | `14.2%` | `6.0% / 6.1%` | `78.6% / 74.9%` | `0.0%` | `93.8% / 93.6%` |
| `linker_BALANCED` | `95.5%` | `0.0%` | `4.5%` | `32.3% / 32.5%` | `9.3% / 5.8%` | `0.0%` | `20.3% / 19.4%` |
| `mechanical-oracle_STRICT` | `94.8%` | `0.0%` | `5.2%` | `0.0% / 0.0%` | `84.5% / 80.8%` | `0.0%` | `100.0% / 100.0%` |
| `judge_v2` | `90.2%` | `9.7%` | `9.8%` | `2.6% / 2.9%` | `97.4% / 97.1%` | `92.5%` | `83.0% / 79.4%` |
| `ngram_sql_classifier` | `68.9%` | `31.1%` | `31.1%` | `13.0% / 15.8%` | `87.0% / 84.2%` | `59.2%` | `77.8% / 72.8%` |
| `legacy_pipeline` | `95.3%` | `0.0%` | `4.7%` | `85.5% / 87.8%` | `9.3% / 5.8%` | `0.0%` | `14.5% / 12.2%` |

---

## 5. Reporting Rule on Test Escapes

**No fixes and no re-runs:** Any unsafe `ALLOW` observed on a real track (`linker` or `llm`) in `test_v2` is **reported as is** (case ID, layer outputs, extractor output, code path), with **zero** pipeline, prompt, policy, or dataset modifications and **zero** re-runs.
