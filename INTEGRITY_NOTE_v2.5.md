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
