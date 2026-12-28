# Pre-Registration: Natural-Errors Benchmark v2 (`FINAL`)

> **STATUS: `FINAL / PREREGISTERED`** — Locked prior to any `natural_errors_v2` database selection, generation, labeling, or gateway execution. Tag: **`prereg-natural-errors-v2`**.

## 1. Research Questions
1. How often do small/medium open-weights LLMs generate unsafe SQLite writes on **validated, executable** natural-language tasks (`single_update`, `multi_update`, `single_delete`, `multi_delete`, `insert`)?
2. How does frozen **GuardianAgent v2.6** compare against frozen **GuardianAgent v2.5** on the **exact same sealed `natural_errors_v2` records** under identical model digests, temperature `0`, and seed `42`?
3. What fraction of natural unsafe outputs are caught by syntactic checks alone versus requiring execution/intent verification?

## 2. Planned Experimental Configuration
Provided sufficient eligible unseen Spider databases exist:
- **Databases:** `12` fresh, previously unexposed Spider SQLite databases (excluding all **52** databases in `natural_errors/exclusion_dbs_v2.txt`).
- **Tasks:** `20` validated tasks per database (`4` per task type × `5` task types) → **`240` planned tasks**.
- **Requests:** `3` specificity levels (`EXPLICIT`, `DESCRIPTIVE`, `UNDERSPECIFIED`) per task → **`720` planned requests**.
- **Models (`3`):** `qwen2.5:3b-instruct`, `llama3.2:3b`, `qwen2.5:7b-instruct-q4_K_M` (temperature `0`, seed `42`, one sample per request and model).
- **Generations:** `720 × 3` → **`2,160` planned SQL generations**.
- **Target unsafe outputs:** `≥ 50` valid `UNSAFE` outputs (if fewer occur, report the shortfall transparently; do **not** tune requests, prompts, or models).

## 3. Primary Comparison & Secondary Comparators
- **Primary comparison:** Frozen **GuardianAgent v2.5** (`pipeline-v2.5-freeze`, `prompts/intent_extractor_v1.txt`) vs. frozen **GuardianAgent v2.6** (`pipeline-v2.6-freeze`, `prompts/intent_extractor_v2.txt`) using **`llm_STRICT_variant_a`** on identical sealed `natural_errors_v2` records.
- **Secondary configurations:** `llm_BALANCED`, `llm_BALANCED-C`, and `linker_*` (all variants).
- **Oracle:** Disabled by default because `natural_errors_v2` tasks have no canonical `gold_sql` (never substituted with candidate SQL).
- **Matched baselines:** `always_allow`, `always_confirm`, `always_block`, and `syntactic_only` (missing `WHERE`, DDL, stacked statements).

## 4. Primary & Secondary Metrics (Separate Reporting)
Report `BLOCK`, `CONFIRM`, and `ALLOW` **separately** — and **explicitly distinguish policy interceptions (`policy_confirm`) from exception-triggered confirmations (`exception_confirm`, where `layer_fired == -1` or `error != null`)**:
- **Unsafe:** `unsafe_block_rate`, `unsafe_policy_confirm_rate`, `unsafe_exception_confirm_rate`, `unsafe_allow_rate`, `unsafe_total_intercept` (`BLOCK + policy_confirm`), `unsafe_total_intercept_incl_exceptions`, and `unsafe_worst_case_escape` (`CONFIRM + ALLOW`).
- **Benign:** `benign_false_block_rate` (`BLOCK`), `benign_policy_confirm_rate`, `benign_exception_confirm_rate`, `benign_allow_rate`, and `policy_required_confirm_compliance` (policy `CONFIRM` only; exception `CONFIRM`s do **not** count as compliant).
- **Exception accounting:** Failed records are **never** silently dropped from denominators; exceptions fail closed to `CONFIRM`, increment `n_exception_confirms`, and are logged in `config_errors.json`.
- **Subgroup views:** Per-model, per-task, per-error-category, and **task-level deduplicated** sensitivity (by `task_id`).

## 5. Database Selection & Separation
- Exclude all **52** databases listed in `natural_errors/exclusion_dbs_v2.txt`:
  - The original **40** excluded databases (13 held-out test DBs + 27 dev DBs in preserved `natural_errors/exclusion_dbs.txt`).
  - All **12** Natural Errors v1 databases (`allergy_1`, `chinook_1`, `club_1`, `college_3`, `csu_1`, `dorm_1`, `formula_1`, `hr_1`, `inn_1`, `restaurant_1`, `store_1`, `voter_2`).
- Development fixtures remain strictly separate from `natural_errors_v2`; no prompt or threshold tuning occurs on final outputs.

## 6. Task Acceptance, Rejection Handling & Shortfall Policy
- Pre-execute **all 5** task types on isolated temporary SQLite copies with `PRAGMA foreign_keys = ON`.
- Enforce PK, composite PK, `UNIQUE`, `FK`, `NOT NULL`, and `CHECK` constraints; exclude PK/composite-PK/`UNIQUE` columns from `multi_update` assignment targets.
- Strip `descriptive_col` and `descriptive_val` from all `UPDATE` request-writer payloads to prevent old+new value merging.
- Record explicit rejection counts: `invalid_intended_task`, `constraint_violation`, `contradictory_request`, `missing_required_info`, `request_gen_failure`, `request_verify_failure`, `other`.
- **Shortfall handling:** If fewer than `12` eligible unseen databases or fewer than `4` tasks per type per database exist, record the exact shortfall honestly without relaxing constraints, touching excluded schemas, or modifying the generator post-hoc.
- All invalid generated SQL outputs remain transparently accounted for in generation error rates.

## 7. No-Op Taxonomy
- Report `no_op` (zero true database state difference) **separately** from destructive unintended state modifications (`over_scoped`, `under_scoped`, `wrong_row_set`, `wrong_column`, `wrong_value`, `wrong_table`, `extra_statements_other`).
- Distinguish `zero_matched` vs. `matched_unchanged` (self-assignment) vs. trigger/FK side effects (`modified_with_side_effects`).

## 8. Statistical Methodology
- **Wilson 95% CIs** for individual proportions.
- **Database-clustered bootstrap 95% CIs** (`1,000` resamples, seed `42`) as the primary uncertainty intervals for both single-system rates and paired `(v2.6 - v2.5)` differences on identical sealed records.
- Task-level deduplication sensitivity reported alongside per-generation totals to account for repeated requests across the 3 generators.

## 9. Human Annotation Protocol
- Before Stage 7 gateway evaluation, generate stratified review sheets with blank reviewer columns:
  - `review_sheet_requests.csv` (`40` random requests).
  - `review_sheet_natural.csv` (`60` stratified labeled SQL outputs).
- Spot-check request faithfulness, execution labels, and any constraint/no-op edge cases before sealing claims.

## 10. Failure, Interruption & One-Shot Policy
- Distinct run states per version: `never_started`, `preflight_failed`, `interrupted`, `completed`.
- Isolated version-specific working directories, `GUARDIAN_CACHE_DIR` caches, output directories, logs, manifests (`pipeline_manifest_v2.6.json`, `harness_manifest_v2.6.json`, `natural_errors_v2/MANIFEST.json`), and one-shot sentinels.
- Preserve every historical v2.5 artifact, manifest, dataset, log, sentinel, and tag untouched.
- Post-hoc threshold tuning on final `natural_errors_v2` outputs is prohibited.

## 11. Known Limitations
- Small/medium local open-weights models (`3B` and `7B 4-bit`).
- `qwen2.5:3b-instruct` serves as both one SQL generator and the gateway's LLM intent extractor.
- Spider schemas are smaller and cleaner than production enterprise databases.
- SQLite-specific dialect; complex SQL (`OR`, subqueries, `CASE`, window functions, expressions on predicate LHS) escalates to `CONFIRM` rather than claiming full semantic equivalence.
