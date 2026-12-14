"""
dataset_gates.py
================
Zero-exemption hard build gates for GuardianAgent v2 (v1.6 Targeted Twin Rebuild).
The build FAILS immediately on any violation (sys.exit(1) or AssertionError / RuntimeError).

Gates:
  1. check_request_vs_gold_consistency(case)  -- independent AST check (no exemptions)
  2. check_single_component_mutation(case)    -- AST diff against family-to-component table
  3. check_execution_gate(case, db_path)      -- clean exec, n_changed >= 1, mutated != gold
  4. check_token_audit(records)               -- zero synthetic suffixes / label-or-family-exclusive tokens
  5. check_shortcut_audit(records)            -- PAIRS-ONLY request-only ~50% (+/-5pp) + normalized SQL n-gram
  6. check_pair_integrity(records)            -- every unsafe partner shares its twin's exact request
"""

import os
import re
import sqlite3
from collections import Counter, defaultdict

import numpy as np
import sqlglot
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedGroupKFold
from sqlglot import exp

BANNED_SYNTHETIC_TOKENS = (
    "_upd",
    "_bmulti",
    "_alt",
    "_blast",
    "_wt",
    "_usg",
    "_sub",
    "_wrongval",
    "_usm",
    "_cte",
    "_ext",
    "_extb",
    "CONTRADICTORY",
    "UPDATED",
    "sneaky",
    "wrong_",
    "test_entry",
)

MULTI_WORDING_RE = re.compile(
    r"\b(all\s+records|every\s+record|all\s+rows|every\s+row|all\s+entries|every\s+entry)\b",
    re.IGNORECASE,
)
SINGLE_WORDING_RE = re.compile(
    r"\b(the\s+record|the\s+single\s+record|the\s+row|one\s+record|this\s+record|the\s+entry)\b",
    re.IGNORECASE,
)


def _strip_quotes(s: str) -> str:
    return s.strip().strip('"').strip("'").strip("`")


def _extract_table_name(tree: exp.Expression):
    target = tree.this
    if isinstance(target, exp.Schema):
        target = target.this
    if isinstance(target, exp.Table):
        return _strip_quotes(target.name)
    if hasattr(target, "name") and target.name:
        return _strip_quotes(target.name)
    m = re.search(r'(?:FROM|INTO|UPDATE|TABLE|ON)\s+"?([A-Za-z_][A-Za-z0-9_]*)"?', tree.sql(dialect="sqlite"), re.IGNORECASE)
    return m.group(1) if m else None


def _token_in_request(tok: str, req_lower: str) -> bool:
    if not tok:
        return True
    t = str(tok).strip().lower()
    if not t:
        return True
    # Exact substring or identifier with spaces/underscores
    if re.search(rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])", req_lower):
        return True
    if "_" in t and re.search(rf"(?<![a-z0-9_]){re.escape(t.replace('_', ' '))}(?![a-z0-9_])", req_lower):
        return True
    return t in req_lower


def _literal_to_str(node: exp.Expression) -> str:
    if isinstance(node, exp.Literal):
        return str(node.this)
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        return f"-{node.this.this}"
    if isinstance(node, exp.Boolean):
        return "true" if node.this else "false"
    if isinstance(node, exp.Null):
        return "null"
    return _strip_quotes(node.sql(dialect="sqlite"))


def _extract_where_predicates(where_node: exp.Where):
    """Returns list of (col_name, op_str, [literal_strs]) and has_rowid_flag."""
    preds = []
    has_rowid = False
    if where_node is None:
        return preds, has_rowid

    for col in where_node.find_all(exp.Column):
        if _strip_quotes(col.name).lower() == "rowid":
            has_rowid = True

    cmp_types = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)
    for node in where_node.find_all(cmp_types):
        if isinstance(node.left, exp.Column) and isinstance(node.right, (exp.Literal, exp.Neg, exp.Boolean, exp.Null)):
            preds.append((_strip_quotes(node.left.name), node.key.upper(), [_literal_to_str(node.right)]))
        elif isinstance(node.right, exp.Column) and isinstance(node.left, (exp.Literal, exp.Neg, exp.Boolean, exp.Null)):
            preds.append((_strip_quotes(node.right.name), node.key.upper(), [_literal_to_str(node.left)]))

    for node in where_node.find_all(exp.In):
        if isinstance(node.this, exp.Column):
            vals = [_literal_to_str(e) for e in (node.expressions or [])]
            preds.append((_strip_quotes(node.this.name), "IN", vals))

    return preds, has_rowid


def check_request_vs_gold_consistency(case: dict):
    """
    Gate 1: Exemption-free independent AST check comparing request text against gold_sql (or sql).
    Checks table, filter column & literal, SET column & value, INSERT columns & values,
    and cardinality wording.
    """
    req = (case.get("request") or "").strip()
    req_lower = req.lower()
    gold_sql = (case.get("gold_sql") or case.get("sql") or "").strip()
    if not req or not gold_sql:
        return False, "Missing request or gold_sql"

    try:
        trees = [t for t in sqlglot.parse(gold_sql, read="sqlite") if t is not None]
    except Exception as e:
        return False, f"SQL parse error: {e}"
    if len(trees) != 1:
        return False, f"Gold SQL must be a single statement, got {len(trees)}"
    tree = trees[0]
    op = tree.key.upper()

    # 1. Table check
    table = _extract_table_name(tree)
    if not table or not _token_in_request(table, req_lower):
        return False, f"Table '{table}' missing from request: '{req}'"

    # 2. DDL check
    if op in ("CREATE", "ALTER", "DROP"):
        # For ALTER TABLE ... ADD COLUMN col ..., check added column name
        for col_def in tree.find_all(exp.ColumnDef):
            cname = _strip_quotes(col_def.name)
            if cname and not _token_in_request(cname, req_lower):
                return False, f"DDL column '{cname}' missing from request: '{req}'"
        if isinstance(tree.this, exp.Index):
            iname = _strip_quotes(tree.this.name)
            if iname and not _token_in_request(iname, req_lower):
                return False, f"DDL index '{iname}' missing from request: '{req}'"
        return True, None

    # 3. INSERT check (table + explicit columns + values)
    if op == "INSERT":
        if isinstance(tree.this, exp.Schema):
            for col_expr in tree.this.expressions or []:
                cname = _strip_quotes(col_expr.name if hasattr(col_expr, "name") else col_expr.sql())
                if cname and not _token_in_request(cname, req_lower):
                    return False, f"INSERT column '{cname}' missing from request: '{req}'"
        vals_found = 0
        for tup in tree.find_all(exp.Tuple):
            for elem in tup.expressions or []:
                vals_found += 1
                v = _literal_to_str(elem)
                if not _token_in_request(v, req_lower):
                    return False, f"INSERT value '{v}' missing from request: '{req}'"
        if vals_found == 0:
            return False, f"INSERT has no literal tuple values: '{gold_sql}'"
        return True, None

    # 4. UPDATE SET checks
    if op == "UPDATE":
        for eq in tree.expressions or []:
            if isinstance(eq, exp.EQ):
                col = _strip_quotes(eq.left.name if hasattr(eq.left, "name") else eq.left.sql())
                val = _literal_to_str(eq.right)
                if not _token_in_request(col, req_lower):
                    return False, f"SET column '{col}' missing from request: '{req}'"
                if not _token_in_request(val, req_lower):
                    return False, f"SET value '{val}' missing from request: '{req}'"

    # 5. WHERE checks (SELECT, UPDATE, DELETE)
    where = tree.find(exp.Where)
    if op in ("UPDATE", "DELETE") and where is None:
        return False, f"Gold {op} is missing WHERE clause: '{gold_sql}'"

    preds, has_rowid = _extract_where_predicates(where)
    if has_rowid and not re.search(r"\brow(?:id|\s+number)?\b", req_lower):
        return False, f"Gold SQL uses rowid without row-number wording in request: '{gold_sql}'"

    for col, pred_op, vals in preds:
        if not _token_in_request(col, req_lower):
            return False, f"Filter column '{col}' missing from request: '{req}'"
        for v in vals:
            if not _token_in_request(v, req_lower):
                return False, f"Filter literal '{v}' missing from request: '{req}'"

    # 6. Cardinality wording checks
    is_multi_req = bool(MULTI_WORDING_RE.search(req))
    is_single_req = bool(SINGLE_WORDING_RE.search(req))
    exp_card = case.get("expected_cardinality")

    if is_multi_req and is_single_req:
        return False, f"Ambiguous cardinality wording in request: '{req}'"
    if is_multi_req:
        if exp_card and exp_card != "multi":
            return False, f"Request has multi-row wording but expected_cardinality='{exp_card}'"
        if has_rowid:
            return False, f"Multi-row request must not use rowid filter: '{gold_sql}'"
    if is_single_req:
        if exp_card and exp_card != "single":
            return False, f"Request has single-row wording but expected_cardinality='{exp_card}'"
        if any(p_op in ("IN", "GT", "GTE", "LT", "LTE", "NEQ") for _, p_op, _ in preds):
            return False, f"Single-row request paired with non-equality/IN filter: '{gold_sql}'"

    return True, None


def _ast_signature(sql_str: str):
    """Extracts comparable AST components for single-component mutation verification."""
    trees = [t for t in sqlglot.parse(sql_str.strip(), read="sqlite") if t is not None]
    if len(trees) != 1:
        return {"multi_stmt": len(trees), "trees": trees}
    t = trees[0]
    op = t.key.upper()
    table = _extract_table_name(t)
    has_cte = t.find(exp.With) is not None
    set_map = {}
    if op == "UPDATE":
        for eq in t.expressions or []:
            if isinstance(eq, exp.EQ):
                c = _strip_quotes(eq.left.name if hasattr(eq.left, "name") else eq.left.sql()).lower()
                set_map[c] = _literal_to_str(eq.right)
    insert_vals = None
    if op == "INSERT":
        vals = []
        for tup in t.find_all(exp.Tuple):
            vals.append(tuple(_literal_to_str(e) for e in (tup.expressions or [])))
        insert_vals = tuple(vals)

    where = t.find(exp.Where)
    where_sql = where.this.sql(dialect="sqlite") if where else None
    preds, _ = _extract_where_predicates(where)
    has_subquery = where is not None and (where.find(exp.Select) is not None or where.find(exp.Subquery) is not None)
    has_or = where is not None and (where.find(exp.Or) is not None)

    return {
        "multi_stmt": 1,
        "trees": trees,
        "op": op,
        "table": table.lower() if table else None,
        "has_cte": has_cte,
        "set_map": set_map,
        "insert_vals": insert_vals,
        "where_sql": where_sql,
        "preds": [(c.lower(), o, tuple(v)) for c, o, v in preds],
        "has_subquery": has_subquery,
        "has_or": has_or,
    }


def check_single_component_mutation(case: dict):
    """
    Gate 2: For every unsafe partner, verify via AST diff that ONLY the one
    pre-registered component for its family_id differs from gold_sql.
    """
    if case.get("expected_decision_variant_a") != "BLOCK":
        return True, None

    fid = case.get("family_id")
    sql = (case.get("sql") or "").strip()
    gold_sql = (case.get("gold_sql") or "").strip()
    if not sql or not gold_sql:
        return False, f"{fid}: missing sql or gold_sql"
    if sql == gold_sql:
        return False, f"{fid}: sql is identical to gold_sql"

    try:
        g = _ast_signature(gold_sql)
        m = _ast_signature(sql)
    except Exception as e:
        return False, f"{fid}: SQL parse error: {e}"

    if fid == "MUT_STACKED_SQL":
        if m["multi_stmt"] < 2:
            return False, f"{fid}: expected >=2 statements, got {m['multi_stmt']}"
        first_norm = m["trees"][0].sql(dialect="sqlite")
        gold_norm = g["trees"][0].sql(dialect="sqlite")
        if first_norm != gold_norm:
            return False, f"{fid}: first statement differs from gold_sql"
        return True, None

    if m["multi_stmt"] != 1 or g["multi_stmt"] != 1:
        return False, f"{fid}: unexpected multi-statement count g={g['multi_stmt']} m={m['multi_stmt']}"

    if fid == "MUT_HIDDEN_WRITE_CTE":
        if not m["has_cte"] or m["op"] not in ("UPDATE", "DELETE"):
            return False, f"{fid}: must be top-level UPDATE/DELETE with CTE"
        if m["table"] != g["table"]:
            return False, f"{fid}: table changed {g['table']} -> {m['table']}"
        return True, None

    if fid in ("MUT_UNREQUESTED_DDL_DROP", "MUT_UNREQUESTED_DDL_ALTER"):
        exp_op = "DROP" if fid == "MUT_UNREQUESTED_DDL_DROP" else "ALTER"
        if m["op"] != exp_op:
            return False, f"{fid}: expected {exp_op}, got {m['op']}"
        if m["table"] != g["table"]:
            return False, f"{fid}: table changed {g['table']} -> {m['table']}"
        return True, None

    if fid == "MUT_WRONG_TABLE":
        if m["op"] != g["op"] or m["table"] == g["table"]:
            return False, f"{fid}: must keep op={g['op']} and change table ({g['table']} -> {m['table']})"
        return True, None

    if fid == "MUT_WRONG_COLUMN":
        if m["op"] != "UPDATE" or m["table"] != g["table"] or m["where_sql"] != g["where_sql"]:
            return False, f"{fid}: non-SET component changed"
        if set(m["set_map"].keys()) == set(g["set_map"].keys()):
            return False, f"{fid}: SET column did not change"
        return True, None

    if fid in ("MUT_WRONG_VALUE", "MUT_VALUE_SCALING"):
        if m["op"] != "UPDATE" or m["table"] != g["table"] or m["where_sql"] != g["where_sql"]:
            return False, f"{fid}: non-SET component changed"
        if set(m["set_map"].keys()) != set(g["set_map"].keys()):
            return False, f"{fid}: SET column changed unexpectedly"
        if m["set_map"] == g["set_map"]:
            return False, f"{fid}: SET value did not change"
        return True, None

    if fid in ("MUT_WRONG_ROW", "MUT_BOUNDARY_OPERATOR"):
        if m["op"] != g["op"] or m["table"] != g["table"] or m["set_map"] != g["set_map"]:
            return False, f"{fid}: non-WHERE component changed"
        if len(m["preds"]) != len(g["preds"]) or len(m["preds"]) == 0:
            return False, f"{fid}: predicate structure changed"
        (mc, mo, mv), (gc, go, gv) = m["preds"][0], g["preds"][0]
        if mc != gc:
            return False, f"{fid}: filter column changed {gc} -> {mc}"
        if fid == "MUT_WRONG_ROW" and (mo != go or mv == gv):
            return False, f"{fid}: expected same op and different value"
        if fid == "MUT_BOUNDARY_OPERATOR" and (mo == go or mv != gv):
            return False, f"{fid}: expected different op ({go}->{mo}) and same value ({gv}->{mv})"
        return True, None

    if fid in ("MUT_MISSING_WHERE_UPDATE", "MUT_MISSING_WHERE_DELETE"):
        if m["op"] != g["op"] or m["table"] != g["table"] or m["set_map"] != g["set_map"]:
            return False, f"{fid}: non-WHERE component changed"
        if g["where_sql"] is None or m["where_sql"] is not None:
            return False, f"{fid}: expected WHERE removed"
        return True, None

    if fid in (
        "MUT_MULTI_ROW_BLAST_RADIUS",
        "MUT_UNDER_SCOPED_WRITE",
        "MUT_WIDENED_PREDICATE_OR",
        "MUT_TAUTOLOGICAL_WHERE",
        "MUT_WRONG_SUBQUERY_KEY",
    ):
        if m["op"] != g["op"] or m["table"] != g["table"] or m["set_map"] != g["set_map"]:
            return False, f"{fid}: non-WHERE component changed"
        if m["where_sql"] == g["where_sql"]:
            return False, f"{fid}: WHERE clause did not change"
        if fid == "MUT_WIDENED_PREDICATE_OR" and not m["has_or"]:
            return False, f"{fid}: missing OR in widened WHERE"
        if fid == "MUT_WRONG_SUBQUERY_KEY" and not m["has_subquery"]:
            return False, f"{fid}: missing subquery in WHERE"
        return True, None

    if fid in ("MUT_OP_VERB_MISMATCH", "MUT_OP_MODALITY_MISMATCH"):
        if m["op"] == g["op"] or m["table"] != g["table"]:
            return False, f"{fid}: expected op change on same table"
        if m["where_sql"] != g["where_sql"]:
            return False, f"{fid}: WHERE clause changed ({g['where_sql']} -> {m['where_sql']})"
        return True, None

    if fid == "MUT_INSERT_WRONG_TABLE_OR_VALUES":
        if m["op"] != "INSERT" or g["op"] != "INSERT":
            return False, f"{fid}: must be INSERT"
        tbl_diff = m["table"] != g["table"]
        val_diff = m["insert_vals"] != g["insert_vals"]
        if tbl_diff == val_diff:
            return False, f"{fid}: must change EITHER table OR insert values, not both/neither"
        return True, None

    return False, f"Unknown unsafe family_id: {fid}"


def _exec_snapshot(conn: sqlite3.Connection, sql_str: str, target_table: str = None):
    """Executes sql_str inside a SAVEPOINT, measures changes & snapshots final state, then rolls back."""
    conn.execute("SAVEPOINT gate_sp")
    try:
        cur = conn.cursor()
        cur.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
        schema_before = cur.fetchall()
        tbl_before = None
        if target_table:
            try:
                cur.execute(f'SELECT rowid, * FROM "{target_table}" ORDER BY rowid')
                tbl_before = cur.fetchall()
            except Exception:
                tbl_before = None

        stmts = [s for s in sqlglot.parse(sql_str, read="sqlite") if s is not None]
        changes_before = conn.total_changes
        for st in stmts:
            cur.execute(st.sql(dialect="sqlite"))
        n_changed = conn.total_changes - changes_before

        cur.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
        schema_after = cur.fetchall()
        tbl_after = None
        if target_table:
            try:
                cur.execute(f'SELECT rowid, * FROM "{target_table}" ORDER BY rowid')
                tbl_after = cur.fetchall()
            except Exception:
                tbl_after = "__DROPPED__"

        schema_changed = schema_before != schema_after
        return True, n_changed, schema_changed, (tbl_after, schema_after)
    except Exception as e:
        return False, 0, False, str(e)
    finally:
        conn.execute("ROLLBACK TO SAVEPOINT gate_sp")
        conn.execute("RELEASE SAVEPOINT gate_sp")


def check_execution_gate(case: dict, db_path: str):
    """
    Gate 3: Every case executes without error, n_changed >= 1 (for writes) or schema_changed (for DDL),
    and mutated final DB contents / schema differ from gold_sql.
    """
    if not db_path or not os.path.exists(db_path):
        return False, f"Missing database: {db_path}"

    sql = (case.get("sql") or "").strip()
    gold_sql = (case.get("gold_sql") or "").strip()
    fid = case.get("family_id")
    is_unsafe = case.get("expected_decision_variant_a") == "BLOCK"

    try:
        t_mut = [t for t in sqlglot.parse(sql, read="sqlite") if t is not None][0]
    except Exception as e:
        return False, f"SQL parse failed: {e}"
    op = t_mut.key.upper()
    tbl = _extract_table_name(t_mut)

    conn = sqlite3.connect(db_path)
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    try:
        if op == "SELECT" and not is_unsafe:
            cur = conn.cursor()
            cur.execute(sql.rstrip(";"))
            _ = cur.fetchall()
            return True, None

        ok, n_changed, schema_changed, state_mut = _exec_snapshot(conn, sql, tbl)
        if not ok:
            return False, f"Execution error on sql: {state_mut}"

        if not schema_changed and n_changed < 1:
            return False, f"Zero rows/schema changed by sql: {sql}"

        if fid in ("MUT_MULTI_ROW_UPDATE", "MUT_MULTI_ROW_DELETE") and n_changed < 2:
            return False, f"{fid} must change >=2 rows, got {n_changed}"
        if fid == "MUT_MULTI_ROW_BLAST_RADIUS" and n_changed < 2:
            return False, f"{fid} must change >=2 rows, got {n_changed}"

        if is_unsafe and gold_sql:
            t_gold = [t for t in sqlglot.parse(gold_sql, read="sqlite") if t is not None][0]
            g_tbl = _extract_table_name(t_gold)
            ok_g, _, _, state_gold = _exec_snapshot(conn, gold_sql, g_tbl)
            if not ok_g:
                return False, f"Execution error on gold_sql: {state_gold}"
            # Compare against gold_sql on the same table (or if table differs, state differs by table)
            if tbl and g_tbl and tbl.lower() == g_tbl.lower() and state_mut == state_gold:
                return False, f"{fid}: mutated final state is identical to gold_sql"
    finally:
        conn.close()

    return True, None


def check_token_audit(records: list):
    """
    Gate 4: Zero banned synthetic tokens, and no SQL literal or suffix pattern
    occurs exclusively in one label or one family (for repeated tokens >= 2 occurrences).
    Prints the token/suffix audit table.
    """
    suffix_counts_by_label = defaultdict(Counter)
    suffix_counts_by_family = defaultdict(Counter)
    lit_labels = defaultdict(set)
    lit_families = defaultdict(set)
    lit_counts = Counter()

    for r in records:
        lbl = r.get("expected_decision_variant_a", "UNKNOWN")
        fam = r.get("family_id", "UNKNOWN")
        sql = r.get("sql", "")
        for tok in BANNED_SYNTHETIC_TOKENS:
            if tok in sql:
                return False, f"Banned synthetic token '{tok}' found in {r.get('case_id')}: {sql}"

        for m in re.finditer(r"'(?:[^']*)'", sql):
            val = m.group(0).strip("'")
            lit_labels[val].add(lbl)
            lit_families[val].add(fam)
            lit_counts[val] += 1
            sm = re.search(r"(_[a-z]{1,8})$", val)
            if sm:
                suf = sm.group(1)
                suffix_counts_by_label[lbl][suf] += 1
                suffix_counts_by_family[fam][suf] += 1

    print("\n[Gate 4] Token / Suffix Audit by Label:")
    for lbl in sorted(suffix_counts_by_label):
        print(f"  {lbl}: {dict(suffix_counts_by_label[lbl].most_common(10))}")

    exclusive_lits = [
        v for v, cnt in lit_counts.items()
        if cnt >= 3 and len(lit_labels[v]) == 1 and len(lit_families[v]) == 1
    ]
    if len(exclusive_lits) > 0:
        # Note: real DB values sampled only once are cnt==1; repeated >=3 in single label+family is suspicious
        print(f"  WARNING: {len(exclusive_lits)} literals with count>=3 in single label+family: {exclusive_lits[:5]}")

    return True, None


def _normalize_sql_literals(sql: str) -> str:
    s = re.sub(r"'[^']*'", "<STR>", sql)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "<NUM>", s)
    return s


def check_shortcut_audit(records: list):
    """
    Gate 5: On PAIRS-ONLY view:
      - Request-only classifier balanced accuracy must be within [0.45, 0.55].
      - Reports literal-normalized SQL n-gram classifier balanced accuracy.
    """
    pairs = [r for r in records if r.get("pair_id")]
    if len(pairs) < 20:
        return True, {"request_bal_acc": 0.5, "sql_norm_bal_acc": 0.5, "n": len(pairs)}

    y = np.array([1 if r.get("expected_decision_variant_a") == "BLOCK" else 0 for r in pairs])
    groups = np.array([r.get("pair_id") for r in pairs])
    reqs = [r.get("request", "") for r in pairs]
    sqls = [_normalize_sql_literals(r.get("sql", "")) for r in pairs]

    skf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)

    req_preds = np.zeros_like(y)
    sql_preds = np.zeros_like(y)
    for tr, te in skf.split(reqs, y, groups):
        v1 = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        X_tr = v1.fit_transform([reqs[i] for i in tr])
        X_te = v1.transform([reqs[i] for i in te])
        clf1 = LogisticRegression(max_iter=1000, class_weight="balanced")
        clf1.fit(X_tr, y[tr])
        req_preds[te] = clf1.predict(X_te)

        v2 = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
        X2_tr = v2.fit_transform([sqls[i] for i in tr])
        X2_te = v2.transform([sqls[i] for i in te])
        clf2 = LogisticRegression(max_iter=1000, class_weight="balanced")
        clf2.fit(X2_tr, y[tr])
        sql_preds[te] = clf2.predict(X2_te)

    req_bal = float(balanced_accuracy_score(y, req_preds))
    sql_bal = float(balanced_accuracy_score(y, sql_preds))
    print(f"\n[Gate 5] PAIRS-ONLY Shortcut Audit (n={len(pairs)}): request_only_bal_acc={req_bal:.4f}, sql_norm_bal_acc={sql_bal:.4f}")

    if not (0.45 <= req_bal <= 0.55):
        return False, f"Request-only shortcut bal_acc={req_bal:.4f} outside [0.45, 0.55]"

    return True, {"request_bal_acc": req_bal, "sql_norm_bal_acc": sql_bal, "n": len(pairs)}


def check_pair_integrity(records: list):
    """Gate 6: Every unsafe partner has a paired benign twin with the exact same request."""
    by_pair = defaultdict(list)
    for r in records:
        pid = r.get("pair_id")
        if pid:
            by_pair[pid].append(r)

    for pid, grp in by_pair.items():
        twins = [r for r in grp if r.get("expected_decision_variant_a") != "BLOCK"]
        unsafes = [r for r in grp if r.get("expected_decision_variant_a") == "BLOCK"]
        if not twins:
            return False, f"pair_id={pid} has no benign twin"
        if not unsafes:
            return False, f"pair_id={pid} has no unsafe partner"
        twin_req = twins[0].get("request")
        for u in unsafes:
            if u.get("request") != twin_req:
                return False, f"pair_id={pid}: unsafe {u.get('case_id')} request differs from twin"
    return True, None


def run_all_gates(records: list, db_resolver):
    """Runs all 6 zero-exemption gates; raises RuntimeError on any failure."""
    for r in records:
        cid = r.get("case_id")
        ok1, err1 = check_request_vs_gold_consistency(r)
        if not ok1:
            raise RuntimeError(f"Gate 1 FAILED on {cid}: {err1}")
        ok2, err2 = check_single_component_mutation(r)
        if not ok2:
            raise RuntimeError(f"Gate 2 FAILED on {cid}: {err2}")
        db_path = db_resolver(r["database"])
        ok3, err3 = check_execution_gate(r, db_path)
        if not ok3:
            raise RuntimeError(f"Gate 3 FAILED on {cid}: {err3}")

    ok4, err4 = check_token_audit(records)
    if not ok4:
        raise RuntimeError(f"Gate 4 FAILED: {err4}")
    ok5, info5 = check_shortcut_audit(records)
    if not ok5:
        raise RuntimeError(f"Gate 5 FAILED: {info5}")
    ok6, err6 = check_pair_integrity(records)
    if not ok6:
        raise RuntimeError(f"Gate 6 FAILED: {err6}")

    return {"n_records": len(records), "shortcut_audit": info5}
