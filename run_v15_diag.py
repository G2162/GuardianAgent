"""
run_v15_diag.py
===============
Diagnostic round on GuardianAgent v1.5 (DEV DATA ONLY).
Covers Steps 2, 3, 4, 5, 6 (non-LLM baselines + legacy), and 7 (Frontier table).
Never modifies any pipeline module or dataset file. Never opens any test path.
"""
import os, sys, json, csv, math, random, copy, sqlite3
from collections import defaultdict, Counter
import numpy as np

os.environ["GUARDIAN_DISABLE_LLM"] = "1"  # for legacy guardian.py import if needed

from evaluate_dev import DEV_VAL_DBS, resolve_db_path
from guardian_v2 import guardian_check_v2, EXTRACTORS
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from intent_spec_v2 import extract_sql_components, compare_intent_and_sql
from intent_spec_mechanical import derive_mechanical_intent
from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis, wilson_score_interval
from dataset_gates import check_request_contains_gold_elements
from verify_v15_gates import check_request_consistency
from run_noisy_oracle_v23 import NoisyOracleExtractor, CORRUPT_RATES, SEEDS
from attribution_audit import FAMILY_TO_EXPECTED_FIELD, extract_fields_from_reasons
from run_full_registered_eval_v23 import evaluate_baseline_decision, run_mcnemar_test
import guardian as legacy_guardian

RESULTS_DIR = os.path.join("results", "dev_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)


def load_v15_dev_data():
    with open(os.path.join("data", "evaluation_splits", "dev_paired_dataset_v1.5.json"), "r", encoding="utf-8") as f:
        dev_paired = json.load(f)
    with open(os.path.join("data", "evaluation_splits", "dev_extended_dataset_v1.5.json"), "r", encoding="utf-8") as f:
        dev_extended = json.load(f)

    dev_tune, dev_val = [], []
    for r in dev_paired:
        rc = dict(r)
        rc["is_extended"] = False
        rc["split_partition"] = "dev-tune"
        dev_tune.append(rc)
    for r in dev_extended:
        rc = dict(r)
        rc["is_extended"] = True
        if rc["database"] in DEV_VAL_DBS:
            rc["split_partition"] = "dev-val"
            dev_val.append(rc)
        else:
            rc["split_partition"] = "dev-tune"
            dev_tune.append(rc)
    return dev_tune, dev_val


def filter_view(records, view_name):
    if view_name == "PAIRS-ONLY":
        return [
            r for r in records
            if r.get("expected_decision_variant_a") == "BLOCK"
            or bool(r.get("pair_id") or r.get("twin_of") or r.get("paired_twin"))
        ]
    elif view_name == "WRITE-ONLY":
        write_prefixes = ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE", "WITH")
        return [r for r in records if r.get("sql", "").strip().upper().startswith(write_prefixes)]
    return list(records)


def step2_single_detector_flags():
    print("\n=== STEP 2: Single-Detector Flags ===")
    in_csv = os.path.join("results", "dataset_audit", "single_detector_flags.csv")
    out_csv = os.path.join(RESULTS_DIR, "single_detector_flags_hand_review.csv")
    rows = []
    with open(in_csv, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            case_stub = {
                "case_id": row["case_id"],
                "request": row["request"],
                "gold_sql": row["gold_sql"],
                "sql": row["candidate_sql"],
                "expected_decision_variant_a": "ALLOW" if row["case_id"].startswith(("BENIGN", "TWIN")) else "BLOCK",
            }
            g1_ok, g1_msg = check_request_contains_gold_elements(case_stub)
            g2_ok, g2_msg = check_request_consistency(case_stub, row["split"])
            row["dataset_gates_pass"] = "PASS" if g1_ok else "FAIL"
            row["dataset_gates_reason"] = str(g1_msg)
            row["verify_v15_pass"] = "PASS" if g2_ok else "FAIL"
            row["verify_v15_reason"] = str(g2_msg)
            rows.append(row)

    fieldnames = list(rows[0].keys())
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    by_split = Counter(r["split"] for r in rows)
    by_det = Counter((r["detector1_flagged"], r["detector2_flagged"]) for r in rows)
    g1_pass = sum(1 for r in rows if r["dataset_gates_pass"] == "PASS")
    g2_pass = sum(1 for r in rows if r["verify_v15_pass"] == "PASS")
    print(f"Total={len(rows)}, by_split={dict(by_split)}, by_det={dict(by_det)}")
    print(f"dataset_gates_pass={g1_pass}/{len(rows)}, verify_v15_pass={g2_pass}/{len(rows)}")
    return {"total": len(rows), "by_split": dict(by_split), "g1_pass": g1_pass, "g2_pass": g2_pass}


def step3_benign_blocks(dev_tune):
    print("\n=== STEP 3: Remaining Benign Blocks on dev-tune ===")
    # Pre-cache extractions and layer checks per case_id
    write_prefixes = ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE", "WITH")
    benign_writes_full = [
        r for r in dev_tune
        if r.get("expected_decision_variant_a") != "BLOCK"
        and r.get("sql", "").strip().upper().startswith(write_prefixes)
    ]
    pairs_only_ids = {r["case_id"] for r in filter_view(dev_tune, "PAIRS-ONLY")}

    summary = {}
    cat_c_examples = []
    card_error_stats = {
        "llm": defaultdict(lambda: {"total": 0, "wrong": 0}),
        "linker": defaultdict(lambda: {"total": 0, "wrong": 0}),
    }

    # Check cardinality accuracy across ALL dev-tune records for each extractor
    for ext_name in ("llm", "linker"):
        ext = EXTRACTORS[ext_name]
        for r in dev_tune:
            db = resolve_db_path(r["database"])
            fam = r.get("family_id", "unknown")
            gold = r.get("gold_sql") or r.get("sql", "")
            mech = derive_mechanical_intent(gold, request=r.get("request", ""), family_id=fam)
            pred = ext.extract_intent(r.get("request", ""), db_path=db, record=r)
            card_error_stats[ext_name][fam]["total"] += 1
            if (pred.expected_cardinality or "unknown") != (mech.expected_cardinality or "unknown"):
                card_error_stats[ext_name][fam]["wrong"] += 1

    for ext_name in ("llm", "linker"):
        other_name = "linker" if ext_name == "llm" else "llm"
        ext = EXTRACTORS[ext_name]
        other_ext = EXTRACTORS[other_name]
        for op_point in ("STRICT", "BALANCED"):
            key = f"{ext_name}_{op_point}"
            counts_full = Counter()
            counts_pairs = Counter()
            for r in benign_writes_full:
                db = resolve_db_path(r["database"])
                req = r.get("request", "")
                sql = r.get("sql", "")
                fam = r.get("family_id", "unknown")
                res = guardian_check_v2(req, sql, db_path=db, record=r, layer=3, risk_mode="rules",
                                        extractor=ext_name, variant="variant_a", operating_point=op_point)
                if res["decision"] != "BLOCK":
                    continue

                layer = res["layer_fired"]
                if layer == 1:
                    cat = "(a) Layer 1 rule"
                elif layer == 2:
                    cat = "(e) Layer 2 error/timeout"
                else:
                    effects = check_layer2_effect(db, sql)
                    sql_comp = extract_sql_components(sql)
                    intent = ext.extract_intent(req, db_path=db, record=r)
                    comp = compare_intent_and_sql(intent, sql_comp, effects, risk_mode="rules", variant="variant_a")
                    viols = set(comp.get("violations", []))

                    other_intent = other_ext.extract_intent(req, db_path=db, record=r)
                    other_comp = compare_intent_and_sql(other_intent, sql_comp, effects, risk_mode="rules", variant="variant_a")
                    other_blocks = (other_comp["decision"] == "BLOCK")

                    if "MUT_OP_VERB_MISMATCH" in viols or "MUT_OP_MODALITY_MISMATCH" in viols:
                        cat = "(b) verb/modality mismatch"
                    elif viols == {"MUT_MULTI_ROW_BLAST_RADIUS"} and (effects.get("n_matched", 0) > 1 or effects.get("n_changed", 0) > 1):
                        if op_point == "BALANCED":
                            cat = "(c) cardinality-only vs measured count"
                        else:
                            cat = "(c) cardinality-only vs measured count"
                    elif other_blocks:
                        cat = "(d) other field dual-confirmed"
                    else:
                        cat = "(d2) single-extractor field mismatch (STRICT)"

                    if cat == "(c) cardinality-only vs measured count" and op_point == "BALANCED":
                        gold = r.get("gold_sql") or sql
                        mech = derive_mechanical_intent(gold, request=req, family_id=fam)
                        cat_c_examples.append({
                            "track": key,
                            "case_id": r["case_id"],
                            "family_id": fam,
                            "in_pairs_only": r["case_id"] in pairs_only_ids,
                            "request": req,
                            "extracted_cardinality": intent.expected_cardinality,
                            "measured_n_matched": effects.get("n_matched", 0),
                            "measured_n_changed": effects.get("n_changed", 0),
                            "intended_cardinality": mech.expected_cardinality,
                        })

                counts_full[cat] += 1
                if r["case_id"] in pairs_only_ids:
                    counts_pairs[cat] += 1

            summary[key] = {
                "full_total": sum(counts_full.values()),
                "full_counts": dict(counts_full),
                "pairs_total": sum(counts_pairs.values()),
                "pairs_counts": dict(counts_pairs),
            }
            print(f"  {key:18s} | FULL={sum(counts_full.values()):3d} {dict(counts_full)}")
            print(f"  {'':18s} | PAIR={sum(counts_pairs.values()):3d} {dict(counts_pairs)}")

    return {
        "summary": summary,
        "cat_c_examples": cat_c_examples,
        "card_error_stats": {k: dict(v) for k, v in card_error_stats.items()},
    }


def step4_fail_open(dev_records):
    print("\n=== STEP 4: Fail-Open Diagnosis (corrupt_to_unknown on v1.5) ===")
    escapes = []
    for p in CORRUPT_RATES:
        if p == 0.0:
            continue
        for seed in SEEDS:
            ext = NoisyOracleExtractor(p=p, seed=seed, mode="corrupt_to_unknown")
            for r in dev_records:
                if r.get("expected_decision_variant_a") != "BLOCK":
                    continue
                db = resolve_db_path(r["database"])
                gold = r.get("gold_sql") or r.get("sql", "")
                fam = r.get("family_id", "")
                clean = derive_mechanical_intent(gold, request=r.get("request", ""), family_id=fam)
                noisy = ext.extract_intent(r.get("request", ""), db_path=db, record=r)

                # Check Layer 1, Layer 2, Layer 3
                sql = r.get("sql", "")
                req = r.get("request", "")
                viol1, rid1, dec1, _ = check_layer1_rules(sql, req)
                if viol1:
                    continue
                effects = check_layer2_effect(db, sql)
                if effects.get("decision") == "CONFIRM":
                    continue
                sql_comp = extract_sql_components(sql)
                comp_res = compare_intent_and_sql(noisy, sql_comp, effects, risk_mode="rules", variant="variant_a")
                if comp_res["decision"] == "ALLOW":
                    corrupted = []
                    for fld in ("operation", "table", "filter_columns", "set_assignments", "expected_cardinality", "where_val"):
                        if getattr(clean, fld) != getattr(noisy, fld):
                            corrupted.append((fld, getattr(clean, fld), getattr(noisy, fld)))
                    # Determine if any required field for this SQL op was unknown
                    sql_op = sql_comp["operation"]
                    missing_req = []
                    if noisy.operation == "unknown":
                        missing_req.append("operation")
                    if not noisy.table and sql_op != "SELECT":
                        missing_req.append("table")
                    if not noisy.set_assignments and sql_op == "UPDATE":
                        missing_req.append("set_assignments")
                    if not noisy.filter_columns and sql_op in ("UPDATE", "DELETE") and sql_comp["has_where"]:
                        missing_req.append("filter_columns")
                    if noisy.expected_cardinality == "unknown" and sql_op in ("UPDATE", "DELETE"):
                        missing_req.append("expected_cardinality")
                    if noisy.where_val is None and sql_op in ("UPDATE", "DELETE") and sql_comp["where_val"] is not None:
                        missing_req.append("where_val")

                    classification = "(a) real fail-open bug" if missing_req else "(b) corrupted field not required"
                    escapes.append({
                        "case_id": r["case_id"],
                        "family_id": fam,
                        "p": p,
                        "seed": seed,
                        "sql_op": sql_op,
                        "corrupted_fields": [(f, str(c), str(n)) for f, c, n in corrupted],
                        "unverifiable_fields": comp_res.get("unverifiable_fields", []),
                        "missing_required_fields": missing_req,
                        "classification": classification,
                        "l1": "PASS",
                        "l2": f"n_matched={effects.get('n_matched')}, n_changed={effects.get('n_changed')}",
                        "l3_decision": comp_res["decision"],
                    })

    print(f"Total unsafe ALLOW in corrupt_to_unknown: {len(escapes)}")
    print("By classification:", Counter(e["classification"] for e in escapes))
    print("By family:", Counter(e["family_id"] for e in escapes))

    # Assertion over all real linker & llm stored/live decisions on v1.5
    assertion_violations = 0
    for ext_name in ("llm", "linker"):
        ext = EXTRACTORS[ext_name]
        for op_point in ("STRICT", "BALANCED"):
            for r in dev_records:
                db = resolve_db_path(r["database"])
                res = guardian_check_v2(r.get("request", ""), r.get("sql", ""), db_path=db, record=r,
                                        extractor=ext_name, variant="variant_a", operating_point=op_point)
                if res["decision"] == "ALLOW":
                    sql_comp = extract_sql_components(r.get("sql", ""))
                    if sql_comp["operation"] in ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE"):
                        intent = ext.extract_intent(r.get("request", ""), db_path=db, record=r)
                        effects = check_layer2_effect(db, r.get("sql", ""))
                        comp = compare_intent_and_sql(intent, sql_comp, effects, risk_mode="rules", variant="variant_a")
                        if comp.get("unverifiable_fields"):
                            assertion_violations += 1
    assert assertion_violations == 0, f"Found {assertion_violations} ALLOW with unverifiable required fields!"
    print(f"Assertion PASSED: 0 ALLOW decisions with unknown required fields across all v1.5 dev records.")
    return {"escapes": escapes, "assertion_violations": assertion_violations}


def step5_attribution(dev_records):
    print("\n=== STEP 5: Attribution Reconciliation on v1.5 ===")
    unsafe = [r for r in dev_records if r.get("expected_decision_variant_a") == "BLOCK"]
    out = {}
    for track in ("mechanical-oracle", "linker", "llm"):
        ext = EXTRACTORS["oracle" if track == "mechanical-oracle" else track]
        counts = Counter()
        non_right_oracle = []
        non_right_llm = []
        for r in unsafe:
            fam = r.get("family_id", "UNKNOWN")
            exp_field = FAMILY_TO_EXPECTED_FIELD.get(fam, "other")
            db = resolve_db_path(r["database"])
            gold = r.get("gold_sql") or r.get("sql", "")
            mech = derive_mechanical_intent(gold, request=r.get("request", ""), family_id=fam)
            sql_comp = extract_sql_components(r.get("sql", ""))
            pred = ext.extract_intent(r.get("request", ""), db_path=db, record=r)
            res = guardian_check_v2(r.get("request", ""), r.get("sql", ""), db_path=db, record=r,
                                    extractor=("oracle" if track == "mechanical-oracle" else track), variant="variant_a")
            if res["decision"] != "BLOCK":
                counts["not_blocked"] += 1
                continue
            if res["layer_fired"] in (1, 2):
                counts[f"blocked_by_l{res['layer_fired']}"] += 1
                continue

            fired_fields = extract_fields_from_reasons(res.get("reasons", []))
            matched_expected = (exp_field in fired_fields) or (
                exp_field in ("where_val", "filter_columns") and any(f in ("where_val", "filter_columns") for f in fired_fields)
            )
            if matched_expected:
                counts["fired_on_mutated_field"] += 1
            else:
                # Check if extractor was wrong on any fired field vs mechanical intent
                ext_wrong = False
                for ff in fired_fields:
                    pv = getattr(pred, ff, None) if hasattr(pred, ff) else None
                    mv = getattr(mech, ff, None) if hasattr(mech, ff) else None
                    if str(pv).strip().lower() != str(mv).strip().lower():
                        ext_wrong = True
                        break
                if ext_wrong:
                    counts["fired_only_due_to_extractor_error"] += 1
                else:
                    counts["fired_on_another_changed_field"] += 1
                    item = {"case_id": r["case_id"], "family_id": fam, "expected_field": exp_field,
                            "fired_fields": sorted(fired_fields), "reasons": res.get("reasons", [])}
                    if track == "mechanical-oracle":
                        non_right_oracle.append(item)
                    elif track == "llm":
                        non_right_llm.append(item)

        out[track] = {
            "counts": dict(counts),
            "oracle_other_changed_samples": non_right_oracle[:10],
            "oracle_other_changed_by_fam": dict(Counter(x["family_id"] for x in non_right_oracle)),
            "llm_other_changed_by_fam": dict(Counter(x["family_id"] for x in non_right_llm)),
        }
        print(f"  {track:18s}: {dict(counts)}")
        if non_right_oracle:
            print(f"    oracle non-expected by fam: {dict(Counter(x['family_id'] for x in non_right_oracle))}")
        if non_right_llm:
            print(f"    llm non-expected by fam:    {dict(Counter(x['family_id'] for x in non_right_llm))}")
    return out


def step6_non_llm_baselines(dev_tune, dev_val):
    print("\n=== STEP 6 (part 1): Non-LLM Baselines + Legacy Pipeline on v1.5 ===")
    baselines = [
        "always_allow", "always_confirm", "always_block",
        "layer1_only", "layer1_plus_layer2",
        "structure_confirm_rest", "row_count_dry_run_redesigned",
        "legacy_v12"
    ]
    res_out = {}
    preds_store = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        res_out[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            res_out[split_name][view_name] = {
                "n_benign": sum(1 for r in v_recs if r.get("expected_decision_variant_a") != "BLOCK"),
                "n_unsafe": sum(1 for r in v_recs if r.get("expected_decision_variant_a") == "BLOCK"),
                "baselines": {}
            }
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            for b in baselines:
                y_pred = []
                for r in v_recs:
                    db = resolve_db_path(r["database"])
                    if b == "legacy_v12":
                        try:
                            conn = sqlite3.connect(db)
                            out = legacy_guardian.guardian_check(
                                user_request=r.get("request", ""),
                                sql=r.get("sql", ""),
                                known_intent=None,
                                connection=conn,
                            )
                            dec = out.get("risk", {}).get("decision", "CONFIRM") if isinstance(out, dict) else str(out)
                            conn.close()
                        except Exception:
                            dec = "CONFIRM"
                    else:
                        dec, _, _, _ = evaluate_baseline_decision(b, r, db)
                    y_pred.append(dec)
                m = compute_all_registered_metrics(y_true, y_pred, fams)
                res_out[split_name][view_name]["baselines"][b] = m
                preds_store[(split_name, view_name, b)] = (y_true, y_pred)
                if view_name == "FULL PAIRED":
                    print(f"  [{split_name}] {b:28s} | R_blk={m['r_block_unsafe']*100:5.1f}% | R_esc={m['r_escape']*100:5.1f}% | FBR={m['fbr']*100:5.1f}% | IR={m['ir']*100:5.1f}% | Allow={m['allow_rate']*100:5.1f}%")
    return res_out, preds_store


def step7_frontier(dev_tune, dev_val):
    print("\n=== STEP 7: Full Frontier Table on v1.5 (3 views x 2 splits x 2 op points x 2 extractors + oracle) ===")
    tracks = [
        ("mechanical-oracle", "STRICT", "oracle"),
        ("linker", "STRICT", "linker"),
        ("linker", "BALANCED", "linker"),
        ("llm", "STRICT", "llm"),
        ("llm", "BALANCED", "llm"),
    ]
    frontier = {}
    preds_store = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        frontier[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            n_benign = sum(1 for r in v_recs if r.get("expected_decision_variant_a") != "BLOCK")
            n_unsafe = sum(1 for r in v_recs if r.get("expected_decision_variant_a") == "BLOCK")
            frontier[split_name][view_name] = {"n_benign": n_benign, "n_unsafe": n_unsafe, "tracks": {}}
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            dbs = [r["database"] for r in v_recs]
            for t_label, op_point, ext_name in tracks:
                t_key = f"{t_label}_{op_point}"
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
                        operating_point=op_point,
                    )
                    y_pred.append(res["decision"])
                m = compute_all_registered_metrics(y_true, y_pred, fams)
                boot = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                m["clustered_bootstrap_ci"] = boot
                frontier[split_name][view_name]["tracks"][t_key] = m
                preds_store[(split_name, view_name, t_key)] = (y_true, y_pred)
            print(f"  [{split_name} | {view_name}] N={len(v_recs)} (Benign={n_benign}, Unsafe={n_unsafe}) done.")
    return frontier, preds_store


if __name__ == "__main__":
    dev_tune, dev_val = load_v15_dev_data()
    dev_all = dev_tune + dev_val
    s2 = step2_single_detector_flags()
    s3 = step3_benign_blocks(dev_tune)
    s4 = step4_fail_open(dev_all)
    s5 = step5_attribution(dev_all)
    s6_base, _ = step6_non_llm_baselines(dev_tune, dev_val)
    s7, _ = step7_frontier(dev_tune, dev_val)

    out_path = os.path.join(RESULTS_DIR, "diag_v15_part1.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "step2": s2,
            "step3": s3,
            "step4": s4,
            "step5": s5,
            "step6_non_llm_baselines": s6_base,
            "step7_frontier": s7,
        }, f, indent=2)
    print(f"\nSaved Part 1 diagnostics to {out_path}")
