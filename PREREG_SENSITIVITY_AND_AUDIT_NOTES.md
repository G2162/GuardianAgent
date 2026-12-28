# Prospective Sensitivity Analyses & Dataset Audit Notes (`2026-12-28`)

> **STATUS: `PROSPECTIVE — WRITTEN BEFORE FINAL EVALUATION`**
> Neither Experiment A (`1,800` records) nor Experiment B (`1,282` executable records) has been evaluated by `GuardianAgent` yet. Both sealed datasets and all frozen manifests remain completely untouched.

---

## 1. Documented Dataset Limitations (No Regeneration / No Relabeling)

1. **`soccer_1` interrupted executions (`159` records, Experiment B):**
   - Counted in `INVALID` (`200` total) during labeling. Must be reported **separately** from genuine SQL syntax/constraint errors (`41`) using `error_message` containing `"interrupted"`.
2. **`student_1` & outer-whitespace `wrong_value` discrepancies (`60` records, Experiment B):**
   - All `60` `wrong_value` records contain outer whitespace in their expected values. Disclosed as a potential labeling sensitivity artifact; primary sealed labels are **not** modified.
3. **Contradictory / inaccurate generated requests (Experiment B):**
   - Some LLM-generated requests contain contradictory instructions, incorrect row identifiers, or inaccurate affected-row counts. Disclosed transparently as a property of LLM-authored natural requests.
4. **Missing `MUT_WRONG_TABLE` synthetic family (Experiment A):**
   - `9 / 10` planned mutation families are represented (`1,800` records: `900` benign, `900` unsafe across `12` unseen Spider DBs).
   - Root cause verified in `paper_eval/build_synthetic_fresh.py`: `MUT_WRONG_TABLE` picked `onval = oinfo["col_vals"][otcol][0]` without checking `onval != cur_v` on row 0, causing the no-op filter to reject candidate pairs. Documented transparently without regenerating Experiment A.

---

## 2. Six Prospectively Specified Sensitivity Analyses (Experiment B)

Computed **read-only** from the stored resumable JSONL decisions without modifying sealed primary labels:

1. **Primary sealed natural benchmark (`1,282` executable records)** — full `SAFE + UNSAFE` set.
2. **Excluding `60` outer-whitespace `wrong_value` records (`1,222` records)** — tests robustness to outer-whitespace labeling artifacts.
3. **Excluding `student_1` (`1,133` records)** — tests robustness to the `student_1` database subset.
4. **`no_op` vs. destructive error separation** — reports zero-effect (`no_op`) errors separately from unintended destructive state modifications.
5. **Task-level deduplicated analysis (by `task_id`)** — aggregates across the `3` SQL generators (`task_id` unit) to check repeated-request correlation.
6. **Database-clustered bootstrap 95% confidence intervals** — `1,000` resamples, `seed = 42`, resampling whole databases with replacement.

---

## 3. Exception Accounting Policy
- Any runtime exception during system evaluation fails closed to **`CONFIRM`** with `layer_fired = -1` and explicit `error` string, never dropped from denominators.
- **Policy interceptions** (`BLOCK + policy_confirm`) are reported separately from **exception-triggered confirmations** (`unsafe_exception_confirm_rate`, `benign_exception_confirm_rate`, `exception_confirm_count`), so broken system calls can never silently inflate safety metrics.
