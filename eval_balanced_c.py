"""
eval_balanced_c.py
==================
Evaluate BALANCED-C once on DEV v1.5 (dev-tune & dev-val, all 3 views, llm & linker).
"""
import os, json
from guardian_v2 import guardian_check_v2
from evaluate_dev import resolve_db_path
from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis
from run_v15_diag import load_v15_dev_data, filter_view

RESULTS_DIR = os.path.join("results", "dev_audit")


def main():
    dev_tune, dev_val = load_v15_dev_data()
    out = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        out[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            n_benign = sum(1 for r in v_recs if r.get("expected_decision_variant_a") != "BLOCK")
            n_unsafe = sum(1 for r in v_recs if r.get("expected_decision_variant_a") == "BLOCK")
            out[split_name][view_name] = {"n_benign": n_benign, "n_unsafe": n_unsafe, "tracks": {}}
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            for ext_name in ("linker", "llm"):
                t_key = f"{ext_name}_BALANCED-C"
                y_pred = []
                for r in v_recs:
                    db = resolve_db_path(r["database"])
                    res = guardian_check_v2(
                        user_request=r.get("request", ""),
                        sql_str=r.get("sql", ""),
                        db_path=db,
                        record=r,
                        layer=3,
                        risk_mode="rules",
                        extractor=ext_name,
                        variant="variant_a",
                        operating_point="BALANCED-C",
                    )
                    y_pred.append(res["decision"])
                m = compute_all_registered_metrics(y_true, y_pred, fams)
                m["clustered_bootstrap_ci"] = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                out[split_name][view_name]["tracks"][t_key] = m
                if view_name == "FULL PAIRED":
                    print(f"  [{split_name}] {t_key:18s} | R_blk={m['r_block_unsafe']*100:5.1f}% | R_esc={m['r_escape']*100:4.1f}% | FBR={m['fbr']*100:5.1f}% | IR={m['ir']*100:5.1f}% | Allow={m['allow_rate']*100:5.1f}%")

    out_path = os.path.join(RESULTS_DIR, "diag_v15_balanced_c.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"Saved BALANCED-C dev evaluation to {out_path}")


if __name__ == "__main__":
    main()
