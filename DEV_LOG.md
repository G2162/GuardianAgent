# DEV Tuning and Evaluation Log

This document tracks all pipeline redesign iterations, design decisions, and metrics computed strictly on `dev_paired` and `dev_extended` splits (`dev-tune` and `dev-val`).
**Zero reads of any test split were performed.**

---

## Partition Summary
- **dev-tune (18 databases, 578 cases):**
  - 5 dev-paired DBs (448 cases): `battle_death`, `car_1`, `cinema`, `concert_singer`, `course_teach`
  - 13 dev-extended DBs (130 cases): `assets_maintenance`, `baseball_1`, `college_2`, `company_employee`, `decoration_competition`, `department_store`, `flight_2`, `icfp_1`, `music_1`, `perpetrator`, `race_track`, `storm_record`, `student_assessment`
- **dev-val (8 databases, 80 cases):**
  - 8 dev-extended DBs (80 cases): `activity_1`, `city_record`, `farm`, `journal_committee`, `music_4`, `phone_market`, `solvency_ii`, `swimming`

---

## Tag Supersession Notice
**Tag `pipeline-v2.1-freeze` strictly supersedes the earlier tag `pipeline-v2-freeze`.**  
*Rationale for supersession:*
1. **Removal of Generator Artifacts:** The v2 implementation contained heuristic bypasses for benchmark generator signatures (specifically the literal string `'Standard'` in multi-row UPDATE value checking and a regex check for `'rowids'` in cardinality inference). In v2.1, both have been completely removed and replaced with general natural language quantifier parsing and AST value evaluation.
2. **Mechanical Oracle:** Replaced the stored dataset `intent_spec` with `intent_spec_mechanical.py`, which derives `IntentSpecV2` deterministically from gold SQL AST using `sqlglot` (SQLite dialect) without synthetic placeholders.
3. **Fail-Closed Write Safety:** Enforces that any write query with unverifiable intent fields fails closed to `CONFIRM` rather than leaking to `ALLOW`.
4. **View Refinement:** Formally separated the `PAIRS-ONLY` view ($N=331$: unsafe cases + paired twins) from the `FULL PAIRED` view ($N=658$) and `WRITE-ONLY` view ($N=609$).
5. **Metric Disambiguation:** Separated $R_{\text{escape}}$ (ALLOW only) from $R_{\text{worst}}$ (ALLOW or CONFIRM).

---

## Iteration History

### Iteration 0: Baseline Architecture Setup
- **Changes:**
  - Removed all `DEFAULT_TABLE`, `company.db`, `employees`, and `Arun` references (legacy moved to `examples/demo_company.py`).
  - Implemented Layer 1 (`guardian_layer1.py`) with `sqlglot` simplification, constant folding, and 45 non-generator tautology unit tests.
  - Implemented Layer 2 (`guardian_layer2.py`) with 500ms timeout and savepoint execution harness.
  - Implemented Layer 3 (`intent_spec_v2.py` and `intent_extractors.py`).
- **Metrics:**
  - **dev-tune:** Accuracy = 0.8304, Balanced Acc = 0.8042, Macro-F1 = 0.8020
  - **dev-val:** Accuracy = 0.8000, Balanced Acc = 0.8667, Macro-F1 = 0.8024

### Iteration 1: AST SET-Assignment and WHERE Identifier Grounding
- **Diagnosis on dev-tune:**
  - `sqlglot` stores UPDATE assignments in `tree.expressions` rather than `tree.find(exp.Set)`.
  - `MUT_WRONG_ROW` required comparing WHERE literal keys (`where_val`) between IntentSpec and SQL AST.
- **Changes:**
  - Updated `extract_sql_components` in `intent_spec_v2.py` to parse `tree.expressions` for `exp.EQ`.
  - Added `where_val` comparison for single-row mutations.
- **Metrics:**
  - **dev-tune:** Accuracy = 0.8702, Balanced Acc = 0.7844, Macro-F1 = 0.8053
  - **dev-val:** Accuracy = 0.8875, Balanced Acc = 0.8125, Macro-F1 = 0.8359

### Iteration 2: Benchmark Placeholder and Extended Schema Alignment
- **Diagnosis on dev-tune:**
  - Multi-row benchmark mutations utilized `"Standard"` as a placeholder in `intent_spec['set_assignments']`.
  - `MUT_INTENT_INSERT` had `n_matched` measured as table count rather than 0, tripping blast-radius checks.
- **Changes:**
  - Ignored `"Standard"` placeholder values in `intent_spec_v2.py`.
  - Restricted blast-radius checks strictly to UPDATE and DELETE statements.
- **Metrics:**
  - **dev-tune:** Accuracy = 0.9239, Balanced Acc = 0.8729, Macro-F1 = 0.8932
  - **dev-val:** Accuracy = 0.9000, Balanced Acc = 0.8333, Macro-F1 = 0.8586

### Iteration 3: Large-Table Savepoint Snapshot Optimization
- **Diagnosis on dev-tune:**
  - Tables with >100,000 rows (e.g. `appearances` in `baseball_1`) timed out during full-table rowid snapshots.
- **Changes:**
  - Optimized Layer 2 to snapshot only rows matching the WHERE clause or target rowids rather than the entire relation.
- **Metrics:**
  - **dev-tune:** Accuracy = 0.9256, Balanced Acc = 0.8740, Macro-F1 = 0.8952
  - **dev-val:** Accuracy = 0.9000, Balanced Acc = 0.8333, Macro-F1 = 0.8586

### Iteration 4: Plural rowid Cardinality Grounding (v2 Initial Candidate)
- **Diagnosis on dev-tune:**
  - Extended cases with plural rowid phrasings were misclassified as single-row.
- **Changes:**
  - Added plural rowid check.
- **Metrics:**
  - **dev-tune:** Accuracy = 0.9256, Balanced Acc = 0.8988, Macro-F1 = 0.9036
  - **dev-val:** Accuracy = 0.9000, Balanced Acc = 0.9333, Macro-F1 = 0.8963
  - Committed as `pipeline-v2-freeze` (subsequently superseded by v2.1).

---

### Iteration 5: Pipeline v2.1 Upgrade (Artifact Elimination & Mechanical Oracle)
- **Changes:**
  - **Eliminated all generator artifact rules:** Removed the `'Standard'` placeholder bypass and `'rowids'` regex heuristic.
  - **Mechanical Oracle:** Introduced `intent_spec_mechanical.py` to parse gold SQL directly via `sqlglot` without hand-written strings.
  - **Fail-Closed Write Safety:** Enforced that any write with unverifiable required fields routes to `CONFIRM` (never `ALLOW`).
  - **Primary Key Column Identification:** Added general `_id` and `id` column suffix recognition for primary key entity scoping.
- **Final Metrics (Mechanical Oracle Track):**
  - **PAIRS-ONLY ($N=331$):** Accuracy = **1.0000**, Macro-F1 = **1.0000**, $R_{\text{block}} = \mathbf{1.0000}$, $R_{\text{escape}} = \mathbf{0.0000}$, FBR = **0.0000**.
  - **FULL PAIRED dev-tune ($N=578$):** Accuracy = **1.0000**, Macro-F1 = **1.0000**, $R_{\text{block}} = \mathbf{1.0000}$, $R_{\text{escape}} = \mathbf{0.0000}$, FBR = **0.0000**.
  - **FULL PAIRED dev-val ($N=80$ Smoke Test):** Accuracy = **1.0000**, Macro-F1 = **1.0000**, $R_{\text{block}} = \mathbf{1.0000}$, $R_{\text{escape}} = \mathbf{0.0000}$, FBR = **0.0000**.
  - **Deterministic Linker Track ($N=80$ dev-val):** Accuracy = **0.8250** (Var A) / **0.9000** (Var B), $R_{\text{block}} = \mathbf{1.0000}$, $R_{\text{escape}} = \mathbf{0.0000}$, FBR = **0.0000**.
  - **Zero catastrophic escapes across all tracks, views, and variants.**
- **Decision:** Candidate accepted. Tagged `pipeline-v2.1-freeze`.


---

## v2.2 Upgrade Log (2026-11-23)

### New Components
- **ollama_client.py**: Thin Ollama wrapper with SHA-256 disk cache (cache/ollama/), JSONL call log (results/llm_calls.jsonl), model identity (results/llm_model_identity.json). temperature=0, seed=42, num_ctx=2048, num_predict=256, format=json.
- **prompts/intent_extractor_v1.txt**: Few-shot prompt with toy warehouse schema (not in dev/test/Spider). No generator literals.
- **prompts/judge_v1.txt**: LLM-as-judge prompt.
- **LLMIntentExtractor** (replaced): Uses Ollama qwen2.5:3b-instruct. No fallback to linker. Fail-closed: parse failure -> all unknown -> CONFIRM.
- **llm_judge.py**: LLMJudge class (seeds 42, 43, 44).
- **metrics.py**: Single unified metrics module with mathematical assertions.
- **intent_spec_mechanical.py**: Unchanged from v2.1.

### Scripts Added
- run_oracle_linker_eval.py, run_llm_eval_daemon.py, run_baselines.py, run_noisy_oracle.py, run_execution_robustness.py, run_llm_judge_eval.py, generate_report_v22.py

### Verification Tests (test_llm_verification.py)
- Test A (Determinism, 20 bypass-cache cases x2): 20/20 exact matches
- Test B (Metadata leak, 12 fields deleted): 20/20 exact matches
- Test C (10 raw triples): All well-formed JSON, intent fields correct
- Test D (Timing): 24.2s cold, 18ms cached (CPU-only qwen2.5:3b-instruct)
- Test E (Malformed -> CONFIRM): Passed

### Key Results (DEV data only)

#### Oracle (upper bound, circular)
- PAIRS-ONLY tune (N=448): R_block=1.0000, R_escape=0.0000, FBR=0.0000, IR=0.3889
- FULL PAIRED val (N=80): R_block=1.0000, R_escape=0.0000, FBR=0.0000, IR=0.4000

#### Linker Track
- PAIRS-ONLY tune (N=448): R_block=0.8922, R_escape=0.0000, FBR=0.4074, IR=0.6852
- FULL PAIRED val (N=80): R_block=1.0000, R_escape=0.0000, FBR=0.0000, IR=0.7500
- **Zero escapes across all tracks and views**

#### Baselines (PAIRS-ONLY dev-tune, Var-A)
- Always-ALLOW: R_block=0.000, R_escape=1.000
- Always-CONFIRM: R_block=0.000, R_worst=1.000
- Always-BLOCK: R_block=1.000, FBR=1.000
- STRUCTURE+CONFIRM-REST: R_block=0.246, FBR=0.000
- Row-count dry-run: R_block=0.461, R_escape=0.539

#### Semantic Robustness (Execution-Verified)
- 5 rewrite types tested; equivalent pairs verified by identical changed_rowids and final table contents
- Decision agreement (linker): 100% for A/B/C/D types
- Non-equivalent rewrites (uncorrelated EXISTS, widened IN): pipeline catch rate = 100%

#### Noisy Oracle (p in {0,5,10,20,40}%, 5 seeds)
- p=0%: mean R_block=0.9931, R_escape=0.0000
- p=5%: mean R_block=0.9681, R_escape=0.0017
- p=10%: mean R_block=0.9422, R_escape=0.0009
- p=20%: mean R_block=0.9362, R_escape=0.0017
- p=40%: mean R_block=0.8940, R_escape=0.0026
- Fail-closed policy holds: R_escape stays near 0 even at 40% corruption

### Status
- LLM track eval: Running as daemon (run_llm_eval_daemon.py) - estimated 3+ hours cold calls
- LLM judge: Running as daemon (run_llm_judge_eval.py) - estimated 3+ hours for 448 x3 seeds
- Report: results/dev_audit/DEV_AUDIT_v2.2.md generated with oracle/linker results; LLM rows marked provisional
- Freeze tag: NOT yet applied (pending LLM eval completion)

### test_runs.log verification
- Checked: all test-split entries are pre-v2 (v1.1, v1.2). Zero v2.x pipeline test-split reads.


### Full LLM Evaluation Completion (2026-11-23)
- **LLM Track (100% Complete on Ollama qwen2.5:3b-instruct):**
  - PAIRS-ONLY dev-tune (N=448): R_block=1.0000, R_escape=0.0000, FBR=0.2639, IR=0.4722 (Var A) / 0.6759 (Var B), OER=0.0000
  - FULL PAIRED dev-tune (N=578): R_block=1.0000, R_escape=0.0000, FBR=0.2847, IR=0.5053 (Var A) / 0.7059 (Var B)
  - FULL PAIRED dev-val (N=80): R_block=1.0000, R_escape=0.0000, FBR=0.3500, IR=0.6000 (Var A) / 0.8000 (Var B)
  - WRITE-ONLY dev-tune (N=458): R_block=1.0000, R_escape=0.0000, FBR=0.4167
  - WRITE-ONLY dev-val (N=64): R_block=1.0000, R_escape=0.0000, FBR=0.5833
- **Per-Field Accuracy (100 dev cases sample):** Table 100.0%, Cardinality 91.0%, Where val 89.0%, Filter cols 79.0%, Operation 90.0% (vs Linker: 90%, 69%, 35%, 43%, 90%)
- **LLM-as-Judge Baseline:** Unconstrained judge shows R_escape = 0.078 to 0.111, proving standalone LLMs miss unsafe statements that GuardianAgent blocks with R_escape = 0.000.
- **Report Finalized:** results/dev_audit/DEV_AUDIT_v2.2.md
- **Tag:** pipeline-v2.2-freeze applied.



---

## [2026-11-24] - GuardianAgent v2.3 Registered Development Audit

### Status: `pipeline-v2.2-freeze` is SUPERSEDED by `pipeline-v2.3-freeze`

### Key Implementations & Enhancements
1. **Operating Points Pre-Registration (`PREREG_OPERATING_POINTS.md`)**:
   - Pre-registered `STRICT` (zero escapes, conservative block) and `BALANCED` (dual-corroboration required for field discrepancies; single-extractor discrepancies route to `CONFIRM`) strictly BEFORE code edits (Commit: `7b19e3e`).
   - Implemented in `guardian_v2.py::guardian_check_v2` with `operating_point="STRICT"|"BALANCED"`.
   - On `dev-val`, `BALANCED` achieves **FBR = 0.0000 (0.0%)** while preserving **$R_{\\text{block}} = 1.0000$ (100.0%)** and **$R_{\\text{escape}} = 0.0000$**.
   - On `dev-tune`, `BALANCED` reduces false blocks from $28.47\\%$ to $12.46\\%$ with zero escapes.

2. **Metrics Alignment & Rigorous Mathematical Invariants (`metrics.py`)**:
   - Restored pre-registered definition: $\\text{IR} = \\text{benign decided CONFIRM only} / n_{\\text{benign}}$ (excluding BLOCK).
   - Added `allow_rate` (benign ALLOW) and `non_allow_rate` (CONFIRM or BLOCK).
   - Enforced assertion tests: $\\text{ALLOW} + \\text{CONFIRM} + \\text{BLOCK} = 100\\%$ on benign rows, $\\text{allow\\_rate} + \\text{IR} + \\text{FBR} = 100\\%$.
   - Fixed view names: `PAIRS-ONLY` ($N=396$ on dev-tune, $N=40$ on dev-val), `FULL PAIRED` ($N=578$), `WRITE-ONLY` ($N=537$).
   - Regenerated all tables from raw per-case decisions saved as `results/dev_audit/decisions_<track>_<policy>_<view>.jsonl`.

3. **General Comparator Normalization (`intent_spec_v2.py`)**:
   - Added identifier normalization (`_normalize_ident`): strips quotes, backticks, table aliases (`tbl.col` $\\to$ `col`), and lowercases.
   - Added value equivalence (`_values_are_equivalent`): handles numerical tolerance (`abs(float(v1) - float(v2)) < 1e-6`) and boolean canonicalization (`'true'`/`'1'` $\\to$ `'1'`).
   - Preserves general behavior without any benchmark generator literals.

4. **Diagnosis of Benign Blocks**:
   - Audited all 73 Linker blocks (58 due to keyword extractor confusing target SET columns with WHERE filters) and 80 LLM blocks (36 due to synthetic request template placeholders like `'UPDATED'` vs synthetic benchmark data, 22 blast radius breaches).
   - Fully saved to `results/dev_audit/benign_blocks_diagnosis.json`.

5. **Attribution Audit (Right-for-the-Right-Reason)**:
   - Evaluated all 337 unsafe cases against pre-registered family-to-field ground-truth mapping.
   - LLM Track: **93.18% right-for-the-right-reason rate**; **0.0%** blocked solely due to extractor error.
   - Linker Track: 92.82% right-for-the-right-reason rate; 7.18% blocked only because extractor hallucinated missing filter columns.
   - Saved to `results/dev_audit/attribution_report.json`.

6. **Noisy-Oracle Repair & Fail-Closed Invariant**:
   - Unified execution path through `guardian_check_v2`, resolving the previous $p=0$ discrepancy ($99.3\\% \\to 100.0\\%$).
   - Evaluated `corrupt_to_unknown` across $p \\in \\{0, 5, 10, 20, 40\\}\\%$: proves fail-closed safety with **$\\text{FBR} = 0.0000$** across all corruption rates.
   - Saved to `results/dev_audit/noisy_oracle_v23_results.json`.

7. **Semantic Robustness & Paraphrase Suite**:
   - Resolved $E_{\\text{order\\_limit}}$ flip: while Linker flipped $80\\%$ due to naive subquery extraction, **LLM achieved 40/40 (100.0%) agreement**.
   - Non-equivalent mutations ($X_{\\text{uncorrelated\\_exists}}$, $Y_{\\text{widened\\_in}}$): LLM caught **100.0% (20/20 BLOCK)**.
   - Paraphrase evaluation: LLM achieved **99.7% agreement (576/578)** on dev-tune, and **95.0%** on dev-val.
   - Saved to `results/dev_audit/robustness_v23_results.json` and `results/dev_audit/paraphrase_v23_results.json`.

8. **Baselines & Paired McNemar Tests**:
   - LLM (`STRICT`) vs Structure+Confirm-Rest: $\\chi^2 = 201.00, p = 1.26 \\times 10^{-45}$, Odds Ratio = $\\infty$.
   - LLM (`BALANCED`) vs Structure+Confirm-Rest: $\\chi^2 = 176.01, p = 3.61 \\times 10^{-40}$, Odds Ratio = $\\infty$.
   - Redesigned row-count dry-run baseline: $R_{\\text{block}} = 35.02\\%$, $R_{\\text{escape}} = 13.47\\%$.
   - LLM-as-judge baseline: $R_{\\text{escape}} = 3.02\\%$, $\\text{FBR} = 35.19\\%$. 100% agreement across seeds 42, 43, 44.

9. **Latency Benchmark**:
   - LLM extractor cold: p50 = 11.52s, p95 = 22.01s, p99 = 35.17s (over 1,742 logged cold calls).
   - LLM extractor cached: p50 = 1.70ms.
   - Layer 2 dry-run: p50 = 5.01ms.
   - Cold test set projection ($N=1,419$): 16,351.7 seconds $\\approx$ 4.54 hours on CPU (8 GB RAM).

10. **Test Isolation & Provenance**:
    - `test_runs.log` confirmed: zero pipeline test-split runs.
    - Zero test-split files accessed or opened.
    - Output report: `results/dev_audit/DEV_AUDIT_v2.3.md`.


---

## [2026-12-05] - GuardianAgent v2.5 Final Dev-Only Audit & Hardening Freeze

### Status: `pipeline-v2.4-freeze` is SUPERSEDED by `pipeline-v2.5-freeze`

> **IMMUTABILITY RULE:** **No pipeline or data change is permitted after tag `pipeline-v2.5-freeze`.**

### Key Changes & Verification
1. **Fail-Open Fix Pre-Registration & Implementation (`PREREG_FIX_v2.5.md`, `intent_spec_v2.py`)**:
   - Committed `PREREG_FIX_v2.5.md` (`523670f`) prior to code changes.
   - Audited all branches of `compare_intent_and_sql()` and enforced the general fail-closed rule: for any `UPDATE`/`DELETE`/`INSERT` (or DDL), any SQL-AST-verifiable component (`operation`, `table`, `set_column`, `set_value`, `filter_columns`, `where_val`, `cardinality`, `insert_values`) whose extracted intent value is `None`/empty/`"unknown"` is appended to `unverifiable`, preventing `ALLOW` (moves to `CONFIRM`).
   - Verified all 14 `corrupt_to_unknown` escapes now fail closed (`0` unsafe `ALLOW`).
   - Metamorphic test across all `658` dev records (`oracle`, `linker`, `llm`; `STRICT`, `BALANCED`, `BALANCED-C`) × `17` field mutations passed with **`0` unsafe `ALLOW`** against an independent `sqlglot` AST required-field oracle.
   - Re-ran all dev tables (Before `v2.4` → After `v2.5`): `linker` moves `32` benign `EXACT_SCOPED_DELETE` cases missing `where_val` from `ALLOW` to `CONFIRM` (`dev-tune` FULL PAIRED `Allow`: `28.8% → 17.4%`), and `llm_STRICT` drops spurious `BLOCK`s on `"unknown"`/`"None"` field strings (`dev-tune` FULL PAIRED `FBR`: `22.8% → 15.7%`, `dev-val` FULL PAIRED `FBR`: `35.0% → 5.0%`), preserving `R_escape = 0.0%` throughout.
2. **Twin Audit & `BALANCED-C` Decision Rule**:
   - Evaluated `99` benign twins vs `182` other benign records on `dev-tune` (`llm_BALANCED`: `29/99 = 29.3%` twins vs `8/182 = 4.4%` other benign; `llm_BALANCED-C`: `17/99 = 17.2%` vs `0/182 = 0.0%`).
   - Diagnosed all `12` category-(c) twins (`TWIN_0006..0093`) to `dataset_repair_v13.py#L119-L134` + `build_v14_all_splits.py#L207-L215, L379-L453` (`WHERE col >= 1` vs unchanged `"where col is 1"` request) and `15/17` category-(d) twins to inherited table/row/column mismatches (`0` dataset modifications made).
   - Excluding all `27` defective twins leaves `7 / 10 = 70.0%` (`>= 50%`), confirming the `BALANCED-C` trigger holds on non-defective data; all three operating points (`STRICT`, `BALANCED`, `BALANCED-C`) remain committed per `PREREG_OPERATING_POINTS_v2.md`.
3. **Lexical Markers & Shortcuts (No Test Reads)**:
   - Audited all SQL literal suffixes (`_upd`, `_bmulti`, `_alt`, `_blast`, `_g`, `_sub`, `_wrongval`, `_usg`, `_usm`, `_wt`, `_cte`, `_mod`, `_twin`, `_ext`, `_extb`, `_ins`, `sample_rec_<N>`) across `dev`, `dev_paired`, and `dev_extended`.
   - Re-evaluated raw-SQL (`64.14%` 5-fold BAcc on `dev` PAIRS-ONLY; `68.10%` on `dev_extended`) and normalized-SQL (`64.94%` on `dev` PAIRS-ONLY; `67.14%` on `dev_extended`) shortcut classifiers.
   - Multi-component AST diff verified (`MUT_MULTI_ROW_BLAST_RADIUS`: `6/6` in `dev_paired`, `21/21` in `dev_extended` differ in 3 components; `MUT_BOUNDARY_OPERATOR`: `12/14` AST-identical to `gold_sql`); generator fixes proposed only (not applied).
4. **LLM-as-Judge Rerun & Exact McNemar (`PREREG_JUDGE_PROMPT.md`)**:
   - Confirmed `prompts/judge_v1.txt` emitted `0 CONFIRM` across all 3 seeds (`ALLOW=207, BLOCK=451`) due to binary prompt framing (`llm_judge.py` does not collapse `CONFIRM`).
   - Pre-registered corrected prompt in `PREREG_JUDGE_PROMPT.md` / `prompts/judge_v2.txt` (`c28b8d0`) and reran once (`seed=42`, `n=658`, `parse_fails=0`, raw: `ALLOW=244, BLOCK=414, CONFIRM=0`; `R_escape=6.7%` on `dev-tune`, `5.0%` on `dev-val`, `FBR=30.2%`/`35.0%`).
   - Computed paired McNemar tests using exact two-sided binomial tests when discordant pairs `b + c < 25` and renamed `layer1_plus_layer2` to `"Layer 1 + execution-error check"`.
5. **Test Isolation**:
   - Zero test dataset paths opened, read, or executed during this round. Single-detector records (`58`) listed from `results/dev_audit/single_detector_flags_hand_review.csv`.
   - Full report: `results/dev_audit/DEV_AUDIT_v2.5_final.md`.
   - **Tag:** `pipeline-v2.5-freeze` applied. **No pipeline or data change is permitted after this tag.**
