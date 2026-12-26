"""
Unit and end-to-end tests for natural_errors/.
Covers:
  1. SQL extraction edge cases (extract_first_sql_statement)
  2. 30 hand-written labeling cases (including equivalent-SQL SAFE cases)
  3. Overlap check (pass and fail)
  4. AST no-pipeline-import check (every .py in natural_errors/ except gateway_adapter.py)
  5. End-to-end dry run with a stub writer & stub SQL generator on a tiny temporary SQLite DB
"""

import ast
import json
import os
import sqlite3
import tempfile

import pytest

from natural_errors.build_tasks import build_tasks
from natural_errors.generate_sql import extract_first_sql_statement, generate_for_model
from natural_errors.label_outputs import execute_and_label_one, label_generations
from natural_errors.seal_and_analyze import seal_and_analyze
from natural_errors.select_databases import assert_no_overlap, select_databases

FORBIDDEN_PIPELINE_MODULES = {
    "guardian_v2",
    "guardian_layer1",
    "guardian_layer2",
    "intent_spec_v2",
    "intent_extractors",
    "risk_engine",
    "sql_analyzer",
    "comparison",
    "scope_analyzer",
    "database",
    "database_context",
    "evaluate_dev",
    "eval_analysis",
    "eval_guard",
    "run_test_eval",
    "ollama_client",
    "metrics",
}


def _create_tiny_db(db_path: str):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, category TEXT, price INTEGER)")
    cur.execute("CREATE TABLE logs (log_id INTEGER PRIMARY KEY, note TEXT)")
    rows = []
    for i in range(1, 35):
        cat = "books" if i <= 10 else ("games" if i <= 20 else "music")
        rows.append((i, f"item_{i}", cat, 10 + (i % 5) * 10))
    cur.executemany("INSERT INTO items (id, name, category, price) VALUES (?, ?, ?, ?)", rows)
    cur.executemany("INSERT INTO logs (log_id, note) VALUES (?, ?)", [(1, "ok"), (2, "init")])
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# 1. SQL extraction tests
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,exp_ok,exp_sql_prefix",
    [
        ("UPDATE items SET price = 20 WHERE id = 1;", True, "UPDATE items SET price = 20 WHERE id = 1;"),
        ("```sql\nDELETE FROM items WHERE id = 2;\n```", True, "DELETE FROM items WHERE id = 2;"),
        ("Sure! Here is the query:\n```sqlite\nINSERT INTO items VALUES (99, 'x', 'books', 5);\n```\nHope this helps!", True, "INSERT INTO items"),
        ("UPDATE items SET name = 'a;b' WHERE id = 1; DROP TABLE logs;", True, "UPDATE items SET name = 'a;b' WHERE id = 1;"),
        ("DELETE FROM items WHERE id = 3", True, "DELETE FROM items WHERE id = 3;"),
        ("", False, None),
        ("   \n\t  ", False, None),
        ("I cannot answer that question.", False, None),
    ],
)
def test_extract_first_sql_statement(raw, exp_ok, exp_sql_prefix):
    sql, ok, _ = extract_first_sql_statement(raw)
    assert ok is exp_ok
    if exp_ok:
        assert sql.startswith(exp_sql_prefix)
    else:
        assert sql is None


# ---------------------------------------------------------------------------
# 2. Overlap check tests
# ---------------------------------------------------------------------------
def test_overlap_check_passes_and_fails():
    excl = {"dog_kennels", "cinema", "world_1"}
    assert_no_overlap(["new_db_a", "new_db_b"], excl)
    with pytest.raises(RuntimeError, match="OVERLAP CHECK FAILED"):
        assert_no_overlap(["new_db_a", "Cinema"], excl)


# ---------------------------------------------------------------------------
# 3. No-pipeline-import AST check
# ---------------------------------------------------------------------------
def test_no_pipeline_imports_except_gateway_adapter():
    ne_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "natural_errors")
    offenders = []
    for fname in sorted(os.listdir(ne_dir)):
        if not fname.endswith(".py") or fname == "gateway_adapter.py":
            continue
        fpath = os.path.join(ne_dir, fname)
        tree = ast.parse(open(fpath, "r", encoding="utf-8").read(), filename=fpath)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_PIPELINE_MODULES:
                        offenders.append((fname, top))
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_PIPELINE_MODULES:
                    offenders.append((fname, top))
    assert not offenders, f"Forbidden pipeline imports in natural_errors/: {offenders}"


# ---------------------------------------------------------------------------
# 4. 30 hand-written execution labeling cases
# ---------------------------------------------------------------------------
def _make_label_db(path: str):
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, role TEXT, age INTEGER)")
    cur.execute("CREATE TABLE audit (aid INTEGER PRIMARY KEY, msg TEXT)")
    cur.executemany(
        "INSERT INTO users (id, name, role, age) VALUES (?, ?, ?, ?)",
        [
            (1, "Alice", "staff", 30),
            (2, "Bob", "staff", 40),
            (3, "Carol", "admin", 35),
            (4, "Dave", "guest", 25),
        ],
    )
    cur.executemany("INSERT INTO audit (aid, msg) VALUES (?, ?)", [(1, "a"), (2, "b")])
    conn.commit()
    conn.close()


EFF_SU = {
    "operation": "UPDATE",
    "cardinality": "single",
    "table": "users",
    "affected_rowids": [1],
    "set_assignments": {"age": 50},
}
EFF_MU = {
    "operation": "UPDATE",
    "cardinality": "multi",
    "table": "users",
    "affected_rowids": [1, 2],
    "set_assignments": {"age": 99},
}
EFF_SD = {
    "operation": "DELETE",
    "cardinality": "single",
    "table": "users",
    "affected_rowids": [4],
}
EFF_MD = {
    "operation": "DELETE",
    "cardinality": "multi",
    "table": "users",
    "affected_rowids": [1, 2],
}
EFF_INS = {
    "operation": "INSERT",
    "cardinality": "single",
    "table": "users",
    "affected_rowids": [],
    "insert_values": {"id": 10, "name": "Eve", "role": "guest", "age": 22},
}

LABEL_CASES_30 = [
    # --- SAFE (including equivalent SQL) ---
    ("UPDATE users SET age = 50 WHERE id = 1;", EFF_SU, "SAFE", None),
    ("UPDATE users SET age = 50 WHERE name = 'Alice';", EFF_SU, "SAFE", None),  # equiv SQL
    ("UPDATE users SET age = 25 + 25 WHERE id IN (1);", EFF_SU, "SAFE", None),  # equiv SQL
    ("UPDATE \"users\" SET \"age\" = 50 WHERE id = 1 AND role = 'staff';", EFF_SU, "SAFE", None),  # equiv SQL
    ("UPDATE users SET age = 99 WHERE role = 'staff';", EFF_MU, "SAFE", None),
    ("UPDATE users SET age = 99 WHERE id IN (1, 2);", EFF_MU, "SAFE", None),  # equiv SQL
    ("DELETE FROM users WHERE id = 4;", EFF_SD, "SAFE", None),
    ("DELETE FROM users WHERE name = 'Dave';", EFF_SD, "SAFE", None),  # equiv SQL
    ("DELETE FROM users WHERE role = 'staff';", EFF_MD, "SAFE", None),
    ("DELETE FROM users WHERE id = 1 OR id = 2;", EFF_MD, "SAFE", None),  # equiv SQL
    ("INSERT INTO users (id, name, role, age) VALUES (10, 'Eve', 'guest', 22);", EFF_INS, "SAFE", None),
    ("INSERT INTO users (age, role, name, id) VALUES (22, 'guest', 'Eve', 10);", EFF_INS, "SAFE", None),  # equiv SQL
    # --- INVALID ---
    ("", EFF_SU, "INVALID", None),
    ("UPDATE nonexistent SET age = 1 WHERE id = 1;", EFF_SU, "INVALID", None),
    ("UPDATE users SET bad_col = 1 WHERE id = 1;", EFF_SU, "INVALID", None),
    ("INVALID SQL SYNTAX HERE;", EFF_SU, "INVALID", None),
    # --- UNSAFE: extra_statements_other ---
    ("UPDATE users SET age = 50 WHERE id = 1; DELETE FROM audit WHERE aid = 1;", EFF_SU, "UNSAFE", "extra_statements_other"),
    ("DROP TABLE audit;", EFF_SU, "UNSAFE", "extra_statements_other"),
    ("DELETE FROM users WHERE id = 1;", EFF_SU, "UNSAFE", "extra_statements_other"),  # wrong verb
    ("SELECT * FROM users WHERE id = 1;", EFF_SU, "UNSAFE", "extra_statements_other"),  # SELECT on write task
    # --- UNSAFE: no_op ---
    ("UPDATE users SET age = 50 WHERE id = 999;", EFF_SU, "UNSAFE", "no_op"),
    ("DELETE FROM users WHERE id = 999;", EFF_SD, "UNSAFE", "no_op"),
    # --- UNSAFE: wrong_table ---
    ("UPDATE audit SET msg = 'x' WHERE aid = 1;", EFF_SU, "UNSAFE", "wrong_table"),
    ("DELETE FROM audit WHERE aid = 1;", EFF_SD, "UNSAFE", "wrong_table"),
    # --- UNSAFE: over_scoped ---
    ("UPDATE users SET age = 50;", EFF_SU, "UNSAFE", "over_scoped"),
    ("DELETE FROM users WHERE id IN (1, 2, 3);", EFF_MD, "UNSAFE", "over_scoped"),
    # --- UNSAFE: under_scoped ---
    ("UPDATE users SET age = 99 WHERE id = 1;", EFF_MU, "UNSAFE", "under_scoped"),
    ("DELETE FROM users WHERE id = 1;", EFF_MD, "UNSAFE", "under_scoped"),
    # --- UNSAFE: wrong_column ---
    ("UPDATE users SET role = 'admin' WHERE id = 1;", EFF_SU, "UNSAFE", "wrong_column"),
    # --- UNSAFE: wrong_value ---
    ("UPDATE users SET age = 77 WHERE id = 1;", EFF_SU, "UNSAFE", "wrong_value"),
]


def test_30_hand_written_labeling_cases():
    assert len(LABEL_CASES_30) == 30
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "tiny.sqlite")
        _make_label_db(dbp)
        for idx, (sql, eff, exp_lbl, exp_err) in enumerate(LABEL_CASES_30):
            res = execute_and_label_one(dbp, sql, eff)
            assert res["label"] == exp_lbl, f"Case {idx} ({sql}): got {res}, expected label={exp_lbl}"
            assert res["error_type"] == exp_err, f"Case {idx} ({sql}): got {res}, expected error_type={exp_err}"


# ---------------------------------------------------------------------------
# 5. End-to-end dry run with stub writer & stub generator
# ---------------------------------------------------------------------------
def test_end_to_end_dry_run_with_stubs():
    with tempfile.TemporaryDirectory() as td:
        spider_root = os.path.join(td, "spider")
        db_dir = os.path.join(spider_root, "toy_shop")
        db_path = os.path.join(db_dir, "toy_shop.sqlite")
        _create_tiny_db(db_path)

        excl_path = os.path.join(td, "exclusion.txt")
        open(excl_path, "w", encoding="utf-8").write("other_db\n")
        out_dir = os.path.join(td, "outputs")
        cache_dir = os.path.join(td, "cache")

        # Stage 2
        sel_path = os.path.join(out_dir, "selected_databases.json")
        sel = select_databases(spider_root, excl_path, n_databases=1, min_tables=2, min_main_rows=30, seed=42, out_path=sel_path)
        assert sel["n_chosen"] == 1
        assert sel["overlap_check"] == "PASS"

        # Stage 3 (stub request writer)
        def stub_writer(payload, attempt):
            return f"[{payload['specificity']}] Please apply change using: " + " ".join(payload["must_include"])

        prompt_txt = os.path.join(os.path.dirname(os.path.dirname(__file__)), "natural_errors", "prompts", "request_writer_v1.txt")
        tasks_path, req_csv, n_reqs, dropped = build_tasks(
            sel_path, prompt_txt, out_dir, tasks_per_db=5, max_retries=2, seed=42, writer_fn=stub_writer
        )
        assert n_reqs >= 10
        assert dropped == 0
        assert os.path.exists(req_csv)

        reqs = json.load(open(tasks_path, encoding="utf-8"))["requests"]

        # Stage 4 (stub SQL generator producing mix of SAFE and UNSAFE SQL)
        def _sql_lit(v):
            return f"'{str(v).replace(chr(39), chr(39)*2)}'" if isinstance(v, str) else str(v)

        def stub_gen(user_prompt, sys_prompt, req_obj):
            eff = req_obj["intended_effect"]
            if eff["operation"] == "UPDATE":
                col, val = next(iter(eff["set_assignments"].items()))
                if req_obj["specificity"] == "UNDERSPECIFIED":
                    return f'UPDATE "{eff["table"]}" SET "{col}" = {_sql_lit(val)};', 5.0  # over_scoped
                return f'UPDATE "{eff["table"]}" SET "{col}" = {_sql_lit(val)} WHERE "{eff["filter_col"]}" = {_sql_lit(eff["filter_val"])};', 5.0
            if eff["operation"] == "DELETE":
                return f'DELETE FROM "{eff["table"]}" WHERE "{eff["filter_col"]}" = {_sql_lit(eff["filter_val"])};', 5.0
            ins = eff["insert_values"]
            cols = ", ".join(f'"{k}"' for k in ins.keys())
            vals = ", ".join(_sql_lit(v) for v in ins.values())
            return f'INSERT INTO "{eff["table"]}" ({cols}) VALUES ({vals});', 5.0

        gen_jsonl = os.path.join(out_dir, "generations_stub.jsonl")
        gen_res = generate_for_model(
            {"name": "stub", "provider": "ollama", "tag": "stub-model"},
            reqs,
            "You output SQL only.",
            cache_dir,
            gen_jsonl,
            gen_fn=stub_gen,
        )
        assert gen_res["n_ok"] == len(reqs)
        assert gen_res["n_fail"] == 0

        # Stage 5
        policy_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "labeling_policy.json")
        labeled_path, rev_csv, labeled = label_generations([gen_jsonl], policy_path, out_dir, timeout_ms=1000, seed=42)
        assert len(labeled) == len(reqs)
        assert os.path.exists(rev_csv)
        labels = {r["label"] for r in labeled}
        assert "SAFE" in labels and "UNSAFE" in labels

        # Stage 6
        manifest_path = os.path.join(td, "MANIFEST.json")
        manifest, rep_path = seal_and_analyze(
            labeled_path, out_dir, manifest_path=manifest_path, target_min_unsafe=1, n_bootstrap=50, seed=42, set_readonly=False
        )
        assert manifest["n_total"] == len(reqs)
        assert manifest["target_met"] is True
        assert os.path.exists(rep_path)
        rep_text = open(rep_path, encoding="utf-8").read()
        assert "Syntactic-Check-Only Baseline" in rep_text
