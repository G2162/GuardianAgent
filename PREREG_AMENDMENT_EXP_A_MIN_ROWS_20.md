# Prospective Preregistration Amendment: Experiment A `min_main_rows=20` (`AMENDMENT-2026-12-28b`)

> **STATUS: `PROSPECTIVE AMENDMENT — LOCKED`**
> **Scope:** **Experiment A (`synthetic_fresh`) ONLY.** Experiment B (`natural_errors_v2`) is sealed and **completely unchanged**.
> **Amends:** `PREREG_AMENDMENT_SINGLE_FRAMEWORK.md` (tag `prereg-paper-amendment-2026-12-28`, preserved untouched).
> **Evaluated system:** **GuardianAgent** (frozen commit **`bc754c6`**, tag `pipeline-v2.6-freeze`).

---

## 1. Transparent Timing & Observation Disclosure
- **Experiment B (`natural_errors_v2`)** dataset generation and sealing are already complete and **not modified, regenerated, or relabeled**:
  - `9` eligible unseen Spider databases (shortfall of `3` relative to planned `12`)
  - `178` constructed tasks, `494` verified requests, `1,482` generated SQL records
  - `1,282` executable records (`1,038` `SAFE`, `244` `UNSAFE`), `200` `INVALID`
- **Experiment A (`synthetic_fresh`)** has **NOT** been generated yet.
- **No final GuardianAgent evaluation outcomes** (nor any baseline/ablation outcomes) on either Experiment A or Experiment B have been executed or observed.

---

## 2. Database Eligibility Audit & Justification
Original Experiment A requirement: `min_main_rows = 30`, `n_databases = 12`, excluding all **52** historical databases (`natural_errors/exclusion_dbs_v2.txt`) plus the **9** selected Experiment B databases (**`61` total exclusions**).

Read-only audit across all **166** Spider SQLite databases:

| `min_main_rows` Threshold | Eligible Remaining Databases | Meets Planned `n_databases = 12`? |
|---:|---:|---|
| **`30` (original)** | **`0`** | No (infeasible) |
| `25` | `0` | No (infeasible) |
| **`20` (amended)** | **`16`** | **Yes (highest tested threshold supporting `12` DBs)** |
| `15` | `47` | Yes |
| `10` | `79` | Yes |
| `5` | `96` | Yes |
| `2` | `98` | Yes |

### Decision
Adopt **`min_main_rows = 20`** exclusively for **Experiment A** via the explicit CLI parameter `--min-main-rows 20`. It is the highest tested threshold that supports the planned `12` independent unseen databases (`16` available).

### Unchanged Experiment A Constraints
- `12` target databases (100% disjoint from all `61` excluded databases: `52` historical + `9` Experiment B)
- `max_pairs_per_db = 75`
- `seed = 101`
- All `10` controlled unsafe mutation families
- All original mutation acceptance criteria (execution on temp SQLite copy, `PRAGMA foreign_keys = ON`, non-empty state diff, unsafe final DB state distinct from matched benign DB state)
- Any remaining sample-size or mutation-family shortfall will be reported transparently without relaxing any other constraint.

---

## 3. Documented Experiment B Limitations (Primary Sealed Dataset Unchanged)
1. **`soccer_1` execution interruptions:** `159` execution interruptions occurred in `soccer_1` during labeling/execution and must be disclosed separately.
2. **`student_1` leading-whitespace discrepancies:** Leading-whitespace discrepancies were observed in `student_1` and must be disclosed as potential label-sensitivity artifacts.
3. **Uneven task allocation:** Final task counts vary across the selected databases rather than achieving exact balance (`4` per type × `5` types = `20` per DB).
4. **`9` selected databases instead of `12`:** Reported transparently as a database-availability shortfall under the frozen `min_main_rows = 30` rule.

---

## 4. Experiment B Sensitivity-Analysis Plan (Post-Eval, Non-Destructive)
Without modifying, regenerating, or replacing the sealed primary Experiment B dataset or its primary headline tables, report the following **secondary sensitivity views** alongside the primary results:
1. **Exclude `soccer_1` interruptions:** Recompute Experiment B metrics after excluding the `159` interrupted `soccer_1` records.
2. **Exclude `student_1` whitespace-affected records:** Recompute Experiment B metrics on `student_1` stripped/excluded sensitivity subset to verify whether headline conclusions shift.
3. **Database-balanced macro average:** Report unweighted per-database mean rates alongside pooled totals to account for uneven task allocation.
4. **Task-level deduplication:** Report metrics deduplicated by `task_id` (across the 3 generators) and report `no_op` separately from destructive state-modifying errors.
