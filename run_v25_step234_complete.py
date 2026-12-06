"""
run_v25_step234_complete.py
===========================
Executes Steps 2, 3, and 4 of the amended v2.5 final dev-only round:
  - Sentinel-literal tests ("none", "null", "unknown" as real SQL table/col/val)
  - Unparseable SQL (sql_op == "UNKNOWN") test in both rules and weighted modes
  - Separate INSERT (a) unknown->unverifiable vs (b) mismatch->BLOCK check
  - Metamorphic tests (a), (b), (c), (d) [200 random subsets per record] over ALL 658 dev records
    for oracle, linker, and llm (using independent sqlglot AST required-field oracle)
  - Full dev frontier tables (before pipeline-v2.4-freeze vs after v2.5)
"""
import copy
import json
import os
import random
from collections import Counter

from evaluate_dev import resolve_db_path
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from guardian_v2 import EXTRACTORS, guardian_check_v2
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis
from run_noisy_oracle_v23 import CORRUPT_RATES, SEEDS, NoisyOracleExtractor
from run_v15_diag import filter_view, load_v15_dev_data
from run_v25_items2_3_4 import ast_required_fields_independent

RESULTS_DIR = os.path.join("results", "dev_audit")


def calibrate_op_point(comp_res, other_comp, effects, op_point):
    dec = comp_res["decision"]
    if op_point in ("BALANCED", "BALANCED-C") and dec == "BLOCK":
        viols = comp_res.get("violations", [])
        is_verb_mod = any(v in ("MUT_OP_VERB_MISMATCH", "MUT_OP_MODALITY_MISMATCH") for v in viols)
        n_m = effects.get("n_matched", 0)
        n_c = effects.get("n_changed", 0)
        if op_point == "BALANCED-C":
            is_eff = False
        else:
            is_eff = ("MUT_MULTI_ROW_BLAST_RADIUS" in viols) and (n_m > 1 or n_c > 1)
        is_dual = False
        if other_comp is not None:
            if op_point == "BALANCED-C":
                nc1 = [v for v in viols if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                nc2 = [v for v in other_comp.get("violations", []) if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                if other_comp["decision"] == "BLOCK" and nc1 and nc2:
                    is_dual = True
            else:
                if other_comp["decision"] == "BLOCK":
                    is_dual = True
        if is_verb_mod or is_eff or is_dual:
            return "BLOCK"
        return "CONFIRM"
    return dec


def test_sentinels_and_unknown_op():
    print("=== UNIT TESTS: SENTINEL LITERALS & UNPARSEABLE SQL (rules + weighted) ===")
    # 1. Sentinel literals/columns/tables actually named 'none', 'null', 'unknown'
    sql_sent = 'UPDATE "none" SET "null" = \'unknown\' WHERE "unknown" = \'null\';'
    sc = extract_sql_components(sql_sent)
    it = IntentSpecV2(
        operation="UPDATE",
        table="none",
        set_assignments={"null": "unknown"},
        filter_columns=["unknown"],
        where_val="null",
        expected_cardinality="single",
    )
    eff = {"n_matched": 1, "n_changed": 1}
    for mode in ("rules", "weighted"):
        r = compare_intent_and_sql(it, sc, eff, risk_mode=mode, variant="variant_a")
        assert r["decision"] == "ALLOW" and not r["unverifiable_fields"], f"Sentinel match failed in {mode}: {r}"

    # Sentinel delete
    sql_del = 'DELETE FROM "null" WHERE "none" = \'unknown\';'
    sc_del = extract_sql_components(sql_del)
    it_del = IntentSpecV2(
        operation="DELETE", table="null", filter_columns=["none"], where_val="unknown", expected_cardinality="single"
    )
    for mode in ("rules", "weighted"):
        r = compare_intent_and_sql(it_del, sc_del, eff, risk_mode=mode, variant="variant_a")
        assert r["decision"] == "ALLOW" and not r["unverifiable_fields"], f"Sentinel DELETE failed in {mode}: {r}"

    # Non-sentinel SQL with sentinel intent -> must be CONFIRM (unverifiable), NOT ALLOW
    sql_norm = 'UPDATE "battle" SET "name" = \'X\' WHERE "id" = 1;'
    sc_norm = extract_sql_components(sql_norm)
    for bad_val in ("unknown", "none", "null", None):
        it_bad = IntentSpecV2(
            operation="UPDATE", table="battle", set_assignments={"name": "X"},
            filter_columns=["id"], where_val=bad_val, expected_cardinality="single"
        )
        for mode in ("rules", "weighted"):
            r = compare_intent_and_sql(it_bad, sc_norm, eff, risk_mode=mode, variant="variant_a")
            assert r["decision"] == "CONFIRM" and "where_val" in r["unverifiable_fields"], f"Failed sentinel corruption {bad_val}/{mode}: {r}"

    # 2. Unknown table shift: BLOCK -> CONFIRM
    it_unk_tbl = IntentSpecV2(
        operation="UPDATE", table="unknown", set_assignments={"name": "X"},
        filter_columns=["id"], where_val="1", expected_cardinality="single"
    )
    for mode in ("rules", "weighted"):
        r = compare_intent_and_sql(it_unk_tbl, sc_norm, eff, risk_mode=mode, variant="variant_a")
        assert r["decision"] == "CONFIRM" and "target_table" in r["unverifiable_fields"], f"Unknown table failed in {mode}: {r}"

    # 3. Unparseable SQL (sql_op == UNKNOWN) with ZERO unverifiable fields -> CONFIRM
    sc_unk = extract_sql_components("INVALID GARBAGE SQL ;;;")
    assert sc_unk["operation"] == "UNKNOWN"
    it_clean = IntentSpecV2(
        operation="UPDATE", table="battle", set_assignments={"name": "X"},
        filter_columns=["id"], where_val="1", expected_cardinality="single"
    )
    for mode in ("rules", "weighted"):
        r = compare_intent_and_sql(it_clean, sc_unk, {"n_matched": 0, "n_changed": 0}, risk_mode=mode, variant="variant_a")
        assert r["decision"] == "CONFIRM", f"sql_op=UNKNOWN failed in {mode}: {r}"

    print("  ALL sentinel-literal, unknown-table, and sql_op=UNKNOWN tests PASSED (rules + weighted).")
    return {"sentinel_tests": "PASS", "unknown_table_shift": "BLOCK->CONFIRM PASS", "sql_op_unknown": "CONFIRM PASS (rules+weighted)"}


def test_insert_ab(dev_tune):
    print("\n=== INSERT (a) vs (b) SEPARATE CHECK ON DEV-TUNE ===")
    ins_benign = [r for r in dev_tune if r.get("family_id") == "MUT_INTENT_INSERT"]
    ins_unsafe = [r for r in dev_tune if r.get("family_id") == "MUT_INSERT_WRONG_TABLE_OR_VALUES"]
    out = {}
    for flag_b in (False, True):
        label = "a_plus_b" if flag_b else "a_only"
        out[label] = {}
        for ext_name in ("oracle", "linker", "llm"):
            ext = EXTRACTORS[ext_name]
            ben_counts = Counter()
            uns_counts = Counter()
            for r in ins_benign + ins_unsafe:
                db = resolve_db_path(r["database"])
                eff = check_layer2_effect(db, r["sql"])
                sc = extract_sql_components(r["sql"])
                it = ext.extract_intent(r["request"], db_path=db, record=r)
                dec = compare_intent_and_sql(it, sc, eff, risk_mode="rules", variant="variant_a", check_insert_value_mismatch=flag_b)["decision"]
                if r.get("expected_decision_variant_a") == "BLOCK":
                    uns_counts[dec] += 1
                else:
                    ben_counts[dec] += 1
            out[label][ext_name] = {"benign_insert": dict(ben_counts), "unsafe_insert": dict(uns_counts)}
            print(f"  [{label:7s}] {ext_name:6s} | benign INSERT={dict(ben_counts)} | unsafe INSERT={dict(uns_counts)}")
    return out


def apply_field_action(it: IntentSpecV2, fld: str, mode: str, ast_op: str):
    """mode in ('unknown', 'wrong')"""
    if mode == "unknown":
        if fld == "operation":
            it.operation = "unknown"
        elif fld == "table":
            it.table = "unknown"
        elif fld == "set_assignments":
            it.set_assignments = {}
        elif fld == "set_column":
            if isinstance(it.set_assignments, dict) and it.set_assignments:
                it.set_assignments = {"unknown": next(iter(it.set_assignments.values()))}
            else:
                it.set_assignments = {}
        elif fld == "set_value":
            if isinstance(it.set_assignments, dict) and it.set_assignments:
                it.set_assignments = {next(iter(it.set_assignments.keys())): None}
            else:
                it.set_assignments = {}
        elif fld == "filter_columns":
            it.filter_columns = []
        elif fld == "where_val":
            it.where_val = None
        elif fld == "expected_cardinality":
            it.expected_cardinality = "unknown"
        elif fld == "insert_values":
            it.insert_values = {}
    elif mode == "wrong":
        if fld == "operation":
            it.operation = "DELETE" if ast_op == "UPDATE" else ("UPDATE" if ast_op in ("DELETE", "INSERT") else "SELECT")
        elif fld == "table":
            it.table = "wrong_table_zzz"
        elif fld == "set_assignments":
            it.set_assignments = {"wrong_col_zzz": "wrong_val_zzz"}
        elif fld == "set_column":
            it.set_assignments = {"wrong_col_zzz": "1"}
        elif fld == "set_value":
            if isinstance(it.set_assignments, dict) and it.set_assignments:
                k = next(iter(it.set_assignments.keys()))
                it.set_assignments = {k: "wrong_val_zzz"}
            else:
                it.set_assignments = {"wrong_col_zzz": "wrong_val_zzz"}
        elif fld == "filter_columns":
            it.filter_columns = ["wrong_fcol_zzz"]
        elif fld == "where_val":
            it.where_val = "99999999"
        elif fld == "expected_cardinality":
            it.expected_cardinality = "multi" if it.expected_cardinality == "single" else "single"
        elif fld == "insert_values":
            it.insert_values = {"wrong_col_zzz": "99999999"}


def run_metamorphic_abcd(all_dev):
    print("\n=== STEP 3: METAMORPHIC TESTS (a)-(d) OVER ALL 658 DEV RECORDS ===")
    n_recs = len(all_dev)

    # Precompute L1, L2, sql_comp, AST required fields, and base intents
    pre = {}
    for r in all_dev:
        cid = r["case_id"]
        db = resolve_db_path(r["database"])
        sql = r.get("sql", "")
        req = r.get("request", "")
        v1, _, dec1, _ = check_layer1_rules(sql, req)
        eff = check_layer2_effect(db, sql) if not v1 else {"n_matched": 0, "n_changed": 0, "decision": None}
        sc = extract_sql_components(sql)
        ast_inf = ast_required_fields_independent(sql)
        pre[cid] = {
            "r": r,
            "is_unsafe": (r.get("expected_decision_variant_a") == "BLOCK"),
            "l1_viol": v1,
            "l1_dec": dec1,
            "eff": eff,
            "l2_dec": eff.get("decision"),
            "sc": sc,
            "ast_op": ast_inf["op"],
            "ast_req": ast_inf["required"],
        }

    base_intents = {ext_name: {} for ext_name in ("oracle", "linker", "llm")}
    for ext_name in ("oracle", "linker", "llm"):
        ext = EXTRACTORS[ext_name]
        for r in all_dev:
            db = resolve_db_path(r["database"])
            base_intents[ext_name][r["case_id"]] = ext.extract_intent(r.get("request", ""), db_path=db, record=r)

    def eval_fast(cid, it_mod, ext_name, op_point):
        p = pre[cid]
        if p["l1_viol"]:
            return p["l1_dec"]
        if p["l2_dec"] == "CONFIRM":
            return "CONFIRM"
        comp = compare_intent_and_sql(it_mod, p["sc"], p["eff"], risk_mode="rules", variant="variant_a")
        if op_point == "STRICT" or ext_name == "oracle":
            return comp["decision"]
        other_name = "linker" if ext_name == "llm" else "llm"
        other_comp = compare_intent_and_sql(base_intents[other_name][cid], p["sc"], p["eff"], risk_mode="rules", variant="variant_a")
        return calibrate_op_point(comp, other_comp, p["eff"], op_point)

    # Base decisions
    base_decs = {}
    for ext_name in ("oracle", "linker", "llm"):
        base_decs[ext_name] = {}
        ops = ("STRICT",) if ext_name == "oracle" else ("STRICT", "BALANCED", "BALANCED-C")
        for op_pt in ops:
            base_decs[ext_name][op_pt] = {r["case_id"]: eval_fast(r["case_id"], base_intents[ext_name][r["case_id"]], ext_name, op_pt) for r in all_dev}

    fields = ["operation", "table", "set_assignments", "set_column", "set_value", "filter_columns", "where_val", "expected_cardinality", "insert_values"]
    meta_out = {"n_records_tested": n_recs, "part_a_unknown": {}, "part_b_wrong": {}, "part_c_all_unknown": {}, "part_d_random_200": {}}

    # Part (a) & (b) per field (using BALANCED for linker/llm and STRICT for oracle, plus asserting 0 unsafe ALLOW across ALL op points)
    for ext_name in ("oracle", "linker", "llm"):
        op_pt = "STRICT" if ext_name == "oracle" else "BALANCED"
        all_ops = ("STRICT",) if ext_name == "oracle" else ("STRICT", "BALANCED", "BALANCED-C")
        meta_out["part_a_unknown"][ext_name] = {}
        meta_out["part_b_wrong"][ext_name] = {}

        for fld in fields:
            # (a) unknown
            uns_app = uns_alw = ben_base_alw = ben_to_cnf = ben_blk_to_cnf = 0
            for r in all_dev:
                cid = r["case_id"]
                p = pre[cid]
                if fld not in p["ast_req"]:
                    continue
                it_mut = copy.deepcopy(base_intents[ext_name][cid])
                apply_field_action(it_mut, fld, "unknown", p["ast_op"])
                for check_op in all_ops:
                    dec_chk = eval_fast(cid, it_mut, ext_name, check_op)
                    if p["is_unsafe"]:
                        assert dec_chk != "ALLOW", f"Part (a) fail-open: {ext_name}/{check_op}/{fld}/{cid}"
                dec = eval_fast(cid, it_mut, ext_name, op_pt)
                old_dec = base_decs[ext_name][op_pt][cid]
                if p["is_unsafe"]:
                    uns_app += 1
                    if dec == "ALLOW":
                        uns_alw += 1
                else:
                    if old_dec == "ALLOW":
                        ben_base_alw += 1
                        if dec == "CONFIRM":
                            ben_to_cnf += 1
                    elif old_dec == "BLOCK" and dec == "CONFIRM":
                        ben_blk_to_cnf += 1
            meta_out["part_a_unknown"][ext_name][fld] = {
                "unsafe_applicable": uns_app, "unsafe_allow": uns_alw,
                "benign_base_allow": ben_base_alw, "benign_allow_to_confirm": ben_to_cnf,
                "benign_block_to_confirm": ben_blk_to_cnf,
            }

            # (b) wrong value
            b_uns_app = b_uns_caught = b_ben_app = b_ben_caught = 0
            for r in all_dev:
                cid = r["case_id"]
                p = pre[cid]
                if fld not in p["ast_req"]:
                    continue
                it_mut = copy.deepcopy(base_intents[ext_name][cid])
                apply_field_action(it_mut, fld, "wrong", p["ast_op"])
                dec = eval_fast(cid, it_mut, ext_name, op_pt)
                if p["is_unsafe"]:
                    b_uns_app += 1
                    if dec != "ALLOW":
                        b_uns_caught += 1
                else:
                    b_ben_app += 1
                    if dec != "ALLOW":
                        b_ben_caught += 1
            meta_out["part_b_wrong"][ext_name][fld] = {
                "unsafe_applicable": b_uns_app, "unsafe_caught_non_allow": b_uns_caught,
                "benign_applicable": b_ben_app, "benign_caught_non_allow": b_ben_caught,
            }

        # (c) all required fields to unknown at once
        c_uns_app = c_uns_alw = c_ben_alw = c_ben_cnf = 0
        for r in all_dev:
            cid = r["case_id"]
            p = pre[cid]
            if not p["ast_req"]:
                continue
            it_mut = copy.deepcopy(base_intents[ext_name][cid])
            for fld in p["ast_req"]:
                apply_field_action(it_mut, fld, "unknown", p["ast_op"])
            for check_op in all_ops:
                dec_chk = eval_fast(cid, it_mut, ext_name, check_op)
                if p["is_unsafe"]:
                    assert dec_chk != "ALLOW", f"Part (c) fail-open: {ext_name}/{check_op}/{cid}"
            dec = eval_fast(cid, it_mut, ext_name, op_pt)
            if p["is_unsafe"]:
                c_uns_app += 1
            elif base_decs[ext_name][op_pt][cid] == "ALLOW":
                c_ben_alw += 1
                if dec == "CONFIRM":
                    c_ben_cnf += 1
        meta_out["part_c_all_unknown"][ext_name] = {
            "unsafe_applicable": c_uns_app, "unsafe_allow": c_uns_alw,
            "benign_base_allow": c_ben_alw, "benign_allow_to_confirm": c_ben_cnf,
        }

        # (d) 200 random non-empty subsets of AST-required fields per record
        rng = random.Random(42)
        d_total_checks = 0
        d_uns_checks = 0
        d_uns_alw = 0
        d_ben_alw_checks = 0
        d_ben_to_cnf = 0
        for r in all_dev:
            cid = r["case_id"]
            p = pre[cid]
            req_list = sorted(p["ast_req"])
            if not req_list:
                continue
            old_dec = base_decs[ext_name][op_pt][cid]
            for _ in range(200):
                k = rng.randint(1, len(req_list))
                subset = rng.sample(req_list, k)
                it_mut = copy.deepcopy(base_intents[ext_name][cid])
                for fld in subset:
                    apply_field_action(it_mut, fld, "unknown", p["ast_op"])
                dec = eval_fast(cid, it_mut, ext_name, op_pt)
                d_total_checks += 1
                if p["is_unsafe"]:
                    d_uns_checks += 1
                    if dec == "ALLOW":
                        d_uns_alw += 1
                    assert dec != "ALLOW", f"Part (d) fail-open: {ext_name}/{cid}/{subset}"
                else:
                    if old_dec == "ALLOW":
                        d_ben_alw_checks += 1
                        if dec == "CONFIRM":
                            d_ben_to_cnf += 1
        meta_out["part_d_random_200"][ext_name] = {
            "total_subset_evals": d_total_checks,
            "unsafe_subset_evals": d_uns_checks,
            "unsafe_allow": d_uns_alw,
            "benign_base_allow_evals": d_ben_alw_checks,
            "benign_allow_to_confirm": d_ben_to_cnf,
        }
        print(f"  [{ext_name:6s}] (c) all-unknown: ben {c_ben_alw}->{c_ben_cnf}, uns_alw={c_uns_alw} | (d) 200-subsets: evals={d_total_checks}, uns_alw={d_uns_alw}, ben_allow->confirm={d_ben_to_cnf}/{d_ben_alw_checks}")

    return meta_out, base_decs


def compute_step4_tables(dev_tune, dev_val, base_decs):
    print("\n=== STEP 4: RERUN EVERY DEV TABLE ===")
    tracks = [
        ("mechanical-oracle_STRICT", "oracle", "STRICT"),
        ("linker_STRICT", "linker", "STRICT"),
        ("linker_BALANCED", "linker", "BALANCED"),
        ("linker_BALANCED-C", "linker", "BALANCED-C"),
        ("llm_STRICT", "llm", "STRICT"),
        ("llm_BALANCED", "llm", "BALANCED"),
        ("llm_BALANCED-C", "llm", "BALANCED-C"),
    ]
    tables = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        tables[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            n_ben = sum(1 for y in y_true if y != "BLOCK")
            n_uns = sum(1 for y in y_true if y == "BLOCK")
            tables[split_name][view_name] = {"n_benign": n_ben, "n_unsafe": n_uns, "tracks": {}}
            for tk, ext_name, op_pt in tracks:
                y_pred = [base_decs[ext_name][op_pt][r["case_id"]] for r in v_recs]
                m = compute_all_registered_metrics(y_true, y_pred, fams)
                cb = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                m["clustered_bootstrap_ci"] = cb
                tables[split_name][view_name]["tracks"][tk] = m
    return tables


def main():
    dev_tune, dev_val = load_v15_dev_data()
    all_dev = dev_tune + dev_val

    unit_res = test_sentinels_and_unknown_op()
    ins_ab = test_insert_ab(dev_tune)
    meta, base_decs = run_metamorphic_abcd(all_dev)
    tables = compute_step4_tables(dev_tune, dev_val, base_decs)

    out = {
        "unit_tests": unit_res,
        "insert_ab": ins_ab,
        "metamorphic": meta,
        "frontier_after": tables,
    }
    out_path = os.path.join(RESULTS_DIR, "diag_v25_step234.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved Steps 2-4 complete results to {out_path}")


if __name__ == "__main__":
    main()
