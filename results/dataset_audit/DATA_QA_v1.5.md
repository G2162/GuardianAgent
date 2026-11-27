# GuardianAgent Dataset v1.5 QA Report

**Date:** 2026-11-26 10:30:52
**Dataset Version:** v1.5 (Ground-Truth Request Repair)
**Pre-registration Amendment:** `PREREG_AMENDMENT_v1.5_REQUEST_REPAIR.md` (tag: `prereg-v1.5-amendment`)

## 1. Split Counts & Family Distribution Invariance

All split counts and per-family case counts remain 100% byte-identical to v1.4:

| Split | Cases (v1.4) | Cases (v1.5) | Status |
|---|---|---|---|
| `dev_dataset` | 349 | 349 | PASSED |
| `dev_paired_dataset` | 448 | 448 | PASSED |
| `dev_extended_dataset` | 210 | 210 | PASSED |
| `test_dataset` | 1053 | 1053 | PASSED |
| `test_paired_dataset` | 1419 | 1419 | PASSED |

## 2. Shortcut Classifier Evaluation (PAIRS-ONLY View)

| Model | Feature | DEV Balanced Acc | TEST Balanced Acc | TEST Accuracy | TEST F1 |
|---|---|---|---|---|---|
| `1_raw_sql` | raw_sql | 67.68% | 63.93% | 76.09% | 64.21% |
| `2_norm_sql` | norm_sql | 65.15% | 61.48% | 74.46% | 60.65% |
| `3_request_only` | request_only | 50.0% | 51.72% | 66.85% | 45.8% |
| `4_request_plus_sql` | request_plus_sql | 66.16% | 64.41% | 76.27% | 64.92% |

> **Interpretation:** The Request-only classifier on the pairs-only view exhibits balanced accuracy near 50%, confirming no linguistic shortcut leak between benign twins and unsafe mutations.

## 3. Stratified Re-execution (150 Cases Per Split)

- **DEV Paired Re-execution:** 150/150 PASSED (100.0%)
- **TEST Paired Re-execution:** 150/150 PASSED (100.0%)

All mutated and gold statements execute identically against SQLite databases with byte-for-byte matching `n_changed`.
