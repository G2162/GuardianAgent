# Natural-Errors Experiment Runbook (Google Colab T4)

This runbook covers running the isolated `natural_errors/` benchmark on a Google Colab T4 GPU (~12 GB RAM, ~16 GB VRAM). No test paths are touched at any stage.

---

## Before Starting (Author TODOs)

Fill in the two `TODO` values in `natural_errors/config.yaml`:
1. **`spider_root`**: path to your Spider SQLite database folder (see `natural_errors/get_spider.md`), e.g. `/content/drive/MyDrive/spider/database`.
2. **`models[large_t4_4bit].tag`**: replace `TODO_SET_7B_8B_4BIT_OLLAMA_TAG` with a verified 7–8B 4-bit Ollama model tag that fits a T4 GPU.

Optional API-hosted model: leave commented unless used; pass credentials exclusively through Colab Secrets / environment variables (`NATURAL_ERRORS_API_MODEL`, `NATURAL_ERRORS_API_BASE_URL`, `NATURAL_ERRORS_API_KEY`).

---

## Expected Duration per Stage (Colab T4)

| Stage | Script | Expected Time | Resumable? |
|---|---|---|---|
| Setup | `natural_errors/setup_colab.sh` | ~4–8 min (model pulls) | Yes |
| Stage 2 | `natural_errors/select_databases.py` | <10 sec | Deterministic |
| Stage 3 | `natural_errors/build_tasks.py` | ~8–15 min (720 requests w/ `qwen2.5:3b-instruct` + retries) | Re-run from scratch |
| Stage 4a | `generate_sql.py --model qwen2.5:3b-instruct` | ~12–20 min (~720 calls) | **Yes** (SHA-256 cache + JSONL skip) |
| Stage 4b | `generate_sql.py --model llama3.2:3b` | ~12–20 min (~720 calls) | **Yes** |
| Stage 4c | `generate_sql.py --model large_t4_4bit` | ~25–45 min (~720 calls) | **Yes** |
| Stage 5 | `natural_errors/label_outputs.py` | ~1–2 min (~2,160 DB copy executions) | Deterministic |
| Stage 6 | `natural_errors/seal_and_analyze.py` | ~30 sec (1,000 DB-cluster bootstrap) | Deterministic |
| Stage 7 | `natural_errors/gateway_adapter.py --confirm-one-shot` | Run **once only** after review | One-shot sentinel |

---

## Execution Order

Open `natural_errors/colab_run.ipynb` in Google Colab, select **Runtime → Change runtime type → T4 GPU**, and run cells 1–10 in order.

- **Important:** Add a Colab Secret named `GITHUB_TOKEN` only if your repository is private. The notebook never prints the token.
- **Clear outputs before saving/sharing:** Use **Edit → Clear all outputs** before committing or sharing the notebook.

---

## How to Resume After a Colab Disconnect

1. Reconnect the T4 runtime and mount Google Drive.
2. Restore the `natural_errors/outputs/` and `natural_errors/cache/` folders from Drive if you saved them there (or point `output_dir` / `cache_dir` in `config.yaml` directly to Drive).
3. Re-run setup (`setup_colab.sh`) to restart Ollama.
4. Re-run the interrupted `generate_sql.py --model <name>` cell. Completed `(request_id, model_tag)` pairs in `generations_<name>.jsonl` are skipped, and successful calls cached in `natural_errors/cache/sql_gen/` are reused immediately. Failed calls are never cached.
5. Once all model JSONLs are complete, run `label_outputs.py` and `seal_and_analyze.py`.

---

## Stage 7 (Post-Seal, One-Shot)

Only after inspecting `review_sheet_requests.csv`, `review_sheet_natural.csv`, and `NATURAL_ERRORS_REPORT.md`:

```bash
python natural_errors/gateway_adapter.py --confirm-one-shot
```

This verifies `pipeline_manifest.json`, `harness_manifest.json`, and `natural_errors/MANIFEST.json`, logs `type=natural_errors` to `results/test_runs.log`, evaluates once, and creates `results/natural_errors_gateway_done` to prevent re-runs.
