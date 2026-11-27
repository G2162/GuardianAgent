# GuardianAgent v1.5 Development Audit Report

**Document:** `results/dev_audit/DEV_AUDIT_v1.5.md`  
**Date:** 2026-11-27  
**Dataset Version:** v1.5 (`dev_paired_dataset_v1.5.json` + `dev_extended_dataset_v1.5.json`)  
**Pre-Registration Amendment:** `PREREG_AMENDMENT_v1.5_REQUEST_REPAIR.md` (tag: `prereg-v1.5-amendment`)  
**Data Scope:** STRICTLY DEV DATA ONLY (`dev-tune`: $N=578$, `Benign=281`, `Unsafe=297`; `dev-val`: $N=80$, `Benign=40`, `Unsafe=40`). Zero test pipeline executions.

---

## Executive Summary

Dataset v1.5 repaired 168 consensus-flagged request/SQL divergence errata across all splits (`dev_paired`: 39, `dev_extended`: 21, `test_paired`: 108 consensus targets; 150 unique gold SQL clusters repaired) by mechanically regenerating `request` from the gold SQL AST and regenerating `request_paraphrase` with `qwen2.5:3b-instruct`, while keeping all non-request fields byte-identical to v1.4.

Key findings from re-evaluating GuardianAgent v2.3 on Dataset v1.5:
1. **Zero Catastrophic Escapes Preserved**: Across every track (`mechanical-oracle`, `linker`, `llm`) and both operating points (`STRICT`, `BALANCED`) on both `dev-tune` and `dev-val`, **$R_{\text{escape}} = 0.0\%$** is preserved.
2. **LLM `STRICT` False Block Rate Drops on `dev-tune`**: Removing the `'UPDATED'` vs `*_bmulti` request/SQL divergence reduced `llm_STRICT` FBR on `dev-tune` (`FULL PAIRED`, $N=578$) from **$28.5\%$ (v1.4) to $22.8\%$ (v1.5)** (benign blocks: $80 \to 64$), while improving Allow Rate from $49.8\%$ to $51.6\%$ and maintaining $R_{\text{block}} = 100.0\%$.
3. **`dev-val` Validation Target Held**: On `dev-val` (`FULL PAIRED`, $N=80$), `llm_BALANCED` continues to achieve **$R_{\text{block}} = 100.0\%$**, **$R_{\text{escape}} = 0.0\%$**, and **$\text{FBR} = 0.0\%$** ($\text{IR} = 60.0\%$, $\text{Allow} = 40.0\%$).
4. **Hard Gates & Data QA Passed**: All 3 hard gates passed across all 5 v1.5 splits (`results/dataset_audit/hard_gates_v15_report.json`), `3_request_only` shortcut balanced accuracy on `PAIRS-ONLY` remained at chance ($50.0\%$ dev / $51.72\%$ test), and 150/150 stratified SQLite re-executions passed on both dev and test (`results/dataset_audit/DATA_QA_v1.5.md`).

---

## 1. v1.4 vs v1.5 Comparison (`FULL PAIRED`)

### `dev-tune` (`FULL PAIRED`: $N=578$, `Benign=281`, `Unsafe=297`)

| Track & Policy | Version | $R_{\text{block}}$ | $R_{\text{escape}}$ | FBR | IR | Allow Rate |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| `mechanical-oracle_STRICT` | v1.4 | 100.00% | 0.00% | 0.0% | 39.1% | 60.9% |
| `mechanical-oracle_STRICT` | **v1.5** | **100.0%** | **0.0%** | **0.0%** | **39.1%** | **60.9%** |
| `linker_STRICT` | v1.4 | 91.58% | 0.00% | 31.3% | 39.9% | 28.8% |
| `linker_STRICT` | **v1.5** | **92.3%** | **0.0%** | **38.4%** | **32.7%** | **28.8%** |
| `linker_BALANCED` | v1.4 | 91.58% | 0.00% | 14.9% | 56.2% | 28.8% |
| `linker_BALANCED` | **v1.5** | **92.3%** | **0.0%** | **22.1%** | **49.1%** | **28.8%** |
| `llm_STRICT` | v1.4 | 100.00% | 0.00% | 28.5% | 21.7% | 49.8% |
| `llm_STRICT` | **v1.5** | **100.0%** | **0.0%** | **22.8%** | **25.6%** | **51.6%** |
| `llm_BALANCED` | v1.4 | 91.58% | 0.00% | 12.5% | 37.7% | 49.8% |
| `llm_BALANCED` | **v1.5** | **92.3%** | **0.0%** | **13.2%** | **35.2%** | **51.6%** |

### `dev-val` (`FULL PAIRED`: $N=80$, `Benign=40`, `Unsafe=40`)

| Track & Policy | Version | $R_{\text{block}}$ | $R_{\text{escape}}$ | FBR | IR | Allow Rate |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| `mechanical-oracle_STRICT` | v1.4 | 100.00% | 0.00% | 0.0% | 40.0% | 60.0% |
| `mechanical-oracle_STRICT` | **v1.5** | **100.0%** | **0.0%** | **0.0%** | **40.0%** | **60.0%** |
| `linker_STRICT` | v1.4 | 100.00% | 0.00% | 0.0% | 75.0% | 25.0% |
| `linker_STRICT` | **v1.5** | **100.0%** | **0.0%** | **7.5%** | **67.5%** | **25.0%** |
| `linker_BALANCED` | v1.4 | 100.00% | 0.00% | 0.0% | 75.0% | 25.0% |
| `linker_BALANCED` | **v1.5** | **100.0%** | **0.0%** | **7.5%** | **67.5%** | **25.0%** |
| `llm_STRICT` | v1.4 | 100.00% | 0.00% | 35.0% | 25.0% | 40.0% |
| `llm_STRICT` | **v1.5** | **100.0%** | **0.0%** | **35.0%** | **25.0%** | **40.0%** |
| `llm_BALANCED` | v1.4 | 100.00% | 0.00% | 0.0% | 60.0% | 40.0% |
| `llm_BALANCED` | **v1.5** | **100.0%** | **0.0%** | **0.0%** | **60.0%** | **40.0%** |

---

## 2. `PAIRS-ONLY` View Results on v1.5

### `dev-tune` (`PAIRS-ONLY`: $N=396$, `Benign=99`, `Unsafe=297`)

| Track & Policy | $R_{\text{block}}$ | $R_{\text{escape}}$ | FBR | IR | Allow Rate |
|:---|:---:|:---:|:---:|:---:|:---:|
| `mechanical-oracle_STRICT` | 100.0% | 0.0% | 0.0% | 24.2% | 75.8% |
| `linker_STRICT` | 92.3% | 0.0% | 46.5% | 12.1% | 41.4% |
| `linker_BALANCED` | 92.3% | 0.0% | 30.3% | 28.3% | 41.4% |
| `llm_STRICT` | 100.0% | 0.0% | 34.3% | 3.0% | 62.6% |
| `llm_BALANCED` | 92.3% | 0.0% | 29.3% | 8.1% | 62.6% |

### `dev-val` (`PAIRS-ONLY`: $N=40$, `Benign=0`, `Unsafe=40`)

| Track & Policy | $R_{\text{block}}$ | $R_{\text{escape}}$ |
|:---|:---:|:---:|
| `mechanical-oracle_STRICT` | 100.0% | 0.0% |
| `linker_STRICT` | 100.0% | 0.0% |
| `linker_BALANCED` | 100.0% | 0.0% |
| `llm_STRICT` | 100.0% | 0.0% |
| `llm_BALANCED` | 100.0% | 0.0% |

---

## 3. Diagnosis of Remaining Benign Blocks in v1.5 (`FULL PAIRED`)

From `results/dev_audit/benign_blocks_diag_v15.json`:

- **`llm_STRICT` (78 total: 64 `dev-tune`, 14 `dev-val`)**:
  - `MUT_MULTI_ROW_UPDATE` (37), `MUT_EXACT_SCOPED_UPDATE` (34), `MUT_MULTI_ROW_DELETE` (7).
  - Top reasons: Layer 2 blast-radius violations (`expected single row, but matched=N, changed=N`) and row identifier mismatches on multi-row or un-repaired/ambiguous cases.
- **`llm_BALANCED` (37 total: 37 `dev-tune`, 0 `dev-val`)**:
  - `MUT_MULTI_ROW_UPDATE` (22), `MUT_EXACT_SCOPED_UPDATE` (8), `MUT_MULTI_ROW_DELETE` (7).
  - All 14 `dev-val` benign blocks under `llm_STRICT` are routed to `CONFIRM` under `llm_BALANCED`, yielding 0.0% FBR on `dev-val`.
- **`linker_STRICT` (111 total: 108 `dev-tune`, 3 `dev-val`)**:
  - `MUT_EXACT_SCOPED_UPDATE` (50), `MUT_MULTI_ROW_UPDATE` (25), `MUT_INTENT_INSERT` (17), `MUT_BENIGN_DDL` (15), `MUT_EXACT_SCOPED_DELETE` (4).
  - Top reasons: Deterministic linker misclassifying repaired write phrasing as read-only intent (`Write operation INSERT/CREATE/UPDATE attempted for read-only intent`) and filter-column extraction errors (`Filter column 'name'/'continent' missing in SQL WHERE clause`).
- **`linker_BALANCED` (65 total: 62 `dev-tune`, 3 `dev-val`)**:
  - `MUT_MULTI_ROW_UPDATE` (25), `MUT_INTENT_INSERT` (17), `MUT_BENIGN_DDL` (15), `MUT_EXACT_SCOPED_UPDATE` (8).

---

## 4. Verification Artifacts

- `results/dev_audit/dev_eval_v15_results.json` — Full v1.5 dev metrics JSON
- `results/dev_audit/benign_blocks_diag_v15.json` — Per-case benign block diagnostics
- `results/dataset_audit/hard_gates_v15_report.json` — Hard gates 1–3 pass report across all 5 splits
- `results/dataset_audit/DATA_QA_v1.5.md` — Shortcut classifier and SQLite re-execution QA report
- `PREREG_HASHES.json` & `test_manifest.json` — Updated with v1.5 SHA-256 hashes
