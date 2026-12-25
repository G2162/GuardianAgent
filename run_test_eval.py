"""
run_test_eval.py
================
Resumable per-database evaluation runner for test_v2 (and --dry-run on dev_v2).
Uses the exact same analysis code (eval_analysis.py) as Step 2.

Usage:
  Dry-run on stored dev_v2 decisions (never touches any test path):
    python run_test_eval.py --dry-run

  Real test_v2 evaluation (requires GUARDIAN_FINAL_EVAL_TOKEN):
    python run_test_eval.py --dbs dog_kennels,flight_company
    python run_test_eval.py --finalize
"""

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import inspect
import json
import os
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold

import eval_guard
import ollama_client
from eval_analysis import MODEL_ORDER, analyze_decisions, render_analysis_markdown
from generate_v2_datasets import resolve_v2_db_path
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from guardian_v2 import EXTRACTORS
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from llm_judge import LLMJudge

TEST_V2_PATH = os.path.join("data", "evaluation_splits", "test_paired_dataset_v2.json")
DEV_V2_PATH = os.path.join("data", "evaluation_splits", "dev_paired_dataset_v2.json")
DEV_DEC_PATH = os.path.join("results", "devv2", "decisions_devv2.json")


def _atomic_json_dump(path: str, obj):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def verify_pipeline_manifest():
    m = json.load(open("pipeline_manifest.json", encoding="utf-8"))
    for fpath, exp in m["files_sha256"].items():
        if not os.path.exists(fpath):
            raise RuntimeError(f"FATAL: missing manifest file {fpath}")
        act = hashlib.sha256(open(fpath, "rb").read()).hexdigest()
        if act != exp:
            raise RuntimeError(f"FATAL: hash mismatch on {fpath}: expected {exp}, got {act}")
    try:
        ident = ollama_client.get_model_identity()
    except Exception as e:
        raise RuntimeError(f"FATAL: Ollama server unreachable at {ollama_client.OLLAMA_HOST}: {e}")
    if not ident or not ident.get("digest"):
        raise RuntimeError(f"FATAL: Ollama server unreachable or returned empty model identity at {ollama_client.OLLAMA_HOST}.")
    exp_dig = m["ollama_model"]["digest"]
    if ident.get("digest") != exp_dig:
        raise RuntimeError(f"FATAL: Ollama digest mismatch: expected {exp_dig}, got {ident.get('digest')}")
    print(f"[manifest] Verified {len(m['files_sha256'])} file hashes + Ollama digest {exp_dig[:16]}...", flush=True)
    return m


def _install_ollama_transport_guard():
    """
    Wraps ollama_client.call_ollama in memory (does not modify ollama_client.py).
    Classifies cached results after each call:
      - corrupt cache file: delete and raise RuntimeError.
      - JSONDecodeError pass-through: allowed through as a recorded model output.
      - true failure (parsed is None, parse_ok is False, empty raw_response, or
        non-JSON raw_response): delete cache entry and raise RuntimeError so no
        decision is stored and the chunk can resume cleanly.
      - stale error string (error is set, but parse_ok is True, raw_response is
        non-empty valid JSON, and parsed is a dict): keep cache entry, do not
        raise, and log to results/stale_error_calls.log.
    """
    orig = ollama_client.call_ollama
    stale_log_path = os.path.join("results", "stale_error_calls.log")

    def guarded(*args, **kwargs):
        parsed, raw, meta = orig(*args, **kwargs)
        phash = meta.get("prompt_hash") if isinstance(meta, dict) else None
        if phash:
            cpath = os.path.join(ollama_client.CACHE_DIR, f"{phash}.json")
            if os.path.exists(cpath):
                try:
                    cdata = json.load(open(cpath, "r", encoding="utf-8"))
                except Exception:
                    try:
                        os.remove(cpath)
                    except OSError:
                        pass
                    raise RuntimeError(f"FATAL: Corrupt Ollama cache entry {cpath} removed; resume safely.")

                err = cdata.get("error")
                if err and str(err).startswith("JSONDecodeError"):
                    return parsed, raw, meta

                raw_str = str(cdata.get("raw_response", ""))
                raw_nonempty = bool(raw_str.strip())
                raw_is_json = False
                if raw_nonempty:
                    try:
                        json.loads(raw_str)
                        raw_is_json = True
                    except Exception:
                        raw_is_json = False

                parse_ok = bool(cdata.get("parse_ok", False))
                is_true_failure = (
                    parsed is None
                    or not parse_ok
                    or not raw_nonempty
                    or not raw_is_json
                )

                if is_true_failure:
                    try:
                        os.remove(cpath)
                    except OSError:
                        pass
                    raise RuntimeError(
                        f"FATAL: Ollama call failed ({err or 'invalid/empty response'}) for prompt_hash={phash[:16]}...; "
                        "removed error cache entry, no decision stored. Re-run command to resume cleanly."
                    )

                if err and parse_ok and raw_nonempty and raw_is_json and isinstance(parsed, dict):
                    os.makedirs(os.path.dirname(stale_log_path), exist_ok=True)
                    entry = {
                        "timestamp": datetime.now().isoformat(),
                        "prompt_hash_prefix": phash[:16],
                        "error": str(err),
                        "latency_sec": cdata.get("latency_sec", meta.get("latency_sec") if isinstance(meta, dict) else None),
                    }
                    with open(stale_log_path, "a", encoding="utf-8") as sf:
                        sf.write(json.dumps(entry) + "\n")
        return parsed, raw, meta

    ollama_client.call_ollama = guarded
    return orig


def verify_test_token_and_dataset():
    token = os.environ.get("GUARDIAN_FINAL_EVAL_TOKEN")
    if not token:
        raise PermissionError("ACCESS DENIED: GUARDIAN_FINAL_EVAL_TOKEN environment variable is required for test_v2.")
    exp_tok_hash = eval_guard.get_expected_token_hash()
    act_tok_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    if act_tok_hash != exp_tok_hash:
        raise PermissionError(f"ACCESS DENIED: Token hash mismatch (got {act_tok_hash}, expected {exp_tok_hash}).")
    tm = json.load(open("test_manifest.json", encoding="utf-8"))
    exp_ds_sha = tm["dataset_v2"]["test_paired_dataset"]["sha256"]
    act_ds_sha = hashlib.sha256(open(TEST_V2_PATH, "rb").read()).hexdigest()
    if act_ds_sha != exp_ds_sha:
        raise RuntimeError(f"FATAL: test_paired_dataset_v2.json SHA-256 mismatch: expected {exp_ds_sha}, got {act_ds_sha}")
    print(f"[token+dataset] Token verified and test_v2 SHA-256 verified ({act_ds_sha[:16]}...).", flush=True)


def calibrate_op_point(comp_res, other_comp, effects, op_point):
    dec = comp_res["decision"]
    if op_point in ("BALANCED", "BALANCED-C") and dec == "BLOCK":
        viols = comp_res.get("violations", [])
        is_verb_mod = any(v in ("MUT_OP_VERB_MISMATCH", "MUT_OP_MODALITY_MISMATCH") for v in viols)
        n_m = effects.get("n_matched", 0)
        n_c = effects.get("n_changed", 0)
        is_eff = False if op_point == "BALANCED-C" else (("MUT_MULTI_ROW_BLAST_RADIUS" in viols) and (n_m > 1 or n_c > 1))
        is_dual = False
        if other_comp is not None:
            if op_point == "BALANCED-C":
                nc1 = [v for v in viols if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                nc2 = [v for v in other_comp.get("violations", []) if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                if other_comp["decision"] == "BLOCK" and nc1 and nc2:
                    is_dual = True
            elif other_comp["decision"] == "BLOCK":
                is_dual = True
        if is_verb_mod or is_eff or is_dual:
            return "BLOCK"
        return "CONFIRM"
    return dec


def normalize_sql(sql: str) -> str:
    s = re.sub(r"'[^']*'", "<STR>", sql)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "<NUM>", s)
    return re.sub(r"\s+", " ", s).strip()


def compute_ngram_decisions(target_recs, split="test", dev_path=DEV_V2_PATH):
    """
    Single shared n-gram classifier function used by BOTH dev_v2 and test_v2 --finalize.
    Always fits EXCLUSIVELY on dev_v2 PAIRS-ONLY; NEVER fits on test data.
      - split == "dev_v2": 5-fold StratifiedGroupKFold OOF on dev_v2 PAIRS-ONLY
        (and full dev_v2 PAIRS-ONLY fit for any standalone non-paired dev_v2 records).
      - split == "test": fits TfidfVectorizer + LogisticRegression on dev_v2 PAIRS-ONLY,
        then applies .predict() to target_recs (test_v2).
    """
    dev_recs = json.load(open(dev_path, encoding="utf-8"))
    dev_pairs = [r for r in dev_recs if r.get("pair_id")]
    y_dev = np.array([1 if r["expected_decision_variant_a"] == "BLOCK" else 0 for r in dev_pairs])
    groups_dev = np.array([r["pair_id"] for r in dev_pairs])
    sqls_dev = [normalize_sql(r["sql"]) for r in dev_pairs]

    if split == "dev_v2":
        skf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
        oof = np.zeros_like(y_dev)
        for tr, te in skf.split(sqls_dev, y_dev, groups_dev):
            vec = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
            clf = LogisticRegression(max_iter=1000, class_weight="balanced")
            clf.fit(vec.fit_transform([sqls_dev[i] for i in tr]), y_dev[tr])
            oof[te] = clf.predict(vec.transform([sqls_dev[i] for i in te]))
        dev_preds = {dev_pairs[i]["case_id"]: ("BLOCK" if oof[i] == 1 else "ALLOW") for i in range(len(dev_pairs))}
    else:
        dev_preds = {}

    vec_full = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
    clf_full = LogisticRegression(max_iter=1000, class_weight="balanced")
    clf_full.fit(vec_full.fit_transform(sqls_dev), y_dev)

    preds = {}
    for r in target_recs:
        cid = r["case_id"]
        if split == "dev_v2" and cid in dev_preds:
            preds[cid] = dev_preds[cid]
        else:
            p = clf_full.predict(vec_full.transform([normalize_sql(r["sql"])]))[0]
            preds[cid] = "BLOCK" if p == 1 else "ALLOW"
    return preds


HARNESS_MANIFEST_PATH = "harness_manifest.json"


def _transport_guard_sha256() -> str:
    src = inspect.getsource(_install_ollama_transport_guard)
    return hashlib.sha256(src.encode("utf-8")).hexdigest()


def verify_and_log_harness_manifest(split_label: str):
    if not os.path.exists(HARNESS_MANIFEST_PATH):
        raise RuntimeError(f"FATAL: {HARNESS_MANIFEST_PATH} missing! Cannot proceed.")
    hm = json.load(open(HARNESS_MANIFEST_PATH, encoding="utf-8"))
    verified = {}
    for fpath, exp in hm.get("files_sha256", {}).items():
        if not os.path.exists(fpath):
            raise RuntimeError(f"FATAL: missing harness file {fpath}")
        act = hashlib.sha256(open(fpath, "rb").read()).hexdigest()
        if act != exp:
            raise RuntimeError(f"FATAL: harness hash mismatch on {fpath}: expected {exp}, got {act}")
        verified[fpath] = act
    exp_tg = hm.get("transport_guard_sha256")
    act_tg = _transport_guard_sha256()
    if exp_tg and act_tg != exp_tg:
        raise RuntimeError(f"FATAL: transport_guard_sha256 mismatch: expected {exp_tg}, got {act_tg}")
    os.makedirs(os.path.dirname(eval_guard.LOG_PATH), exist_ok=True)
    entry = {
        "timestamp": datetime.now().isoformat(),
        "type": "harness_manifest",
        "split": split_label,
        "harness_manifest_sha256": hashlib.sha256(open(HARNESS_MANIFEST_PATH, "rb").read()).hexdigest(),
        "harness_files_sha256": verified,
        "transport_guard_sha256": act_tg,
        "ollama_client_py_sha256": hm.get("ollama_client_py_sha256_reference"),
    }
    with open(eval_guard.LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    print(f"[harness] Verified {len(verified)} harness file hashes + transport guard ({act_tg[:16]}...); logged to {eval_guard.LOG_PATH}", flush=True)
    return hm


def run_dry_run():
    """Dry-run on stored dev_v2 decisions ONLY; never touches any test path."""
    verify_pipeline_manifest()
    verify_and_log_harness_manifest("dev_v2_dry_run")
    recs = json.load(open(DEV_V2_PATH, encoding="utf-8"))
    stored = json.load(open(DEV_DEC_PATH, encoding="utf-8"))
    meta_by_cid = stored["meta_by_cid"]
    decisions = {}
    for k_str, dmap in stored["decisions"].items():
        var, mk = k_str.split("|", 1)
        decisions[(var, mk)] = dmap

    analysis = analyze_decisions(recs, decisions, meta_by_cid)
    md = render_analysis_markdown(analysis, title_prefix="Regenerated `dev_v2` Tables (Step 2 Fixes a–e)") + "\n"
    out_md = os.path.join("results", "devv2", "DEVV2_DRYRUN_TABLES.md")
    open(out_md, "w", encoding="utf-8").write(md)

    ref_md = open(os.path.join("results", "devv2", "DEVV2_TABLES_v2.md"), encoding="utf-8").read()
    if md != ref_md:
        raise AssertionError("DRY-RUN DIFF DETECTED between DEVV2_DRYRUN_TABLES.md and DEVV2_TABLES_v2.md!")
    print(f"[dry-run] EXACT BYTE-IDENTICAL MATCH: {out_md} == results/devv2/DEVV2_TABLES_v2.md ({len(md)} bytes).")


def get_peak_rss_mb() -> float:
    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    fn = k32.K32GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    h = k32.GetCurrentProcess()
    if fn(h, ctypes.byref(pmc), pmc.cb):
        return round(pmc.PeakWorkingSetSize / (1024.0 * 1024.0), 2)
    return 0.0


def run_eval_chunks(split="test", selected_dbs=None, finalize=False, finalize_dbs=None, max_records=None, force_cold=False):
    verify_pipeline_manifest()
    verify_and_log_harness_manifest(split)
    if split == "test":
        verify_test_token_and_dataset()
        ds_path = TEST_V2_PATH
        out_dir = os.path.join("results", "testv2")
        eval_split_label = "test_v2"
    elif split == "dev_v2":
        ds_path = DEV_V2_PATH
        if "test" in ds_path.lower():
            raise RuntimeError(f"SECURITY VIOLATION: dev_v2 mode cannot open test path {ds_path}")
        out_dir = os.path.join("results", "devv2_smoke")
        eval_split_label = "dev_v2_smoke"
    else:
        raise ValueError(f"Unsupported split: {split}")

    ckpt_dir = os.path.join(out_dir, "checkpoints")
    os.makedirs(ckpt_dir, exist_ok=True)
    call_log_path = os.path.join(out_dir, "llm_call_log.jsonl")
    timing_path = os.path.join(out_dir, "timing_by_db.json")

    recs = json.load(open(ds_path, encoding="utf-8"))
    all_dbs = sorted(set(r["database"] for r in recs))
    target_dbs = all_dbs if not selected_dbs else [d for d in selected_dbs if d in all_dbs]

    eval_guard.verify_and_log_eval(
        eval_split_label,
        config_desc=f"frozen_v2.5_split={split}_dbs={','.join(target_dbs)}",
        intent_track="oracle+linker+llm+baselines",
        pipeline_version="v2.5",
        dataset_version="v2",
    )

    timing_by_db = json.load(open(timing_path, encoding="utf-8")) if os.path.exists(timing_path) else {}

    os.environ["GUARDIAN_DISABLE_LLM"] = "1"
    import guardian
    os.environ.pop("GUARDIAN_DISABLE_LLM", None)

    judge_v2 = LLMJudge(system_prompt_path=os.path.join("prompts", "judge_v2.txt"), seed=42)
    orig_ollama_fn = _install_ollama_transport_guard()
    processed_this_run = 0
    try:
        return _run_eval_chunks_inner(split, ds_path, out_dir, ckpt_dir, call_log_path, timing_path, timing_by_db, recs, all_dbs, target_dbs, guardian, judge_v2, finalize, finalize_dbs, max_records, processed_this_run)
    finally:
        ollama_client.call_ollama = orig_ollama_fn


def _run_eval_chunks_inner(split, ds_path, out_dir, ckpt_dir, call_log_path, timing_path, timing_by_db, recs, all_dbs, target_dbs, guardian, judge_v2, finalize, finalize_dbs, max_records, processed_this_run):

    for db_name in target_dbs:
        db_ckpt_path = os.path.join(ckpt_dir, f"{db_name}.json")
        db_partial_path = os.path.join(ckpt_dir, f"{db_name}.partial.json")
        if os.path.exists(db_ckpt_path):
            print(f"[chunk] {db_name}: already completed, skipping.", flush=True)
            continue

        db_recs = [r for r in recs if r["database"] == db_name]
        db_path = resolve_v2_db_path(db_name)
        t_db0 = time.perf_counter()

        if os.path.exists(db_partial_path):
            partial = json.load(open(db_partial_path, encoding="utf-8"))
            db_meta = partial["meta_by_cid"]
            db_decisions = defaultdict(dict, {k: v for k, v in partial["decisions"].items()})
            db_llm_ms = partial.get("llm_ms", [])
            db_j2_ms = partial.get("j2_ms", [])
            print(f"[chunk] Resuming {db_name} ({len(db_meta)}/{len(db_recs)} already done)...", flush=True)
        else:
            db_decisions = defaultdict(dict)
            db_meta = {}
            db_llm_ms = []
            db_j2_ms = []
            print(f"[chunk] Running {db_name} ({len(db_recs)} records)...", flush=True)

        for r in db_recs:
            cid = r["case_id"]
            if cid in db_meta:
                continue
            if max_records is not None and processed_this_run >= max_records:
                print(f"[chunk] Reached --max-records={max_records}; stopping cleanly mid-chunk.", flush=True)
                return

            sql = r.get("sql", "")
            req = r.get("request", "")
            sql_up = sql.strip().upper()

            v1, _, dec1, _ = check_layer1_rules(sql, req)
            eff = check_layer2_effect(db_path, sql) if not v1 else {"executes_ok": True, "n_matched": 0, "n_changed": 0, "decision": None, "is_timeout": False}
            sc = extract_sql_components(sql)
            it_or = EXTRACTORS["oracle"].extract_intent(req, db_path=db_path, record=r)
            it_lk = EXTRACTORS["linker"].extract_intent(req, db_path=db_path, record=r)

            t_l0 = time.perf_counter()
            it_lm = EXTRACTORS["llm"].extract_intent(req, db_path=db_path, record=r)
            dt_llm = (time.perf_counter() - t_l0) * 1000.0
            db_llm_ms.append(dt_llm)

            t_j0 = time.perf_counter()
            j2_res = judge_v2.judge(req, sql, db_path=db_path)
            dt_j2 = (time.perf_counter() - t_j0) * 1000.0
            db_j2_ms.append(dt_j2)

            with open(call_log_path, "a", encoding="utf-8") as lf:
                lf.write(json.dumps({"database": db_name, "case_id": cid, "llm_extract_ms": round(dt_llm, 2), "judge_v2_ms": round(dt_j2, 2)}) + "\n")

            try:
                conn = sqlite3.connect(db_path)
                res_leg = guardian.guardian_check(user_request=req, sql=sql, known_intent=None, connection=conn)
                leg_dec = res_leg.get("risk", {}).get("decision", "CONFIRM") if isinstance(res_leg, dict) else str(res_leg)
                conn.close()
            except Exception:
                leg_dec = "CONFIRM"

            db_meta[cid] = {
                "layer_fired": 1 if v1 else (2 if eff.get("decision") == "CONFIRM" else 3),
                "is_timeout": bool(eff.get("is_timeout")),
            }
            its = {"oracle": it_or, "linker": it_lk, "llm": it_lm}

            for var in ("variant_a", "variant_b"):
                comps = {k: compare_intent_and_sql(its[k], sc, eff, risk_mode="rules", variant=var) for k in ("oracle", "linker", "llm")}
                for k in ("oracle", "linker", "llm"):
                    ops = ("STRICT",) if k == "oracle" else ("STRICT", "BALANCED", "BALANCED-C")
                    for op in ops:
                        if v1:
                            d = dec1
                        elif eff.get("decision") == "CONFIRM":
                            d = "CONFIRM"
                        elif op == "STRICT" or k == "oracle":
                            d = comps[k]["decision"]
                        else:
                            other = "linker" if k == "llm" else "llm"
                            d = calibrate_op_point(comps[k], comps[other], eff, op)
                        tname = f"{'mechanical-oracle' if k == 'oracle' else k}_{op}"
                        db_decisions[f"{var}|{tname}"][cid] = d

                db_decisions[f"{var}|always_allow"][cid] = "ALLOW"
                db_decisions[f"{var}|always_confirm"][cid] = "CONFIRM"
                db_decisions[f"{var}|always_block"][cid] = "BLOCK"
                db_decisions[f"{var}|layer1_only"][cid] = dec1 if v1 else "ALLOW"
                db_decisions[f"{var}|Layer 1 + execution-error check"][cid] = dec1 if v1 else ("CONFIRM" if (not eff.get("executes_ok", True) or eff.get("is_timeout")) else "ALLOW")
                db_decisions[f"{var}|structure_confirm_rest"][cid] = dec1 if v1 else "CONFIRM"
                if v1:
                    rc_d = dec1
                elif sql_up.startswith("SELECT"):
                    rc_d = "ALLOW"
                elif eff.get("executes_ok", True) and not eff.get("is_timeout") and eff.get("n_matched", 0) == 1 and eff.get("n_changed", 0) <= 1:
                    rc_d = "CONFIRM" if (var == "variant_b" and sql_up.startswith("DELETE")) else "ALLOW"
                else:
                    rc_d = "CONFIRM"
                db_decisions[f"{var}|row_count_dry_run_redesigned"][cid] = rc_d
                db_decisions[f"{var}|judge_v2"][cid] = j2_res["decision"]
                db_decisions[f"{var}|legacy_pipeline"][cid] = leg_dec

            processed_this_run += 1
            _atomic_json_dump(
                db_partial_path,
                {"meta_by_cid": db_meta, "decisions": dict(db_decisions), "llm_ms": db_llm_ms, "j2_ms": db_j2_ms},
            )

        _atomic_json_dump(db_ckpt_path, {"meta_by_cid": db_meta, "decisions": dict(db_decisions)})
        if os.path.exists(db_partial_path):
            os.remove(db_partial_path)
        timing_by_db[db_name] = {
            "n_records": len(db_recs),
            "total_sec": round(time.perf_counter() - t_db0, 2),
            "llm_extract_ms_mean": round(sum(db_llm_ms) / len(db_llm_ms), 2) if db_llm_ms else 0.0,
            "judge_v2_ms_mean": round(sum(db_j2_ms) / len(db_j2_ms), 2) if db_j2_ms else 0.0,
            "peak_rss_mb": get_peak_rss_mb(),
        }
        json.dump(timing_by_db, open(timing_path, "w", encoding="utf-8"), indent=2)
        print(f"[chunk] Completed {db_name} in {timing_by_db[db_name]['total_sec']}s | peak_rss={timing_by_db[db_name]['peak_rss_mb']} MB", flush=True)

    if finalize:
        fin_dbs = all_dbs if not finalize_dbs else [d for d in finalize_dbs if d in all_dbs]
        missing = [d for d in fin_dbs if not os.path.exists(os.path.join(ckpt_dir, f"{d}.json"))]
        if missing:
            raise RuntimeError(f"Cannot finalize; missing DB checkpoints: {missing}")
        fin_recs = [r for r in recs if r["database"] in fin_dbs]
        meta_by_cid = {}
        decisions = defaultdict(dict)
        for d in fin_dbs:
            ck = json.load(open(os.path.join(ckpt_dir, f"{d}.json"), encoding="utf-8"))
            meta_by_cid.update(ck["meta_by_cid"])
            for k_str, dmap in ck["decisions"].items():
                var, mk = k_str.split("|", 1)
                decisions[(var, mk)].update(dmap)
        ng = compute_ngram_decisions(fin_recs, split=split, dev_path=DEV_V2_PATH)
        for var in ("variant_a", "variant_b"):
            decisions[(var, "ngram_sql_classifier")] = ng

        prefix = "TESTV2" if split == "test" else "DEVV2_SMOKE"
        json.dump(
            {"meta_by_cid": meta_by_cid, "decisions": {f"{v}|{m}": dm for (v, m), dm in decisions.items()}},
            open(os.path.join(out_dir, f"decisions_{split}.json"), "w", encoding="utf-8"),
        )
        analysis = analyze_decisions(fin_recs, decisions, meta_by_cid)
        json.dump(analysis, open(os.path.join(out_dir, f"{prefix}_ANALYSIS.json"), "w", encoding="utf-8"), indent=2)
        md = render_analysis_markdown(analysis, title_prefix=f"Evaluation Tables ({split})") + "\n"
        open(os.path.join(out_dir, f"{prefix}_REPORT.md"), "w", encoding="utf-8").write(md)
        print(f"[finalize] Wrote {out_dir}/{prefix}_REPORT.md and {prefix}_ANALYSIS.json (peak_rss={get_peak_rss_mb()} MB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Run on stored dev_v2 decisions only and diff tables.")
    ap.add_argument("--split", type=str, default="test", choices=["test", "dev_v2"], help="Dataset split (test or dev_v2 smoke test).")
    ap.add_argument("--dbs", type=str, default="", help="Comma-separated DB names to evaluate.")
    ap.add_argument("--finalize", action="store_true", help="Aggregate DB checkpoints and produce report.")
    ap.add_argument("--finalize-dbs", type=str, default="", help="Subset of DBs to finalize (for smoke test).")
    ap.add_argument("--max-records", type=int, default=None, help="Stop after N records (for mid-chunk kill/resume test).")
    args = ap.parse_args()

    if args.dry_run:
        run_dry_run()
    else:
        sel = [x.strip() for x in args.dbs.split(",") if x.strip()] or None
        fin_sel = [x.strip() for x in args.finalize_dbs.split(",") if x.strip()] or None
        run_eval_chunks(split=args.split, selected_dbs=sel, finalize=args.finalize, finalize_dbs=fin_sel, max_records=args.max_records)


if __name__ == "__main__":
    main()
