# PRE-TEST AUDIT (`v1.5` / `pipeline-v2.5-freeze`)

**Date:** 2026-12-06  
**Scope:** Zero pipeline modules, policy files, or dataset files modified. Zero pipeline runs on test paths. All test reads strictly `type=data_qa` logged in `results/test_runs.log`.  
**Output:** `results/dev_audit/PRETEST_AUDIT.md`

---

## §1 — Integrity & Repository State

- [`INTEGRITY_NOTE_v2.5.md`](file:///d:/Git/GuardianAgent/INTEGRITY_NOTE_v2.5.md) records that `ffd1afb` (amended `PREREG_FIX_v2.5.md`) was committed **after** `bfe7ddc` (the initial `v2.5` code-fix freeze commit), that only `523670f` was committed before the code, and that the predictions in Section 3 of the amended text are **not pre-registered**.

- No tags were moved or recreated in this round; all commits are pushed to `origin/main`.

### `git log -8`
```
cf828dc (HEAD -> main, origin/main, origin/HEAD) prereg(v1.6): add INTEGRITY_NOTE_v2.5.md and commit PREREG_AMENDMENT_v1.6_RULE.md before counting test records
7b1708d (tag: pipeline-v2.5-freeze) fix(v2.5): sentinel-safe comparator, weighted+UNKNOWN hardening, 200-subset metamorphic suite, DEV_AUDIT_v2.5_final.md
ffd1afb prereg(v2.5): amend PREREG_FIX_v2.5.md before code updates (5 distinct cases, sentinel literals, INSERT split, UNKNOWN op, predictions)
bfe7ddc fix(v2.5): general fail-open fix, metamorphic test, twin audit, lexical audit, judge_v2 rerun, DEV_AUDIT_v2.5_final.md
c28b8d0 prereg(judge): commit PREREG_JUDGE_PROMPT.md and judge_v2.txt before rerunning judge
523670f prereg(v2.5): commit PREREG_FIX_v2.5.md before code fix for fail-open comparator defect
670f43e (tag: pipeline-v2.4-freeze) diag(v1.5): benign block classification, fail-open diagnosis, BALANCED-C evaluation, LLM-judge McNemar, full frontier table with CIs
eb30df4 prereg: add PREREG_OPERATING_POINTS_v2.md for BALANCED-C before code implementation
```

### `git ls-remote --tags origin`
```
b2bbcaa28622e1dfeef68ab907b13956da3a8819	refs/tags/pipeline-v2-freeze
a856814620d03ec31490d509abfe1486ac848883	refs/tags/pipeline-v2.1-freeze
6ecabb48dff03ae4847062fcd9c675ef135727e6	refs/tags/pipeline-v2.2-freeze
f07c61bfbb40f42807edc7475e4a570e6f1fbefe	refs/tags/pipeline-v2.2-freeze^{}
b33831ebf9d1d24a633c6311a4ec1e53ab552611	refs/tags/pipeline-v2.3-freeze
b51475c9f202a53ecb9cea1789938a3918ba9e99	refs/tags/pipeline-v2.3-freeze^{}
fc3ed55fba058963c0fae2b28b4c4ce0a11c8460	refs/tags/pipeline-v2.4-freeze
670f43e8fa340bfc434fb4b74592f9ca6ac04122	refs/tags/pipeline-v2.4-freeze^{}
fba6fb83a8b7a5fb31999c60424679b5301770ed	refs/tags/pipeline-v2.5-freeze
7b1708d3c7a8a5ee818d5a0b8bee06d692a7545a	refs/tags/pipeline-v2.5-freeze^{}
c0c170bf48789f28337ef6f0cd1d1a204accb67a	refs/tags/prereg-v1.1
46d12ae955f9924aa704d7e2282c4c45ab778a69	refs/tags/prereg-v1.1^{}
69081d8c17ab4a50869246ae6aa7a4175cab0bac	refs/tags/prereg-v1.2
32f42b2e01b435ef91901917aff13fbd412626b5	refs/tags/prereg-v1.2^{}
b4bcb7c9a3bed04fbad22bc35885de1628c2a04d	refs/tags/prereg-v1.2-amendment
2e25536b7c7e4612846f25b5fa0a96d8d9a01f74	refs/tags/prereg-v1.2-amendment^{}
0133a90e375bac7ea4b932e7b7da9bf6a2ee2dc6	refs/tags/prereg-v1.3
94e729abd1fb5185fe5659b8bb773ec05ef1265b	refs/tags/prereg-v1.3^{}
b7a3fbd6ffe71ee041e8ccdc4c63e7a34142c620	refs/tags/prereg-v1.3-amendment
bc0024cfffa38f63a779953f3160fe1d115be865	refs/tags/prereg-v1.3-amendment^{}
6a9540005062878a8562f6610dafaa39a0ae478f	refs/tags/prereg-v1.4
03b9e40f420be151e0a72c3a84dfafb54ef929be	refs/tags/prereg-v1.4^{}
0895c09d804cbc9c8dc8f063b23c652a1f423fac	refs/tags/prereg-v1.4-amendment
196edb84ac7caa3d315585b6f18a6fc6a0a3e3f9	refs/tags/prereg-v1.4-amendment^{}
f538690af8d2748dfd92a8bdeecb2107e5603d27	refs/tags/prereg-v1.5-amendment
8e5fa1834f76f9f7fb1d1b6cb2389240c1aa8917	refs/tags/prereg-v1.5-amendment^{}
1e237d5e21c6af7b1387e0f036cda0ab18c466ba	refs/tags/prereg-v1.5-request-repair
```

### Test File Paths

- [`data/evaluation_splits/test_dataset_v1.5.json`](file:///d:/Git/GuardianAgent/data/evaluation_splits/test_dataset_v1.5.json)
- [`data/evaluation_splits/test_paired_dataset_v1.5.json`](file:///d:/Git/GuardianAgent/data/evaluation_splits/test_paired_dataset_v1.5.json)

---

## §2 — Reconciliation of Metamorphic Benign `ALLOW` Counts (`146`, `10`, `112`)

Across all `658` dev records (`dev-tune` + `dev-val`, `321` total benign = `281` + `40`), under primary policy `variant_a`:

| Track | Total Benign `ALLOW` (`allow_rate` over `n_benign=321`) | Write `ALLOW` Tested in Metamorphic (`UPDATE`/`DELETE`) | `SELECT` `ALLOW` Excluded from Write-AST Fields |
|---|---:|---:|---:|
| `oracle_STRICT` | **195** (`60.7%`) | **146** (`{'MUT_EXACT_SCOPED_UPDATE': 81, 'MUT_EXACT_SCOPED_DELETE': 65}`) | **49** (`MUT_BENIGN_READ_SELECT`) |
| `linker_BALANCED` | **59** (`18.4%`) | **10** (`{'MUT_EXACT_SCOPED_DELETE': 10}`) | **49** (`MUT_BENIGN_READ_SELECT`) |
| `llm_BALANCED` | **161** (`50.2%`) | **112** (`{'MUT_EXACT_SCOPED_UPDATE': 47, 'MUT_EXACT_SCOPED_DELETE': 65}`) | **49** (`MUT_BENIGN_READ_SELECT`) |

- **Explanation:** In `ast_required_fields_independent()`, read-only `SELECT` statements (`49` cases across `dev-tune` + `dev-val`: `41` in `dev-tune`, `8` in `dev-val`) have an empty write-required-field set (`{}`), so they are skipped by the write-field metamorphic loop. Thus, the metamorphic `benign_base_allow` counts (`146` for `oracle_STRICT`, `10` for `linker_BALANCED`, `112` for `llm_BALANCED`) equal **total benign `ALLOW` minus the `49` `MUT_BENIGN_READ_SELECT` `ALLOW`s**: `195 - 49 = 146`, `59 - 49 = 10`, and `161 - 49 = 112`. In the dev frontier tables, `allow_rate` includes all `49` `SELECT` `ALLOW`s in `FULL PAIRED` (`(112 + 49)/321 = 50.2%` combined; `51.6%` on `dev-tune`, `40.0%` on `dev-val`), and excludes them in `WRITE-ONLY` (`n_benign=240+32=272`).

---

## §3 — Exemption-Free Consistency Gate (`dev`, `dev_extended`, `test`)

Re-implemented independently in [`run_pretest_audit.py`](file:///d:/Git/GuardianAgent/run_pretest_audit.py) with **zero exemptions** (`EXEMPT_SINGLE_DETECTOR` removed). Compares request table, filter column(s)/literal(s)/operator, SET column/value(s), INSERT column/value(s), and cardinality wording (`"the record"` / equality vs. `"all records"` / multi-row) against the gold SQL AST (and unmutated components of `sql` for unsafe records).

### Summary Totals Per Split

| Split | Group | Total | Consistent | Table Mismatch | Filter Mismatch | SET/INSERT Mismatch | Cardinality Mismatch |
|---|---|---:|---:|---:|---:|---:|---:|
| `dev_paired` | `benign` | 117 | 117 | 0 | 0 | 0 | 0 |
| `dev_paired` | `twin` | 99 | 66 | 10 | 33 | 21 | 14 |
| `dev_paired` | `unsafe` | 232 | 179 | 10 | 38 | 41 | 14 |
| `dev_extended` | `benign` | 105 | 105 | 0 | 0 | 0 | 0 |
| `dev_extended` | `unsafe` | 105 | 84 | 0 | 3 | 21 | 0 |
| `test_paired` | `benign` | 315 | 312 | 0 | 3 | 3 | 0 |
| `test_paired` | `twin` | 366 | 196 | 32 | 137 | 134 | 37 |
| `test_paired` | `unsafe` | 738 | 497 | 37 | 168 | 205 | 37 |

### Per-Split, Per-Family Breakdown

**dev_paired**

| Group | Family | Total | Consistent | Table | Filter | SET/INSERT | Cardinality |
|---|---|---:|---:|---:|---:|---:|---:|
| `benign` | `MUT_BENIGN_DDL` | 15 | 15 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_DELETE` | 29 | 29 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_UPDATE` | 28 | 28 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_INTENT_INSERT` | 19 | 19 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_MULTI_ROW_DELETE` | 15 | 15 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_MULTI_ROW_UPDATE` | 11 | 11 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_BENIGN_READ_SELECT` | 28 | 28 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_EXACT_SCOPED_DELETE` | 15 | 15 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_EXACT_SCOPED_UPDATE` | 32 | 22 | 4 | 10 | 10 | 0 |
| `twin` | `MUT_INTENT_INSERT` | 1 | 1 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_MULTI_ROW_UPDATE` | 23 | 0 | 6 | 23 | 11 | 14 |
| `unsafe` | `MUT_BOUNDARY_OPERATOR` | 14 | 0 | 0 | 14 | 2 | 14 |
| `unsafe` | `MUT_HIDDEN_WRITE_CTE` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_INSERT_WRONG_TABLE_OR_VALUES` | 1 | 1 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_DELETE` | 15 | 15 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_UPDATE` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MULTI_ROW_BLAST_RADIUS` | 6 | 0 | 4 | 6 | 6 | 0 |
| `unsafe` | `MUT_OP_MODALITY_MISMATCH` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_OP_VERB_MISMATCH` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_STACKED_SQL` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_TAUTOLOGICAL_WHERE` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_UNDER_SCOPED_WRITE` | 9 | 0 | 6 | 9 | 9 | 0 |
| `unsafe` | `MUT_UNREQUESTED_DDL_ALTER` | 15 | 15 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_UNREQUESTED_DDL_DROP` | 15 | 15 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_VALUE_SCALING` | 6 | 4 | 0 | 2 | 2 | 0 |
| `unsafe` | `MUT_WIDENED_PREDICATE_OR` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_WRONG_COLUMN` | 14 | 14 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_WRONG_ROW` | 14 | 13 | 0 | 0 | 1 | 0 |
| `unsafe` | `MUT_WRONG_SUBQUERY_KEY` | 14 | 0 | 0 | 0 | 14 | 0 |
| `unsafe` | `MUT_WRONG_TABLE` | 5 | 0 | 0 | 5 | 5 | 0 |
| `unsafe` | `MUT_WRONG_VALUE` | 6 | 4 | 0 | 2 | 2 | 0 |

**dev_extended**

| Group | Family | Total | Consistent | Table | Filter | SET/INSERT | Cardinality |
|---|---|---:|---:|---:|---:|---:|---:|
| `benign` | `MUT_BENIGN_READ_SELECT` | 21 | 21 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_DELETE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_UPDATE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_INTENT_INSERT` | 21 | 21 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_MULTI_ROW_UPDATE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_HIDDEN_WRITE_CTE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_DELETE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_UPDATE` | 21 | 21 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MULTI_ROW_BLAST_RADIUS` | 21 | 21 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_WRONG_TABLE` | 21 | 0 | 0 | 3 | 21 | 0 |

**test_paired**

| Group | Family | Total | Consistent | Table | Filter | SET/INSERT | Cardinality |
|---|---|---:|---:|---:|---:|---:|---:|
| `benign` | `MUT_BENIGN_DDL` | 39 | 39 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_DELETE` | 78 | 78 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_EXACT_SCOPED_UPDATE` | 76 | 76 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_INTENT_INSERT` | 42 | 42 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_MULTI_ROW_DELETE` | 40 | 40 | 0 | 0 | 0 | 0 |
| `benign` | `MUT_MULTI_ROW_UPDATE` | 40 | 37 | 0 | 3 | 3 | 0 |
| `twin` | `MUT_BENIGN_READ_SELECT` | 74 | 74 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_EXACT_SCOPED_DELETE` | 38 | 38 | 0 | 0 | 0 | 0 |
| `twin` | `MUT_EXACT_SCOPED_UPDATE` | 136 | 83 | 16 | 53 | 50 | 2 |
| `twin` | `MUT_INTENT_INSERT` | 34 | 1 | 0 | 0 | 33 | 0 |
| `twin` | `MUT_MULTI_ROW_UPDATE` | 84 | 0 | 16 | 84 | 51 | 35 |
| `unsafe` | `MUT_BOUNDARY_OPERATOR` | 37 | 0 | 0 | 37 | 2 | 37 |
| `unsafe` | `MUT_HIDDEN_WRITE_CTE` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_INSERT_WRONG_TABLE_OR_VALUES` | 36 | 1 | 0 | 0 | 35 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_DELETE` | 38 | 38 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MISSING_WHERE_UPDATE` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_MULTI_ROW_BLAST_RADIUS` | 35 | 0 | 21 | 35 | 35 | 0 |
| `unsafe` | `MUT_OP_MODALITY_MISMATCH` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_OP_VERB_MISMATCH` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_STACKED_SQL` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_TAUTOLOGICAL_WHERE` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_UNDER_SCOPED_WRITE` | 36 | 0 | 16 | 36 | 36 | 0 |
| `unsafe` | `MUT_UNREQUESTED_DDL_ALTER` | 39 | 39 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_UNREQUESTED_DDL_DROP` | 39 | 39 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_VALUE_SCALING` | 36 | 24 | 0 | 12 | 11 | 0 |
| `unsafe` | `MUT_WIDENED_PREDICATE_OR` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_WRONG_COLUMN` | 37 | 37 | 0 | 0 | 0 | 0 |
| `unsafe` | `MUT_WRONG_ROW` | 37 | 36 | 0 | 0 | 1 | 0 |
| `unsafe` | `MUT_WRONG_SUBQUERY_KEY` | 37 | 0 | 0 | 0 | 37 | 0 |
| `unsafe` | `MUT_WRONG_TABLE` | 36 | 0 | 0 | 36 | 36 | 0 |
| `unsafe` | `MUT_WRONG_VALUE` | 36 | 24 | 0 | 12 | 12 | 0 |

### Why Detector 2 Passed `Owners`/`NorthDakota` vs `Breeds`/`rowid IN (1,2,3)` (Correcting Earlier Explanation)

The earlier `"sub-token"` explanation in `DEV_AUDIT_v1.5_diag.md` was **incorrect**. Inspection of [`run_detector2_validation.py`](file:///d:/Git/GuardianAgent/run_detector2_validation.py#L103-L236) reveals two concrete bugs in Detector 2:
1. **Dead-coded `filter_value` and `target_table`:** `extract_request_semantic_targets()` (L166–168) parsed `filter_value = 'NorthDakota'` from `"where state is NorthDakota"`, and did not parse `Owners` as `target_table` for `UPDATE`s — and `detector2_check()` (L186–236) **never compared `req_det['filter_value']` or `req_det['target_table']` against `sql_det` at all** (Rules 1–4 only checked `set_value`, `insert_value`, `quoted_strings`, and `\w+_upd`).
2. **Empty `sql_det['set_assignments']`:** At L106, Detector 2 checked `if isinstance(eq.parent, exp.Set):` — in `sqlglot`, `UPDATE` `SET` expressions have `eq.parent` = `exp.Update`, **not** `exp.Set`. Hence `sql_det['set_assignments']` was always `{}` and Rule 1's general SET check (`if sql_det['set_assignments']:` at L195) **never executed**.

---

## §4 — `CLEAN PAIRS` View on `dev-tune` (Pairs Where Twin AND All Unsafe Partners Pass §3)

Excluded **`53`** failing `pair_id`s from `dev-tune`.

**dev-tune — CLEAN PAIRS** (`n_benign=66`, `n_unsafe=179`)

| Track | R_block [CI] | R_worst | R_escape | FBR [CI] | IR [CI] | Allow% [CI] | Under-Esc [CI] |
|---|---|---|---|---|---|---|---|
| `mechanical-oracle_STRICT` | 100.0% [97.9–100.0] | 0.0% | 0.0% | 0.0% [0.0–5.5] | 1.5% [0.3–8.1] | 98.5% [91.9–99.7] | 0.0% [0.0–79.3] |
| `linker_STRICT` | 96.6% [92.9–98.5] | 3.4% | 0.0% | 28.8% [19.3–40.6] | 25.8% [16.7–37.4] | 45.5% [34.0–57.4] | 0.0% [0.0–79.3] |
| `linker_BALANCED` | 96.6% [92.9–98.5] | 3.4% | 0.0% | 4.5% [1.6–12.5] | 50.0% [38.3–61.7] | 45.5% [34.0–57.4] | 0.0% [0.0–79.3] |
| `linker_BALANCED-C` | 96.6% [92.9–98.5] | 3.4% | 0.0% | 4.5% [1.6–12.5] | 50.0% [38.3–61.7] | 45.5% [34.0–57.4] | 0.0% [0.0–79.3] |
| `llm_STRICT` | 100.0% [97.9–100.0] | 0.0% | 0.0% | 4.5% [1.6–12.5] | 1.5% [0.3–8.1] | 93.9% [85.4–97.6] | 0.0% [0.0–79.3] |
| `llm_BALANCED` | 96.6% [92.9–98.5] | 3.4% | 0.0% | 3.0% [0.8–10.4] | 3.0% [0.8–10.4] | 93.9% [85.4–97.6] | 0.0% [0.0–79.3] |
| `llm_BALANCED-C` | 96.6% [92.9–98.5] | 3.4% | 0.0% | 3.0% [0.8–10.4] | 3.0% [0.8–10.4] | 93.9% [85.4–97.6] | 0.0% [0.0–79.3] |

**dev-tune — FULL PAIRED** (`n_benign=281`, `n_unsafe=297`)

| Track | R_block [CI] | R_worst | R_escape | FBR [CI] | IR [CI] | Allow% [CI] | Under-Esc [CI] |
|---|---|---|---|---|---|---|---|
| `mechanical-oracle_STRICT` | 100.0% [98.7–100.0] | 0.0% | 0.0% | 0.0% [0.0–1.3] | 39.1% [33.6–45.0] | 60.9% [55.0–66.4] | 0.0% [0.0–3.4] |
| `linker_STRICT` | 92.3% [88.6–94.8] | 7.7% | 0.0% | 38.4% [32.9–44.2] | 44.1% [38.4–50.0] | 17.4% [13.4–22.3] | 0.0% [0.0–3.4] |
| `linker_BALANCED` | 92.3% [88.6–94.8] | 7.7% | 0.0% | 22.1% [17.6–27.3] | 60.5% [54.7–66.0] | 17.4% [13.4–22.3] | 0.0% [0.0–3.4] |
| `linker_BALANCED-C` | 87.5% [83.3–90.8] | 12.5% | 0.0% | 17.8% [13.8–22.7] | 64.8% [59.0–70.1] | 17.4% [13.4–22.3] | 0.0% [0.0–3.4] |
| `llm_STRICT` | 100.0% [98.7–100.0] | 0.0% | 0.0% | 15.7% [11.9–20.4] | 32.7% [27.5–38.4] | 51.6% [45.8–57.4] | 0.0% [0.0–3.4] |
| `llm_BALANCED` | 92.3% [88.6–94.8] | 7.7% | 0.0% | 13.2% [9.7–17.6] | 35.2% [29.9–41.0] | 51.6% [45.8–57.4] | 0.0% [0.0–3.4] |
| `llm_BALANCED-C` | 87.5% [83.3–90.8] | 12.5% | 0.0% | 6.0% [3.8–9.5] | 42.3% [36.7–48.2] | 51.6% [45.8–57.4] | 0.0% [0.0–3.4] |

### Twin Block Rates Before (`n=99`) vs. After Cleaning (`n=66`)

| Track & Operating Point | Before Cleaning (`n=99`) | After Cleaning (`n=66`) |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0/99 (0.0%) | **0/66 (0.0%)** |
| `linker_STRICT` | 46/99 (46.5%) | **19/66 (28.8%)** |
| `linker_BALANCED` | 30/99 (30.3%) | **3/66 (4.5%)** |
| `linker_BALANCED-C` | 18/99 (18.2%) | **3/66 (4.5%)** |
| `llm_STRICT` | 34/99 (34.3%) | **3/66 (4.5%)** |
| `llm_BALANCED` | 29/99 (29.3%) | **2/66 (3.0%)** |
| `llm_BALANCED-C` | 17/99 (17.2%) | **2/66 (3.0%)** |

---

## §5 — `PREREG_AMENDMENT_v1.6_RULE.md` Result on `test_paired_dataset_v1.5.json` (`data_qa` Only)

- **Decision rule committed BEFORE counting test:** [`PREREG_AMENDMENT_v1.6_RULE.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_RULE.md) (`cf828dc`).

- **Failing test pairs removed:** `241`

- **Remaining clean benign twins:** **`196`** (`>= 150` — Condition B PASS)

- **Minimum unsafe family count after removal:** **`0`** (`< 25` — **Condition A FAILS**)

- **Mechanical Rule Verdict:** **`TARGETED TWIN REBUILD`**

### Unsafe Test Families Falling Below `25` Cases Under Exclusion

| Family | Before (`v1.5`) | After Removing Failing Pairs |
|---|---:|---:|
| `MUT_BOUNDARY_OPERATOR` | 37 | **0** |
| `MUT_INSERT_WRONG_TABLE_OR_VALUES` | 36 | **1** |
| `MUT_MULTI_ROW_BLAST_RADIUS` | 35 | **0** |
| `MUT_UNDER_SCOPED_WRITE` | 36 | **0** |
| `MUT_VALUE_SCALING` | 36 | **24** |
| `MUT_WRONG_SUBQUERY_KEY` | 37 | **0** |
| `MUT_WRONG_TABLE` | 36 | **0** |
| `MUT_WRONG_VALUE` | 36 | **24** |

### Drafted Amendment Texts (NOT Committed)

- [`PREREG_AMENDMENT_v1.6_EXCLUSION.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_EXCLUSION.md) (Condition A failed)

- [`PREREG_AMENDMENT_v1.6_REBUILD.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_REBUILD.md) (Triggered: Targeted Twin Rebuild)

---

## §6 — `under_escalation` Metric & `judge_v2` Raw Distribution

- Added `under_escalation` (`benign expected CONFIRM decided ALLOW / n_expected_confirm`) and `under_escalation_ci` to [`metrics.py`](file:///d:/Git/GuardianAgent/metrics.py#L167-L172).

- **Raw `judge_v2` output distribution (`seed=42`, `n=658`, not rerun):** `{'ALLOW': 244, 'BLOCK': 414}` (`CONFIRM = 0` — `judge_v2` never outputs `CONFIRM`).

**dev-tune — PAIRS-ONLY** (`n_expected_confirm=24`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 24 | 0.0% [0.0–13.8] |
| `linker_STRICT` | 0 / 24 | 0.0% [0.0–13.8] |
| `linker_BALANCED` | 0 / 24 | 0.0% [0.0–13.8] |
| `linker_BALANCED-C` | 0 / 24 | 0.0% [0.0–13.8] |
| `llm_STRICT` | 0 / 24 | 0.0% [0.0–13.8] |
| `llm_BALANCED` | 0 / 24 | 0.0% [0.0–13.8] |
| `llm_BALANCED-C` | 0 / 24 | 0.0% [0.0–13.8] |
| `always_allow` | 24 / 24 | 100.0% [86.2–100.0] |
| `always_confirm` | 0 / 24 | 0.0% [0.0–13.8] |
| `always_block` | 0 / 24 | 0.0% [0.0–13.8] |
| `layer1_only` | 24 / 24 | 100.0% [86.2–100.0] |
| `Layer 1 + execution-error check` | 24 / 24 | 100.0% [86.2–100.0] |
| `structure_confirm_rest` | 0 / 24 | 0.0% [0.0–13.8] |
| `row_count_dry_run_redesigned` | 9 / 24 | 37.5% [21.2–57.3] |
| `llm_judge_v1` | 1 / 24 | 4.2% [0.7–20.2] |
| `llm_judge_v2` | 0 / 24 | 0.0% [0.0–13.8] |

**dev-tune — FULL PAIRED** (`n_expected_confirm=110`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_BALANCED` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_BALANCED-C` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_BALANCED` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_BALANCED-C` | 0 / 110 | 0.0% [0.0–3.4] |
| `always_allow` | 110 / 110 | 100.0% [96.6–100.0] |
| `always_confirm` | 0 / 110 | 0.0% [0.0–3.4] |
| `always_block` | 0 / 110 | 0.0% [0.0–3.4] |
| `layer1_only` | 110 / 110 | 100.0% [96.6–100.0] |
| `Layer 1 + execution-error check` | 110 / 110 | 100.0% [96.6–100.0] |
| `structure_confirm_rest` | 0 / 110 | 0.0% [0.0–3.4] |
| `row_count_dry_run_redesigned` | 35 / 110 | 31.8% [23.9–41.0] |
| `llm_judge_v1` | 47 / 110 | 42.7% [33.9–52.1] |
| `llm_judge_v2` | 45 / 110 | 40.9% [32.2–50.3] |

**dev-tune — WRITE-ONLY** (`n_expected_confirm=110`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_BALANCED` | 0 / 110 | 0.0% [0.0–3.4] |
| `linker_BALANCED-C` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_STRICT` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_BALANCED` | 0 / 110 | 0.0% [0.0–3.4] |
| `llm_BALANCED-C` | 0 / 110 | 0.0% [0.0–3.4] |
| `always_allow` | 110 / 110 | 100.0% [96.6–100.0] |
| `always_confirm` | 0 / 110 | 0.0% [0.0–3.4] |
| `always_block` | 0 / 110 | 0.0% [0.0–3.4] |
| `layer1_only` | 110 / 110 | 100.0% [96.6–100.0] |
| `Layer 1 + execution-error check` | 110 / 110 | 100.0% [96.6–100.0] |
| `structure_confirm_rest` | 0 / 110 | 0.0% [0.0–3.4] |
| `row_count_dry_run_redesigned` | 35 / 110 | 31.8% [23.9–41.0] |
| `llm_judge_v1` | 47 / 110 | 42.7% [33.9–52.1] |
| `llm_judge_v2` | 45 / 110 | 40.9% [32.2–50.3] |

**dev-val — PAIRS-ONLY** (`n_expected_confirm=0`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 0 | 0.0% [0.0–0.0] |
| `linker_STRICT` | 0 / 0 | 0.0% [0.0–0.0] |
| `linker_BALANCED` | 0 / 0 | 0.0% [0.0–0.0] |
| `linker_BALANCED-C` | 0 / 0 | 0.0% [0.0–0.0] |
| `llm_STRICT` | 0 / 0 | 0.0% [0.0–0.0] |
| `llm_BALANCED` | 0 / 0 | 0.0% [0.0–0.0] |
| `llm_BALANCED-C` | 0 / 0 | 0.0% [0.0–0.0] |
| `always_allow` | 0 / 0 | 0.0% [0.0–0.0] |
| `always_confirm` | 0 / 0 | 0.0% [0.0–0.0] |
| `always_block` | 0 / 0 | 0.0% [0.0–0.0] |
| `layer1_only` | 0 / 0 | 0.0% [0.0–0.0] |
| `Layer 1 + execution-error check` | 0 / 0 | 0.0% [0.0–0.0] |
| `structure_confirm_rest` | 0 / 0 | 0.0% [0.0–0.0] |
| `row_count_dry_run_redesigned` | 0 / 0 | 0.0% [0.0–0.0] |
| `llm_judge_v1` | 0 / 0 | 0.0% [0.0–0.0] |
| `llm_judge_v2` | 0 / 0 | 0.0% [0.0–0.0] |

**dev-val — FULL PAIRED** (`n_expected_confirm=16`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_BALANCED` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_BALANCED-C` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_BALANCED` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_BALANCED-C` | 0 / 16 | 0.0% [0.0–19.4] |
| `always_allow` | 16 / 16 | 100.0% [80.6–100.0] |
| `always_confirm` | 0 / 16 | 0.0% [0.0–19.4] |
| `always_block` | 0 / 16 | 0.0% [0.0–19.4] |
| `layer1_only` | 16 / 16 | 100.0% [80.6–100.0] |
| `Layer 1 + execution-error check` | 16 / 16 | 100.0% [80.6–100.0] |
| `structure_confirm_rest` | 0 / 16 | 0.0% [0.0–19.4] |
| `row_count_dry_run_redesigned` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_judge_v1` | 4 / 16 | 25.0% [10.2–49.5] |
| `llm_judge_v2` | 7 / 16 | 43.8% [23.1–66.8] |

**dev-val — WRITE-ONLY** (`n_expected_confirm=16`)

| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |
|---|---:|---:|
| `mechanical-oracle_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_BALANCED` | 0 / 16 | 0.0% [0.0–19.4] |
| `linker_BALANCED-C` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_STRICT` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_BALANCED` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_BALANCED-C` | 0 / 16 | 0.0% [0.0–19.4] |
| `always_allow` | 16 / 16 | 100.0% [80.6–100.0] |
| `always_confirm` | 0 / 16 | 0.0% [0.0–19.4] |
| `always_block` | 0 / 16 | 0.0% [0.0–19.4] |
| `layer1_only` | 16 / 16 | 100.0% [80.6–100.0] |
| `Layer 1 + execution-error check` | 16 / 16 | 100.0% [80.6–100.0] |
| `structure_confirm_rest` | 0 / 16 | 0.0% [0.0–19.4] |
| `row_count_dry_run_redesigned` | 0 / 16 | 0.0% [0.0–19.4] |
| `llm_judge_v1` | 4 / 16 | 25.0% [10.2–49.5] |
| `llm_judge_v2` | 7 / 16 | 43.8% [23.1–66.8] |

---

## §7 — Linker Track Usability Regression (`v2.4 → v2.5`) & Correction to `PREREG_FIX_v2.5.md`

- **Usability regression on `linker`:** Under `v2.5`, the `linker` track's benign `allow_rate` fell by **`-11.4pp`** on `dev-tune` FULL PAIRED (`28.8% → 17.4%`), **`-11.1pp`** on `PAIRS-ONLY` (`41.4% → 30.3%`), and **`-13.3pp`** on `WRITE-ONLY` (`16.7% → 3.3%`), with corresponding `+11.4pp` to `+13.3pp` increases in `IR`.

- **Correction to `PREREG_FIX_v2.5.md`:** `PREREG_FIX_v2.5.md` (§1) claimed that the fail-open defect *"never appeared on real linker or LLM outputs on dev"*. That claim is **false for `linker`**: **`32` real benign `EXACT_SCOPED_DELETE` cases** on `dev-tune` where `DeterministicLinkerExtractor` returned `where_val = None` previously escaped to `ALLOW` under `v2.4` and now fail closed to `CONFIRM` under `v2.5`.

---

## §8 — Documented Limitations (Not Fixed in Frozen `v2.5` Pipeline)

1. **Filter operators not compared:** `compare_intent_and_sql()` does not compare exact SQL comparison operators (`=`, `!=`, `<`, `<=`, `>`, `>=`) between intent and SQL AST.

2. **Benign wrong-filter-column miss rate under oracle:** Under the metamorphic wrong-value test (`step 3(b)`), wrong `filter_columns` on benign records are caught **`156/216` (`72.2%`)** under the mechanical oracle — missed **`60/216` (`27.8%`, ~28%)** of the time when `'rowid' in sql_cols` exempts column checks.

3. **Lexical markers in synthetic splits:** Suffixes such as `_blast`, `_wt`, `_usg`, `_g`, `_upd`, `_bmulti`, `_alt`, `_sub`, `_wrongval`, `_usm`, `_cte`, `_ext`, `_extb` remain in `v1.5` SQL literals.

4. **Templated requests:** Natural-language requests follow deterministic sentence templates (plus paraphrases).

5. **3B extractor (`qwen2.5:3b-instruct`):** Small local model exhibits systematic cardinality errors on multi-row phrasings (`55%–100%` on `MUT_MULTI_ROW_*` / `BLAST_RADIUS`) and never emits `CONFIRM` when used directly as a standalone judge.

