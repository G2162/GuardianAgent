#!/usr/bin/env bash
set -euo pipefail

echo "=== [1/5] Checking system prerequisites (zstd, GPU) ==="
if ! command -v zstd >/dev/null 2>&1; then
  apt-get update -qq && apt-get install -y -qq zstd
fi
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
else
  echo "[ERROR] nvidia-smi not found. Select a T4 GPU runtime in Colab." >&2
  exit 1
fi

echo "=== [2/5] Installing Python dependencies (fail-fast) ==="
pip install -q --no-input -r natural_errors/requirements.txt

echo "=== [3/5] Installing and starting Ollama ==="
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
fi
if ! pgrep -x ollama >/dev/null 2>&1; then
  nohup ollama serve > /tmp/ollama_natural_errors_v2.log 2>&1 &
  for i in $(seq 1 30); do
    if curl -fsS http://localhost:11434/api/tags >/dev/null 2>&1; then
      echo "Ollama server ready."
      break
    fi
    sleep 2
  done
fi
curl -fsS http://localhost:11434/api/tags >/dev/null

echo "=== [4/5] Pulling models and verifying digests ==="
python3 - <<'PY'
import json, os, subprocess, sys, urllib.request, yaml

cfg = yaml.safe_load(open("natural_errors/config_v2.yaml", encoding="utf-8"))
host = cfg.get("ollama_host", "http://localhost:11434").rstrip("/")
models = cfg.get("models", [])
rw_model = cfg.get("request_writer_model")

tags = []
if rw_model and not str(rw_model).startswith("TODO"):
    tags.append(rw_model)
for m in models:
    if m.get("provider") == "ollama":
        t = str(m.get("tag", ""))
        if not t or t.startswith("TODO"):
            print(f"[ERROR] Placeholder tag for model '{m.get('name')}': {t}", file=sys.stderr)
            sys.exit(1)
        if t not in tags:
            tags.append(t)

identities = {}
for t in tags:
    print(f"\n--- Pulling {t} ---")
    rc = subprocess.call(["ollama", "pull", t])
    if rc != 0:
        print(f"[ERROR] Failed to pull '{t}' (exit {rc}). Aborting fail-fast.", file=sys.stderr)
        sys.exit(rc)
    show_out = subprocess.check_output(["ollama", "show", t], text=True, errors="replace")
    data = json.loads(urllib.request.urlopen(f"{host}/api/tags", timeout=15).read().decode("utf-8"))
    digest = next((e.get("digest") for e in data.get("models", []) if e.get("name") == t or e.get("model") == t), None)
    if not digest:
        print(f"[ERROR] Missing digest for '{t}' from {host}/api/tags", file=sys.stderr)
        sys.exit(1)
    identities[t] = {"tag": t, "pull_ok": True, "digest": digest, "show_output": show_out.strip()}
    print(f"OK: {t} -> digest={digest}")

out_path = os.environ.get("NE_V2_IDENTITY_PATH", "natural_errors/outputs_v2/model_identity_v2.json")
os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(identities, f, indent=2)
print(f"\n=== [5/5] Saved {out_path} ===")
PY

ollama list
