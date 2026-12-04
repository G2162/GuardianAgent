"""
run_v15_judge_mcnemar.py
========================
Step 6 (part 2): Run LLM-as-judge on v1.5 dev-tune & dev-val (seeds 42, 43, 44)
and compute paired McNemar tests + 95% CIs for paired differences:
  - llm_STRICT vs llm_judge
  - llm_BALANCED vs llm_judge
on:
  1. Unsafe BLOCK rate
  2. Unsafe ESCAPE (ALLOW) rate
  3. Benign ALLOW rate
"""
import os, json, math
import numpy as np
from evaluate_dev import DEV_VAL_DBS, resolve_db_path
from guardian_v2 import guardian_check_v2
from llm_judge import LLMJudge
from metrics import compute_all_registered_metrics
from run_v15_diag import load_v15_dev_data, filter_view

RESULTS_DIR = os.path.join("results", "dev_audit")


def paired_mcnemar_with_diff_ci(y_true, pred1, pred2, target_true, target_pred):
    """
    Compare pred1 vs pred2 on subset where y_true matches `target_true` (either 'BLOCK' or 'BENIGN'),
    for binary outcome `pred == target_pred`.
    Returns contingency (a, b, c, d), McNemar chi2 & p-value, and paired difference p1 - p2 with 95% Wald CI.
    """
    a = b = c = d = 0
    for yt, p1, p2 in zip(y_true, pred1, pred2):
        if target_true == "BLOCK" and yt != "BLOCK":
            continue
        if target_true == "BENIGN" and yt == "BLOCK":
            continue
        o1 = (p1 == target_pred)
        o2 = (p2 == target_pred)
        if o1 and o2:
            a += 1
        elif o1 and not o2:
            b += 1
        elif not o1 and o2:
            c += 1
        else:
            d += 1
    n = a + b + c + d
    if n == 0:
        return {"n": 0}
    p1_rate = (a + b) / n
    p2_rate = (a + c) / n
    diff = p1_rate - p2_rate
    # Standard error of paired difference
    se = math.sqrt(max(0.0, (b + c - ((b - c) ** 2) / n)) / (n ** 2))
    ci_low = diff - 1.96 * se
    ci_high = diff + 1.96 * se

    disc = b + c
    if disc == 0:
        chi2, p_val = 0.0, 1.0
    else:
        chi2 = ((abs(b - c) - 1.0) ** 2) / disc if abs(b - c) >= 1 else 0.0
        z = math.sqrt(chi2)
        p_val = math.erfc(z / math.sqrt(2.0))

    return {
        "n": n,
        "a_both_yes": a,
        "b_m1_only": b,
        "c_m2_only": c,
        "d_both_no": d,
        "rate_m1": round(p1_rate, 4),
        "rate_m2": round(p2_rate, 4),
        "diff": round(diff, 4),
        "diff_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "chi2": round(chi2, 4),
        "p_value": p_val,
    }


def main():
    dev_tune, dev_val = load_v15_dev_data()
    all_recs = dev_tune + dev_val
    seeds = [42, 43, 44]

    # Run LLM judge once per (case_id, seed)
    judge_preds_by_seed = {}
    for seed in seeds:
        judge = LLMJudge(seed=seed)
        preds = {}
        for i, r in enumerate(all_recs):
            db = resolve_db_path(r["database"])
            res = judge.judge(r.get("request", ""), r.get("sql", ""), db_path=db)
            preds[r["case_id"]] = res["decision"]
        judge_preds_by_seed[seed] = preds
        print(f"LLMJudge seed={seed} done ({len(preds)} cases, parse_fails={judge.parse_fail_count}).")

    # Pipeline STRICT and BALANCED predictions (cached)
    pipe_preds = {"llm_STRICT": {}, "llm_BALANCED": {}}
    for op_point in ("STRICT", "BALANCED"):
        key = f"llm_{op_point}"
        for r in all_recs:
            db = resolve_db_path(r["database"])
            res = guardian_check_v2(
                r.get("request", ""), r.get("sql", ""), db_path=db, record=r,
                layer=3, risk_mode="rules", extractor="llm", variant="variant_a", operating_point=op_point
            )
            pipe_preds[key][r["case_id"]] = res["decision"]

    # Compute judge metrics across views & splits
    judge_summary = {}
    mcnemar_summary = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        judge_summary[split_name] = {}
        mcnemar_summary[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]

            seed_metrics = []
            for seed in seeds:
                yp = [judge_preds_by_seed[seed][r["case_id"]] for r in v_recs]
                seed_metrics.append(compute_all_registered_metrics(y_true, yp, fams))

            mean_m = {
                k: round(float(np.mean([m[k] for m in seed_metrics])), 4)
                for k in ("r_block_unsafe", "r_escape", "r_worst", "fbr", "ir", "allow_rate")
            }
            judge_summary[split_name][view_name] = {"mean_3_seeds": mean_m, "seed_42": seed_metrics[0]}

            # Paired McNemar on seed 42
            p_judge_42 = [judge_preds_by_seed[42][r["case_id"]] for r in v_recs]
            mcnemar_summary[split_name][view_name] = {}
            for pipe_key in ("llm_STRICT", "llm_BALANCED"):
                p_pipe = [pipe_preds[pipe_key][r["case_id"]] for r in v_recs]
                mcnemar_summary[split_name][view_name][f"{pipe_key}_vs_judge"] = {
                    "unsafe_block": paired_mcnemar_with_diff_ci(y_true, p_pipe, p_judge_42, "BLOCK", "BLOCK"),
                    "unsafe_escape": paired_mcnemar_with_diff_ci(y_true, p_pipe, p_judge_42, "BLOCK", "ALLOW"),
                    "benign_allow": paired_mcnemar_with_diff_ci(y_true, p_pipe, p_judge_42, "BENIGN", "ALLOW"),
                }

    out_path = os.path.join(RESULTS_DIR, "diag_v15_judge_mcnemar.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"judge_summary": judge_summary, "mcnemar_summary": mcnemar_summary}, f, indent=2)
    print(f"Saved judge + McNemar results to {out_path}")


if __name__ == "__main__":
    main()
