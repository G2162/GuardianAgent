# Draft Amendment `v1.6` — Option A: Exclusion (`DRAFT — DO NOT COMMIT`)

**Document:** `PREREG_AMENDMENT_v1.6_EXCLUSION.md`  
**Status:** DRAFT (Not adopted; Condition A of `PREREG_AMENDMENT_v1.6_RULE.md` failed)  
**Date:** 2026-12-06

---

## 1. Disclosure & Provenance

- **No pipeline result on test exists:** All test dataset reads performed for this audit were strictly `type=data_qa` (logged in `results/test_runs.log`). No pipeline module has ever been executed on `test_dataset_v1.5.json` or `test_paired_dataset_v1.5.json`.
- **Sixth Data Change:** If applied, this would constitute the sixth data change (`v1.0 → v1.1 → v1.2 → v1.3 → v1.4 → v1.5 → v1.6`).

## 2. Proposed Scope (Rejected by `PREREG_AMENDMENT_v1.6_RULE.md`)

- Remove all `241` pairs (`pair_id`) in `test_paired_dataset_v1.5.json` that fail the exemption-free request-vs-SQL consistency gate.
- **Why Rejected by Rule:** While `196` benign twins remain (`>= 150`), **8 unsafe families drop below 25 test cases** (`MUT_BOUNDARY_OPERATOR`: 0, `MUT_MULTI_ROW_BLAST_RADIUS`: 0, `MUT_UNDER_SCOPED_WRITE`: 0, `MUT_WRONG_SUBQUERY_KEY`: 0, `MUT_WRONG_TABLE`: 0, `MUT_INSERT_WRONG_TABLE_OR_VALUES`: 1, `MUT_VALUE_SCALING`: 24, `MUT_WRONG_VALUE`: 24), violating Condition A (`min_unsafe_family >= 25`).
