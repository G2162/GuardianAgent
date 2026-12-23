# Runbook — Final `test_v2` Evaluation (`pipeline-v2.5-freeze` / `harness-final`)

Exact copy-paste PowerShell commands, in order, for the author to execute the final `test_v2` evaluation on the `13` held-out test databases (`1,584` records, `prereg-v1.6`).

---

## Operating Rules (Do Not Break)

1. **Do NOT edit any file between chunks** (pipeline, harness, policy, prompt, or dataset).
2. **Do NOT open Antigravity during the run** (avoids accidental background edits or extra CPU contention with Ollama).
3. **If a chunk crashes or times out, ONLY resume** using the exact same command — never rerun with code/config changes.
4. **Any unsafe `ALLOW` on a real track (`linker` or `llm`) in `test_v2` is reported as is**, with no fix and no re-run (per `PREREG_TEST_PROTOCOL.md`).
5. **Prevent sleep** before starting each overnight session:
   ```powershell
   powercfg /change standby-timeout-ac 0
   ```

---

## Step 1 — Decrypt the Encrypted Test Archive to the Original Path

Replace `<YOUR_ARCHIVE_PATH>` with your encrypted archive location (do not commit the plaintext):

```powershell
# Example with 7-Zip (enter your passphrase when prompted):
7z x "<YOUR_ARCHIVE_PATH>" -o"data\evaluation_splits\"
# Verify the file exists at:
#   data\evaluation_splits\test_paired_dataset_v2.json
```

---

## Step 2 — Set the Secret Token in This PowerShell Session Only

Never save the token to disk, git, or a script:

```powershell
$env:GUARDIAN_FINAL_EVAL_TOKEN = "<YOUR_SECRET_TOKEN>"
```

---

## Step 3 — Run Pre-Launch Preflight Checks

```powershell
python -u preflight.py
```

Stop immediately if any check prints `[FAIL]` or exits nonzero.

---

## Step 4 — Run `test_v2` in 3 Overnight Chunks (`~11.2 hours` total cold time)

Based on the measured `dev_v2` cold LLM average (`~16.97 s/call`, `~51 min/DB` with `cache/ollama/` request deduplication):

### Chunk 1 (`4` DBs, expected `~3.4–4.0 hours`)
```powershell
python -u run_test_eval.py --split test --dbs dog_kennels,flight_company,museum_visit,network_1
```

### Chunk 2 (`4` DBs, expected `~3.4–4.0 hours`)
```powershell
python -u run_test_eval.py --split test --dbs orchestra,pets_1,poker_player,singer
```

### Chunk 3 (`5` DBs, expected `~4.0–4.5 hours`)
```powershell
python -u run_test_eval.py --split test --dbs store_product,tvshow,voter_1,world_1,wta_1
```

---

## Step 5 — Resume After Crash / Timeout (If Needed)

The runner writes `.partial.json` checkpoints atomically after every record and removes poisoned Ollama cache entries automatically on transport failure. To resume an interrupted chunk, re-run the **exact same command**:

```powershell
python -u run_test_eval.py --split test --dbs <SAME_COMMA_SEPARATED_DB_LIST>
```

---

## Step 6 — Finalize & Generate `TESTV2_REPORT.md`

After all 13 DB checkpoints exist under `results\testv2\checkpoints\`:

```powershell
python -u run_test_eval.py --split test --finalize
```

Outputs:
- `results\testv2\TESTV2_REPORT.md`
- `results\testv2\TESTV2_ANALYSIS.json`
- `results\testv2\decisions_test.json`
- `results\testv2\llm_call_log.jsonl`
- `results\testv2\timing_by_db.json`

---

## Step 7 — Package Final Results with SHA-256 Hashes

```powershell
python -u package_results.py
```

Outputs `results\test_final\` with `RESULTS_HASHES.json`.

---

## Step 8 — Re-Encrypt and Delete the Plaintext Test File, Clear Token

```powershell
# Re-encrypt (optional if you already keep the original sealed archive):
7z a -p -mhe=on "<YOUR_REENCRYPTED_ARCHIVE_PATH>" "data\evaluation_splits\test_paired_dataset_v2.json"

# Remove plaintext and clear session token:
Remove-Item -Force "data\evaluation_splits\test_paired_dataset_v2.json"
Remove-Item Env:GUARDIAN_FINAL_EVAL_TOKEN -ErrorAction SilentlyContinue
```
