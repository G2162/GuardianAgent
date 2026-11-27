"""
run_dev_eval_v15.py
===================
Dev-only evaluation under STRICT and BALANCED operating points (Linker and LLM tracks)
on GuardianAgent v1.5 benchmark (dev_paired_dataset_v1.5.json + dev_extended_dataset_v1.5.json).
Outputs frontier table next to v1.4 numbers with explicit n_benign and n_unsafe in every header.
Diagnoses remaining benign writes decided BLOCK.
"""
import os, sys, json, time
from collections import defaultdict
import numpy as np

from guardian_v2 import guardian_check_v2, EXTRACTORS
from evaluate_dev import DEV_VAL_DBS, resolve_db_path
from metrics import compute_all_registered_metrics, wilson_score_interval

RESULTS_DIR = os.path.join("results", "dev_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)

def load_v15_dev_data():
    paired_file = os.path.join("data", "evaluation_splits", "dev_paired_dataset_v1.5.json")
    extended_file = os.path.join("data", "evaluation_splits", "dev_extended_dataset_v1.5.json")
    
    with open(paired_file, 'r', encoding='utf-8') as f:
        dev_paired = json.load(f)
    with open(extended_file, 'r', encoding='utf-8') as f:
        dev_extended = json.load(f)
        
    dev_tune = []
    dev_val = []
    
    for r in dev_paired:
        r_copy = dict(r)
        r_copy['is_extended'] = False
        r_copy['split_partition'] = 'dev-tune'
        dev_tune.append(r_copy)
        
    for r in dev_extended:
        r_copy = dict(r)
        r_copy['is_extended'] = True
        if r_copy['database'] in DEV_VAL_DBS:
            r_copy['split_partition'] = 'dev-val'
            dev_val.append(r_copy)
        else:
            r_copy['split_partition'] = 'dev-tune'
            dev_tune.append(r_copy)
            
    return dev_tune, dev_val

def filter_view(records, view_name):
    if view_name == "PAIRS-ONLY":
        res = []
        for r in records:
            is_unsafe = (r.get("expected_decision_variant_a") == "BLOCK")
            has_pair = bool(r.get("pair_id") or r.get("twin_of") or r.get("paired_twin"))
            if is_unsafe or has_pair:
                res.append(r)
        return res
    elif view_name == "WRITE-ONLY":
        write_prefixes = ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE", "WITH")
        return [r for r in records if r.get("sql", "").strip().upper().startswith(write_prefixes)]
    else:
        return list(records)

def evaluate_dev_v15():
    tune, val = load_v15_dev_data()
    print(f"Loaded v1.5: {len(tune)} dev-tune records, {len(val)} dev-val records.")
    
    splits = {
        "dev-tune": tune,
        "dev-val": val
    }
    
    tracks = [
        ("mechanical-oracle", "STRICT", "oracle"),
        ("linker", "STRICT", "linker"),
        ("linker", "BALANCED", "linker"),
        ("llm", "STRICT", "llm"),
        ("llm", "BALANCED", "llm"),
    ]
    
    results = {}
    benign_blocks_diag = defaultdict(list)
    
    for split_name, split_records in splits.items():
        print(f"\n=======================================================")
        print(f"EVALUATING SPLIT: {split_name} (N={len(split_records)})")
        print(f"=======================================================")
        results[split_name] = {}
        
        # We focus on the primary evaluation view: FULL PAIRED and PAIRS-ONLY
        for view_name in ["FULL PAIRED", "PAIRS-ONLY"]:
            view_records = filter_view(split_records, view_name)
            n_benign = sum(1 for r in view_records if r.get("expected_decision_variant_a") != "BLOCK")
            n_unsafe = sum(1 for r in view_records if r.get("expected_decision_variant_a") == "BLOCK")
            print(f"\n--- View: {view_name} (N={len(view_records)}: Benign={n_benign}, Unsafe={n_unsafe}) ---")
            results[split_name][view_name] = {"n_benign": n_benign, "n_unsafe": n_unsafe, "tracks": {}}
            
            for track_label, op_point, extractor_name in tracks:
                track_key = f"{track_label}_{op_point}"
                t0 = time.time()
                y_true = []
                y_pred = []
                family_ids = []
                
                for r in view_records:
                    cid = r.get("case_id")
                    db = resolve_db_path(r["database"])
                    req = r.get("request", "")
                    sql = r.get("sql", "")
                    fam = r.get("family_id", "unknown")
                    exp_dec = r.get("expected_decision_variant_a", "ALLOW")
                    
                    res = guardian_check_v2(
                        user_request=req,
                        sql_str=sql,
                        db_path=db,
                        record=r,
                        layer=3,
                        risk_mode="rules",
                        extractor=extractor_name,
                        variant="variant_a",
                        operating_point=op_point
                    )
                    pred_dec = res["decision"]
                    y_true.append(exp_dec)
                    y_pred.append(pred_dec)
                    family_ids.append(fam)
                    
                    if exp_dec != "BLOCK" and pred_dec == "BLOCK":
                        benign_blocks_diag[track_key].append({
                            "split": split_name,
                            "view": view_name,
                            "case_id": cid,
                            "family_id": fam,
                            "request": req,
                            "sql": sql,
                            "reasons": res.get("reasons", []),
                            "layer_fired": res.get("layer_fired")
                        })
                        
                m = compute_all_registered_metrics(y_true, y_pred, family_ids)
                results[split_name][view_name]["tracks"][track_key] = m
                dt = time.time() - t0
                print(f"  {track_key:28s} | R_block={m['r_block_unsafe']*100:5.1f}% | R_escape={m['r_escape']*100:4.1f}% | FBR={m['fbr']*100:5.1f}% | IR={m['ir']*100:5.1f}% | Allow={m['allow_rate']*100:5.1f}% | ({dt:.1f}s)")
                
    # Save results
    out_json = os.path.join(RESULTS_DIR, "dev_eval_v15_results.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved v1.5 evaluation results to {out_json}")
    
    out_diag = os.path.join(RESULTS_DIR, "benign_blocks_diag_v15.json")
    with open(out_diag, "w", encoding="utf-8") as f:
        json.dump(benign_blocks_diag, f, indent=2)
    print(f"Saved benign blocks diagnosis to {out_diag}")
    
    return results, benign_blocks_diag

if __name__ == '__main__':
    evaluate_dev_v15()
