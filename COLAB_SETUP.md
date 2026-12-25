# Running GuardianAgent in Google Colab

No pipeline or harness files need to be edited — [`run_colab.py`](run_colab.py) wraps `run_test_eval.py` in memory on Linux so every hash in `pipeline_manifest.json` and `harness_manifest.json` (`harness-final-v2`) stays **100% intact**.

---

## 1. Before You Start (Upload SQLite DBs to Google Drive)

Because `*.sqlite` files are gitignored, upload these two folders from your local machine to Google Drive (e.g., `MyDrive/GuardianAgent_data/`):
- `data/evaluation_dbs/` (`18` `.sqlite` files — 5 dev + 13 test DBs)
- `data/dev_extended_dbs/` (`21` `.sqlite` files — needed for `dev_v2` / `dev_extended`)

*(Optional)* If you want to resume from an existing checkpoint without re-running completed DBs, also upload `results/testv2/checkpoints/` (e.g. `dog_kennels.json`) to Drive.

---

## 2. Colab Setup Cells (Copy-Paste in Order)

### Cell 1 — Clone Repo & Install Dependencies
```bash
!git clone https://github.com/Giri-31/GuardianAgent.git
%cd GuardianAgent
!pip install -q -r requirements.txt
```

### Cell 2 — Mount Google Drive & Copy SQLite Databases
```python
from google.colab import drive
drive.mount('/content/drive')

!cp -n /content/drive/MyDrive/GuardianAgent_data/evaluation_dbs/*.sqlite data/evaluation_dbs/
!cp -n /content/drive/MyDrive/GuardianAgent_data/dev_extended_dbs/*.sqlite data/dev_extended_dbs/

# Optional: restore existing checkpoints to resume
# !mkdir -p results/testv2/checkpoints
# !cp -n /content/drive/MyDrive/GuardianAgent_data/checkpoints/*.json results/testv2/checkpoints/
```

### Cell 3 — Install & Start Ollama + Pull Exact Model
```bash
!curl -fsSL https://ollama.com/install.sh | sh
!nohup ollama serve > /tmp/ollama.log 2>&1 &
!sleep 5
!ollama pull qwen2.5:3b-instruct
!ollama list
```

### Cell 4 — Set Secret Token (Session Only — Never Hardcode/Commit)
```python
import getpass, os
os.environ["GUARDIAN_FINAL_EVAL_TOKEN"] = getpass.getpass("GUARDIAN_FINAL_EVAL_TOKEN: ")
```

---

## 3. Run Evaluation (GPU in Colab Is Much Faster Than Local CPU)

### Verify Setup (Dry-Run on `dev_v2`)
```bash
!python -u run_colab.py --dry-run
```

### Run `test_v2` (Per-DB Chunks + Finalize)
```bash
!python -u run_colab.py --split test --dbs dog_kennels,flight_company,museum_visit,network_1
!python -u run_colab.py --split test --dbs orchestra,pets_1,poker_player,singer
!python -u run_colab.py --split test --dbs store_product,tvshow,voter_1,world_1,wta_1
!python -u run_colab.py --split test --finalize
!python -u package_results.py
```

### Save Outputs Back to Google Drive
```bash
!cp -r results/testv2 /content/drive/MyDrive/GuardianAgent_data/results_testv2
!cp -r results/test_final /content/drive/MyDrive/GuardianAgent_data/results_test_final
```

---

## Notes
- **Digest check:** `run_colab.py` verifies `qwen2.5:3b-instruct` matches digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` in `pipeline_manifest.json`.
- **Line endings:** If `git clone` converts CRLF to LF on Linux and triggers a SHA-256 mismatch against Windows-computed manifest hashes, clone with `git -c core.autocrlf=false clone ...` or ensure exact working-tree bytes match `pipeline_manifest.json` / `harness_manifest.json`.
- **Safety rules:** Do not modify any file between chunks; any unsafe `ALLOW` on a real track in `test_v2` is reported as is.
