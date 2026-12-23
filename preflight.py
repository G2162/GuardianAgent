"""
preflight.py
============
Pre-launch verification script for the final GuardianAgent test_v2 run.
Does NOT open, read, list, hash, or execute anything under any test path.
Does NOT print or store GUARDIAN_FINAL_EVAL_TOKEN.

Checks:
  (a) Every hash in pipeline_manifest.json and harness_manifest.json matches on disk.
  (b) Git: working tree clean; HEAD is 5332451 or a descendant that changed only new
      non-harness files; required tags exist locally AND on origin.
  (c) Ollama reachable at OLLAMA_HOST, model digest matches pipeline_manifest.json,
      and one tiny throwaway generation call succeeds (cache bypassed, not written).
  (d) cache/ollama/ contains 0 failure entries (poisoning scan).
  (e) expected_token_hash.txt SHA-256 matches PREREG_HASHES.json, and env var
      GUARDIAN_FINAL_EVAL_TOKEN is set (reports only set/unset, never its value).
  (f) Free disk space >= 5 GB, free RAM printed, power-plan sleep setting printed
      via powercfg /query with a warning if sleep is enabled.
  (g) Dry-run (python run_test_eval.py --dry-run) reproduces DEVV2_TABLES_v2.md
      byte for byte.

Exits with code 0 only if all required checks PASS; nonzero on any FAIL.
"""

import ctypes
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import requests

import ollama_client

REQUIRED_TAGS = [
    "pipeline-v2.5-manifest",
    "harness-final",
    "prereg-token-v3",
    "prereg-test-protocol",
    "devv2-judge-erratum",
    "prereg-v1.6",
]

BASE_HARNESS_COMMIT = "5332451"
ALLOWED_MODIFIED_AFTER_HARNESS = {"INTEGRITY_NOTE_v2.5.md"}


def _sha256_file(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _record(results, name: str, passed: bool, detail: str):
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {name}: {detail}", flush=True)
    results.append((name, passed, detail))


def check_a_manifests(results):
    ok = True
    details = []
    for mpath in ("pipeline_manifest.json", "harness_manifest.json"):
        if not os.path.exists(mpath):
            ok = False
            details.append(f"{mpath} missing")
            continue
        m = json.load(open(mpath, encoding="utf-8"))
        for fpath, exp in m.get("files_sha256", {}).items():
            if not os.path.exists(fpath):
                ok = False
                details.append(f"{fpath} missing ({mpath})")
                continue
            act = _sha256_file(fpath)
            if act != exp:
                ok = False
                details.append(f"hash mismatch on {fpath} ({mpath})")
        details.append(f"{mpath}: {len(m.get('files_sha256', {}))} files checked")
    _record(results, "(a) Manifests", ok, "; ".join(details))


def check_b_git(results):
    ok = True
    notes = []

    # Working tree clean
    st = subprocess.check_output(["git", "status", "--porcelain"]).decode("utf-8", "replace").strip()
    if st:
        dirty_lines = [l for l in st.splitlines() if l.strip()]
        ok = False
        notes.append(f"working tree dirty ({len(dirty_lines)} entries)")
    else:
        notes.append("working tree clean")

    # HEAD is 5332451 or descendant changing only new non-harness files
    try:
        subprocess.check_call(
            ["git", "merge-base", "--is-ancestor", BASE_HARNESS_COMMIT, "HEAD"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        hm = json.load(open("harness_manifest.json", encoding="utf-8"))
        pm = json.load(open("pipeline_manifest.json", encoding="utf-8"))
        protected = set(hm.get("files_sha256", {}).keys()) | set(pm.get("files_sha256", {}).keys())
        diff_out = subprocess.check_output(
            ["git", "diff", "--name-status", f"{BASE_HARNESS_COMMIT}..HEAD"]
        ).decode("utf-8", "replace").strip()
        bad_changes = []
        for line in diff_out.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            status_code = parts[0]
            fname = parts[-1].replace("\\", "/")
            if fname in protected:
                bad_changes.append(f"{status_code} {fname} (protected)")
            elif not status_code.startswith("A") and fname not in ALLOWED_MODIFIED_AFTER_HARNESS:
                # Allow non-code erratum/docs added under results/devv2/
                if not fname.startswith("results/devv2/"):
                    bad_changes.append(f"{status_code} {fname} (modified non-new file)")
        if bad_changes:
            ok = False
            notes.append(f"unexpected changes since {BASE_HARNESS_COMMIT}: {bad_changes}")
        else:
            notes.append(f"HEAD is descendant of {BASE_HARNESS_COMMIT} (no protected files changed)")
    except Exception as e:
        ok = False
        notes.append(f"ancestor check failed: {e}")

    # Required tags exist locally AND on origin
    local_tags = set(subprocess.check_output(["git", "tag", "-l"]).decode("utf-8", "replace").split())
    try:
        remote_raw = subprocess.check_output(["git", "ls-remote", "--tags", "origin"]).decode("utf-8", "replace")
        remote_tags = set()
        for line in remote_raw.splitlines():
            if "\trefs/tags/" in line:
                tname = line.split("\trefs/tags/", 1)[1].removesuffix("^{}")
                remote_tags.add(tname)
    except Exception as e:
        ok = False
        remote_tags = set()
        notes.append(f"git ls-remote failed: {e}")

    missing_local = [t for t in REQUIRED_TAGS if t not in local_tags]
    missing_remote = [t for t in REQUIRED_TAGS if t not in remote_tags]
    if missing_local or missing_remote:
        ok = False
        notes.append(f"missing local={missing_local}, missing remote={missing_remote}")
    else:
        notes.append(f"all {len(REQUIRED_TAGS)} required tags present locally and on origin")

    _record(results, "(b) Git state & tags", ok, "; ".join(notes))


def check_c_ollama(results):
    ok = True
    notes = []
    pm = json.load(open("pipeline_manifest.json", encoding="utf-8"))
    exp_dig = pm["ollama_model"]["digest"]
    model_tag = pm["ollama_model"]["name"]
    host = ollama_client.OLLAMA_HOST

    try:
        ident = ollama_client.get_model_identity()
        act_dig = ident.get("digest")
        if act_dig != exp_dig:
            ok = False
            notes.append(f"digest mismatch (expected {exp_dig[:16]}..., got {str(act_dig)[:16]}...)")
        else:
            notes.append(f"reachable at {host}, digest matches ({act_dig[:16]}...)")
    except Exception as e:
        ok = False
        notes.append(f"unreachable at {host}: {e}")
        _record(results, "(c) Ollama live check", ok, "; ".join(notes))
        return

    # One tiny throwaway generation call, cache bypassed, NOT written to cache/ollama/
    try:
        payload = {
            "model": model_tag,
            "prompt": 'Return JSON {"ok": true}',
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "seed": 42, "num_ctx": 256, "num_predict": 16},
            "keep_alive": "5m",
        }
        resp = requests.post(f"{host}/api/generate", json=payload, timeout=120)
        if resp.status_code == 200:
            raw = resp.json().get("response", "").strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                notes.append(f"throwaway generation OK (not cached): {raw}")
            else:
                ok = False
                notes.append(f"throwaway generation returned non-dict JSON: {raw}")
        else:
            ok = False
            notes.append(f"throwaway generation HTTP {resp.status_code}")
    except Exception as e:
        ok = False
        notes.append(f"throwaway generation failed: {e}")

    _record(results, "(c) Ollama live check", ok, "; ".join(notes))


def check_d_cache(results):
    cache_files = sorted(glob.glob(os.path.join("cache", "ollama", "*.json")))
    bad = 0
    for cf in cache_files:
        try:
            d = json.load(open(cf, encoding="utf-8"))
        except Exception:
            bad += 1
            continue
        if d.get("error") or not d.get("parse_ok", False) or not str(d.get("raw_response", "")).strip():
            bad += 1
    _record(
        results,
        "(d) Cache poisoning scan",
        bad == 0,
        f"{len(cache_files)} files scanned in cache/ollama/, {bad} failure entries",
    )


def check_e_token(results):
    ok = True
    notes = []
    ph = json.load(open("PREREG_HASHES.json", encoding="utf-8"))
    exp_file_sha = ph.get("files", {}).get("expected_token_hash.txt")
    act_file_sha = _sha256_file("expected_token_hash.txt") if os.path.exists("expected_token_hash.txt") else None
    if act_file_sha != exp_file_sha:
        ok = False
        notes.append("expected_token_hash.txt SHA-256 does NOT match PREREG_HASHES.json")
    else:
        notes.append("expected_token_hash.txt SHA-256 matches PREREG_HASHES.json")

    is_set = bool(os.environ.get("GUARDIAN_FINAL_EVAL_TOKEN"))
    if not is_set:
        ok = False
        notes.append("GUARDIAN_FINAL_EVAL_TOKEN is UNSET")
    else:
        notes.append("GUARDIAN_FINAL_EVAL_TOKEN is SET")

    _record(results, "(e) Token hash & env var", ok, "; ".join(notes))


def _get_free_ram_gb() -> float:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
    return round(ms.ullAvailPhys / (1024 ** 3), 2)


def check_f_system(results):
    ok = True
    notes = []
    usage = shutil.disk_usage(".")
    free_gb = round(usage.free / (1024 ** 3), 2)
    if free_gb < 5.0:
        ok = False
        notes.append(f"free disk {free_gb} GB (< 5 GB)")
    else:
        notes.append(f"free disk {free_gb} GB (>= 5 GB)")

    free_ram_gb = _get_free_ram_gb()
    notes.append(f"free RAM {free_ram_gb} GB")

    # Windows sleep setting via powercfg /query
    try:
        out = subprocess.check_output(
            ["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"],
            stderr=subprocess.STDOUT,
        ).decode("utf-8", "replace")
        ac_m = re.search(r"Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", out)
        dc_m = re.search(r"Current DC Power Setting Index:\s*0x([0-9a-fA-F]+)", out)
        ac_sec = int(ac_m.group(1), 16) if ac_m else None
        dc_sec = int(dc_m.group(1), 16) if dc_m else None
        sleep_msg = f"sleep AC={ac_sec}s DC={dc_sec}s"
        if ac_sec and ac_sec > 0:
            sleep_msg += " [WARNING: AC sleep is ENABLED; set powercfg /change standby-timeout-ac 0 before overnight run]"
        notes.append(sleep_msg)
    except Exception as e:
        notes.append(f"powercfg /query unavailable: {e}")

    _record(results, "(f) Disk / RAM / Power", ok, "; ".join(notes))


def check_g_dryrun(results):
    try:
        proc = subprocess.run(
            [sys.executable, "-u", "run_test_eval.py", "--dry-run"],
            capture_output=True,
            text=True,
            timeout=900,
        )
        ok = proc.returncode == 0 and "EXACT BYTE-IDENTICAL MATCH" in proc.stdout
        detail = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip()[-200:]
        _record(results, "(g) Dry-run parity", ok, detail)
    except Exception as e:
        _record(results, "(g) Dry-run parity", False, str(e))


def main():
    print("=== GuardianAgent Pre-Launch Preflight ===")
    results = []
    check_a_manifests(results)
    check_b_git(results)
    check_c_ollama(results)
    check_d_cache(results)
    check_e_token(results)
    check_f_system(results)
    check_g_dryrun(results)

    n_fail = sum(1 for _, p, _ in results if not p)
    print(f"\nPreflight summary: {len(results) - n_fail}/{len(results)} PASS, {n_fail} FAIL.")
    sys.exit(1 if n_fail > 0 else 0)


if __name__ == "__main__":
    main()
