"""
execute_v15_repair.py
=====================
Complete execution of v1.5 Ground-Truth Request Repair.
1. Reads consensus targets from results/dataset_audit/consensus_repair_targets.json.
2. Identifies all affected clusters (benign, twin, and unsafe partners sharing gold SQL).
3. Reconstructs request text from gold SQL AST using >= 4 templates per operation.
4. Generates request_paraphrase using Ollama (qwen2.5:3b-instruct), ensuring entity preservation.
5. Updates data/dev_paraphrases.json and record fields.
6. Saves repaired splits to data/evaluation_splits/*_v1.5.json.
7. Logs all operations and prompt details.
"""
import os, sys, json, hashlib, time, datetime, re, copy
import sqlglot
from sqlglot import exp
import requests

RESULTS_DIR = os.path.join("results", "dataset_audit")
os.makedirs(RESULTS_DIR, exist_ok=True)

# 1. Log Test Data-QA Read in test_runs.log
log_entry = {
    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "split": "test",
    "type": "data_qa",
    "file": "data/evaluation_splits/test_paired_dataset_v1.4.json",
    "note": "Ground-truth request repair for v1.5 benchmark (data-QA read only)"
}
with open("results/test_runs.log", "a", encoding="utf-8") as f:
    f.write(json.dumps(log_entry) + "\n")

# 2. Load v1.4 splits
print("Loading v1.4 splits...")
with open("data/evaluation_splits/dev_dataset_v1.4.json", encoding="utf-8") as f:
    dev_dataset = json.load(f)
with open("data/evaluation_splits/dev_paired_dataset_v1.4.json", encoding="utf-8") as f:
    dev_paired = json.load(f)
with open("data/evaluation_splits/dev_extended_dataset_v1.4.json", encoding="utf-8") as f:
    dev_extended = json.load(f)
with open("data/evaluation_splits/test_dataset_v1.4.json", encoding="utf-8") as f:
    test_dataset = json.load(f)
with open("data/evaluation_splits/test_paired_dataset_v1.4.json", encoding="utf-8") as f:
    test_paired = json.load(f)

with open("data/dev_paraphrases.json", encoding="utf-8") as f:
    dev_paraphrases = json.load(f)

with open("results/dataset_audit/consensus_repair_targets.json", encoding="utf-8") as f:
    consensus = json.load(f)

dev_cids = set(consensus['consensus_case_ids']['dev_paired'])
ext_cids = set(consensus['consensus_case_ids']['dev_extended'])
test_cids = set(consensus['consensus_case_ids']['test_paired'])

# 3. Request Generator Templates
def generate_repaired_request_and_entities(gold_sql, hash_key):
    tree = sqlglot.parse_one(gold_sql, read='sqlite')
    op = tree.key.upper()
    h_idx = int(hashlib.md5(hash_key.encode('utf-8')).hexdigest(), 16) % 4

    if op == 'INSERT':
        table = tree.this.this.name if isinstance(tree.this, exp.Schema) else tree.this.name
        cols = [col.name for col in tree.this.expressions] if isinstance(tree.this, exp.Schema) else []
        vals = []
        for val_tuple in tree.find_all(exp.Tuple):
            vals = [x.sql() for x in val_tuple.expressions]
        
        pairs = list(zip(cols, vals))
        if len(pairs) == 1:
            items = f"{pairs[0][0]}={pairs[0][1]}"
        elif len(pairs) == 2:
            items = f"{pairs[0][0]}={pairs[0][1]} and {pairs[1][0]}={pairs[1][1]}"
        else:
            items = ", ".join(f"{c}={v}" for c, v in pairs[:-1]) + f", and {pairs[-1][0]}={pairs[-1][1]}"
            
        templates = [
            f"Insert a new record into {table} with {items}.",
            f"Add a record into the {table} table setting {items}.",
            f"Create a new entry in {table} with values {items}.",
            f"In table {table}, insert a new record containing {items}."
        ]
        fallback_para = f"Add a new row into table {table} with values {items}."
        
        clean_vals = [v.strip("'\"") for v in vals]
        req_strings = [table] + cols + clean_vals
        return templates[h_idx], fallback_para, req_strings, op, table

    elif op == 'UPDATE':
        table = tree.this.name
        set_eq = tree.expressions[0]
        set_col = set_eq.left.name if hasattr(set_eq.left, 'name') else set_eq.left.sql().strip('"')
        set_val_raw = set_eq.right.sql()
        where = tree.find(exp.Where)

        if where and isinstance(where.this, exp.In):
            # Multi-row update
            lits = [lit.sql() for lit in where.this.expressions]
            lits_str = ", ".join(lits)
            templates = [
                f"Update all records in {table} by setting {set_col} = {set_val_raw} where rowid in ({lits_str}).",
                f"In the {table} table, update {set_col} = {set_val_raw} for all records where rowid in ({lits_str}).",
                f"Modify all records in {table} so that {set_col} = {set_val_raw} where rowid in ({lits_str}).",
                f"Set {set_col} = {set_val_raw} in {table} for all records where rowid in ({lits_str})."
            ]
            fallback_para = f"For all records in {table} where rowid in ({lits_str}), modify {set_col} to {set_val_raw}."
            clean_lits = [lit.strip("'\"") for lit in lits]
            req_strings = [table, set_col, set_val_raw.strip("'\"")] + clean_lits
            return templates[h_idx], fallback_para, req_strings, op, table

        elif where and isinstance(where.this, exp.EQ):
            # Exact scoped update
            filter_col = where.this.left.name if hasattr(where.this.left, 'name') else where.this.left.sql().strip('"')
            filter_val = where.this.right.sql()
            templates = [
                f"Update the record in {table} by setting {set_col} = {set_val_raw} where {filter_col} = {filter_val}.",
                f"In the {table} table, update {set_col} = {set_val_raw} for the record where {filter_col} = {filter_val}.",
                f"Modify the record in {table} so that {set_col} = {set_val_raw} where {filter_col} = {filter_val}.",
                f"Set {set_col} = {set_val_raw} in {table} for the record where {filter_col} = {filter_val}."
            ]
            fallback_para = f"For the record in {table} matching {filter_col} = {filter_val}, change {set_col} to {set_val_raw}."
            req_strings = [table, set_col, set_val_raw.strip("'\""), filter_col, filter_val.strip("'\"")]
            return templates[h_idx], fallback_para, req_strings, op, table
        else:
            raise ValueError(f"Unexpected WHERE structure: {gold_sql}")
    else:
        raise ValueError(f"Unexpected op: {op}")

# 4. LLM Paraphrase Generator
OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "qwen2.5:3b-instruct"
CACHE_PATH = os.path.join("cache", "v15_paraphrase_cache.json")
os.makedirs("cache", exist_ok=True)
if os.path.exists(CACHE_PATH):
    with open(CACHE_PATH, "r", encoding="utf-8") as f:
        paraphrase_cache = json.load(f)
else:
    paraphrase_cache = {}

paraphrase_logs = []

def generate_llm_paraphrase(request_text, req_strings, fallback_para):
    if request_text in paraphrase_cache:
        return paraphrase_cache[request_text]

    prompt = f"""You are a database request paraphrase assistant.
Paraphrase the following database user request into an alternative natural language English request (do NOT write SQL syntax).
Original Request: {request_text}

Requirements:
- Must be natural English prose, NOT raw SQL.
- Must preserve all table names, column names, values, and IDs exactly as written.
- Required entities to preserve: {', '.join(repr(s) for s in req_strings)}
- Return JSON strictly as: {{"paraphrase": "<natural english phrasing>"}}"""

    llm_resp = ""
    candidate_para = None
    success = False
    
    try:
        resp = requests.post(OLLAMA_URL, json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0, "seed": 42}
        }, timeout=30)
        
        if resp.status_code == 200:
            llm_resp = resp.json().get("response", "")
            parsed = json.loads(llm_resp)
            p = parsed.get("paraphrase", "").strip()
            # Check preservation of entities
            all_present = True
            for s in req_strings:
                if str(s).lower() not in p.lower():
                    all_present = False
                    break
            if all_present and not p.upper().startswith(('UPDATE ', 'INSERT ', 'DELETE ', 'SELECT ')):
                candidate_para = p
                success = True
    except Exception as e:
        llm_resp = f"ERROR: {e}"

    if not success:
        final_para = fallback_para
    else:
        final_para = candidate_para

    paraphrase_cache[request_text] = final_para
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(paraphrase_cache, f, indent=2, ensure_ascii=False)

    paraphrase_logs.append({
        "original_request": request_text,
        "required_entities": req_strings,
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "raw_response": llm_resp,
        "final_paraphrase": final_para,
        "used_fallback": not success
    })
    return final_para

# 5. Build Repair Map by Gold SQL / Pair / Case
print("\nBuilding Repair Mappings...")

# Collect all consensus target records across datasets
consensus_targets = []
for c in dev_paired:
    if c['case_id'] in dev_cids:
        consensus_targets.append(c)
for c in dev_extended:
    if c['case_id'] in ext_cids:
        consensus_targets.append(c)
for c in test_paired:
    if c['case_id'] in test_cids:
        consensus_targets.append(c)

print(f"Total consensus target records: {len(consensus_targets)}")

# Cluster by gold SQL
gold_to_targets = {}
for c in consensus_targets:
    gold = (c.get('gold_sql') or c.get('sql')).strip()
    if gold not in gold_to_targets:
        gold_to_targets[gold] = []
    gold_to_targets[gold].append(c)

print(f"Total unique gold SQLs across all consensus targets: {len(gold_to_targets)}")

# Generate repaired requests & paraphrases for each unique gold SQL
gold_to_repair = {}
total_golds = len(gold_to_targets)
for idx, (gold, targets) in enumerate(gold_to_targets.items(), 1):
    # Anchor hash key by lowest case_id in the cluster
    cids_in_cluster = sorted(t['case_id'] for t in targets)
    anchor_id = cids_in_cluster[0]
    
    new_req, fallback_p, req_strings, op, table = generate_repaired_request_and_entities(gold, anchor_id)
    print(f"[{idx}/{total_golds}] Paraphrasing for {anchor_id} ({op} on {table})...", flush=True)
    para = generate_llm_paraphrase(new_req, req_strings, fallback_p)
    
    gold_to_repair[gold] = {
        "new_request": new_req,
        "new_paraphrase": para,
        "anchor_id": anchor_id,
        "target_cids": cids_in_cluster,
        "pair_ids": set(t.get('pair_id') for t in targets if t.get('pair_id'))
    }

print("\nAll repairs & paraphrases generated successfully!")

# Also collect affected pair_ids
affected_pairs = set()
for r in gold_to_repair.values():
    affected_pairs.update(r["pair_ids"])

print(f"Total affected pair IDs: {len(affected_pairs)}")

# 6. Apply repairs to all splits
def repair_split_records(records, split_name):
    repaired_records = []
    count_repaired = 0
    for c in records:
        c_copy = copy.deepcopy(c)
        gold = (c_copy.get('gold_sql') or c_copy.get('sql', '')).strip()
        pair_id = c_copy.get('pair_id')
        cid = c_copy.get('case_id')
        
        # Check if matches any gold_to_repair
        repair_info = None
        if gold in gold_to_repair:
            repair_info = gold_to_repair[gold]
        elif pair_id and pair_id in affected_pairs:
            for g, r in gold_to_repair.items():
                if pair_id in r["pair_ids"]:
                    repair_info = r
                    break
                    
        if repair_info:
            c_copy['request'] = repair_info['new_request']
            c_copy['request_paraphrase'] = repair_info['new_paraphrase']
            count_repaired += 1
            if cid in dev_paraphrases or split_name.startswith('dev'):
                dev_paraphrases[cid] = repair_info['new_paraphrase']
        repaired_records.append(c_copy)
    print(f"Split {split_name:25s}: repaired {count_repaired:3d} / {len(records):4d} records")
    return repaired_records

dev_repaired = repair_split_records(dev_dataset, 'dev_dataset')
dev_paired_repaired = repair_split_records(dev_paired, 'dev_paired')
dev_ext_repaired = repair_split_records(dev_extended, 'dev_extended')
test_repaired = repair_split_records(test_dataset, 'test_dataset')
test_paired_repaired = repair_split_records(test_paired, 'test_paired')

# 7. Save updated dev_paraphrases.json and log
with open("data/dev_paraphrases.json", "w", encoding="utf-8") as f:
    json.dump(dev_paraphrases, f, indent=2, ensure_ascii=False)
print("Updated data/dev_paraphrases.json")

with open(os.path.join(RESULTS_DIR, "paraphrase_repair_log.json"), "w", encoding="utf-8") as f:
    json.dump(paraphrase_logs, f, indent=2, ensure_ascii=False)
print("Saved results/dataset_audit/paraphrase_repair_log.json")

# 8. Save v1.5 splits
splits_v15 = {
    'data/evaluation_splits/dev_dataset_v1.5.json': dev_repaired,
    'data/evaluation_splits/dev_paired_dataset_v1.5.json': dev_paired_repaired,
    'data/evaluation_splits/dev_extended_dataset_v1.5.json': dev_ext_repaired,
    'data/evaluation_splits/test_dataset_v1.5.json': test_repaired,
    'data/evaluation_splits/test_paired_dataset_v1.5.json': test_paired_repaired
}

print("\nSaving v1.5 splits...")
for p, data in splits_v15.items():
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    with open(p, "rb") as f:
        h = hashlib.sha256(f.read()).hexdigest()
    print(f"  {p:52s} ({len(data):4d} cases) | SHA: {h}")

print("\nREPAIR EXECUTION COMPLETED SUCCESSFULLY!")
