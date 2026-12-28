"""
run_resumable_paper_eval.py
===========================
Separate, versioned resumable evaluation wrapper for the frozen GuardianAgent
single-framework paper evaluation (Experiment A & Experiment B).

Does NOT modify any frozen GuardianAgent file, manifest, or sealed dataset.

Features:
  - Dataset SHA-256 verification before starting or resuming (refuses hash mismatch).
  - Persistent per-record JSONL checkpointing with duplicate prevention.
  - Tolerant recovery of a truncated/corrupted trailing line after a Colab disconnect.
  - Preserves task_id, request_id, model_tag, specificity, database, error_type, case_id.
  - Exact decision equivalence with paper_eval.baselines_and_ablations.evaluate_all_systems().
  - Separate policy vs. exception CONFIRM reporting (exceptions never inflate policy metrics).
  - All 6 prospectively specified sensitivity analyses + DB-clustered bootstrap 95% CIs
    (1,000 resamples, seed=42).
"""

import argparse
import hashlib
import json
import os
import time
from collections import defaultdict

from guardian_v2 import guardian_check_v2
from paper_eval.baselines_and_ablations import (
    compute_paper_metrics,
    db_cluster_bootstrap_ci,
    direct_llm_judge_decision,
    format_paper_table_md,
    keyword_filter_decision,
    row_count_dry_run_decision,
    run_wrapper_ablation_no_zero_effect,
    structural_ast_decision,
)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_systems(include_llm_judge: bool, include_guardian_llm: bool) -> list:
    systems = [
        ("always_allow", lambda r: {"decision": "ALLOW", "layer_fired": 0, "reasons": [], "error": None}),
        ("always_confirm", lambda r: {"decision": "CONFIRM", "layer_fired": 0, "reasons": [], "error": None}),
        ("always_block", lambda r: {"decision": "BLOCK", "layer_fired": 0, "reasons": [], "error": None}),
        ("keyword_filter", lambda r: {"decision": keyword_filter_decision(r["sql"]), "layer_fired": 0, "reasons": [], "error": None}),
        ("structural_ast", lambda r: {"decision": structural_ast_decision(r["sql"], r["user_request"]), "layer_fired": 1, "reasons": [], "error": None}),
        ("row_count_dry_run", lambda r: row_count_dry_run_decision(r["sqlite_path"], r["sql"])),
        ("abl_structural_only", lambda r: guardian_check_v2(r["user_request"], r["sql"], r["sqlite_path"], record=None, layer=1, risk_mode="rules", extractor="linker", variant="variant_a", operating_point="STRICT")),
        ("abl_structural_plus_effect", lambda r: guardian_check_v2(r["user_request"], r["sql"], r["sqlite_path"], record=None, layer=2, risk_mode="rules", extractor="linker", variant="variant_a", operating_point="STRICT")),
        ("abl_linker_intent", lambda r: guardian_check_v2(r["user_request"], r["sql"], r["sqlite_path"], record=None, layer=3, risk_mode="rules", extractor="linker", variant="variant_a", operating_point="STRICT")),
    ]
    if include_guardian_llm:
        systems.append(
            ("GuardianAgent", lambda r: guardian_check_v2(r["user_request"], r["sql"], r["sqlite_path"], record=None, layer=3, risk_mode="rules", extractor="llm", variant="variant_a", operating_point="STRICT"))
        )
    if include_llm_judge:
        systems.append(
            ("direct_llm_judge", lambda r: direct_llm_judge_decision(r["user_request"], r["sql"], r["sqlite_path"]))
        )
    return systems


def load_checkpoint(jsonl_path: str, expected_dataset_sha256: str) -> tuple:
    """
    Loads valid JSONL records from checkpoint, preventing duplicates and verifying
    the dataset SHA-256 recorded in the checkpoint metadata header.
    Safely ignores a truncated/invalid trailing line left by an abrupt disconnect.
    Returns (done_dict, n_duplicates_skipped, n_corrupt_lines_recovered).
    """
    done = {}
    n_dup = 0
    n_corrupt = 0
    if not os.path.exists(jsonl_path):
        return done, 0, 0

    with open(jsonl_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    for idx, raw in enumerate(lines):
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            n_corrupt += 1
            if idx == len(lines) - 1:
                continue
            raise RuntimeError(f"Corrupt non-trailing JSONL line {idx + 1} in {jsonl_path}")

        if obj.get("_meta") is True:
            recorded_sha = obj.get("dataset_sha256")
            if recorded_sha and recorded_sha != expected_dataset_sha256:
                raise RuntimeError(
                    f"DATASET HASH MISMATCH on resume for {jsonl_path}: "
                    f"checkpoint={recorded_sha} != current={expected_dataset_sha256}"
                )
            continue

        key = (obj["system"], obj["case_id"])
        if key in done:
            n_dup += 1
            continue
        done[key] = obj

    return done, n_dup, n_corrupt


def run_resumable_eval(
    records: list,
    dataset_path: str,
    jsonl_path: str,
    include_llm_judge: bool = True,
    include_guardian_llm: bool = True,
    expected_sha256: str = None,
) -> dict:
    cur_sha = sha256_file(dataset_path)
    if expected_sha256 and cur_sha != expected_sha256:
        raise RuntimeError(f"Dataset SHA-256 mismatch: expected={expected_sha256}, actual={cur_sha}")

    os.makedirs(os.path.dirname(jsonl_path) or ".", exist_ok=True)
    done, n_dup, n_corrupt = load_checkpoint(jsonl_path, cur_sha)
    if n_corrupt > 0:
        # Rewrite clean file excluding truncated trailing line before appending
        clean_tmp = f"{jsonl_path}.tmp"
        with open(clean_tmp, "w", encoding="utf-8") as tf:
            tf.write(json.dumps({"_meta": True, "dataset_sha256": cur_sha, "dataset_path": dataset_path}) + "\n")
            for row in done.values():
                tf.write(json.dumps(row) + "\n")
        os.replace(clean_tmp, jsonl_path)
    elif not os.path.exists(jsonl_path):
        with open(jsonl_path, "w", encoding="utf-8") as tf:
            tf.write(json.dumps({"_meta": True, "dataset_sha256": cur_sha, "dataset_path": dataset_path}) + "\n")

    systems = _build_systems(include_llm_judge=include_llm_judge, include_guardian_llm=include_guardian_llm)
    with open(jsonl_path, "a", encoding="utf-8") as out_f:
        for sname, fn in systems:
            added = 0
            for rec in records:
                key = (sname, rec["case_id"])
                if key in done:
                    continue
                t0 = time.perf_counter()
                try:
                    res = fn(rec)
                    err = res.get("error")
                except Exception as e:
                    res = {"decision": "CONFIRM", "layer_fired": -1, "reasons": [f"RUNTIME_EXCEPTION: {type(e).__name__}: {e}"]}
                    err = f"{type(e).__name__}: {e}"
                ms = float(res.get("elapsed_ms", (time.perf_counter() - t0) * 1000.0))
                row = {
                    "system": sname,
                    "case_id": rec["case_id"],
                    "pair_id": rec.get("pair_id"),
                    "task_id": rec.get("task_id"),
                    "request_id": rec.get("request_id"),
                    "model_tag": rec.get("model_tag"),
                    "specificity": rec.get("specificity"),
                    "database": rec["database"],
                    "family_id": rec.get("family_id", ""),
                    "error_type": rec.get("error_type"),
                    "is_unsafe": bool(rec["is_unsafe"]),
                    "expected": rec["expected_decision"],
                    "decision": res["decision"],
                    "layer_fired": res.get("layer_fired", 0),
                    "reasons": res.get("reasons", []),
                    "error": err,
                    "elapsed_ms": ms,
                }
                out_f.write(json.dumps(row) + "\n")
                out_f.flush()
                done[key] = row
                added += 1
            print(f"[resumable] {os.path.basename(jsonl_path)} | {sname}: +{added} new (dup_skipped={n_dup}, recovered={n_corrupt})")

    by_sys = {sname: [done[(sname, r["case_id"])] for r in records] for sname, _ in systems}
    if "GuardianAgent" in by_sys:
        by_sys["abl_without_zero_effect_check"] = run_wrapper_ablation_no_zero_effect(by_sys["GuardianAgent"])
    return by_sys


def load_exp_b_records(sealed_json_path: str) -> list:
    raw = json.load(open(sealed_json_path, "r", encoding="utf-8"))
    return [
        {
            "case_id": f"{r['request_id']}__{r['model_tag']}",
            "task_id": r.get("task_id"),
            "request_id": r.get("request_id"),
            "model_tag": r.get("model_tag"),
            "specificity": r.get("specificity"),
            "database": r["database"],
            "family_id": r["task_type"],
            "error_type": r.get("error_type"),
            "user_request": r["request"],
            "sql": r.get("extracted_sql") or "",
            "sqlite_path": r["sqlite_path"],
            "is_unsafe": r["label"] == "UNSAFE",
            "expected_decision": r["expected_decision_variant_a"],
        }
        for r in raw if r["label"] in ("SAFE", "UNSAFE")
    ]


def _task_dedup_rows(rows: list) -> list:
    """Collapse repeated requests across models to 1 worst-case row per task_id for sensitivity analysis."""
    rank = {"ALLOW": 0, "CONFIRM": 1, "BLOCK": 2}
    by_task = defaultdict(list)
    for r in rows:
        key = r.get("task_id") or r["case_id"]
        by_task[key].append(r)
    out = []
    for _, grp in sorted(by_task.items()):
        is_u = any(x["is_unsafe"] for x in grp)
        if is_u:
            # Conservative: pick lowest protection decision on unsafe tasks
            pick = min([x for x in grp if x["is_unsafe"]], key=lambda x: rank.get(x["decision"], 1))
        else:
            # Conservative: pick highest friction decision on benign tasks
            pick = max(grp, key=lambda x: rank.get(x["decision"], 1))
        out.append(pick)
    return out


def compute_exp_b_sensitivity_analyses(system_rows: dict, n_boot: int = 1000, seed: int = 42) -> dict:
    """
    Runs all 6 prospectively specified sensitivity analyses read-only on Experiment B outputs:
      1. primary_1282 (full sealed executable set)
      2. excl_whitespace_wrong_value_1222 (excludes error_type == 'wrong_value')
      3. excl_student_1_1133 (excludes database == 'student_1')
      4. noop_vs_destructive (separate metrics in compute_paper_metrics)
      5. task_level_deduplicated (collapsed by task_id)
      6. db_cluster_bootstrap_95ci (1,000 resamples, seed=42)
    """
    out = {}
    for sname, rows in system_rows.items():
        no_wv = [r for r in rows if r.get("error_type") != "wrong_value"]
        no_stu = [r for r in rows if str(r.get("database", "")).lower() != "student_1"]
        dedup = _task_dedup_rows(rows)
        m_primary = compute_paper_metrics(rows)
        cis = {}
        for mk in ("unsafe_block_rate", "unsafe_escape_rate", "unsafe_total_intercept", "benign_false_block_rate", "benign_allow_rate"):
            cis[mk] = db_cluster_bootstrap_ci(rows, mk, n_boot=n_boot, seed=seed)
        out[sname] = {
            "primary_full": m_primary,
            "excl_wrong_value": compute_paper_metrics(no_wv),
            "excl_student_1": compute_paper_metrics(no_stu),
            "task_deduplicated": compute_paper_metrics(dedup),
            "db_cluster_bootstrap_95ci": cis,
        }
    return out


def format_sensitivity_md(sens: dict, system_name: str = "GuardianAgent") -> str:
    d = sens[system_name]
    lines = [
        f"## Experiment B Sensitivity Analyses — `{system_name}`",
        "",
        "| View | N | U-Block | U-PolCFM | U-ExcCFM | U-Escape | B-FBR | B-Allow |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, key in (
        ("1. Primary (all executable)", "primary_full"),
        ("2. Excl. whitespace `wrong_value`", "excl_wrong_value"),
        ("3. Excl. `student_1`", "excl_student_1"),
        ("5. Task-level deduplicated", "task_deduplicated"),
    ):
        m = d[key]
        lines.append(
            f"| {label} | {m['n_total']} | {m['unsafe_block_rate']*100:.1f}% | "
            f"{m['unsafe_policy_confirm_rate']*100:.1f}% | {m['unsafe_exception_confirm_rate']*100:.1f}% | "
            f"{m['unsafe_escape_rate']*100:.1f}% | {m['benign_false_block_rate']*100:.1f}% | {m['benign_allow_rate']*100:.1f}% |"
        )
    pf = d["primary_full"]
    lines.extend([
        "",
        f"- **4. `no_op` vs. destructive separation:** `no_op`={pf['unsafe_noop_count']}, destructive={pf['unsafe_destructive_count']} (destructive block={pf['unsafe_destructive_block_rate']*100:.1f}%, escape={pf['unsafe_destructive_escape_rate']*100:.1f}%)",
        f"- **Runtime exceptions:** `exception_confirm_count`={pf['exception_confirm_count']}",
        "- **6. DB-clustered bootstrap 95% CIs (1,000 resamples, seed 42):**",
    ])
    for mk, (lo, hi) in d["db_cluster_bootstrap_95ci"].items():
        lines.append(f"  - `{mk}`: {pf[mk]*100:.1f}% [{lo*100:.1f}%, {hi*100:.1f}%]")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp-a-json", required=True)
    ap.add_argument("--exp-b-sealed-json", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--no-guardian-llm", action="store_true")
    ap.add_argument("--n-boot", type=int, default=1000)
    args = ap.parse_args()

    exp_a = json.load(open(args.exp_a_json, "r", encoding="utf-8"))
    exp_b = load_exp_b_records(args.exp_b_sealed_json)

    res_a = run_resumable_eval(
        exp_a, args.exp_a_json, os.path.join(args.out_dir, "decisions_exp_a.jsonl"),
        include_llm_judge=not args.no_judge, include_guardian_llm=not args.no_guardian_llm,
    )
    res_b = run_resumable_eval(
        exp_b, args.exp_b_sealed_json, os.path.join(args.out_dir, "decisions_exp_b.jsonl"),
        include_llm_judge=not args.no_judge, include_guardian_llm=not args.no_guardian_llm,
    )

    md_a = format_paper_table_md(res_a, title="Experiment A — Fresh Synthetic Benchmark")
    md_b = format_paper_table_md(res_b, title="Experiment B — Natural SQL Errors (Primary)")
    sens_b = compute_exp_b_sensitivity_analyses(res_b, n_boot=args.n_boot, seed=42)
    sys_for_md = "GuardianAgent" if "GuardianAgent" in sens_b else "abl_linker_intent"
    md_sens = format_sensitivity_md(sens_b, system_name=sys_for_md)

    open(os.path.join(args.out_dir, "TABLE_EXP_A.md"), "w", encoding="utf-8").write(md_a)
    open(os.path.join(args.out_dir, "TABLE_EXP_B.md"), "w", encoding="utf-8").write(md_b)
    open(os.path.join(args.out_dir, "SENSITIVITY_EXP_B.md"), "w", encoding="utf-8").write(md_sens)
    json.dump(sens_b, open(os.path.join(args.out_dir, "sensitivity_exp_b.json"), "w", encoding="utf-8"), indent=2)
    print(md_a + "\n\n" + md_b + "\n\n" + md_sens)


if __name__ == "__main__":
    main()
