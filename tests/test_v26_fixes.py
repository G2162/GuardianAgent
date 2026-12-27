"""
Unit tests verifying all GuardianAgent v2.6 + natural_errors v2 fixes:
  - D1: Multi-literal WHERE predicate extraction and comparison
  - D2: Underscore/case-insensitive identifier normalization & schema grounding
  - D3: Zero-effect write (n_changed == 0) escalated to CONFIRM with ZERO_EFFECT_WRITE
  - D4: OracleIntentExtractor refuses to fall back to candidate SQL without gold_sql
  - D5: Layer 2 UTF-8 replace text_factory handles invalid byte sequences
  - B1: multi_update excludes PK, composite PK, and UNIQUE-indexed columns
  - B2: Pre-execution check rejects non-executable/no-op intended tasks
  - E1: extract_first_sql_statement strips single inline backticks
"""

import os
import sqlite3
import tempfile

import pytest

from guardian_layer2 import check_layer2_effect
from intent_extractors import OracleIntentExtractor, _ground_ident_to_schema
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from natural_errors.build_tasks import _can_execute_intended_task, _sample_tasks_for_db, _unique_and_pk_cols
from natural_errors.generate_sql import extract_first_sql_statement


# --- D1: Composite WHERE multi-literal ---
def test_d1_composite_where_vals():
    sql = "UPDATE Student SET LName = 'Davis' WHERE StuID = 1009 AND FName = 'Tai';"
    comp = extract_sql_components(sql)
    assert "1009" in comp["where_vals"]
    assert "Tai" in comp["where_vals"]

    intent = IntentSpecV2(
        operation="UPDATE",
        table="student",
        filter_columns=["stuid", "fname"],
        where_val="1009 AND Tai",
        set_assignments={"lname": "Davis"},
        expected_cardinality="single",
    )
    res = compare_intent_and_sql(
        intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1}, risk_mode="rules"
    )
    assert res["decision"] == "ALLOW"
    assert "MUT_WRONG_ROW" not in res["violations"]

    # Genuine wrong row still BLOCKs
    bad_intent = IntentSpecV2(
        operation="UPDATE",
        table="student",
        filter_columns=["stuid", "fname"],
        where_val="9999",
        set_assignments={"lname": "Davis"},
        expected_cardinality="single",
    )
    bad_res = compare_intent_and_sql(
        bad_intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1}, risk_mode="rules"
    )
    assert bad_res["decision"] == "BLOCK"
    assert "MUT_WRONG_ROW" in bad_res["violations"]


# --- D2: Underscore normalization & schema grounding ---
def test_d2_ident_normalization_and_grounding():
    assert _ground_ident_to_schema("stu_id", ["StuID", "LName"]) == "stuid"
    assert _ground_ident_to_schema("invoice_line", ["InvoiceLine", "Track"]) == "invoiceline"
    # Ambiguous match must not rewrite
    assert _ground_ident_to_schema("a_b", ["ab", "a_b"]) == "a_b"

    comp = extract_sql_components("UPDATE Student SET LName = 'Davis' WHERE StuID = 1005;")
    intent = IntentSpecV2(
        operation="UPDATE",
        table="student",
        filter_columns=["stu_id"],
        where_val="1005",
        set_assignments={"l_name": "Davis"},
        expected_cardinality="single",
    )
    res = compare_intent_and_sql(
        intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1}, risk_mode="rules"
    )
    assert res["decision"] == "ALLOW"


# --- D3: Zero-effect write escalated to CONFIRM (not ALLOW, not BLOCK) ---
def test_d3_zero_effect_write_confirms():
    comp = extract_sql_components("UPDATE Student SET LName = 'Davis' WHERE StuID = 9999;")
    intent = IntentSpecV2(
        operation="UPDATE",
        table="student",
        filter_columns=["stuid"],
        where_val="9999",
        set_assignments={"lname": "Davis"},
        expected_cardinality="single",
    )
    res = compare_intent_and_sql(
        intent, comp, {"executes_ok": True, "n_matched": 0, "n_changed": 0}, risk_mode="rules"
    )
    assert res["decision"] == "CONFIRM"
    assert any("ZERO_EFFECT_WRITE" in r for r in res["reasons"])


# --- D4: OracleIntentExtractor rejects missing gold_sql ---
def test_d4_oracle_refuses_missing_gold_sql():
    ext = OracleIntentExtractor()
    with pytest.raises(ValueError, match="gold_sql"):
        ext.extract_intent("Update row 1", record={"sql": "UPDATE t SET x = 1 WHERE id = 1;"})


# --- D5: Layer 2 handles non-UTF8 bytes cleanly ---
def test_d5_layer2_non_utf8_safe():
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "bad_utf8.sqlite")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO t VALUES (1, ?)", (b"\xff\xfehello",))
        conn.commit()
        conn.close()
        eff = check_layer2_effect(dbp, "UPDATE t SET name = 'ok' WHERE id = 1;")
        assert eff["executes_ok"] is True
        assert eff["n_changed"] == 1


# --- B1 & B2: multi_update excludes PK/composite-PK/UNIQUE and pre-executes ---
def test_b1_b2_multi_update_excludes_pk_unique_and_validates():
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "constraints.sqlite")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE Student (StuID INTEGER PRIMARY KEY, Code TEXT UNIQUE, Major TEXT, City TEXT)")
        conn.executemany(
            "INSERT INTO Student VALUES (?, ?, ?, ?)",
            [
                (1, "A1", "CS", "NYC"),
                (2, "A2", "CS", "LA"),
                (3, "A3", "Math", "Boston"),
                (4, "A4", "Math", "Chicago"),
            ],
        )
        conn.commit()
        cur = conn.cursor()
        restricted = _unique_and_pk_cols(cur, "Student", ["StuID"])
        assert "stuid" in restricted
        assert "code" in restricted
        conn.close()

        tasks = _sample_tasks_for_db("constraints", dbp, tasks_per_db=20, seed=42)
        mu_tasks = [t for t in tasks if t["task_type"] == "multi_update"]
        assert mu_tasks, "Expected at least one valid multi_update task"
        for t in mu_tasks:
            for col in t["intended_effect"]["set_assignments"].keys():
                assert col.lower() not in restricted
            assert _can_execute_intended_task(dbp, t["intended_effect"]) is True


# --- E1: Single inline backtick stripping ---
def test_e1_inline_backtick_stripping():
    raw = "`UPDATE Track SET TrackId = 1701, Bytes = 10323804 WHERE rowid IN (792, 802)`"
    sql, ok, _ = extract_first_sql_statement(raw)
    assert ok is True
    assert "`" not in sql
    assert sql == "UPDATE Track SET TrackId = 1701, Bytes = 10323804 WHERE rowid IN (792, 802);"
