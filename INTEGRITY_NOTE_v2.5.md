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
- Later on `2026-12-20`, the author replaced `expected_token_hash.txt` with a new SHA-256 digest (`db3a544df7f0d8dd14e293492bd3c359b21963bc09ba180968efae43cbf85144` file SHA-256; recorded in `PREREG_HASHES.json` and `test_manifest.json`). Per the no-tag-movement policy, existing tag `prereg-token-v2` (`0c29d53`) was **not** moved; the new commit is tagged `harness-final` (alongside `prereg-token-v3`). No pipeline, data, policy, or prompt file was modified.

---

## Addendum (2026-12-20): Harness Pinning & In-Memory Ollama Transport Guard

- **In-memory Ollama transport guard (`run_test_eval._install_ollama_transport_guard`):** Wraps `ollama_client.call_ollama` in memory at runtime. When a transport error (`Timeout`, HTTP error, connection reset) occurs, it immediately deletes any poisoned cache file written by `ollama_client.py` and raises `RuntimeError` so no wrong decision is stored and the chunk can resume cleanly. Legitimate `JSONDecodeError` model outputs pass through unchanged.
- **`ollama_client.py` unchanged:** `ollama_client.py` itself was **not** modified (SHA-256 reference: `65ee5314019d5ecff91130bdd69a54ef656026f67f3f2629f11233591ddd2cf5`, pinned in `harness_manifest.json`).
- **Commits modifying `run_test_eval.py` after `prereg-test-protocol` (`a8d0371`):**
  1. `6a7cf3f`: Initial creation of `run_test_eval.py` (resumable per-DB runner, manifest/token/dataset checks, shared `eval_analysis.py`, verified `dev_v2` dry-run).
  2. `38adf01`: Replaced `compute_ngram_oof_decisions()` with shared `compute_ngram_decisions()` (fits n-gram classifier strictly on `dev_v2 PAIRS-ONLY` for both `dev_v2` and `test_v2`), added `--split dev_v2` smoke mode, `.partial.json` atomic mid-chunk resume, Windows peak RSS (`K32GetProcessMemoryInfo`), Ollama down/digest checks, and `_install_ollama_transport_guard()`.
  3. **`harness-final` commit (this commit):** Added `harness_manifest.json` verification and logging of harness + transport guard hashes to `results/test_runs.log` at the start of every run (next to the pipeline manifest check).

---

## Addendum (2026-12-23): Judge Cache Quarantine, Erratum & Cache Read-Path Finding

- **Quarantine & clean re-run (`results/devv2/ERRATUM_judge_cache.md`, tag `devv2-judge-erratum`):**
  - `52` cache entries with failure fields were moved (never deleted) from `cache/ollama/` to `cache/quarantine_2026-12/` (`MOVED_FILES.txt`). Rescanning `cache/ollama/` shows `5,679` files scanned and **`0` failure entries remaining**.
  - On the `23` affected judge records (`12` `dev_v2`, `11` `v1.5` dev), re-running cleanly changed **`1/12` `dev_v2` decision** (`DEV_V2_1316`, `MUT_WRONG_SUBQUERY_KEY`: `CONFIRM → BLOCK`, shifting `judge_v2` `R_block_unsafe` from `696/772` `90.16%` to `697/772` `90.28%`, `R_worst` from `9.84%` to `9.72%`, unsafe `CONFIRM` from `1` to `0`, `R_escape` unchanged at `75/772` `9.72%`) and **`0/11` `v1.5` dev decisions**.
  - **Extractor cache clean (`2,242` dev records checked):** `2,214` OK (`parse_ok=True`, non-empty, no error), `0` bad entries remaining in `cache/ollama/`, and `28` records (`17` `dev_v2`, `1` `dev_paired_v1.5`, `10` `dev_extended_v1.5`) not in `cache/ollama/` because all `28` were moved to `cache/quarantine_2026-12/`. Tracing `results/llm_calls.jsonl` shows `27/28` succeeded on retry (`parse_ok=True`, stale `'Timeout'` error retained by `ollama_client.py`), and `1/28` (`EXT_0205`, `MUT_INTENT_INSERT`, `swimming`) timed out with `parse_ok=False` (fails closed to `CONFIRM`, matching policy).
- **Cache read-path finding (`ollama_client.py` L136–154, unmodified):** `call_ollama()` does **not** check `error` or `parse_ok` before returning a cached file; if a failure entry exists on disk, it logs `cache_hit: True` and returns `(parsed_json, raw_response, ...)` as if it were a valid model response. In `run_test_eval.py`, `_install_ollama_transport_guard()` prevents new transport errors from persisting in `cache/ollama/`.

---

## Addendum (2026-12-23): Final Evaluation Token Hash Replacement (`prereg-token-v4`)

- The earlier token hash in `expected_token_hash.txt` was replaced by the author because the original token was not retained. No test path was read or run before this change. Updated SHA-256 file hashes are recorded in `PREREG_HASHES.json` and `test_manifest.json` (tagged `prereg-token-v4`; no existing tag moved). Neither `pipeline_manifest.json` nor `harness_manifest.json` includes `expected_token_hash.txt`.

---

## Addendum (2026-12-25): Transport Guard Stale-Error Fix (`harness-final-v2`)

- **Cause:** In `run_test_eval._install_ollama_transport_guard()` (introduced in `38adf01`, pinned in `harness-final` / `5332451`), any non-`JSONDecodeError` `error` field in the cached Ollama JSON caused the guard to delete the cache entry and raise `RuntimeError` — even when `ollama_client.py` had succeeded on an internal retry (`parse_ok=True`, valid non-empty JSON `raw_response`, valid `parsed_json` dict), retaining a stale error string from an earlier failed attempt (confirmed via `results/llm_calls.jsonl`, prompt hash prefix `5820bf889b9eb17c`).
- **Fix (`run_test_eval.py` only; `ollama_client.py` unchanged):** `_install_ollama_transport_guard()` now classifies each cached result: corrupt cache files are deleted and raise; `JSONDecodeError` passes through; **true failures** (`parsed is None`, `parse_ok=False`, empty or non-JSON `raw_response`) delete the cache entry and raise `RuntimeError`; **stale error strings** (error set with `parse_ok=True`, non-empty valid JSON `raw_response`, valid `dict` `parsed`) keep the cache entry, do not raise, and log to `results/stale_error_calls.log`.
- **Impact disclosure:** Two `test_v2` run attempts aborted on this harness bug before any decision was stored; **no test result existed when the harness was changed**.
- **Commits:** Prior harness commit `5332451` (`harness-final`), updated by this commit (`harness-final-v2`) with regenerated `harness_manifest.json` (`run_test_eval.py` and `transport_guard_sha256` updated; `ollama_client.py` SHA-256 unchanged at `65ee5314019d5ecff91130bdd69a54ef656026f67f3f2629f11233591ddd2cf5`).
