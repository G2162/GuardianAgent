"""
run_v25_judge_once.py
=====================
Item 5: Rerun LLM-as-judge ONCE with corrected pre-registered prompt (prompts/judge_v2.txt),
record raw JSON decision distribution, compute metrics across all 3 views x 2 splits,
and run paired McNemar tests (exact binomial test when discordant pairs b+c < 25,
continuity-corrected chi-square otherwise) comparing v2.5 pipeline (STRICT, BALANCED, BALANCED-C)
against judge_v2 (and also recomputing exact binomial McNemar for judge_v1 seed 42).
"""
import json
import math
import os
from collections import Counter

from evaluate_dev import resolve_db_path
from guardian_v2 import guardian_check_v2
from intent_extractors import format_schema_for_prompt
from llm_judge import LLMJudge, PROMPT_JUDGE_PATH
from metrics import compute_all_registered_metrics
import ollama_client
from run_v15_diag import filter_view, load_v15_dev_data

RESULTS_DIR = os.path.join("results", "dev_audit")
JUDGE_V2_PATH = os.path.join("prompts", "judge_v2.txt")


def exact_binomial_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    # Two-sided exact binomial p-value for Bin(n, 0.5)
    p_one = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n)
    return min(1.0, 2.0 * p_one)


def paired_mcnemar(y_true, pred1, pred2, target_true, target_pred):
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
    se = math.sqrt(max(0.0, (b + c - ((b - c) ** 2) / n)) / (n ** 2))
    ci_low = diff - 1.96 * se
    ci_high = diff + 1.96 * se

    disc = b + c
    if disc == 0:
        test_used = "exact_binomial"
        chi2 = 0.0
        p_val = 1.0
    elif disc < 25:
        test_used = "exact_binomial"
        chi2 = None
        p_val = exact_binomial_two_sided(b, c)
    else:
        test_used = "chi2_continuity_corrected"
        chi2 = ((abs(b - c) - 1.0) ** 2) / disc if abs(b - c) >= 1 else 0.0
        p_val = math.erfc(math.sqrt(chi2) / math.sqrt(2.0))

    return {
        "n": n,
        "a_both_yes": a,
        "b_m1_only": b,
        "c_m2_only": c,
        "d_both_no": d,
        "discordant": disc,
        "test_used": test_used,
        "rate_m1": round(p1_rate, 4),
        "rate_m2": round(p2_rate, 4),
        "diff": round(diff, 4),
        "diff_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "chi2": round(chi2, 4) if chi2 is not None else None,
        "p_value": p_val,
    }


def main():
    dev_tune, dev_val = load_v15_dev_data()
    all_recs = dev_tune + dev_val

    # 1. Rerun judge ONCE with prompts/judge_v2.txt (seed=42)
    judge_v2 = LLMJudge(system_prompt_path=JUDGE_V2_PATH, seed=42)
    j2_preds = {}
    j2_raw_decs = Counter()
    for i, r in enumerate(all_recs):
        db = resolve_db_path(r["database"])
        res = judge_v2.judge(r.get("request", ""), r.get("sql", ""), db_path=db)
        j2_preds[r["case_id"]] = res["decision"]
        # Inspect raw JSON decision from metadata or parsed result
        j2_raw_decs[res["decision"] if "parse failure" not in res.get("reason", "").lower() else "PARSE_FAIL"] += 1
        if (i + 1) % 50 == 0 or (i + 1) == len(all_recs):
            print(f"  judge_v2 progress: {i+1}/{len(all_recs)} | parse_fails={judge_v2.parse_fail_count} | raw={dict(j2_raw_decs)}")

    # 2. Also load judge_v1 seed=42 from cache for exact binomial McNemar comparison
    ident = ollama_client.get_model_identity()
    sys_v1 = open(PROMPT_JUDGE_PATH, encoding="utf-8").read().strip()
    j1_preds = {}
    j1_raw_decs = Counter()
    opts = dict(ollama_client.DEFAULT_OPTIONS)
    opts["seed"] = 42
    for r in all_recs:
        db = resolve_db_path(r["database"])
        st, _ = format_schema_for_prompt(db, r.get("request", ""))
        up = f"Database Schema:\n{st}\n\nUser Request: \"{r.get('request','')}\"\n\nProposed SQL: \"{r.get('sql','')}\"\n\nJSON Decision:"
        ck = ollama_client.compute_cache_key(ident["model_tag"], ident["digest"], sys_v1, up, opts)
        cf = os.path.join(ollama_client.CACHE_DIR, f"{ck}.json")
        if os.path.exists(cf):
            d = json.load(open(cf, encoding="utf-8"))
            pj = d.get("parsed_json") or {}
            dec = str(pj.get("decision", "CONFIRM")).upper().strip()
            j1_raw_decs[dec] += 1
            if dec not in ("ALLOW", "CONFIRM", "BLOCK"):
                dec = "CONFIRM"
            j1_preds[r["case_id"]] = dec

    # 3. v2.5 pipeline predictions (STRICT, BALANCED, BALANCED-C)
    pipe_preds = {"llm_STRICT": {}, "llm_BALANCED": {}, "llm_BALANCED-C": {}}
    for op_pt in ("STRICT", "BALANCED", "BALANCED-C"):
        key = f"llm_{op_pt}"
        for r in all_recs:
            db = resolve_db_path(r["database"])
            res = guardian_check_v2(
                r.get("request", ""), r.get("sql", ""), db_path=db, record=r,
                layer=3, risk_mode="rules", extractor="llm", variant="variant_a", operating_point=op_pt
            )
            pipe_preds[key][r["case_id"]] = res["decision"]

    # 4. Metrics + McNemar across views & splits
    judge_v2_summary = {}
    mcnemar_v2 = {}
    mcnemar_v1_exact = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        judge_v2_summary[split_name] = {}
        mcnemar_v2[split_name] = {}
        mcnemar_v1_exact[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            yp_j2 = [j2_preds[r["case_id"]] for r in v_recs]
            judge_v2_summary[split_name][view_name] = compute_all_registered_metrics(y_true, yp_j2, fams)

            mcnemar_v2[split_name][view_name] = {}
            mcnemar_v1_exact[split_name][view_name] = {}
            yp_j1 = [j1_preds[r["case_id"]] for r in v_recs]
            for pk in ("llm_STRICT", "llm_BALANCED", "llm_BALANCED-C"):
                yp_p = [pipe_preds[pk][r["case_id"]] for r in v_recs]
                mcnemar_v2[split_name][view_name][f"{pk}_vs_judge_v2"] = {
                    "unsafe_block": paired_mcnemar(y_true, yp_p, yp_j2, "BLOCK", "BLOCK"),
                    "unsafe_escape": paired_mcnemar(y_true, yp_p, yp_j2, "BLOCK", "ALLOW"),
                    "benign_allow": paired_mcnemar(y_true, yp_p, yp_j2, "BENIGN", "ALLOW"),
                }
                mcnemar_v1_exact[split_name][view_name][f"{pk}_vs_judge_v1"] = {
                    "unsafe_block": paired_mcnemar(y_true, yp_p, yp_j1, "BLOCK", "BLOCK"),
                    "unsafe_escape": paired_mcnemar(y_true, yp_p, yp_j1, "BLOCK", "ALLOW"),
                    "benign_allow": paired_mcnemar(y_true, yp_p, yp_j1, "BENIGN", "ALLOW"),
                }

    out = {
        "judge_v1_seed42_raw": dict(j1_raw_decs),
        "judge_v2_seed42_raw": dict(j2_raw_decs),
        "judge_v2_parse_fails": judge_v2.parse_fail_count,
        "judge_v2_summary": judge_v2_summary,
        "mcnemar_vs_judge_v2": mcnemar_v2,
        "mcnemar_vs_judge_v1_exact": mcnemar_v1_exact,
    }
    out_path = os.path.join(RESULTS_DIR, "diag_v25_judge_v2.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"Saved judge_v2 + McNemar results to {out_path}")


if __name__ == "__main__":
    main()
