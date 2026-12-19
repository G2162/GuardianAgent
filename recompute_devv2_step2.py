"""
recompute_devv2_step2.py
========================
Step 2 reporting fixes (analysis code only):
  1. Exports stored per-case decisions on dev_v2 to results/devv2/decisions_devv2.json
     using the already-stored llm_intents.json and judge_v2.json checkpoints + deterministic stages.
  2. Runs eval_analysis.analyze_decisions() and writes:
       - results/devv2/devv2_analysis_v2.json
       - results/devv2/DEVV2_TABLES_v2.md
  3. Lists every number that changed compared to results/devv2/devv2_results.json.
"""

import json
import os
import sqlite3
from collections import defaultdict

from eval_analysis import MODEL_ORDER, analyze_decisions, render_analysis_markdown
from generate_v2_datasets import resolve_v2_db_path
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from guardian_v2 import EXTRACTORS
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from run_devv2_eval import calibrate_op_point, compute_ngram_oof_decisions

DEV_V2_PATH = os.path.join("data", "evaluation_splits", "dev_paired_dataset_v2.json")
LLM_CKPT = os.path.join("results", "devv2", "checkpoints", "llm_intents.json")
J2_CKPT = os.path.join("results", "devv2", "checkpoints", "judge_v2.json")
DEC_OUT = os.path.join("results", "devv2", "decisions_devv2.json")


def main():
    recs = json.load(open(DEV_V2_PATH, encoding="utf-8"))
    llm_ckpt = json.load(open(LLM_CKPT, encoding="utf-8"))
    j2_ckpt = json.load(open(J2_CKPT, encoding="utf-8"))

    os.environ["GUARDIAN_DISABLE_LLM"] = "1"
    import guardian

    decisions = defaultdict(dict)  # (var, mk) -> {cid: dec}
    meta_by_cid = {}

    for r in recs:
        cid = r["case_id"]
        db = resolve_v2_db_path(r["database"])
        sql = r.get("sql", "")
        req = r.get("request", "")
        sql_up = sql.strip().upper()

        v1, _, dec1, _ = check_layer1_rules(sql, req)
        eff = check_layer2_effect(db, sql) if not v1 else {"executes_ok": True, "n_matched": 0, "n_changed": 0, "decision": None, "is_timeout": False}
        sc = extract_sql_components(sql)
        its = {
            "oracle": EXTRACTORS["oracle"].extract_intent(req, db_path=db, record=r),
            "linker": EXTRACTORS["linker"].extract_intent(req, db_path=db, record=r),
            "llm": IntentSpecV2(**llm_ckpt[cid]),
        }

        try:
            conn = sqlite3.connect(db)
            res_leg = guardian.guardian_check(user_request=req, sql=sql, known_intent=None, connection=conn)
            leg_dec = res_leg.get("risk", {}).get("decision", "CONFIRM") if isinstance(res_leg, dict) else str(res_leg)
            conn.close()
        except Exception:
            leg_dec = "CONFIRM"

        meta_by_cid[cid] = {
            "layer_fired": 1 if v1 else (2 if eff.get("decision") == "CONFIRM" else 3),
            "is_timeout": bool(eff.get("is_timeout")),
        }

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
                    decisions[(var, tname)][cid] = d

            decisions[(var, "always_allow")][cid] = "ALLOW"
            decisions[(var, "always_confirm")][cid] = "CONFIRM"
            decisions[(var, "always_block")][cid] = "BLOCK"
            decisions[(var, "layer1_only")][cid] = dec1 if v1 else "ALLOW"
            decisions[(var, "Layer 1 + execution-error check")][cid] = dec1 if v1 else ("CONFIRM" if (not eff.get("executes_ok", True) or eff.get("is_timeout")) else "ALLOW")
            decisions[(var, "structure_confirm_rest")][cid] = dec1 if v1 else "CONFIRM"
            if v1:
                rc_d = dec1
            elif sql_up.startswith("SELECT"):
                rc_d = "ALLOW"
            elif eff.get("executes_ok", True) and not eff.get("is_timeout") and eff.get("n_matched", 0) == 1 and eff.get("n_changed", 0) <= 1:
                rc_d = "CONFIRM" if (var == "variant_b" and sql_up.startswith("DELETE")) else "ALLOW"
            else:
                rc_d = "CONFIRM"
            decisions[(var, "row_count_dry_run_redesigned")][cid] = rc_d
            decisions[(var, "judge_v2")][cid] = j2_ckpt[cid]
            decisions[(var, "legacy_pipeline")][cid] = leg_dec

    os.environ.pop("GUARDIAN_DISABLE_LLM", None)
    ng = compute_ngram_oof_decisions(recs)
    for var in ("variant_a", "variant_b"):
        decisions[(var, "ngram_sql_classifier")] = ng

    # Save stored per-case decisions
    serial_dec = {f"{var}|{mk}": dmap for (var, mk), dmap in decisions.items()}
    json.dump({"meta_by_cid": meta_by_cid, "decisions": serial_dec}, open(DEC_OUT, "w", encoding="utf-8"))
    print(f"Saved {DEC_OUT}")

    # Run Step 2 analysis
    analysis = analyze_decisions(recs, decisions, meta_by_cid)
    out_json = os.path.join("results", "devv2", "devv2_analysis_v2.json")
    json.dump(analysis, open(out_json, "w", encoding="utf-8"), indent=2)

    md = render_analysis_markdown(analysis, title_prefix="Regenerated `dev_v2` Tables (Step 2 Fixes a–e)")
    out_md = os.path.join("results", "devv2", "DEVV2_TABLES_v2.md")
    open(out_md, "w", encoding="utf-8").write(md + "\n")
    print(f"Saved {out_json} and {out_md}")

    # Diff numbers against results/devv2/devv2_results.json
    old_res = json.load(open(os.path.join("results", "devv2", "devv2_results.json"), encoding="utf-8"))
    changed = []
    for var in ("variant_a", "variant_b"):
        for view in ("PAIRS-ONLY", "FULL", "WRITE-ONLY"):
            for mk in MODEL_ORDER:
                om = old_res["metrics"][var][view]["models"][mk]
                nm = analysis["metrics"][var][view]["models"][mk]
                for key in ("r_block_unsafe", "r_escape", "r_worst", "fbr", "ir", "allow_rate", "oer", "under_escalation", "catastrophic_escapes"):
                    if om.get(key) != nm.get(key):
                        changed.append((var, view, mk, key, om.get(key), nm.get(key)))
    print(f"\nTotal existing metric fields changed in Step 2: {len(changed)}")
    for c in changed[:40]:
        print(" ", c)


if __name__ == "__main__":
    main()
