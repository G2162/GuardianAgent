#!/usr/bin/env bash
set -euo pipefail

echo "=== [1/4] Installing Python dependencies ==="
pip install -q -r natural_errors/requirements.txt

echo "=== [2/4] Installing and starting Ollama ==="
if ! command -v ollama >/dev/null 2>&1; then
  curl -fsSL https://ollama.com/install.sh | sh
fi
if ! pgrep -x ollama >/dev/null 2>&1; then
  nohup ollama serve > /tmp/ollama_natural_errors.log 2>&1 &
  sleep 5
fi

echo "=== [3/4] Pulling Ollama models from natural_errors/config.yaml ==="
python3 - <<'PY'
import json, os, subprocess, sys, yaml

cfg = yaml.safe_load(open("natural_errors/config.yaml", encoding="utf-8"))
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
            print(f"[SKIP] Placeholder tag for model '{m.get('name')}': {t} (author must set a real tag in config.yaml)")
            continue
        if t not in tags:
            tags.append(t)

identities = {}
for t in tags:
    print(f"\n--- Pulling {t} ---")
    rc = subprocess.call(["ollama", "pull", t])
    if rc != 0:
        print(f"[WARN] Failed to pull '{t}' (exit {rc}). Verify the tag exists in Ollama registry.")
        identities[t] = {"tag": t, "pull_ok": False}
        continue
    show_out = subprocess.check_output(["ollama", "show", t], text=True, errors="replace")
    list_out = subprocess.check_output(["ollama", "list"], text=True, errors="replace")
    # Fetch digest via API
    import urllib.request
    digest = None
    try:
        req = urllib.request.urlopen(f"{host}/api/tags", timeout=10)
        data = json.loads(req.read().decode("utf-8"))
        for entry in data.get("models", []):
            if entry.get("name") == t or entry.get("model") == t:
                digest = entry.get("digest")
                break
    except Exception as e:
        print(f"[WARN] Could not fetch digest from {host}/api/tags: {e}")

    identities[t] = {
        "tag": t,
        "pull_ok": True,
        "digest": digest,
        "show_output": show_out.strip(),
    }
    print(show_out.strip()[:600])

os.makedirs("natural_errors", exist_ok=True)
with open("natural_errors/model_identity.json", "w", encoding="utf-8") as f:
    json.dump(identities, f, indent=2)
print("\n=== [4/4] Saved natural_errors/model_identity.json ===")
PY

ollama list || true
