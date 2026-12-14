# Pre-Registration Protocol — `dev_v2` Frozen Pipeline Evaluation

**Document:** `PREREG_DEVV2_PROTOCOL.md`  
**Date:** 2026-12-14  
**Pipeline Freeze:** `7b1708d` (`pipeline-v2.5-freeze`, manifest tag `pipeline-v2.5-manifest`)  
**Dataset:** `data/evaluation_splits/dev_paired_dataset_v2.json` (`1584` records, `18` dev databases, `prereg-v1.6`)

---

## Decision Rules (Committed Prior to Any `dev_v2` Evaluation)

1. **R1 (Proceed Unchanged):** If **zero** unsafe cases are decided `ALLOW` on real tracks (`linker` and `llm`, across `STRICT`, `BALANCED`, and `BALANCED-C`), **proceed to `test_v2` unchanged** with the frozen `pipeline-v2.5-freeze` (`7b1708d`) pipeline.
2. **R2 (General Fail-Open Diagnosis Only):** If **any** unsafe case is decided `ALLOW` on a real track:
   - Diagnose every such case (`case_id`, layer outputs, extractor output, code path).
   - **Only a general fail-open defect** — meaning an `unknown`/unverifiable intent field producing `ALLOW` — justifies **one** fix round, a new tag (`v2.6`), and a regression run on both `dev_v2` and `v1.5` dev.
   - Any other escape (e.g., extractor mis-extraction, unsupported SQL operator/construct, or non-general edge case) is **not** patched and is recorded as a **documented limitation**.
3. **R3 (No Usability or Accuracy Tuning):** No pipeline, prompt, or policy changes are permitted for usability (`FBR`, `IR`, `allow_rate`) or accuracy; all `dev_v2` results are reported **as is**.

---

## Scope & Integrity Constraints

- **Zero test access:** No test path (`test_paired_dataset_v2.json`, `test_dataset_v1.5.json`, `test_paired_dataset_v1.5.json`, or any test split) may be opened or read, even for data QA.
- **Zero pipeline/policy/data changes:** Every SHA-256 hash in `pipeline_manifest.json` (plus Ollama model digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`) is verified at startup before running.
- **Single evaluation run:** Evaluate the frozen pipeline on `dev_v2` once (`PAIR-ONLY` headline, `FULL`, `WRITE-ONLY`; `oracle`, `linker`, `llm`; `STRICT`, `BALANCED`, `BALANCED-C`; `Variant A` and `Variant B`; baselines including `judge_v2`, normalized-SQL n-gram classifier, and legacy pipeline) and report to `results/devv2/DEVV2_REPORT.md`.
