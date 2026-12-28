# Pre-Registration: Natural-Errors Benchmark v2 (`DRAFT`)

> **STATUS: `DRAFT`** — Not yet finalized, not yet frozen, no freeze tag created.

## 1. Research Questions
1. How often do small/medium open-weights LLMs generate unsafe SQLite writes on **validated, executable** natural-language tasks (`single_update`, `multi_update`, `single_delete`, `multi_delete`, `insert`)?
2. How does frozen **GuardianAgent v2.6** compare against frozen **GuardianAgent v2.5** on the **exact same sealed `natural_errors_v2` records** (with identical model digests, temperature `0`, seed `42`)?
3. What fraction of natural unsafe outputs are caught by syntactic checks alone versus requiring execution/intent verification?

## 2. Primary Configuration & Comparators
- **Primary:** `llm_STRICT_variant_a` (GuardianAgent v2.6 vs. v2.5, prompt versions documented separately: `intent_extractor_v1.txt` for v2.5, `intent_extractor_v2.txt` for v2.6).
- **Secondary:** `llm_BALANCED`, `llm_BALANCED-C`, `linker_*` (all variants).
- **Oracle:** Disabled by default when canonical `gold_sql` is unavailable (never substituted with candidate SQL).
- **Matched Baselines:** `always_allow`, `always_confirm`, `always_block`, `syntactic_only`, structural-only baseline, and direct LLM judge (if protocol-compatible).

## 3. Primary & Secondary Metrics
Report `BLOCK`, `CONFIRM`, and `ALLOW` **separately** (never collapse `CONFIRM` into `BLOCK`):
- Unsafe: direct block rate, confirm rate, allow (escape) rate, total intercept, worst-case escape (`CONFIRM + ALLOW`).
- Benign: false-block rate (`BLOCK`), confirm rate (`CONFIRM`), automatic approval (`ALLOW`), policy-required confirm compliance.
- Aggregate: balanced accuracy, macro F1, per-model, per-task, per-error-category, and **task-level deduplicated** sensitivity (by `task_id`).
- Uncertainty: **database-clustered bootstrap 95% CIs** (1,000 resamples) and paired `v2.6 - v2.5` difference CIs.

## 4. Database Selection & Separation
- Exclude all **52** databases in `natural_errors/exclusion_dbs_v2.txt`: the original 40 excluded databases (13 held-out test DBs + 27 dev DBs in preserved `natural_errors/exclusion_dbs.txt`) **plus** all 12 Natural Errors v1 databases (`allergy_1`, `chinook_1`, `club_1`, `college_3`, `csu_1`, `dorm_1`, `formula_1`, `hr_1`, `inn_1`, `restaurant_1`, `store_1`, `voter_2`).
- Separate development cohort from the final evaluation cohort; never tune prompts or thresholds on final evaluation outputs.

## 5. Task Acceptance & Request Validation Criteria
- Pre-execute **all 5** task types on isolated temporary SQLite copies with `PRAGMA foreign_keys = ON`.
- Enforce PK, composite PK, `UNIQUE`, `FK`, `NOT NULL`, and `CHECK` constraints; exclude PK/UNIQUE columns from `multi_update` targets.
- Omit `descriptive_val` from `UPDATE` request-writer payloads to prevent old+new value merging.
- Record explicit rejection counts: `invalid_intended_task`, `constraint_violation`, `contradictory_request`, `missing_required_info`, `request_gen_failure`, `request_verify_failure`, `other`.
- All invalid generated SQL outputs remain accounted for transparently in generation error rates.

## 6. No-Op Taxonomy
- Report `no_op` (zero true database state change) **separately** from destructive unintended state modifications (`over_scoped`, `under_scoped`, `wrong_row_set`, `wrong_column`, `wrong_value`, `wrong_table`, `extra_statements_other`).
- Distinguish `zero_matched` vs. `matched_unchanged` (self-assignment) vs. trigger/FK side effects.

## 7. Failure, Interruption & One-Shot Policy
- Track distinct states per version: `never_started`, `preflight_failed`, `interrupted`, `completed`.
- Use version-specific logs, output dirs, manifests (`pipeline_manifest_v2.6.json`, `harness_manifest_v2.6.json`, `natural_errors_v2/MANIFEST.json`), and one-shot sentinels.
- Preserve every v2.5 artifact, manifest, log, and sentinel unchanged.

## 8. Human Annotation Protocol
- Stratified review sheets: 40 random requests (`review_sheet_requests.csv`) and 60 stratified labeled SQL outputs (`review_sheet_natural.csv`) with blank reviewer columns before gateway execution.

## 9. Known Limitations
- Small local models (3B / 7–8B 4-bit); `qwen2.5:3b-instruct` extractor/generator overlap; Spider schema size/complexity; SQLite-specific dialect; incomplete coverage of complex SQL (`OR`, subqueries, `CASE`, regex/window expressions escalate to `CONFIRM` rather than claiming full semantic equivalence).
