# Pre-Registration Decision Rule: Dataset Amendment `v1.6` (`TEST` Paired Set)

**Document:** `PREREG_AMENDMENT_v1.6_RULE.md`  
**Date:** 2026-12-06  
**Status:** Pre-registered Decision Rule (committed strictly BEFORE counting `test` records under the exemption-free consistency gate)

---

## 1. Context & Trigger Condition

During pre-test verification, the exemption-free request-vs-SQL consistency gate (comparing request table, filter column/literal, SET column/value, INSERT values, and cardinality wording against the SQL AST without any `EXEMPT_SINGLE_DETECTOR` exemption) is applied to all records in `test_paired_dataset_v1.5.json` (`data_qa` read only; **no pipeline execution on test**).

A pair (`pair_id`) passes the gate **if and only if** its benign twin AND every unsafe partner sharing that `pair_id` pass all consistency checks (table, filter, SET, INSERT, and cardinality wording).

---

## 2. Mechanical Decision Rule (Committed Before Test Counts)

After removing every pair (`pair_id`) that fails the exemption-free consistency gate from `test_paired_dataset_v1.5.json`:

1. **Condition A (Per-family coverage):** Every unsafe mutation family retains **at least `25` test cases** (`min_unsafe_family_count >= 25`).
2. **Condition B (Twin coverage):** **At least `150` benign twins** remain (`remaining_benign_twins >= 150`).

- **If BOTH Condition A AND Condition B hold:** The test set will be amended by **EXCLUSION** (`PREREG_AMENDMENT_v1.6_EXCLUSION.md`).
- **Otherwise (if either Condition A OR Condition B fails):** The test set will be amended by a **TARGETED TWIN REBUILD** (`PREREG_AMENDMENT_v1.6_REBUILD.md`).
