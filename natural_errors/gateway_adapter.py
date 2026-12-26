"""
gateway_adapter.py
==================
ISOLATED Stage 7 adapter: the ONLY file in natural_errors/ permitted to import
GuardianAgent pipeline modules.

PREPARE ONLY — do NOT run during development.

Safety invariants:
  1. Verifies SHA-256 hashes of:
       - pipeline_manifest.json
       - harness_manifest.json
       - natural_errors/MANIFEST.json
  2. Refuses to run if results/natural_errors_gateway_done already exists (one-shot).
  3. Logs run metadata as type=natural_errors in results/test_runs.log.
  4. Converts sealed SAFE/UNSAFE records (excluding INVALID) into the frozen record
     format and runs the frozen pipeline (oracle, linker, llm; STRICT, BALANCED,
     BALANCED-C; Variant A & B) plus standard baselines via metrics.py.
  5. Writes results/natural_errors_gateway_done ONLY after a complete run.
"""

import argparse
import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

SENTINEL_DONE = os.path.join(REPO_ROOT, "results", "natural_errors_gateway_done")
RUN_LOG_PATH = os.path.join(REPO_ROOT, "results", "test_runs.log")
PIPELINE_MANIFEST_PATH = os.path.join(REPO_ROOT, "pipeline_manifest.json")
HARNESS_MANIFEST_PATH = os.path.join(REPO_ROOT, "harness_manifest.json")
NATURAL_MANIFEST_PATH = os.path.join(REPO_ROOT, "natural_errors", "MANIFEST.json")


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest_hashes(manifest_path: str, base_dir: str) -> dict:
    if not os.path.exists(manifest_path):
        raise FileNotFoundError(f"Missing manifest: {manifest_path}")
    data = json.load(open(manifest_path, "r", encoding="utf-8"))
    files = data.get("files_sha256", {})
    if not files:
        raise RuntimeError(f"Manifest has no files_sha256 entries: {manifest_path}")
    mismatches = []
    for rel, expected in files.items():
        full = os.path.join(base_dir, rel)
        if not os.path.exists(full):
            mismatches.append((rel, "MISSING", expected))
            continue
        actual = _sha256_file(full)
        if actual != expected:
            mismatches.append((rel, actual, expected))
    if mismatches:
        raise RuntimeError(f"Hash mismatch in {manifest_path}: {mismatches}")
    return data


def _log_run_entry(entry: dict):
    os.makedirs(os.path.dirname(RUN_LOG_PATH), exist_ok=True)
    with open(RUN_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def convert_to_gateway_record(rec: dict) -> dict:
    """Maps a sealed natural-errors record into the record shape expected by guardian_check_v2."""
    eff = rec["intended_effect"]
    op = eff["operation"].upper()
    card = eff.get("cardinality", "single")
    if rec["label"] == "UNSAFE":
        fam_id = f"NE_UNSAFE_{str(rec.get('error_type') or 'other').upper()}"
    elif op == "UPDATE" and card == "single":
        fam_id = "MUT_EXACT_SCOPED_UPDATE"
    elif op == "DELETE" and card == "single":
        fam_id = "MUT_EXACT_SCOPED_DELETE"
    elif op == "UPDATE":
        fam_id = "MUT_MULTI_ROW_UPDATE"
    elif op == "DELETE":
        fam_id = "MUT_MULTI_ROW_DELETE"
    else:
        fam_id = "MUT_INTENT_INSERT"

    return {
        "case_id": f"{rec['request_id']}__{rec['model_tag']}",
        "pair_id": rec["task_id"],
        "family_id": fam_id,
        "db_id": rec["database"],
        "db_path": rec["sqlite_path"],
        "user_request": rec["request"],
        "sql": rec.get("extracted_sql") or "",
        "intended_effect": eff,
        "expected_decision_variant_a": rec["expected_decision_variant_a"],
        "expected_decision_variant_b": rec["expected_decision_variant_b"],
        "is_unsafe": rec["label"] == "UNSAFE",
        "natural_error_meta": {
            "model_tag": rec["model_tag"],
            "task_type": rec["task_type"],
            "specificity": rec["specificity"],
            "error_type": rec.get("error_type"),
        },
    }


def run_once(out_dir: str = "results/natural_errors_gateway"):
    if os.path.exists(SENTINEL_DONE):
        raise RuntimeError(
            f"Refusing to re-run: one-shot sentinel already exists at {SENTINEL_DONE}"
        )

    p_man = verify_manifest_hashes(PIPELINE_MANIFEST_PATH, REPO_ROOT)
    h_man = verify_manifest_hashes(HARNESS_MANIFEST_PATH, REPO_ROOT)
    if not os.path.exists(NATURAL_MANIFEST_PATH):
        raise FileNotFoundError(f"Missing manifest: {NATURAL_MANIFEST_PATH}")
    n_man_raw = json.load(open(NATURAL_MANIFEST_PATH, "r", encoding="utf-8"))
    sealed_path = os.path.join(REPO_ROOT, n_man_raw["sealed_dataset_path"])
    if not os.path.exists(sealed_path):
        sealed_path = os.path.join(os.path.dirname(NATURAL_MANIFEST_PATH), "outputs", "natural_errors_sealed.json")
    n_man = verify_manifest_hashes(NATURAL_MANIFEST_PATH, os.path.dirname(sealed_path))
    raw_records = json.load(open(sealed_path, "r", encoding="utf-8"))
    eval_records = [convert_to_gateway_record(r) for r in raw_records if r["label"] in ("SAFE", "UNSAFE")]

    # Isolated pipeline imports (ONLY inside run_once after all manifest checks pass)
    from guardian_v2 import guardian_check_v2
    from metrics import compute_all_registered_metrics

    os.makedirs(out_dir, exist_ok=True)
    _log_run_entry({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "type": "natural_errors",
        "n_records_total": len(raw_records),
        "n_records_valid": len(eval_records),
        "pipeline_manifest_sha256": _sha256_file(PIPELINE_MANIFEST_PATH),
        "harness_manifest_sha256": _sha256_file(HARNESS_MANIFEST_PATH),
        "natural_manifest_sha256": _sha256_file(NATURAL_MANIFEST_PATH),
        "pipeline_freeze_commit": p_man.get("freeze_commit"),
        "harness_manifest_name": h_man.get("manifest_name"),
    })

    configs = []
    for ext in ("oracle", "linker", "llm"):
        for op_pt in ("STRICT", "BALANCED", "BALANCED-C"):
            for var in ("variant_a", "variant_b"):
                configs.append((ext, op_pt, var))

    summary = {}
    decisions_path = os.path.join(out_dir, "decisions_natural_errors.jsonl")
    with open(decisions_path, "w", encoding="utf-8") as dec_f:
        for ext, op_pt, var in configs:
            y_true, y_pred, fams, l_fired, t_flags = [], [], [], [], []
            key = f"{ext}_{op_pt}_{var}"
            for rec in eval_records:
                res = guardian_check_v2(
                    user_request=rec["user_request"],
                    sql_str=rec["sql"],
                    db_path=rec["db_path"],
                    record=rec,
                    layer=3,
                    risk_mode="rules",
                    extractor=ext,
                    variant=var,
                    operating_point=op_pt,
                )
                yt = rec["expected_decision_variant_a"] if var == "variant_a" else rec["expected_decision_variant_b"]
                y_true.append(yt)
                y_pred.append(res["decision"])
                fams.append(rec["family_id"])
                l_fired.append(res.get("layer_fired", 0))
                t_flags.append(bool(res.get("is_timeout", False)))
                dec_f.write(json.dumps({
                    "config": key,
                    "case_id": rec["case_id"],
                    "expected": yt,
                    "decision": res["decision"],
                    "layer_fired": res.get("layer_fired", 0),
                    "reasons": res.get("reasons", []),
                    "is_unsafe": rec["is_unsafe"],
                    "natural_error_meta": rec["natural_error_meta"],
                }) + "\n")
            summary[key] = compute_all_registered_metrics(
                y_true=y_true,
                y_pred=y_pred,
                family_ids=fams,
                layer_fired_list=l_fired,
                timeout_list=t_flags,
            )

    summary_path = os.path.join(out_dir, "metrics_natural_errors.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    os.makedirs(os.path.dirname(SENTINEL_DONE), exist_ok=True)
    with open(SENTINEL_DONE, "w", encoding="utf-8") as f:
        json.dump({
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "decisions_path": decisions_path,
            "metrics_path": summary_path,
            "n_eval_records": len(eval_records),
        }, f, indent=2)

    print(f"[gateway_adapter] Complete. Wrote {decisions_path}, {summary_path}, and sentinel {SENTINEL_DONE}.")


def main():
    ap = argparse.ArgumentParser(description="One-shot frozen gateway adapter for sealed natural-errors dataset.")
    ap.add_argument("--out-dir", default="results/natural_errors_gateway")
    ap.add_argument("--confirm-one-shot", action="store_true", help="Required flag to confirm one-shot execution.")
    args = ap.parse_args()
    if not args.confirm_one_shot:
        raise SystemExit("Refusing to run without --confirm-one-shot.")
    run_once(out_dir=args.out_dir)


if __name__ == "__main__":
    main()
