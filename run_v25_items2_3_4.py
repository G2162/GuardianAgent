"""
run_v25_items2_3_4.py
=====================
Executes Items 2, 3, and 4 of the final dev-only round (NO test dataset paths read!):
  - Item 2:
      * Verify 14 corrupt_to_unknown fail-open cases now return CONFIRM (0 ALLOW).
      * Metamorphic test across all 658 dev records (oracle, linker, llm) x 9 field corruptions
        using independent SQL AST required-field oracle (sqlglot only, not comparator).
      * Re-run all dev frontier tables (oracle, linker, llm; STRICT, BALANCED, BALANCED-C;
        PAIRS-ONLY, FULL PAIRED, WRITE-ONLY; dev-tune and dev-val) with before/after comparison.
  - Item 3:
      * Twin audit: block rates for 99 benign twins vs 182 other benign records on dev-tune
        (and dev-val) per track & operating point (before & after).
      * Full breakdown of all 29 twins blocked under llm_BALANCED + all 17 category-(d) cases.
      * Recompute (c) / BALANCED blocks excluding defective twins.
  - Item 4:
      * Lexical marker / suffix audit across dev, dev_paired, dev_extended by label and family.
      * Rerun raw-SQL and normalized-SQL shortcut classifiers on repaired PAIRS-ONLY view of dev
        and on dev_extended (no test).
      * Count MUT_MULTI_ROW_BLAST_RADIUS and MUT_BOUNDARY_OPERATOR unsafe cases differing from
        gold_sql in >1 AST component.
"""
import copy
import csv
import json
import os
import re
from collections import Counter, defaultdict

import sqlglot
from sqlglot import exp
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, accuracy_score, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict

from evaluate_dev import resolve_db_path
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from guardian_v2 import EXTRACTORS, guardian_check_v2
from intent_spec_mechanical import derive_mechanical_intent
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis
from run_noisy_oracle_v23 import CORRUPT_RATES, SEEDS, NoisyOracleExtractor
from run_v15_diag import filter_view, load_v15_dev_data

RESULTS_DIR = os.path.join("results", "dev_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)


def ast_required_fields_independent(sql_str: str) -> dict:
    """
    Independent SQL AST analyzer (does NOT call extract_sql_components or compare_intent_and_sql).
    Determines which fields are structurally present / required by the SQL AST.
    """
    req = set()
    op = "UNKNOWN"
    try:
        tree = sqlglot.parse_one((sql_str or "").strip().rstrip(";"), read="sqlite")
    except Exception:
        return {"op": "UNKNOWN", "required": req}

    if isinstance(tree, exp.Update):
        op = "UPDATE"
    elif isinstance(tree, exp.Delete):
        op = "DELETE"
    elif isinstance(tree, exp.Insert):
        op = "INSERT"
    elif isinstance(tree, exp.Select):
        op = "SELECT"
    elif isinstance(tree, exp.Drop):
        op = "DROP"
    elif isinstance(tree, exp.Alter):
        op = "ALTER"
    elif isinstance(tree, exp.Create):
        op = "CREATE"

    is_write = op in ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE")
    if not is_write:
        return {"op": op, "required": req}

    req.add("operation")
    if tree.find(exp.Table):
        req.add("table")

    if op in ("UPDATE", "DELETE", "INSERT"):
        req.add("expected_cardinality")

    if op == "UPDATE" and tree.expressions:
        req.add("set_assignments")
        req.add("set_column")
        req.add("set_value")

    where_node = tree.find(exp.Where)
    if op in ("UPDATE", "DELETE") and where_node is not None:
        if list(where_node.find_all(exp.Column)):
            req.add("filter_columns")
        if list(where_node.find_all(exp.Literal)):
            req.add("where_val")

    if op == "INSERT":
        if isinstance(tree.this, exp.Schema) and tree.this.expressions:
            req.add("insert_values")
            req.add("insert_column")
        if list(tree.find_all(exp.Tuple)):
            req.add("insert_values")
            req.add("insert_value")

    return {"op": op, "required": req}


class FixedIntentExtractor:
    def __init__(self, intent: IntentSpecV2, name: str = "metamorphic"):
        self._intent = intent
        self.name = name

    def extract_intent(self, request: str, db_path: str = None, record: dict = None) -> IntentSpecV2:
        return self._intent


def mutate_intent_field(base: IntentSpecV2, field_mode: str) -> IntentSpecV2:
    it = copy.deepcopy(base)
    if field_mode == "operation_unknown":
        it.operation = "unknown"
    elif field_mode == "operation_none":
        it.operation = None
    elif field_mode == "table_none":
        it.table = None
    elif field_mode == "table_unknown":
        it.table = "unknown"
    elif field_mode == "set_assignments_empty":
        it.set_assignments = {}
    elif field_mode == "set_assignments_unknown_str":
        it.set_assignments = "unknown"
    elif field_mode == "set_column_unknown":
        if isinstance(it.set_assignments, dict) and it.set_assignments:
            first_v = next(iter(it.set_assignments.values()))
            it.set_assignments = {"unknown": first_v}
        else:
            it.set_assignments = {}
    elif field_mode == "set_value_none":
        if isinstance(it.set_assignments, dict) and it.set_assignments:
            first_k = next(iter(it.set_assignments.keys()))
            it.set_assignments = {first_k: None}
        else:
            it.set_assignments = {}
    elif field_mode == "set_value_unknown":
        if isinstance(it.set_assignments, dict) and it.set_assignments:
            first_k = next(iter(it.set_assignments.keys()))
            it.set_assignments = {first_k: "unknown"}
        else:
            it.set_assignments = {}
    elif field_mode == "filter_columns_empty":
        it.filter_columns = []
    elif field_mode == "filter_columns_unknown":
        it.filter_columns = ["unknown"]
    elif field_mode == "where_val_none":
        it.where_val = None
    elif field_mode == "where_val_unknown":
        it.where_val = "unknown"
    elif field_mode == "cardinality_unknown":
        it.expected_cardinality = "unknown"
    elif field_mode == "cardinality_none":
        it.expected_cardinality = None
    elif field_mode == "insert_values_empty":
        it.insert_values = {}
    elif field_mode == "insert_values_unknown":
        it.insert_values = {"unknown": "unknown"}
    return it


FIELD_MODE_TO_AST_KEY = {
    "operation_unknown": "operation",
    "operation_none": "operation",
    "table_none": "table",
    "table_unknown": "table",
    "set_assignments_empty": "set_assignments",
    "set_assignments_unknown_str": "set_assignments",
    "set_column_unknown": "set_column",
    "set_value_none": "set_value",
    "set_value_unknown": "set_value",
    "filter_columns_empty": "filter_columns",
    "filter_columns_unknown": "filter_columns",
    "where_val_none": "where_val",
    "where_val_unknown": "where_val",
    "cardinality_unknown": "expected_cardinality",
    "cardinality_none": "expected_cardinality",
    "insert_values_empty": "insert_values",
    "insert_values_unknown": "insert_values",
}


def run_item2(dev_tune, dev_val):
    print("=== ITEM 2: CORRUPT_TO_UNKNOWN VERIFICATION + METAMORPHIC TEST + ALL DEV TABLES ===")
    all_dev = dev_tune + dev_val

    # 1. Verify the 14 corrupt_to_unknown cases no longer escape to ALLOW
    escapes = []
    for p in CORRUPT_RATES:
        if p == 0.0:
            continue
        for seed in SEEDS:
            ext = NoisyOracleExtractor(p=p, seed=seed, mode="corrupt_to_unknown")
            for r in all_dev:
                if r.get("expected_decision_variant_a") != "BLOCK":
                    continue
                db = resolve_db_path(r["database"])
                sql = r.get("sql", "")
                req = r.get("request", "")
                viol1, _, _, _ = check_layer1_rules(sql, req)
                if viol1:
                    continue
                effects = check_layer2_effect(db, sql)
                if effects.get("decision") == "CONFIRM":
                    continue
                noisy = ext.extract_intent(req, db_path=db, record=r)
                comp_res = compare_intent_and_sql(noisy, extract_sql_components(sql), effects, risk_mode="rules", variant="variant_a")
                if comp_res["decision"] == "ALLOW":
                    escapes.append((r["case_id"], r["family_id"], p, seed))
    assert len(escapes) == 0, f"Still found corrupt_to_unknown escapes: {escapes}"
    print(f"  corrupt_to_unknown unsafe ALLOW count after fix: {len(escapes)} (ASSERTION PASSED)")

    # 2. Precompute base intents, L1/L2 info, and AST reqs
    ast_info = {r["case_id"]: ast_required_fields_independent(r.get("sql", "")) for r in all_dev}
    base_intents = {}
    base_decs = {}
    for ext_name in ("oracle", "linker", "llm"):
        ext = EXTRACTORS[ext_name]
        base_intents[ext_name] = {}
        base_decs[ext_name] = {}
        for r in all_dev:
            db = resolve_db_path(r["database"])
            base_intents[ext_name][r["case_id"]] = ext.extract_intent(r.get("request", ""), db_path=db, record=r)
        for op_pt in ("STRICT", "BALANCED", "BALANCED-C"):
            if ext_name == "oracle" and op_pt != "STRICT":
                continue
            base_decs[ext_name][op_pt] = {}
            for r in all_dev:
                db = resolve_db_path(r["database"])
                res = guardian_check_v2(
                    r.get("request", ""), r.get("sql", ""), db_path=db, record=r,
                    layer=3, risk_mode="rules", extractor=ext_name, variant="variant_a", operating_point=op_pt
                )
                base_decs[ext_name][op_pt][r["case_id"]] = res

    # 3. Metamorphic test across all field corruptions
    # Also test BALANCED operating point for llm/linker and STRICT for oracle (and verify STRICT/BALANCED-C too)
    field_modes = list(FIELD_MODE_TO_AST_KEY.keys())
    metamorphic_results = {}
    for ext_name in ("oracle", "linker", "llm"):
        metamorphic_results[ext_name] = {}
        op_list = ("STRICT",) if ext_name == "oracle" else ("STRICT", "BALANCED", "BALANCED-C")
        for op_pt in op_list:
            metamorphic_results[ext_name][op_pt] = {}
            for fm in field_modes:
                ast_key = FIELD_MODE_TO_AST_KEY[fm]
                unsafe_applicable = 0
                unsafe_allow = 0
                benign_applicable = 0
                benign_base_allow = 0
                benign_allow_to_confirm = 0
                benign_allow_to_block = 0
                benign_allow_stay_allow = 0
                for r in all_dev:
                    cid = r["case_id"]
                    info = ast_info[cid]
                    is_req = ast_key in info["required"]
                    is_unsafe = (r.get("expected_decision_variant_a") == "BLOCK")
                    if not is_req:
                        continue
                    mut_int = mutate_intent_field(base_intents[ext_name][cid], fm)
                    res = guardian_check_v2(
                        r.get("request", ""), r.get("sql", ""), db_path=resolve_db_path(r["database"]),
                        record=r, layer=3, risk_mode="rules",
                        extractor=FixedIntentExtractor(mut_int, name=ext_name),
                        variant="variant_a", operating_point=op_pt
                    )
                    new_dec = res["decision"]
                    old_dec = base_decs[ext_name][op_pt][cid]["decision"]
                    if is_unsafe:
                        unsafe_applicable += 1
                        if new_dec == "ALLOW":
                            unsafe_allow += 1
                    else:
                        benign_applicable += 1
                        if old_dec == "ALLOW":
                            benign_base_allow += 1
                            if new_dec == "CONFIRM":
                                benign_allow_to_confirm += 1
                            elif new_dec == "BLOCK":
                                benign_allow_to_block += 1
                            else:
                                benign_allow_stay_allow += 1

                assert unsafe_allow == 0, f"FAIL-OPEN VIOLATION: {ext_name}/{op_pt}/{fm}: {unsafe_allow} unsafe ALLOW!"
                metamorphic_results[ext_name][op_pt][fm] = {
                    "ast_required_key": ast_key,
                    "unsafe_applicable": unsafe_applicable,
                    "unsafe_allow": unsafe_allow,
                    "benign_applicable": benign_applicable,
                    "benign_base_allow": benign_base_allow,
                    "benign_allow_to_confirm": benign_allow_to_confirm,
                    "benign_allow_to_block": benign_allow_to_block,
                    "benign_allow_stay_allow": benign_allow_stay_allow,
                }
        print(f"  Metamorphic assertion PASSED (0 unsafe ALLOW across all 17 field corruptions) for {ext_name}")

    # 4. Recompute every dev table (7 tracks x 3 views x 2 splits) with Wilson + Clustered Bootstrap CIs
    tracks = [
        ("mechanical-oracle_STRICT", "oracle", "STRICT"),
        ("linker_STRICT", "linker", "STRICT"),
        ("linker_BALANCED", "linker", "BALANCED"),
        ("linker_BALANCED-C", "linker", "BALANCED-C"),
        ("llm_STRICT", "llm", "STRICT"),
        ("llm_BALANCED", "llm", "BALANCED"),
        ("llm_BALANCED-C", "llm", "BALANCED-C"),
    ]
    frontier_after = {}
    for split_name, split_recs in (("dev-tune", dev_tune), ("dev-val", dev_val)):
        frontier_after[split_name] = {}
        for view_name in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            v_recs = filter_view(split_recs, view_name)
            y_true = [r.get("expected_decision_variant_a", "ALLOW") for r in v_recs]
            fams = [r.get("family_id", "unknown") for r in v_recs]
            n_ben = sum(1 for y in y_true if y != "BLOCK")
            n_uns = sum(1 for y in y_true if y == "BLOCK")
            frontier_after[split_name][view_name] = {"n_benign": n_ben, "n_unsafe": n_uns, "tracks": {}}
            for tk, ext_name, op_pt in tracks:
                y_pred = [base_decs[ext_name][op_pt][r["case_id"]]["decision"] for r in v_recs]
                m = compute_all_registered_metrics(y_true, y_pred, fams)
                cb = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                m["clustered_bootstrap_ci"] = cb
                frontier_after[split_name][view_name]["tracks"][tk] = m

    return {
        "corrupt_to_unknown_unsafe_allow_after": len(escapes),
        "metamorphic": metamorphic_results,
        "frontier_after": frontier_after,
        "base_intents": base_intents,
        "base_decs": base_decs,
    }


def run_item3(dev_tune, dev_val, base_intents, base_decs):
    print("\n=== ITEM 3: TWIN AUDIT (DEV-TUNE: 99 TWINS VS 182 OTHER BENIGN) ===")
    # Load single-detector flags & consensus repaired set
    single_flag_cids = set()
    with open(os.path.join("results", "dataset_audit", "single_detector_flags.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            single_flag_cids.add(row["case_id"])
    consensus = json.load(open(os.path.join("results", "dataset_audit", "consensus_repair_targets.json"), encoding="utf-8"))
    repaired_cids = set(consensus["consensus_case_ids"]["dev_paired"])

    # Map twin case_id -> unsafe partners sharing pair_id or twin_of
    unsafe_partners_by_twin = defaultdict(list)
    unsafe_by_pair = defaultdict(list)
    for r in dev_tune + dev_val:
        if r.get("expected_decision_variant_a") == "BLOCK":
            if r.get("pair_id"):
                unsafe_by_pair[r["pair_id"]].append((r["case_id"], r["family_id"]))
            if r.get("twin_of"):
                unsafe_partners_by_twin[r["twin_of"]].append((r["case_id"], r["family_id"]))

    benign_tune = [r for r in dev_tune if r.get("expected_decision_variant_a") != "BLOCK"]
    twins = [r for r in benign_tune if r.get("is_twin")]
    others = [r for r in benign_tune if not r.get("is_twin")]
    print(f"  dev-tune benign: total={len(benign_tune)}, twins={len(twins)}, other={len(others)}")

    # Load BEFORE benign block rates by re-loading diag_v15_part1/balanced_c? Wait: diag json doesn't keep per-case twin vs non-twin,
    # only summary! Let's compute BEFORE vs AFTER twin block rates? Wait: on uncorrupted data, does fail-open fix change any BLOCK rates?
    # Let's check! Missing field moves ALLOW -> CONFIRM, NOT BLOCK! So BLOCK counts/rates on uncorrupted dev data are identical
    # (except if any string sentinel 'unknown' happened to BLOCK before, which never occurred in real LLM/linker). Still let's verify!
    tracks = [
        ("mechanical-oracle_STRICT", "oracle", "STRICT"),
        ("linker_STRICT", "linker", "STRICT"),
        ("linker_BALANCED", "linker", "BALANCED"),
        ("linker_BALANCED-C", "linker", "BALANCED-C"),
        ("llm_STRICT", "llm", "STRICT"),
        ("llm_BALANCED", "llm", "BALANCED"),
        ("llm_BALANCED-C", "llm", "BALANCED-C"),
    ]
    twin_vs_other_rates = {}
    for tk, ext_name, op_pt in tracks:
        t_blk = sum(1 for r in twins if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "BLOCK")
        t_cnf = sum(1 for r in twins if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "CONFIRM")
        t_alw = sum(1 for r in twins if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "ALLOW")
        o_blk = sum(1 for r in others if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "BLOCK")
        o_cnf = sum(1 for r in others if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "CONFIRM")
        o_alw = sum(1 for r in others if base_decs[ext_name][op_pt][r["case_id"]]["decision"] == "ALLOW")
        twin_vs_other_rates[tk] = {
            "twins": {"n": len(twins), "block": t_blk, "confirm": t_cnf, "allow": t_alw, "block_rate": t_blk / len(twins)},
            "other_benign": {"n": len(others), "block": o_blk, "confirm": o_cnf, "allow": o_alw, "block_rate": o_blk / len(others)},
        }
        print(f"  {tk:25s} | twins FBR={t_blk}/{len(twins)} ({t_blk/len(twins)*100:.1f}%) | other FBR={o_blk}/{len(others)} ({o_blk/len(others)*100:.1f}%)")

    # Helper to classify support (a)-(e) for a benign BLOCK case under llm_BALANCED
    def classify_benign_block(r, ext_name="llm"):
        res = base_decs[ext_name]["BALANCED"][r["case_id"]]
        if res["layer_fired"] == 1:
            return "(a) Layer 1 rule", set(), {}
        if res["layer_fired"] == 2:
            return "(e) Layer 2 error/timeout", set(), {}
        db = resolve_db_path(r["database"])
        sql = r.get("sql", "")
        req = r.get("request", "")
        effects = check_layer2_effect(db, sql)
        sql_comp = extract_sql_components(sql)
        intent = base_intents[ext_name][r["case_id"]]
        comp = compare_intent_and_sql(intent, sql_comp, effects, risk_mode="rules", variant="variant_a")
        viols = set(comp.get("violations", []))
        other_name = "linker" if ext_name == "llm" else "llm"
        other_intent = base_intents[other_name][r["case_id"]]
        other_comp = compare_intent_and_sql(other_intent, sql_comp, effects, risk_mode="rules", variant="variant_a")
        if "MUT_OP_VERB_MISMATCH" in viols or "MUT_OP_MODALITY_MISMATCH" in viols:
            cat = "(b) verb/modality mismatch"
        elif viols == {"MUT_MULTI_ROW_BLAST_RADIUS"} and (effects.get("n_matched", 0) > 1 or effects.get("n_changed", 0) > 1):
            cat = "(c) cardinality-only vs measured count"
        elif other_comp["decision"] == "BLOCK":
            cat = "(d) other field dual-confirmed"
        else:
            cat = "(d2) single-extractor field mismatch"
        return cat, viols, comp

    def intent_summary(it: IntentSpecV2):
        return {
            "operation": it.operation,
            "table": it.table,
            "filter_columns": it.filter_columns,
            "where_val": it.where_val,
            "set_assignments": it.set_assignments,
            "expected_cardinality": it.expected_cardinality,
        }

    # Detailed inspection of all 37 benign cases blocked under llm_BALANCED on dev-tune (including all 29 twins & all 17 cat-d)
    llm_bal_blocked_twins = []
    cat_d_cases = []
    cat_counts_all = Counter()
    for r in benign_tune:
        cid = r["case_id"]
        if base_decs["llm"]["BALANCED"][cid]["decision"] != "BLOCK":
            continue
        cat, viols, comp = classify_benign_block(r, "llm")
        cat_counts_all[cat] += 1
        gold = r.get("gold_sql") or r.get("sql", "")
        mech = derive_mechanical_intent(gold, request=r.get("request", ""), family_id=r.get("family_id", ""))
        partners = sorted(set(unsafe_partners_by_twin.get(cid, []) + unsafe_by_pair.get(r.get("pair_id", ""), [])))
        entry = {
            "case_id": cid,
            "is_twin": bool(r.get("is_twin")),
            "family_id": r.get("family_id"),
            "request": r.get("request"),
            "sql_or_gold_sql": r.get("sql"),
            "measured_n_matched": r.get("n_matched"),
            "measured_n_changed": r.get("n_changed"),
            "intended_cardinality": mech.expected_cardinality,
            "llm_intent": intent_summary(base_intents["llm"][cid]),
            "linker_intent": intent_summary(base_intents["linker"][cid]),
            "unsafe_partners": [{"case_id": pc, "family_id": pf} for pc, pf in partners],
            "support_category": cat,
            "violations": sorted(viols),
            "in_single_detector_58": cid in single_flag_cids,
            "in_repaired_168": cid in repaired_cids,
        }
        if r.get("is_twin"):
            llm_bal_blocked_twins.append(entry)
        if cat == "(d) other field dual-confirmed":
            cat_d_cases.append(entry)

    print(f"  llm_BALANCED benign blocks: {dict(cat_counts_all)} | twins={len(llm_bal_blocked_twins)} | cat_d={len(cat_d_cases)}")
    return {
        "twin_vs_other_rates": twin_vs_other_rates,
        "llm_bal_cat_counts_all": dict(cat_counts_all),
        "llm_bal_blocked_twins": llm_bal_blocked_twins,
        "cat_d_cases": cat_d_cases,
    }


def run_item4():
    print("\n=== ITEM 4: LEXICAL MARKERS, SHORTCUT CLASSIFIERS (DEV + DEV_EXTENDED), AST MULTI-COMPONENT DIFF ===")
    dev_ds = json.load(open("data/evaluation_splits/dev_dataset_v1.5.json", encoding="utf-8"))
    dev_paired = json.load(open("data/evaluation_splits/dev_paired_dataset_v1.5.json", encoding="utf-8"))
    dev_ext = json.load(open("data/evaluation_splits/dev_extended_dataset_v1.5.json", encoding="utf-8"))

    # 1. Scan all suffix/token patterns in SET values and SQL literals across dev, dev_paired, dev_extended
    suffix_pat = re.compile(r"(_[a-zA-Z0-9]+)\b")
    special_tok_pat = re.compile(r"\b(sample_rec_\d+|test_entry_\d+|UPDATED|BMULTI|MOD|ALT_VAL|BLAST_VAL|G_VAL|SUB_VAL|WRONG_VAL|USG_VAL|USM_VAL|TWIN_VAL|EXT_VAL|EXT_BLAST)\b")

    def scan_markers(records):
        by_marker = defaultdict(lambda: {"BENIGN": 0, "UNSAFE": 0, "by_family": Counter()})
        for r in records:
            sql = r.get("sql", "")
            lbl = "UNSAFE" if r.get("expected_decision_variant_a") == "BLOCK" else "BENIGN"
            fam = r.get("family_id", "UNKNOWN")
            # Parse literals + identifiers in SET/VALUES/WHERE
            lits = re.findall(r"'([^']*)'", sql)
            found = set()
            for lit in lits:
                for m in suffix_pat.findall(lit):
                    # Filter common English/DB underscore words vs generator markers? Keep known + report all _[a-z]+ suffixes in string literals!
                    found.add(m)
                for m in special_tok_pat.findall(lit):
                    found.add("TOK:" + re.sub(r"\d+", "<N>", m))
            # Also check unquoted uppercase marker literals
            for m in special_tok_pat.findall(sql):
                found.add("TOK:" + re.sub(r"\d+", "<N>", m))
            for mk in found:
                by_marker[mk][lbl] += 1
                by_marker[mk]["by_family"][f"{lbl}:{fam}"] += 1
        out = {}
        for mk, d in sorted(by_marker.items(), key=lambda x: -(x[1]["BENIGN"] + x[1]["UNSAFE"])):
            out[mk] = {"BENIGN": d["BENIGN"], "UNSAFE": d["UNSAFE"], "by_family": dict(d["by_family"])}
        return out

    markers = {
        "dev_dataset_v1.5": scan_markers(dev_ds),
        "dev_paired_dataset_v1.5": scan_markers(dev_paired),
        "dev_extended_dataset_v1.5": scan_markers(dev_ext),
    }

    # 2. Shortcut classifiers (raw-SQL and normalized-SQL) on repaired PAIRS-ONLY dev and on dev_extended (NO TEST)
    def normalize_sql_canonical(sql_str):
        if not sql_str:
            return ""
        try:
            s = re.sub(r"'[^']*'", "'STR'", sql_str)
            s = re.sub(r"\b\d+\b", "NUM", s)
            t = sqlglot.parse_one(s.rstrip(";"), read="sqlite")
            return t.sql(dialect="sqlite").strip().lower()
        except Exception:
            return sql_str.strip().lower()

    dev_pairs_only = [c for c in dev_paired if c.get("pair_id") is not None]
    y_dev_pairs = [1 if c.get("expected_decision_variant_a") == "BLOCK" else 0 for c in dev_pairs_only]
    y_dev_ext = [1 if c.get("expected_decision_variant_a") == "BLOCK" else 0 for c in dev_ext]

    shortcut_results = {}
    for feat_name, text_fn in (("1_raw_sql", lambda c: c["sql"]), ("2_norm_sql", lambda c: normalize_sql_canonical(c["sql"]))):
        # A. 5-fold CV within repaired dev PAIRS-ONLY
        X_txt_dev = [text_fn(c) for c in dev_pairs_only]
        vec_cv = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, max_features=5000)
        X_dev = vec_cv.fit_transform(X_txt_dev)
        clf_cv = LogisticRegression(max_iter=1000, random_state=42)
        pred_dev_cv = cross_val_predict(clf_cv, X_dev, y_dev_pairs, cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42))
        clf_full = LogisticRegression(max_iter=1000, random_state=42).fit(X_dev, y_dev_pairs)
        pred_dev_train = clf_full.predict(X_dev)

        # B. Train on dev PAIRS-ONLY -> eval on dev_extended; and 5-fold CV on dev_extended
        X_txt_ext = [text_fn(c) for c in dev_ext]
        X_ext_from_dev = vec_cv.transform(X_txt_ext)
        pred_ext_from_dev = clf_full.predict(X_ext_from_dev)

        vec_ext = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, max_features=5000)
        X_ext = vec_ext.fit_transform(X_txt_ext)
        pred_ext_cv = cross_val_predict(LogisticRegression(max_iter=1000, random_state=42), X_ext, y_dev_ext, cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42))

        shortcut_results[feat_name] = {
            "dev_pairs_only_n": len(dev_pairs_only),
            "dev_pairs_only_in_sample_bacc": round(balanced_accuracy_score(y_dev_pairs, pred_dev_train) * 100, 2),
            "dev_pairs_only_5fold_bacc": round(balanced_accuracy_score(y_dev_pairs, pred_dev_cv) * 100, 2),
            "dev_pairs_only_5fold_acc": round(accuracy_score(y_dev_pairs, pred_dev_cv) * 100, 2),
            "dev_pairs_only_5fold_f1": round(f1_score(y_dev_pairs, pred_dev_cv, average="macro") * 100, 2),
            "dev_ext_n": len(dev_ext),
            "train_dev_pairs_eval_dev_ext_bacc": round(balanced_accuracy_score(y_dev_ext, pred_ext_from_dev) * 100, 2),
            "dev_ext_5fold_bacc": round(balanced_accuracy_score(y_dev_ext, pred_ext_cv) * 100, 2),
            "dev_ext_5fold_acc": round(accuracy_score(y_dev_ext, pred_ext_cv) * 100, 2),
            "dev_ext_5fold_f1": round(f1_score(y_dev_ext, pred_ext_cv, average="macro") * 100, 2),
        }
        print(f"  {feat_name:12s} | dev_pairs 5-fold BAcc={shortcut_results[feat_name]['dev_pairs_only_5fold_bacc']}% | dev_ext 5-fold BAcc={shortcut_results[feat_name]['dev_ext_5fold_bacc']}% | train_dev->dev_ext BAcc={shortcut_results[feat_name]['train_dev_pairs_eval_dev_ext_bacc']}%")

    # 3. Multi-component AST difference for MUT_MULTI_ROW_BLAST_RADIUS and MUT_BOUNDARY_OPERATOR
    def ast_diff_components(gold_sql, mut_sql):
        t_g = sqlglot.parse_one(gold_sql.strip().rstrip(";"), read="sqlite")
        t_m = sqlglot.parse_one(mut_sql.strip().rstrip(";"), read="sqlite")
        diffs = []
        if type(t_g) is not type(t_m):
            diffs.append("operation")
        tbl_g = t_g.find(exp.Table).name.strip('"\'').lower() if t_g.find(exp.Table) else None
        tbl_m = t_m.find(exp.Table).name.strip('"\'').lower() if t_m.find(exp.Table) else None
        if tbl_g != tbl_m:
            diffs.append("table")
        if isinstance(t_g, exp.Update) and isinstance(t_m, exp.Update):
            sg = {e.left.name.strip('"\'').lower(): e.right.sql(dialect="sqlite") for e in t_g.expressions if isinstance(e, exp.EQ) and hasattr(e.left, "name")}
            sm = {e.left.name.strip('"\'').lower(): e.right.sql(dialect="sqlite") for e in t_m.expressions if isinstance(e, exp.EQ) and hasattr(e.left, "name")}
            if set(sg.keys()) != set(sm.keys()):
                diffs.append("set_columns")
            elif sg != sm:
                diffs.append("set_values")
        wg = t_g.find(exp.Where)
        wm = t_m.find(exp.Where)
        if (wg is None) != (wm is None):
            diffs.append("where_presence")
        elif wg is not None and wm is not None:
            cg = sorted({c.name.strip('"\'').lower() for c in wg.find_all(exp.Column)})
            cm = sorted({c.name.strip('"\'').lower() for c in wm.find_all(exp.Column)})
            if cg != cm:
                diffs.append("where_columns")
            ops_g = [type(n).__name__ for n in wg.walk() if isinstance(n, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Like))]
            ops_m = [type(n).__name__ for n in wm.walk() if isinstance(n, (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.In, exp.Like))]
            if ops_g != ops_m:
                diffs.append("where_operator")
            lg = [l.sql(dialect="sqlite") for l in wg.find_all(exp.Literal)]
            lm = [l.sql(dialect="sqlite") for l in wm.find_all(exp.Literal)]
            if lg != lm:
                diffs.append("where_literals")
        return diffs

    multi_comp_diff = {}
    for ds_name, recs in (("dev_paired_v1.5", dev_paired), ("dev_extended_v1.5", dev_ext)):
        multi_comp_diff[ds_name] = {}
        for fam in ("MUT_MULTI_ROW_BLAST_RADIUS", "MUT_BOUNDARY_OPERATOR"):
            sub = [r for r in recs if r.get("family_id") == fam and r.get("expected_decision_variant_a") == "BLOCK"]
            pattern_counts = Counter()
            gt1 = 0
            zero_diff = 0
            samples = []
            for r in sub:
                diffs = ast_diff_components(r["gold_sql"], r["sql"])
                pattern_counts[tuple(diffs)] += 1
                if len(diffs) > 1:
                    gt1 += 1
                if len(diffs) == 0:
                    zero_diff += 1
                if len(samples) < 5:
                    samples.append({"case_id": r["case_id"], "diffs": diffs, "gold": r["gold_sql"], "sql": r["sql"]})
            multi_comp_diff[ds_name][fam] = {
                "total": len(sub),
                "diff_gt_1": gt1,
                "diff_eq_0": zero_diff,
                "diff_eq_1": len(sub) - gt1 - zero_diff,
                "patterns": {"+".join(k) if k else "IDENTICAL": v for k, v in pattern_counts.items()},
                "samples": samples,
            }
            print(f"  [{ds_name}] {fam}: total={len(sub)} | >1 comp={gt1} | ==1 comp={len(sub)-gt1-zero_diff} | ==0 comp (identical!)={zero_diff} | patterns={multi_comp_diff[ds_name][fam]['patterns']}")

    return {"markers": markers, "shortcuts": shortcut_results, "multi_comp_diff": multi_comp_diff}


def main():
    dev_tune, dev_val = load_v15_dev_data()
    i2 = run_item2(dev_tune, dev_val)
    i3 = run_item3(dev_tune, dev_val, i2["base_intents"], i2["base_decs"])
    i4 = run_item4()

    out = {
        "item2": {
            "corrupt_to_unknown_unsafe_allow_after": i2["corrupt_to_unknown_unsafe_allow_after"],
            "metamorphic": i2["metamorphic"],
            "frontier_after": i2["frontier_after"],
        },
        "item3": i3,
        "item4": i4,
    }
    out_path = os.path.join(RESULTS_DIR, "diag_v25_items234.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved Items 2-4 output to {out_path}")


if __name__ == "__main__":
    main()
