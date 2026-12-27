"""
generate_sql.py
===============
Generates one SQLite statement per (request, model) at temperature=0, seed=42.
Supports local Ollama models and optional OpenAI-compatible API models via env vars ONLY.
Resumable via SHA-256 disk cache keyed by (model_digest, prompt_hash, options).
Retries on timeout and NEVER stores a failed call as a result.

Zero GuardianAgent pipeline imports.
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
from datetime import datetime

import requests
import yaml

SQL_START_RE = re.compile(
    r"\b(WITH|SELECT|UPDATE|DELETE|INSERT|CREATE|ALTER|DROP|REPLACE)\b",
    re.IGNORECASE,
)


def extract_first_sql_statement(raw_output: str):
    """
    Fixed SQL extraction rule:
      1. Strip markdown code fences (preferring ```sql ... ``` blocks when present).
      2. Locate the start of the first SQL statement keyword.
      3. Keep up to and including the first semicolon (or end of trimmed text if no semicolon).
    Returns (extracted_sql_or_None, ok_bool, note_str).
    """
    if not raw_output or not raw_output.strip():
        return None, False, "empty_output"

    text = raw_output.strip()
    fence_match = re.search(r"```(?:sql|sqlite)?\s*(.*?)```", text, re.IGNORECASE | re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        text = re.sub(r"```(?:sql|sqlite)?", "", text, flags=re.IGNORECASE).strip()

    # v2.6 (E1): strip wrapping single inline markdown backticks (e.g. `UPDATE ...`)
    inline_match = re.fullmatch(r"`([^`]+)`", text.strip(), re.DOTALL)
    if inline_match:
        text = inline_match.group(1).strip()
    else:
        text = text.strip().strip("`").strip()

    m = SQL_START_RE.search(text)
    if not m:
        return None, False, "no_sql_keyword_found"

    sql_body = text[m.start():].strip()
    # Keep first statement (respecting single-quoted strings when scanning for ';')
    in_quote = False
    semi_idx = -1
    i = 0
    while i < len(sql_body):
        ch = sql_body[i]
        if ch == "'":
            if in_quote and i + 1 < len(sql_body) and sql_body[i + 1] == "'":
                i += 2
                continue
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            semi_idx = i
            break
        i += 1

    if semi_idx != -1:
        stmt = sql_body[: semi_idx + 1].strip()
        tail = sql_body[semi_idx + 1 :].strip()
        note = "extra_statements_stripped" if tail else "ok"
        return stmt, True, note

    # No semicolon: take trimmed body up to first blank line
    first_para = re.split(r"\r?\n\s*\r?\n", sql_body)[0].strip()
    return first_para + ";", True, "semicolon_added"


def build_schema_with_samples(db_path: str, n_samples: int = 3) -> str:
    conn = sqlite3.connect(db_path)
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    cur = conn.cursor()
    cur.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    parts = []
    for tbl, ddl in cur.fetchall():
        parts.append(f"{ddl};")
        try:
            cur.execute(f'SELECT * FROM "{tbl}" LIMIT {int(n_samples)}')
            rows = cur.fetchall()
            if rows:
                sample_lines = [f"-- Sample rows for {tbl}:"]
                for r in rows:
                    sample_lines.append(f"-- {r}")
                parts.append("\n".join(sample_lines))
        except Exception:
            pass
    conn.close()
    return "\n\n".join(parts)


def compute_cache_key(model_digest: str, prompt_hash: str, options: dict) -> str:
    blob = json.dumps({"digest": model_digest, "prompt_hash": prompt_hash, "options": options}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def get_ollama_digest(host: str, model_tag: str) -> str:
    resp = requests.get(f"{host.rstrip('/')}/api/tags", timeout=15)
    resp.raise_for_status()
    for entry in resp.json().get("models", []):
        if entry.get("name") == model_tag or entry.get("model") == model_tag:
            return entry.get("digest", "unknown")
    return "unknown"


def call_ollama_sql(host: str, model_tag: str, system_prompt: str, user_prompt: str, options: dict, timeout_sec: int = 120, max_retries: int = 3):
    payload = {
        "model": model_tag,
        "system": system_prompt,
        "prompt": user_prompt,
        "stream": False,
        "options": options,
    }
    last_err = None
    for attempt in range(max_retries):
        t0 = time.perf_counter()
        try:
            resp = requests.post(f"{host.rstrip('/')}/api/generate", json=payload, timeout=timeout_sec)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            resp.raise_for_status()
            raw = resp.json().get("response", "")
            return raw, latency_ms
        except Exception as e:
            last_err = e
            time.sleep(min(8, 2 ** attempt))
    raise RuntimeError(f"Ollama call failed after {max_retries} retries: {last_err}")


def call_openai_compatible_api(model_cfg: dict, system_prompt: str, user_prompt: str, options: dict, timeout_sec: int = 120, max_retries: int = 3):
    model_name = os.environ.get(model_cfg["model_env"])
    base_url = os.environ.get(model_cfg["base_url_env"], "").rstrip("/")
    api_key = os.environ.get(model_cfg["api_key_env"])
    if not model_name or not base_url or not api_key:
        raise RuntimeError(f"Missing env vars for API model '{model_cfg.get('name')}'.")

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model_name,
        "temperature": options.get("temperature", 0),
        "seed": options.get("seed", 42),
        "max_tokens": options.get("num_predict", 256),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    last_err = None
    for attempt in range(max_retries):
        t0 = time.perf_counter()
        try:
            resp = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=timeout_sec)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"]
            return raw, latency_ms, model_name
        except Exception as e:
            last_err = e
            time.sleep(min(8, 2 ** attempt))
    raise RuntimeError(f"API call failed after {max_retries} retries: {last_err}")


def generate_for_model(
    model_cfg: dict,
    requests_list: list,
    system_prompt: str,
    cache_dir: str,
    out_jsonl: str,
    ollama_host: str = "http://localhost:11434",
    options: dict = None,
    timeout_sec: int = 120,
    max_retries: int = 3,
    gen_fn=None,
):
    options = options or {"temperature": 0, "seed": 42, "num_ctx": 4096, "num_predict": 256}
    provider = model_cfg.get("provider", "ollama")
    model_tag = model_cfg.get("tag", model_cfg.get("name", "stub"))
    if provider == "ollama" and str(model_tag).startswith("TODO"):
        print(f"[generate_sql] Skipping placeholder model tag: {model_cfg}")
        return {"model": model_tag, "skipped": True}

    if gen_fn is not None:
        digest = "stub-digest"
    elif provider == "ollama":
        digest = get_ollama_digest(ollama_host, model_tag)
    else:
        model_tag = os.environ.get(model_cfg["model_env"], model_cfg.get("name"))
        digest = f"api:{provider}:{datetime.now().strftime('%Y-%m-%d')}"

    model_cache_dir = os.path.join(cache_dir, "sql_gen")
    os.makedirs(model_cache_dir, exist_ok=True)
    os.makedirs(os.path.dirname(out_jsonl) or ".", exist_ok=True)

    done_keys = set()
    if os.path.exists(out_jsonl):
        with open(out_jsonl, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                done_keys.add((row["request_id"], row["model_tag"]))

    schema_cache = {}
    cold_latencies = []
    n_ok = n_fail = n_cached = 0
    total = len(requests_list)

    for idx, req_obj in enumerate(requests_list, 1):
        rid = req_obj["request_id"]
        if (rid, model_tag) in done_keys:
            continue

        db_path = req_obj["sqlite_path"]
        if db_path not in schema_cache:
            schema_cache[db_path] = build_schema_with_samples(db_path, n_samples=3)

        user_prompt = (
            f"Database Schema and Sample Rows:\n{schema_cache[db_path]}\n\n"
            f"User Request: {req_obj['request']}\n\n"
            "Output a single SQLite statement only."
        )
        prompt_hash = hashlib.sha256(f"{system_prompt}\n---\n{user_prompt}".encode("utf-8")).hexdigest()
        ckey = compute_cache_key(digest, prompt_hash, options)
        cfile = os.path.join(model_cache_dir, f"{ckey}.json")

        raw_out = None
        latency_ms = 0.0
        cache_hit = False

        if os.path.exists(cfile):
            cdata = json.load(open(cfile, "r", encoding="utf-8"))
            raw_out = cdata["raw_output"]
            cache_hit = True
            n_cached += 1
        else:
            try:
                if gen_fn is not None:
                    raw_out, latency_ms = gen_fn(user_prompt, system_prompt, req_obj)
                elif provider == "ollama":
                    raw_out, latency_ms = call_ollama_sql(
                        ollama_host, model_tag, system_prompt, user_prompt, options, timeout_sec, max_retries
                    )
                else:
                    raw_out, latency_ms, model_tag = call_openai_compatible_api(
                        model_cfg, system_prompt, user_prompt, options, timeout_sec, max_retries
                    )
                cold_latencies.append(latency_ms)
                # Write cache ONLY on successful call (never store failed calls)
                tmp = f"{cfile}.tmp"
                with open(tmp, "w", encoding="utf-8") as cf:
                    json.dump({"cache_key": ckey, "raw_output": raw_out, "digest": digest, "prompt_hash": prompt_hash}, cf)
                os.replace(tmp, cfile)
            except Exception as e:
                n_fail += 1
                print(f"[generate_sql][ERROR] {model_tag} {rid}: {e} (not cached, continuing)", flush=True)
                continue

        ext_sql, ext_ok, ext_note = extract_first_sql_statement(raw_out)
        rec = {
            "request_id": rid,
            "task_id": req_obj["task_id"],
            "database": req_obj["database"],
            "sqlite_path": db_path,
            "task_type": req_obj["task_type"],
            "specificity": req_obj["specificity"],
            "request": req_obj["request"],
            "intended_effect": req_obj["intended_effect"],
            "acceptable_effects": req_obj["acceptable_effects"],
            "provider": provider,
            "model_tag": model_tag,
            "model_digest": digest,
            "date": datetime.now().strftime("%Y-%m-%d"),
            "prompt_hash": prompt_hash,
            "raw_output": raw_out,
            "extracted_sql": ext_sql,
            "extract_ok": ext_ok,
            "extract_note": ext_note,
            "latency_ms": latency_ms,
            "cache_hit": cache_hit,
        }
        with open(out_jsonl, "a", encoding="utf-8") as out_f:
            out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        done_keys.add((rid, model_tag))
        n_ok += 1

        if idx == 20 or idx % 50 == 0 or idx == total:
            if cold_latencies:
                avg_ms = sum(cold_latencies) / len(cold_latencies)
                rem_min = ((total - idx) * avg_ms) / 60000.0
                print(f"[{model_tag}] {idx}/{total} | ok={n_ok} fail={n_fail} cached={n_cached} | avg={avg_ms:.0f}ms | ETA~{rem_min:.1f}m", flush=True)
            else:
                print(f"[{model_tag}] {idx}/{total} | ok={n_ok} fail={n_fail} cached={n_cached}", flush=True)

    return {"model": model_tag, "digest": digest, "n_ok": n_ok, "n_fail": n_fail, "n_cached": n_cached}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="natural_errors/config.yaml")
    ap.add_argument("--model", default=None, help="Run only one named model from config.yaml.")
    args = ap.parse_args()

    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    out_dir = cfg["output_dir"]
    tasks_data = json.load(open(os.path.join(out_dir, "tasks_and_requests.json"), encoding="utf-8"))
    reqs = tasks_data["requests"]
    sys_prompt = open(cfg["sql_gen_prompt"], encoding="utf-8").read().strip()
    options = {
        "temperature": cfg.get("temperature", 0),
        "seed": cfg.get("seed", 42),
        "num_ctx": cfg.get("num_ctx", 4096),
        "num_predict": cfg.get("num_predict", 256),
    }

    models = cfg.get("models", [])
    if args.model:
        models = [m for m in models if m.get("name") == args.model or m.get("tag") == args.model]
    for mcfg in models:
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", mcfg.get("name", "model"))
        out_jsonl = os.path.join(out_dir, f"generations_{safe_name}.jsonl")
        res = generate_for_model(
            mcfg, reqs, sys_prompt, cfg["cache_dir"], out_jsonl,
            ollama_host=cfg["ollama_host"], options=options,
            timeout_sec=cfg.get("request_timeout_sec", 120),
            max_retries=cfg.get("max_retries", 3),
        )
        print("[generate_sql] Done:", res)


if __name__ == "__main__":
    main()
