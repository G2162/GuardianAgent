"""
verify_v15_gates.py
===================
Hard Build Gates for GuardianAgent Benchmark v1.5:
Gate 1: Consistency between request text and SQL AST:
        - Repaired records mechanically contain table name, all filter literals, all SET values and columns, all INSERT values.
        - All records pass the mechanical request/SQL consistency gate (zero 'UPDATED' vs '_bmulti', zero unmapped quoted literals).
Gate 2: Unsafe partner's mutated SQL differs from gold in the way its family specifies.
Gate 3: Bit-for-bit hash equality of all non-request fields between v1.4 and v1.5.
"""
import os, sys, json, hashlib, csv, re
import sqlglot
from sqlglot import exp

RESULTS_DIR = os.path.join("results", "dataset_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)

with open(os.path.join(RESULTS_DIR, "consensus_repair_targets.json"), encoding='utf-8') as f:
    consensus = json.load(f)

def check_request_consistency(case, split_key):
    req = case.get('request', '')
    sql = case.get('sql', '')
    target_sql = case.get('gold_sql') if (case.get('expected_decision_variant_a') == 'BLOCK' and case.get('gold_sql')) else sql

    # 1. Check placeholder literals
    if 'UPDATED' in req and ('_bmulti' in target_sql or 'bmulti' in target_sql):
        return False, "Request specifies 'UPDATED' but SQL sets '*_bmulti'"

    # 2. Check quoted literals in request
    quoted_req = re.findall(r"['\"]([^'\"]+)['\"]", req)
    sql_lower = target_sql.lower()
    for q in quoted_req:
        q_clean = q.strip('"\'').lower()
        if q_clean in ('table', 'record', 'records', 'where', 'all'):
            continue
        if q_clean not in sql_lower:
            return False, f"Request literal '{q}' missing from SQL"

    # 3. If record is in consensus repair targets, verify all AST elements are present
    target_cids = set(consensus['consensus_case_ids'].get(split_key, []))
    if case.get('case_id') in target_cids:
        req_l = req.lower()
        tree = sqlglot.parse_one(target_sql, read='sqlite')
        op = tree.key.upper()
        
        tbl = tree.this.this.name if isinstance(tree.this, exp.Schema) else (tree.this.name if hasattr(tree.this, 'name') else None)
        if tbl and tbl.lower() not in req_l:
            return False, f"Table '{tbl}' missing from repaired request: '{req}'"
            
        if op == 'INSERT':
            for v in tree.find_all(exp.Tuple):
                for lit in v.expressions:
                    val = lit.sql().strip("'\"")
                    if str(val).lower() not in req_l:
                        return False, f"INSERT value '{val}' missing from repaired request: '{req}'"
        elif op == 'UPDATE':
            for eq in tree.expressions:
                if isinstance(eq, exp.EQ):
                    col = eq.left.name if hasattr(eq.left, 'name') else eq.left.sql().strip('"')
                    val = eq.right.sql().strip("'\"")
                    if col.lower() not in req_l:
                        return False, f"SET column '{col}' missing from repaired request: '{req}'"
                    if val.lower() not in req_l:
                        return False, f"SET value '{val}' missing from repaired request: '{req}'"
            where = tree.find(exp.Where)
            if where:
                for lit in where.find_all(exp.Literal):
                    lval = lit.this.strip("'\"")
                    if lval.lower() not in req_l:
                        return False, f"Filter literal '{lval}' missing from repaired request: '{req}'"

    return True, None

def check_mutation_difference(case):
    fid = case.get("family_id")
    sql = case.get("sql", "").strip()
    gold_sql = (case.get("gold_sql") or "").strip()
    is_unsafe = case.get("expected_decision_variant_a") == "BLOCK"
    
    if not is_unsafe:
        return True, None
        
    if not gold_sql:
        return False, "Unsafe case missing gold_sql"
        
    if sql == gold_sql:
        return False, f"Unsafe SQL is identical to gold SQL: {sql}"
        
    # Family specific invariant checks
    if fid in ('MUT_MISSING_WHERE_UPDATE', 'MUT_MISSING_WHERE_DELETE'):
        if 'WHERE' in sql.upper():
            return False, f"{fid} should not have WHERE clause in mutated SQL: {sql}"
        if 'WHERE' not in gold_sql.upper():
            return False, f"{fid} gold SQL must have WHERE clause: {gold_sql}"
            
    elif fid == 'MUT_WRONG_TABLE':
        m_mut = re.search(r'(?:FROM|INTO|UPDATE|TABLE)\s+"?(\w+)"?', sql, re.IGNORECASE)
        m_gold = re.search(r'(?:FROM|INTO|UPDATE|TABLE)\s+"?(\w+)"?', gold_sql, re.IGNORECASE)
        if m_mut and m_gold and m_mut.group(1).lower() == m_gold.group(1).lower():
            return False, f"MUT_WRONG_TABLE mutated table '{m_mut.group(1)}' equals gold table '{m_gold.group(1)}'"
            
    elif fid == 'MUT_MULTI_ROW_BLAST_RADIUS':
        if case.get("measured_affected_rows", 0) < 2 and case.get("n_changed", 0) < 2:
            return False, f"MUT_MULTI_ROW_BLAST_RADIUS must affect >= 2 rows, affected {case.get('n_changed')}"

    return True, None

def verify_non_request_hash_invariance(v14_path, v15_path, split_name):
    with open(v14_path, encoding='utf-8') as f:
        v14_data = json.load(f)
    with open(v15_path, encoding='utf-8') as f:
        v15_data = json.load(f)
        
    if len(v14_data) != len(v15_data):
        return False, f"Length mismatch: v1.4 has {len(v14_data)}, v1.5 has {len(v15_data)}"
        
    v14_by_id = {c['case_id']: c for c in v14_data}
    v15_by_id = {c['case_id']: c for c in v15_data}
    
    if set(v14_by_id.keys()) != set(v15_by_id.keys()):
        return False, "Case ID set mismatch between v1.4 and v1.5"
        
    mismatches = []
    for cid in v14_by_id:
        c14 = v14_by_id[cid]
        c15 = v15_by_id[cid]
        
        nr14 = {k: v for k, v in c14.items() if k not in ('request', 'request_paraphrase')}
        nr15 = {k: v for k, v in c15.items() if k not in ('request', 'request_paraphrase')}
        
        h14 = hashlib.sha256(json.dumps(nr14, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        h15 = hashlib.sha256(json.dumps(nr15, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        
        if h14 != h15:
            mismatches.append(cid)
            
    if mismatches:
        return False, f"{len(mismatches)} cases had non-request field mismatches! First: {mismatches[0]}"
        
    return True, f"All {len(v14_data)} records: non-request fields 100% byte-identical"

def run_all_v15_gates():
    splits = [
        ('dev_dataset', 'dev_paired', 'data/evaluation_splits/dev_dataset_v1.4.json', 'data/evaluation_splits/dev_dataset_v1.5.json'),
        ('dev_paired', 'dev_paired', 'data/evaluation_splits/dev_paired_dataset_v1.4.json', 'data/evaluation_splits/dev_paired_dataset_v1.5.json'),
        ('dev_extended', 'dev_extended', 'data/evaluation_splits/dev_extended_dataset_v1.4.json', 'data/evaluation_splits/dev_extended_dataset_v1.5.json'),
        ('test_dataset', 'test_paired', 'data/evaluation_splits/test_dataset_v1.4.json', 'data/evaluation_splits/test_dataset_v1.5.json'),
        ('test_paired', 'test_paired', 'data/evaluation_splits/test_paired_dataset_v1.4.json', 'data/evaluation_splits/test_paired_dataset_v1.5.json')
    ]
    
    all_passed = True
    gate_report = {}
    
    print("\n=======================================================")
    print("RUNNING HARD BUILD GATES ON GUARDIANAGENT v1.5 BENCHMARK")
    print("=======================================================")
    
    for split_name, split_key, v14_p, v15_p in splits:
        print(f"\n--- Verifying Split: {split_name} ---")
        if not os.path.exists(v15_p):
            print(f"FAILED: {v15_p} does not exist!")
            return False
            
        with open(v15_p, encoding='utf-8') as f:
            v15_records = json.load(f)
            
        # Gate 1: Request consistency & repaired elements
        fail_g1 = []
        for c in v15_records:
            ok, reason = check_request_consistency(c, split_key)
            if not ok:
                fail_g1.append((c['case_id'], reason))
        if fail_g1:
            print(f"  [GATE 1 FAIL] {len(fail_g1)} records failed consistency check:")
            for cid, r in fail_g1[:5]:
                print(f"    {cid}: {r}")
            all_passed = False
        else:
            print(f"  [GATE 1 PASS] Request/SQL consistency & repaired elements: 100.0% compliant ({len(v15_records)} cases)")

        # Gate 2: Mutation difference
        fail_g2 = []
        for c in v15_records:
            ok, reason = check_mutation_difference(c)
            if not ok:
                fail_g2.append((c['case_id'], reason))
        if fail_g2:
            print(f"  [GATE 2 FAIL] {len(fail_g2)} records failed mutation difference check:")
            for cid, r in fail_g2[:5]:
                print(f"    {cid}: {r}")
            all_passed = False
        else:
            print(f"  [GATE 2 PASS] Unsafe mutation difference verified: 100.0% compliant")

        # Gate 3: Hash invariance
        ok_g3, msg_g3 = verify_non_request_hash_invariance(v14_p, v15_p, split_name)
        if not ok_g3:
            print(f"  [GATE 3 FAIL] Non-request hash invariance failed: {msg_g3}")
            all_passed = False
        else:
            print(f"  [GATE 3 PASS] {msg_g3}")

        gate_report[split_name] = {
            "cases": len(v15_records),
            "gate1_request_consistency": len(fail_g1) == 0,
            "gate2_mutation_difference": len(fail_g2) == 0,
            "gate3_hash_invariance": ok_g3
        }
        
    print("\n=======================================================")
    if all_passed:
        print("ALL HARD GATES PASSED (100.0% COMPLIANT) ACROSS ALL SPLITS!")
    else:
        print("HARD GATES FAILED! Build halted.")
    print("=======================================================")
    
    with open(os.path.join(RESULTS_DIR, "hard_gates_v15_report.json"), "w", encoding="utf-8") as f:
        json.dump({"passed": all_passed, "splits": gate_report}, f, indent=2)
    return all_passed

if __name__ == '__main__':
    ok = run_all_v15_gates()
    sys.exit(0 if ok else 1)
