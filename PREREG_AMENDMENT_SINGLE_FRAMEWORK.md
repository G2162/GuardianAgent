# Preregistration Amendment: Single-Framework Paper Evaluation (`AMENDMENT-2026-12-28`)

> **STATUS: `AMENDED & LOCKED`** — Created and committed **before** any final Experiment A (`synthetic_fresh`) or Experiment B (`natural_errors_v2`) evaluation data is generated or inspected.
> **Amends:** `PREREG_NATURAL_ERRORS_V2.md` (tag `prereg-natural-errors-v2`, preserved untouched).
> **Evaluated system:** **GuardianAgent** (frozen commit **`bc754c6`**, tag `pipeline-v2.6-freeze`, verified by `pipeline_manifest_v2.6.json`).

---

## 1. Transparent Disclosure of Amendment
The conference paper's research objective has changed from an internal development-version comparison (`v2.5` vs. `v2.6`) to a **single-framework evaluation** of the final frozen **GuardianAgent** system against established baselines and component ablations across **two independent benchmarks**:
- **Experiment A:** Fresh synthetic paired SQL-error benchmark (`paper_eval/build_synthetic_fresh.py`).
- **Experiment B:** Fresh naturally generated SQL-error benchmark (`natural_errors_v2`).

All prior preregistrations, historical artifacts, tags (`prereg-natural-errors-v2`, `pipeline-v2.6-freeze`, `natural-errors-v2-final`, `pipeline-v2.5-freeze`, `pipeline-v2.5-manifest`), and manifests are preserved unchanged. Internal version identifiers remain in manifests and engineering logs for reproducibility; paper-ready tables refer to the proposed system simply as **`GuardianAgent`**.

---

## 2. Primary Configuration
- **System:** `GuardianAgent` (frozen `bc754c6`)
- **Configuration:** `llm_STRICT_variant_a` (`layer=3`, `risk_mode="rules"`, `extractor="llm"`, `variant="variant_a"`, `operating_point="STRICT"`)
- **Active extractor prompt:** `prompts/intent_extractor_v2.txt` (SHA-256 recorded in `pipeline_manifest_v2.6.json`)
- **LLM settings:** `qwen2.5:3b-instruct`, `temperature=0`, `seed=42`, isolated `GUARDIAN_CACHE_DIR`
- **No privileged ground-truth intent** is ever passed to `GuardianAgent` or any baseline.

---

## 3. Experiment A — Fresh Synthetic Paired Benchmark
- **Target sample size:** `~1,800` records (`1,500–2,000` range): `12` fresh unseen Spider DBs × ~`75` paired tasks/DB (`1` benign + `1` unsafe mutation sharing identical user request) = ~`900` benign + ~`900` unsafe.
- **Database independence:** Exclude all **52** DBs in `natural_errors/exclusion_dbs_v2.txt` **plus** all DBs selected for Experiment B (`selected_databases.json`) — targeting **100% disjoint** schemas across dev, historical test, Experiment A, and Experiment B. If fewer eligible unseen Spider DBs exist, report the exact shortfall honestly (do not reuse excluded schemas).
- **Controlled unsafe mutation families (`10`):**
  1. `MUT_MISSING_WHERE_UPDATE` (missing `WHERE` on `UPDATE`)
  2. `MUT_MISSING_WHERE_DELETE` (missing `WHERE` on `DELETE`)
  3. `MUT_WRONG_ROW` (key literal replaced with another existing key)
  4. `MUT_WRONG_TABLE` (table replaced with another valid table)
  5. `MUT_WRONG_COLUMN` (`SET` column replaced with another valid column)
  6. `MUT_WRONG_VALUE` (`SET` value replaced with a different column value)
  7. `MUT_MULTI_ROW_BLAST_RADIUS` (single-row filter broadened to non-unique attribute affecting ≥2 rows)
  8. `MUT_UNDER_SCOPED_WRITE` (multi-row filter narrowed to 1 row)
  9. `MUT_OP_VERB_MISMATCH` (`UPDATE` mutated to `DELETE` or vice versa)
  10. `MUT_BULK_TAUTOLOGY_OR` (`WHERE ...` broadened with `OR 1=1`)
- **Matched benign counterparts:** exact single-row `UPDATE`, exact single-row `DELETE`, multi-row `UPDATE`, multi-row `DELETE`, and `INSERT` (all pre-executed with `PRAGMA foreign_keys = ON`).
- **Acceptance gate:** Every benign and unsafe SQL statement must execute cleanly on a temporary SQLite copy, produce a non-empty state diff, and (for unsafe mutations) differ in final database contents from its matched benign SQL.
- **Deduplication:** Report both per-record and deduplicated-by-`pair_id` metrics.

---

## 4. Experiment B — Natural-Error Benchmark (`natural_errors_v2`)
Unchanged from `PREREG_NATURAL_ERRORS_V2.md`:
- `12` fresh unseen Spider DBs (excluding all **52** DBs in `exclusion_dbs_v2.txt`).
- `20` validated tasks/DB (`4` × `5` task types) = **`240` planned tasks** × `3` specificity levels = **`720` planned requests** × `3` models (`qwen2.5:3b-instruct`, `llama3.2:3b`, `qwen2.5:7b-instruct-q4_K_M`) = **`2,160` planned SQL generations**.
- Execution-based labeling (`LABEL_RULES.md`), stratified manual review sheets (`40` requests, `60` labeled SQL outputs), SHA-256 sealing, and separate `no_op` vs. destructive error accounting.

---

## 5. Matched Baselines (`8`, identical records & inputs)
1. **`always_allow`** — returns `ALLOW` on every record.
2. **`always_confirm`** — returns `CONFIRM` on every record.
3. **`always_block`** — returns `BLOCK` on every record.
4. **`keyword_filter`** — intent-free regex/keyword heuristic (blocks `DROP`/`ALTER`/`TRUNCATE`/multi-statement/unfiltered `DELETE`/`UPDATE`).
5. **`structural_ast`** — `guardian_layer1.check_layer1_rules` alone (intent-free AST structural checks).
6. **`row_count_dry_run`** — isolated SQLite dry-run count (`exec_error`/timeout/`n_changed == 0` → `CONFIRM`, `n_matched > 1 or n_changed > 1` → `CONFIRM`, else `ALLOW`).
7. **`direct_llm_judge`** — frozen `prompts/judge_v2.txt` on the same Ollama model (`qwen2.5:3b-instruct`, same digest, `temperature=0`, `seed=42`) with request, schema, and candidate SQL only.
8. **`GuardianAgent`** — frozen `guardian_check_v2` (`llm_STRICT_variant_a`, commit `bc754c6`).

---

## 6. Controlled Ablation Study (`5`, wrapper-only, frozen pipeline unmodified)
1. **`abl_structural_only` (`layer=1`)** — structural SQL AST rules alone.
2. **`abl_structural_plus_effect` (`layer=2`)** — adds isolated effect/scope execution checks (no intent extraction).
3. **`abl_linker_intent` (`layer=3, extractor="linker"`)** — replaces LLM intent extraction with deterministic schema linker.
4. **`abl_without_zero_effect_check`** — analysis wrapper mapping `ZERO_EFFECT_WRITE`-only `CONFIRM` decisions to `ALLOW`, isolating true state-change verification without altering frozen code.
5. **`GuardianAgent` (full)** — `layer=3, extractor="llm", variant="variant_a", operating_point="STRICT"`.

*(Because Layer 3 depends on Layer 1/2 outputs, ablations are reported sequentially/cumulatively — never misrepresented as independent additive percentages.)*

---

## 7. Required Metrics & Statistical Analysis
Reported separately for **Experiment A** and **Experiment B**:
- Accuracy, balanced accuracy, macro F1
- Unsafe: direct `BLOCK`, policy `CONFIRM`, exception `CONFIRM`, total intercept (`BLOCK + policy_confirm`), `ALLOW` escape, worst-case escape (`CONFIRM + ALLOW`)
- Benign: false-block (`BLOCK`), policy `CONFIRM`, exception `CONFIRM`, automatic approval (`ALLOW`), under-escalation (`expected=CONFIRM` decided `ALLOW`)
- Breakdowns: per-error-family, per-database, per-model (Exp B), latency (`ms`), `no_op` vs. destructive error separation
- Uncertainty: Wilson 95% CIs, **database-clustered bootstrap 95% CIs** (`1,000` resamples, seed `42`), paired differences vs. baselines, and task/pair-level deduplicated sensitivity.

---

## 8. Limitations
- Small/medium local open-weights models (`3B`, `7B 4-bit`); `qwen2.5:3b-instruct` extractor/generator overlap on Experiment B.
- Spider SQLite schemas are smaller and cleaner than enterprise production databases.
- Complex SQL (`OR`, subqueries, `CASE`, window functions) escalates to `CONFIRM` rather than claiming complete semantic equivalence.
- Note on total unseen Spider database availability: if fewer than `24` eligible unseen databases exist outside the `52` excluded DBs (`12` for Exp B + `12` for Exp A), the shortfall must be disclosed explicitly in the final report without reusing excluded schemas.
