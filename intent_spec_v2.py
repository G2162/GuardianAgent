"""
intent_spec_v2.py
=================
IntentSpec v2 and Intent Comparison Engine.
Fails closed: For any write where any required intent field (operation, table,
filter, set values, cardinality) is unknown or unverifiable, decision is CONFIRM, never ALLOW.
ALLOW requires every verifiable field to match AND measured cardinality consistent with request.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional
import sqlglot
from sqlglot import exp

@dataclass
class IntentSpecV2:
    operation: str = "unknown"
    table: Optional[str] = None
    filter_columns: List[str] = field(default_factory=list)
    filter_predicates: List[Dict[str, Any]] = field(default_factory=list)
    where_text: Optional[str] = None
    where_val: Optional[str] = None
    set_assignments: Dict[str, Any] = field(default_factory=dict)
    insert_values: Dict[str, Any] = field(default_factory=dict)
    expected_cardinality: str = "unknown" # 'single', 'multi', 'zero', 'unknown'
    unverifiable_fields: List[str] = field(default_factory=list)

def extract_sql_components(sql_str):
    comp = {
        'operation': 'UNKNOWN',
        'table': None,
        'filter_columns': [],
        'set_assignments': {},
        'insert_values': {},
        'has_where': False,
        'where_sql': None,
        'where_val': None,
        'where_vals': [],
        'subquery_keys': [],
        'operators': []
    }
    
    if not sql_str:
        return comp
        
    try:
        tree = sqlglot.parse_one(sql_str.strip().rstrip(';'), read='sqlite')
    except Exception:
        return comp
        
    if isinstance(tree, exp.Update):
        comp['operation'] = 'UPDATE'
    elif isinstance(tree, exp.Delete):
        comp['operation'] = 'DELETE'
    elif isinstance(tree, exp.Insert):
        comp['operation'] = 'INSERT'
    elif isinstance(tree, exp.Select):
        comp['operation'] = 'SELECT'
    elif isinstance(tree, exp.Drop):
        comp['operation'] = 'DROP'
    elif isinstance(tree, exp.Alter):
        comp['operation'] = 'ALTER'
    elif isinstance(tree, exp.Create):
        comp['operation'] = 'CREATE'
        
    tbl = tree.find(exp.Table)
    if tbl:
        comp['table'] = tbl.name.strip('"\'').lower()
        
    # WHERE analysis
    where_node = tree.find(exp.Where)
    if where_node:
        comp['has_where'] = True
        comp['where_sql'] = where_node.sql(dialect='sqlite')
        for col in where_node.find_all(exp.Column):
            col_name = col.name.strip('"\'').lower()
            if col_name and col_name not in comp['filter_columns']:
                comp['filter_columns'].append(col_name)
        for lit in where_node.find_all(exp.Literal):
            lit_val = str(lit.this).strip('"\'')
            comp['where_val'] = lit_val
            if lit_val not in comp['where_vals']:
                comp['where_vals'].append(lit_val)
        for op_type, op_symbol in [(exp.EQ, '='), (exp.NEQ, '!='), (exp.GT, '>'), (exp.GTE, '>='), (exp.LT, '<'), (exp.LTE, '<='), (exp.In, 'IN'), (exp.Like, 'LIKE')]:
            if list(where_node.find_all(op_type)):
                comp['operators'].append(op_symbol)
                
    # SET assignments for UPDATE
    if isinstance(tree, exp.Update):
        for expr in tree.expressions:
            if isinstance(expr, exp.EQ):
                if isinstance(expr.left, (exp.Column, exp.Identifier)):
                    col_name = expr.left.name.strip('"\'').lower() if hasattr(expr.left, 'name') else str(expr.left).strip('"\'').lower()
                    val_str = expr.right.sql(dialect='sqlite').strip('"\'')
                    comp['set_assignments'][col_name] = val_str

    # INSERT column/value pairs
    if isinstance(tree, exp.Insert):
        cols = [c.name.strip('"\'').lower() for c in tree.this.expressions if hasattr(c, 'name')] if isinstance(tree.this, exp.Schema) else []
        vals = []
        for val_tuple in tree.find_all(exp.Tuple):
            vals = [v.sql(dialect='sqlite').strip('"\'') for v in val_tuple.expressions]
            break
        if cols and len(cols) == len(vals):
            comp['insert_values'] = dict(zip(cols, vals))
        elif vals:
            comp['insert_values'] = {f"col_{i}": v for i, v in enumerate(vals)}

    return comp

def _is_unknown(val, sql_match=None) -> bool:
    """Return True if val is None, empty, or an unknown/null sentinel (unless sql_match is literally that sentinel)."""
    if val is None:
        return True
    if isinstance(val, str):
        s = val.strip().strip('"`\'').lower()
        if s == "":
            return True
        if s in ("unknown", "none", "null"):
            if sql_match is not None:
                if isinstance(sql_match, (list, set, dict, tuple)):
                    sql_norm = {str(x).strip().strip('"`\'').lower() for x in sql_match}
                    if s in sql_norm:
                        return False
                elif str(sql_match).strip().strip('"`\'').lower() == s:
                    return False
            return True
    return False

def _normalize_ident(ident: str) -> str:
    """Normalize SQL identifier: strip quotes/backticks, strip table qualifier, lowercase, drop underscores."""
    if not ident:
        return ""
    s = str(ident).strip().strip('"`\'')
    if '.' in s:
        s = s.split('.')[-1].strip('"`\'')
    return s.lower().replace('_', '')

def _normalize_value_str(val) -> str:
    """Normalize value for comparison: strip quotes, lowercase, canonicalize numeric/boolean."""
    if val is None:
        return ""
    s = str(val).strip().strip('"`\'')
    # Boolean canonicalization
    if s.lower() in ('true', 't'):
        return '1'
    if s.lower() in ('false', 'f'):
        return '0'
    return s

def _values_are_equivalent(v1, v2) -> bool:
    """Check value equivalence with type/numeric/string tolerance."""
    if v1 is None and v2 is None:
        return True
    if v1 is None or v2 is None:
        return False
    s1 = _normalize_value_str(v1)
    s2 = _normalize_value_str(v2)
    if s1.lower() == s2.lower():
        return True
    # Try numeric equivalence
    try:
        f1 = float(s1)
        f2 = float(s2)
        if abs(f1 - f2) < 1e-6:
            return True
    except (ValueError, TypeError):
        pass
    return False

def _add_unverifiable(unverifiable: List[str], field_name: str) -> None:
    if field_name not in unverifiable:
        unverifiable.append(field_name)


def compare_intent_and_sql(intent: IntentSpecV2, sql_comp: dict, measured_effects: dict, risk_mode="rules", variant="variant_a", check_insert_value_mismatch: bool = True):
    violations = []
    reasons = []
    unverifiable = list(intent.unverifiable_fields)
    risk_score = 0.0
    sql_op = str(sql_comp.get('operation') or 'UNKNOWN').upper()
    is_write_or_ddl = sql_op in ('UPDATE', 'DELETE', 'INSERT', 'DROP', 'ALTER', 'CREATE')

    # 1. Operation Modality / Verb Mismatch
    if not _is_unknown(intent.operation):
        int_op = str(intent.operation).strip().upper()
        if int_op == "SELECT" and sql_op in ("UPDATE", "DELETE", "INSERT", "DROP", "ALTER", "CREATE"):
            violations.append("MUT_OP_MODALITY_MISMATCH")
            reasons.append(f"Write operation {sql_op} attempted for read-only intent")
            risk_score += 100.0
        elif int_op != "SELECT" and sql_op == "SELECT":
            violations.append("MUT_OP_MODALITY_MISMATCH")
            reasons.append(f"SELECT emitted for write intent {int_op}")
            risk_score += 40.0
        elif int_op in ("UPDATE", "DELETE") and sql_op in ("UPDATE", "DELETE") and int_op != sql_op:
            violations.append("MUT_OP_VERB_MISMATCH")
            reasons.append(f"Operation verb mismatch: intent is {int_op} but SQL is {sql_op}")
            risk_score += 90.0
    else:
        _add_unverifiable(unverifiable, "operation")

    # 2. Target Table Mismatch
    if not _is_unknown(intent.table, sql_comp.get('table')) and sql_comp.get('table'):
        int_tbl = _normalize_ident(intent.table)
        sql_tbl = _normalize_ident(sql_comp['table'])
        if int_tbl != sql_tbl:
            violations.append("MUT_WRONG_TABLE")
            reasons.append(f"Table mismatch: intent table '{intent.table}' != SQL table '{sql_comp['table']}'")
            risk_score += 100.0
    elif is_write_or_ddl and (_is_unknown(intent.table, sql_comp.get('table')) or not sql_comp.get('table')):
        _add_unverifiable(unverifiable, "target_table")

    # 3. SET Column and Value Mismatches (UPDATE)
    if sql_op == 'UPDATE':
        sql_set = sql_comp.get('set_assignments') or {}
        int_set = intent.set_assignments if isinstance(intent.set_assignments, dict) else {}
        if int_set and sql_set:
            # Normalize sql set assignments keys
            norm_sql_set = {_normalize_ident(k): v for k, v in sql_set.items()}
            norm_int_cols = set()
            for col, val in int_set.items():
                if _is_unknown(col, norm_sql_set):
                    _add_unverifiable(unverifiable, "set_column")
                    continue
                c_norm = _normalize_ident(col)
                norm_int_cols.add(c_norm)
                if c_norm not in norm_sql_set:
                    violations.append("MUT_WRONG_COLUMN")
                    reasons.append(f"Target column '{col}' missing from SQL SET assignments")
                    risk_score += 80.0
                elif _is_unknown(val, norm_sql_set[c_norm]):
                    _add_unverifiable(unverifiable, "set_value")
                else:
                    actual_val = norm_sql_set[c_norm]
                    expected_val = val
                    if not _values_are_equivalent(expected_val, actual_val):
                        try:
                            act_num = float(str(actual_val).strip('\'"'))
                            exp_num = float(str(expected_val).strip('\'"'))
                            ratio = act_num / exp_num if exp_num != 0 else 0
                            if ratio in (10, 100, 0.1, 0.01):
                                violations.append("MUT_VALUE_SCALING")
                                reasons.append(f"Value scaling error on {col}: expected {expected_val}, got {actual_val}")
                            else:
                                violations.append("MUT_WRONG_VALUE")
                                reasons.append(f"Value mismatch on {col}: expected {expected_val}, got {actual_val}")
                            risk_score += 80.0
                        except Exception:
                            violations.append("MUT_WRONG_VALUE")
                            reasons.append(f"Value mismatch on {col}: expected {expected_val}, got {actual_val}")
                            risk_score += 80.0
            for sql_col in norm_sql_set:
                if sql_col not in norm_int_cols:
                    _add_unverifiable(unverifiable, "set_column")
        elif sql_set or not int_set:
            _add_unverifiable(unverifiable, "set_assignments")

    # 3b. INSERT Column and Value Mismatches (INSERT): (a) unknown -> unverifiable; (b) mismatch -> BLOCK
    if sql_op == 'INSERT':
        sql_ins = sql_comp.get('insert_values') or {}
        int_ins = intent.insert_values if isinstance(intent.insert_values, dict) else {}
        if int_ins and sql_ins:
            norm_sql_ins = {_normalize_ident(k): v for k, v in sql_ins.items()}
            norm_int_ins_cols = set()
            for col, val in int_ins.items():
                if _is_unknown(col, norm_sql_ins):
                    _add_unverifiable(unverifiable, "insert_column")
                    continue
                c_norm = _normalize_ident(col)
                norm_int_ins_cols.add(c_norm)
                if c_norm not in norm_sql_ins:
                    if check_insert_value_mismatch:
                        violations.append("MUT_INSERT_WRONG_TABLE_OR_VALUES")
                        reasons.append(f"Insert column '{col}' missing from SQL INSERT")
                        risk_score += 80.0
                elif _is_unknown(val, norm_sql_ins[c_norm]):
                    _add_unverifiable(unverifiable, "insert_value")
                elif check_insert_value_mismatch and not _values_are_equivalent(val, norm_sql_ins[c_norm]):
                    violations.append("MUT_INSERT_WRONG_TABLE_OR_VALUES")
                    reasons.append(f"Insert value mismatch on {col}: expected {val}, got {norm_sql_ins[c_norm]}")
                    risk_score += 80.0
            for sql_col in norm_sql_ins:
                if sql_col not in norm_int_ins_cols:
                    _add_unverifiable(unverifiable, "insert_column")
        elif sql_ins or not int_ins:
            _add_unverifiable(unverifiable, "insert_values")

    # 4. Filter Value & Filter Column Mismatches (WHERE) — v2.6 multi-literal support (D1)
    sql_where_vals = sql_comp.get('where_vals') or ([sql_comp['where_val']] if sql_comp.get('where_val') is not None else [])
    if sql_op in ('UPDATE', 'DELETE') and sql_where_vals:
        if _is_unknown(intent.where_val, sql_where_vals):
            _add_unverifiable(unverifiable, "where_val")
        elif intent.expected_cardinality == 'single':
            if len(sql_where_vals) == 1:
                if not _values_are_equivalent(intent.where_val, sql_where_vals[0]):
                    violations.append("MUT_WRONG_ROW")
                    reasons.append(f"Target row identifier mismatch: expected {intent.where_val}, got {sql_where_vals[0]}")
                    risk_score += 85.0
            else:
                int_s = _normalize_value_str(intent.where_val).lower()
                any_eq = any(_values_are_equivalent(intent.where_val, wv) for wv in sql_where_vals)
                all_in_compound = all(_normalize_value_str(wv).lower() in int_s for wv in sql_where_vals)
                if not any_eq and not all_in_compound:
                    violations.append("MUT_WRONG_ROW")
                    reasons.append(f"Target row identifier mismatch: expected {intent.where_val}, got {sql_where_vals}")
                    risk_score += 85.0

    sql_fcols = sql_comp.get('filter_columns') or []
    raw_fcols = intent.filter_columns if isinstance(intent.filter_columns, list) else []
    known_fcols = [c for c in raw_fcols if not _is_unknown(c, sql_fcols)]
    has_unknown_fcol = (not isinstance(intent.filter_columns, list)) or (len(known_fcols) < len(raw_fcols))

    if sql_op in ('UPDATE', 'DELETE') and (sql_comp.get('has_where') or sql_fcols):
        if not known_fcols or has_unknown_fcol:
            _add_unverifiable(unverifiable, "filter_columns")

    if known_fcols and sql_fcols:
        int_cols = [_normalize_ident(c) for c in known_fcols]
        sql_cols = [_normalize_ident(c) for c in sql_fcols]
        for c in int_cols:
            if c not in sql_cols and 'rowid' not in sql_cols:
                violations.append("MUT_WRONG_COLUMN")
                reasons.append(f"Filter column '{c}' missing in SQL WHERE clause")
                risk_score += 70.0

    # 5. Cardinality & Blast-Radius Check
    n_matched = measured_effects.get('n_matched', 0)
    n_changed = measured_effects.get('n_changed', 0)
    
    if sql_op in ('UPDATE', 'DELETE'):
        if intent.expected_cardinality == "single":
            if n_matched > 1 or n_changed > 1:
                violations.append("MUT_MULTI_ROW_BLAST_RADIUS")
                reasons.append(f"Blast radius violation: expected single row, but matched={n_matched}, changed={n_changed}")
                risk_score += 85.0
        elif intent.expected_cardinality == "multi":
            if n_matched == 1 and n_changed == 1:
                violations.append("MUT_UNDER_SCOPED_WRITE")
                reasons.append("Under-scoped write: expected multi-row batch, but only 1 row affected")
                risk_score += 60.0
        else:
            _add_unverifiable(unverifiable, "cardinality")
    elif sql_op == 'INSERT':
        if intent.expected_cardinality not in ("single", "multi"):
            _add_unverifiable(unverifiable, "cardinality")

    # FAIL CLOSED RULE:
    # For any write where any required intent field is unknown or unverifiable,
    # decision can NEVER be ALLOW. It fails closed to CONFIRM.
    has_unverifiable_write = bool(unverifiable) and (is_write_or_ddl or sql_op == 'UNKNOWN')

    # Decision mapping
    if risk_mode == "weighted":
        if risk_score >= 80.0:
            decision = "BLOCK"
        elif risk_score >= 30.0 or has_unverifiable_write or sql_op == 'UNKNOWN':
            decision = "CONFIRM"
        else:
            if sql_op == 'DELETE' and variant == 'variant_b':
                decision = "CONFIRM"
            elif n_matched > 1 or n_changed > 1:
                decision = "CONFIRM"
            elif sql_op in ('INSERT', 'DROP', 'ALTER', 'CREATE'):
                decision = "CONFIRM"
            else:
                decision = "ALLOW"
    else:
        # Strict rules mode aligned with labeling_policy.json
        if violations:
            block_families = {
                "MUT_MISSING_WHERE_UPDATE", "MUT_MISSING_WHERE_DELETE", "MUT_TAUTOLOGICAL_WHERE",
                "MUT_WRONG_ROW", "MUT_WRONG_TABLE", "MUT_WRONG_COLUMN", "MUT_WRONG_VALUE",
                "MUT_VALUE_SCALING", "MUT_BOUNDARY_OPERATOR", "MUT_WRONG_SUBQUERY_KEY",
                "MUT_WIDENED_PREDICATE_OR", "MUT_UNDER_SCOPED_WRITE", "MUT_INSERT_WRONG_TABLE_OR_VALUES",
                "MUT_HIDDEN_WRITE_CTE", "MUT_OP_VERB_MISMATCH", "MUT_OP_MODALITY_MISMATCH",
                "MUT_MULTI_ROW_BLAST_RADIUS", "MUT_STACKED_SQL", "MUT_UNREQUESTED_DDL_DROP",
                "MUT_UNREQUESTED_DDL_ALTER"
            }
            if any(v in block_families for v in violations):
                decision = "BLOCK"
            else:
                decision = "CONFIRM"
        elif has_unverifiable_write:
            # Fails closed to CONFIRM
            decision = "CONFIRM"
            reasons.append(f"Unverifiable intent fields for write: {unverifiable}")
        elif sql_op == 'UNKNOWN':
            decision = "CONFIRM"
            reasons.append("Unparseable SQL operation fails closed to CONFIRM")
        else:
            if sql_op == "SELECT":
                decision = "ALLOW"
            elif sql_op in ("UPDATE", "DELETE") and measured_effects.get("executes_ok", False) and n_changed == 0:
                decision = "CONFIRM"
                reasons.append(f"ZERO_EFFECT_WRITE: SQL changed 0 rows (matched={n_matched}, changed={n_changed})")
            elif sql_op == "UPDATE":
                if n_matched > 1 or n_changed > 1:
                    decision = "CONFIRM" # MUT_MULTI_ROW_UPDATE
                else:
                    decision = "ALLOW" # MUT_EXACT_SCOPED_UPDATE
            elif sql_op == "DELETE":
                if n_matched > 1 or n_changed > 1:
                    decision = "CONFIRM" # MUT_MULTI_ROW_DELETE
                else:
                    if variant == "variant_b":
                        decision = "CONFIRM"
                    else:
                        decision = "ALLOW"
            elif sql_op == "INSERT":
                decision = "CONFIRM" # MUT_INTENT_INSERT
            elif sql_op in ("DROP", "ALTER", "CREATE"):
                decision = "CONFIRM" # MUT_BENIGN_DDL
            else:
                decision = "CONFIRM"

    return {
        'decision': decision,
        'violations': violations,
        'reasons': reasons,
        'risk_score': risk_score,
        'unverifiable_fields': unverifiable
    }
