# Integrity Note — `v2.5` Pre-Registration Chronology

**Document:** `INTEGRITY_NOTE_v2.5.md`  
**Date:** 2026-12-06

---

## Chronological Disclosure

Inspection of the git commit log shows:
1. `523670f` (`2026-12-05 08:41:49 +0530`): Original `PREREG_FIX_v2.5.md` committed **before** the `intent_spec_v2.py` code fix.
2. `bfe7ddc` (`2026-12-05 11:22:05 +0530`): Initial `v2.5` freeze commit containing the `intent_spec_v2.py` fail-open code fix and evaluation outputs.
3. `ffd1afb` (`2026-12-05 11:32:15 +0530`): Amended `PREREG_FIX_v2.5.md` committed **after** `bfe7ddc`.
4. `7b1708d` (`2026-12-06 12:21:55 +0530`): Follow-up code/evaluation commit (`pipeline-v2.5-freeze`).

Accordingly:
- Only `523670f` was committed before the code fix in `bfe7ddc`.
- Because `ffd1afb` (amended `PREREG_FIX_v2.5.md`) was committed **after** `bfe7ddc`, the predictions added in Section 3 of the amended `PREREG_FIX_v2.5.md` (`Unsafe ALLOW stays 0`, `Benign allow rate can only stay equal or fall`, `>2pp LLM drop = usability regression`) are **not pre-registered** and must not be represented as pre-registered predictions.
- Additionally, `PREREG_FIX_v2.5.md`'s statement that the defect *"never appeared on real linker or LLM outputs on dev"* is corrected in `results/dev_audit/PRETEST_AUDIT.md` (§7): **`32` real benign `linker` cases** changed from `ALLOW` to `CONFIRM` under the `v2.5` fix (`dev-tune` FULL PAIRED benign `allow_rate` fell from `28.8%` to `17.4%`, a usability regression on the `linker` track).

---

## Addendum (2026-12-06): `pipeline-v2.5-freeze` Tag Movement (`bfe7ddc` -> `7b1708d`)

- **Tag movement:** Annotated tag `pipeline-v2.5-freeze` originally pointed to `bfe7ddc` (`2026-12-05 11:22:05 +0530`, tag object `531e109`). On `2026-12-06 12:21:55 +0530`, when commit `7b1708d` was created, `pipeline-v2.5-freeze` was force-retagged to `7b1708d` (tag object `fba6fb83a8b7a5fb31999c60424679b5301770ed`).
- **Why `git reflog` and `PRETEST_AUDIT.md` did not show it:** `git reflog` records branch/HEAD movements (`bfe7ddc -> ffd1afb -> 7b1708d`), not tag updates. `PRETEST_AUDIT.md` §1 ("No tags were moved or recreated in this round") accurately described the `cf828dc` / `f773b5e` round only, but did not flag the earlier force-retag from `531e109` (`bfe7ddc`) to `fba6fb8` (`7b1708d`).
- **Pipeline file changes (`bfe7ddc..7b1708d`):** Exactly one pipeline module changed between `bfe7ddc` and `7b1708d`: `intent_spec_v2.py` (`56` lines changed: sentinel-safe literal handling and `UNKNOWN` op handling in weighted mode). Non-pipeline files changed in `7b1708d`: `PREREG_FIX_v2.5.md`, `build_v25_final_report.py`, `run_v25_step234_complete.py`, `results/dev_audit/DEV_AUDIT_v2.5_final.md`, and `results/dev_audit/diag_v25_step234.json`.
- **Policy going forward:** No existing tag will ever be moved or recreated again; `pipeline-v2.5-manifest` is added as a new tag pinning `pipeline_manifest.json`.

---

## Addendum (2026-12-20): Final Evaluation Token Hash Replacement

- The SHA-256 digest in `expected_token_hash.txt` was replaced by the author on `2026-12-20` (recorded in `PREREG_HASHES.json` and `test_manifest.json`, tagged `prereg-token-v2`). No pipeline, data, policy, or prompt file was modified.
