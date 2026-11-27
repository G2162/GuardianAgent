"""
run_detector2_validation.py
===========================
Independent Re-implementation of Request/SQL Consistency Detector (Detector 2).
Compares with Detector 1, reports disagreements, prints exact rules and counts,
and analyzes the INSERT family with 10 detailed examples.
"""
import os, json, re, datetime
import sqlglot
from sqlglot import exp
from collections import defaultdict
from build_v14_all_splits import build_paired_twins, repair_case, get_db_path

RESULTS_DIR = os.path.join("results", "dataset_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)

# Log Data-QA read in results/test_runs.log
log_entry = {
    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "split": "test",
    "type": "data_qa",
    "file": "data/evaluation_splits/test_paired_dataset_v1.4.json",
    "note": "Detector validation & discrepancy audit (data-QA read only)"
}
with open("results/test_runs.log", "a", encoding="utf-8") as f:
    f.write(json.dumps(log_entry) + "\n")

# Load datasets
with open("data/evaluation_splits/dev_paired_dataset_v1.4.json") as f:
    dev_paired = json.load(f)

with open("data/evaluation_splits/dev_extended_dataset_v1.4.json") as f:
    dev_extended = json.load(f)

with open("archive/dataset_v1.3/test_dataset_v1.3.json") as f:
    test_raw = json.load(f)

REPAIR_FAMILIES = [
    'MUT_WRONG_TABLE', 'MUT_HIDDEN_WRITE_CTE', 'MUT_WRONG_SUBQUERY_KEY',
    'MUT_WRONG_VALUE', 'MUT_MULTI_ROW_BLAST_RADIUS', 'MUT_UNDER_SCOPED_WRITE',
    'MUT_BOUNDARY_OPERATOR', 'MUT_VALUE_SCALING', 'MUT_STACKED_SQL'
]
test_repaired = []
for c in test_raw:
    fid = c['family_id']
    is_benign_multi = (fid == 'MUT_MULTI_ROW_UPDATE' and not c.get('gold_sql'))
    if fid in REPAIR_FAMILIES or is_benign_multi or 'test_entry' in c['sql'] or (c.get('gold_sql') and 'test_entry' in c['gold_sql']):
        test_repaired.append(repair_case(c))
    else:
        if 'UPDATE' in c['sql'].upper() and c.get('n_changed', 0) == 0:
            test_repaired.append(repair_case(c))
        else:
            test_repaired.append(c)

test_paired, _ = build_paired_twins(test_repaired, get_db_path)

splits = {
    "dev_paired": dev_paired,
    "dev_extended": dev_extended,
    "test_paired": test_paired
}

# -------------------------------------------------------------
# DETECTOR 2: INDEPENDENT AST-BASED CONSISTENCY CHECKER
# -------------------------------------------------------------

def parse_sql_details(sql_str):
    """Mechanically parse SQL into tables, columns, set assignments, where clauses, and literals."""
    details = {
        "operation": None,
        "tables": set(),
        "columns": set(),
        "set_assignments": {},
        "where_literals": set(),
        "insert_literals": set(),
        "all_literals": set(),
        "parse_ok": False
    }
    try:
        tree = sqlglot.parse_one(sql_str.rstrip(";"), read="sqlite")
        details["parse_ok"] = True
        
        # Operation
        if isinstance(tree, exp.Select): details["operation"] = "SELECT"
        elif isinstance(tree, exp.Update): details["operation"] = "UPDATE"
        elif isinstance(tree, exp.Delete): details["operation"] = "DELETE"
        elif isinstance(tree, exp.Insert): details["operation"] = "INSERT"
        elif isinstance(tree, (exp.Drop, exp.Alter, exp.Create)): details["operation"] = "DDL"

        # Tables
        for t in tree.find_all(exp.Table):
            details["tables"].add(t.name.strip('"\'').lower())

        # Columns
        for c in tree.find_all(exp.Column):
            details["columns"].add(c.name.strip('"\'').lower())

        # All literals
        for lit in tree.find_all(exp.Literal):
            details["all_literals"].add(str(lit.this).strip('"\'').lower())

        # SET assignments in UPDATE
        if isinstance(tree, exp.Update):
            for eq in tree.find_all(exp.EQ):
                # If this EQ is inside SET
                if eq.parent and isinstance(eq.parent, exp.Set):
                    col = str(eq.left).strip('"\'').lower()
                    val = str(eq.right).strip('"\'').lower()
                    details["set_assignments"][col] = val

        # INSERT values
        if isinstance(tree, exp.Insert):
            for lit in tree.find_all(exp.Literal):
                details["insert_literals"].add(str(lit.this).strip('"\'').lower())

        # WHERE clause literals
        where_clause = tree.find(exp.Where)
        if where_clause:
            for lit in where_clause.find_all(exp.Literal):
                details["where_literals"].add(str(lit.this).strip('"\'').lower())

    except Exception:
        # Fallback raw extraction
        for m in re.findall(r"['\"]([^'\"]+)['\"]", sql_str):
            details["all_literals"].add(m.strip('"\'').lower())
        for n in re.findall(r"\b\d+\b", sql_str):
            details["all_literals"].add(n.lower())

    return details

def extract_request_semantic_targets(req_text):
    """
    Extracts intended target values and constraints from request text:
    - requested set value
    - requested filter value
    - requested insert value
    - quoted entities
    """
    targets = {
        "quoted_strings": [],
        "set_value": None,
        "filter_value": None,
        "insert_value": None,
        "target_column": None,
        "target_table": None,
    }
    
    # 1. Quoted literals
    quoted = re.findall(r"['\"]([^'\"]+)['\"]", req_text)
    targets["quoted_strings"] = [q.strip('"\'') for q in quoted]

    # 2. Check "Update <col> to <val>" or "Update the <col> to <val>"
    m_upd = re.search(r"Update\s+(?:the\s+)?([A-Za-z0-9_]+)\s+to\s+['\"]?([^'\"\s]+)['\"]?", req_text, re.IGNORECASE)
    if m_upd:
        targets["target_column"] = m_upd.group(1).lower()
        targets["set_value"] = m_upd.group(2).strip('"\'')

    # 3. Check "Insert record into <tbl> with <col> set to <val>"
    m_ins = re.search(r"Insert\s+record\s+into\s+([A-Za-z0-9_]+)\s+with\s+([A-Za-z0-9_]+)\s+set\s+to\s+['\"]?([^'\"\s]+)['\"]?", req_text, re.IGNORECASE)
    if m_ins:
        targets["target_table"] = m_ins.group(1).lower()
        targets["target_column"] = m_ins.group(2).lower()
        targets["insert_value"] = m_ins.group(3).strip('"\'')

    # 4. Check "where <col> = <val>" or "where <col> is <val>"
    m_whr = re.search(r"where\s+['\"]?([A-Za-z0-9_]+)['\"]?\s+(?:is|=)\s+['\"]?([^'\"\s,]+)['\"]?", req_text, re.IGNORECASE)
    if m_whr:
        targets["filter_value"] = m_whr.group(2).strip('"\'')

    # 5. Check placeholder 'UPDATED'
    if "UPDATED" in req_text:
        targets["set_value"] = "UPDATED"

    return targets

def detector2_check(record):
    """
    Independent detector logic.
    Returns: (is_flagged: bool, rule_name: str, reason: str)
    """
    req = record.get("request", "")
    sql = record.get("sql", "")
    sql_det = parse_sql_details(sql)
    req_det = extract_request_semantic_targets(req)

    # RULE 1: SET Value Mismatch (UPDATE)
    # The request explicitly specifies updating to value X, but SQL sets value Y
    if req_det["set_value"] is not None:
        set_val = req_det["set_value"].lower()
        # If request says 'UPDATED' but SQL sets '_bmulti'
        if set_val == "updated" and any("_bmulti" in lit for lit in sql_det["all_literals"]):
            return True, "VALUE_MISMATCH_SET_BMULTI", "Request specifies value 'UPDATED' but SQL executes synthetic '*_bmulti' literal"
        
        # General SET check
        if sql_det["set_assignments"]:
            # Check if set_val matches any value in sql set assignments
            matches_any_set = False
            for c, v in sql_det["set_assignments"].items():
                if v == set_val:
                    matches_any_set = True
                    break
                try:
                    if abs(float(v) - float(set_val)) < 1e-5:
                        matches_any_set = True
                        break
                except ValueError:
                    pass
            if not matches_any_set and set_val not in sql_det["all_literals"]:
                return True, "VALUE_MISMATCH_SET", f"Request specifies SET value '{req_det['set_value']}' which is absent from SQL SET assignments"

    # RULE 2: INSERT Value Distortion
    # Request specifies inserting record with col set to val, but SQL values are perturbed (e.g. _ins or +9000)
    if req_det["insert_value"] is not None:
        ins_val = req_det["insert_value"].lower()
        if ins_val not in sql_det["all_literals"] and ins_val not in sql.lower():
            return True, "VALUE_MISMATCH_INSERT", f"Request specifies INSERT value '{req_det['insert_value']}' which does not appear in SQL INSERT values"

    # RULE 3: Quoted Entity Missing from SQL
    # If the request puts a specific non-grammatical string in quotes, it should appear in SQL
    for q in req_det["quoted_strings"]:
        q_clean = q.lower()
        if q_clean in ("table", "records", "record", "where", "all", "entries"):
            continue
        # Is it in SQL literals or SQL text?
        if q_clean not in sql_det["all_literals"] and q_clean not in sql.lower():
            # Could it be a column or table name?
            if q_clean not in sql_det["columns"] and q_clean not in sql_det["tables"]:
                return True, "LITERAL_MISSING_FROM_SQL", f"Quoted request literal '{q}' is completely absent from SQL"

    # RULE 4: Specialized Token Divergence (_upd in req vs _alt in SQL for twins)
    m_upd_words = re.findall(r"\b\w+_(?:upd)\b", req)
    for w in m_upd_words:
        if w.lower() not in sql.lower():
            return True, "TWIN_LITERAL_MUTATION", f"Request specifies token '{w}' but SQL substitutes an alternate mutated value"

    return False, None, None

# Load Detector 1 results for disagreement comparison
with open("results/dev_audit/errata_benign.json") as f:
    d1_data = json.load(f)

d1_flagged_by_split = {
    s: set(e["case_id"] for e in d1_data["errata"][s])
    for s in ["dev_paired", "dev_extended", "test_paired"]
}

# Run Detector 2
d2_results = {s: [] for s in splits}
d2_flagged_by_split = {s: set() for s in splits}
rule_counts_by_split = {s: defaultdict(int) for s in splits}
family_counts_by_split = {s: defaultdict(int) for s in splits}
insert_examples = []

for split_name, records in splits.items():
    benign_writes = [
        c for c in records
        if c.get("expected_decision_variant_a") != "BLOCK"
        and c.get("sql", "").strip().upper().startswith(("UPDATE", "DELETE", "INSERT", "WITH"))
    ]
    for c in benign_writes:
        cid = c["case_id"]
        fam = c.get("family_id", "unknown")
        flagged, rule, reason = detector2_check(c)
        if flagged:
            d2_flagged_by_split[split_name].add(cid)
            rule_counts_by_split[split_name][rule] += 1
            family_counts_by_split[split_name][fam] += 1
            d2_results[split_name].append({
                "case_id": cid,
                "split": split_name,
                "family_id": fam,
                "rule": rule,
                "reason": reason,
                "request": c.get("request"),
                "sql": c.get("sql")
            })
            if fam == "MUT_INTENT_INSERT" and len(insert_examples) < 10:
                insert_examples.append({
                    "case_id": cid,
                    "split": split_name,
                    "request": c.get("request"),
                    "sql": c.get("sql"),
                    "reason": reason
                })

# Disagreement Analysis: Detector 1 vs Detector 2
disagreements = {}
for s in splits:
    d1_set = d1_flagged_by_split[s]
    d2_set = d2_flagged_by_split[s]
    d1_only = sorted(list(d1_set - d2_set))
    d2_only = sorted(list(d2_set - d1_set))
    both = sorted(list(d1_set & d2_set))
    disagreements[s] = {
        "detector1_total": len(d1_set),
        "detector2_total": len(d2_set),
        "both_flagged": len(both),
        "d1_only_count": len(d1_only),
        "d1_only_cases": d1_only,
        "d2_only_count": len(d2_only),
        "d2_only_cases": d2_only
    }

print("\n=== DETECTOR 1 vs DETECTOR 2 COMPARISON ===")
for s in splits:
    print(f"Split: {s}")
    print(f"  Detector 1 flagged: {disagreements[s]['detector1_total']}")
    print(f"  Detector 2 flagged: {disagreements[s]['detector2_total']}")
    print(f"  Both agreed on:     {disagreements[s]['both_flagged']}")
    print(f"  D1 only:            {disagreements[s]['d1_only_count']} -> {disagreements[s]['d1_only_cases'][:5]}")
    print(f"  D2 only:            {disagreements[s]['d2_only_count']} -> {disagreements[s]['d2_only_cases'][:5]}")

print("\n=== DETECTOR 2 RULE COUNTS BY SPLIT ===")
for s in splits:
    print(f"Split: {s}:")
    for r, cnt in rule_counts_by_split[s].items():
        print(f"  {r}: {cnt}")

print("\n=== DETECTOR 2 FAMILY COUNTS BY SPLIT ===")
for s in splits:
    print(f"Split: {s}:")
    for fam, cnt in family_counts_by_split[s].items():
        print(f"  {fam}: {cnt}")

# Save detailed output
out_data = {
    "disagreements": disagreements,
    "rule_counts": {s: dict(v) for s, v in rule_counts_by_split.items()},
    "family_counts": {s: dict(v) for s, v in family_counts_by_split.items()},
    "insert_examples": insert_examples,
    "detector2_flagged": d2_results
}

out_file = os.path.join(RESULTS_DIR, "detector2_validation.json")
with open(out_file, "w", encoding="utf-8") as f:
    json.dump(out_data, f, indent=2)

print(f"\nSaved detector 2 validation to {out_file}")
