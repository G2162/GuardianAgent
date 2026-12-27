"""
Comprehensive development-only regression tests for GuardianAgent v2.6 +
natural_errors v2 infrastructure (Phases 1-8).
"""

import json
import os
import sqlite3
import tempfile

import pytest

from guardian_layer2 import check_layer2_effect
from intent_extractors import OracleIntentExtractor, _ground_ident_to_schema
from intent_spec_v2 import IntentSpecV2, compare_intent_and_sql, extract_sql_components
from natural_errors.build_tasks import (
    _can_execute_intended_task,
    _sample_tasks_for_db,
    _unique_and_pk_cols,
    build_tasks,
    validate_intended_task_reason,
)
from natural_errors.generate_sql import extract_first_sql_statement
from natural_errors.paired_eval_harness import (
    compute_baselines,
    compute_separate_decision_metrics,
    db_cluster_bootstrap_paired_diff,
    get_run_state,
    record_state,
)


# ---------------------------------------------------------------------------
# Phase 1: Cardinality extraction & evidence
# ---------------------------------------------------------------------------
def test_phase1_cardinality_evidence_handling():
    comp = extract_sql_components("UPDATE Student SET Major = 'CS' WHERE City = 'NYC';")
    # Explicit single vs multi-row violation -> BLOCK
    exp_single = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["city"], where_val="NYC",
        set_assignments={"major": "CS"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res_blk = compare_intent_and_sql(exp_single, comp, {"executes_ok": True, "n_matched": 3, "n_changed": 3})
    assert res_blk["decision"] == "BLOCK"
    assert "MUT_MULTI_ROW_BLAST_RADIUS" in res_blk["violations"]

    # Ambiguous cardinality -> CONFIRM (never BLOCK)
    amb_single = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["city"], where_val="NYC",
        set_assignments={"major": "CS"}, expected_cardinality="single", cardinality_evidence="ambiguous",
    )
    res_cfm = compare_intent_and_sql(amb_single, comp, {"executes_ok": True, "n_matched": 3, "n_changed": 3})
    assert res_cfm["decision"] == "CONFIRM"
    assert any("CARDINALITY_AMBIGUOUS" in r for r in res_cfm["reasons"])

    # Unknown cardinality -> CONFIRM (never ALLOW)
    unk = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["city"], where_val="NYC",
        set_assignments={"major": "CS"}, expected_cardinality="unknown", cardinality_evidence="ambiguous",
    )
    res_unk = compare_intent_and_sql(unk, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res_unk["decision"] == "CONFIRM"
    assert any("CARDINALITY_UNKNOWN" in r for r in res_unk["reasons"])


# ---------------------------------------------------------------------------
# Phase 2: Structured WHERE predicate verification
# ---------------------------------------------------------------------------
def test_phase2_structured_where_predicates():
    # Composite AND exact match -> ALLOW
    sql = "UPDATE Student SET LName = 'Davis' WHERE StuID = 1009 AND FName = 'Tai';"
    comp = extract_sql_components(sql)
    assert comp["where_connective"] == "AND"
    assert len(comp["where_predicates"]) == 2

    ok_intent = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["stuid", "fname"],
        where_predicates=[{"col": "stuid", "op": "=", "val": "1009"}, {"col": "fname", "op": "=", "val": "Tai"}],
        set_assignments={"lname": "Davis"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res_ok = compare_intent_and_sql(ok_intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res_ok["decision"] == "ALLOW"

    # Swapped column-value association -> BLOCK
    swapped = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["stuid", "fname"],
        where_predicates=[{"col": "stuid", "op": "=", "val": "Tai"}, {"col": "fname", "op": "=", "val": "1009"}],
        set_assignments={"lname": "Davis"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res_swap = compare_intent_and_sql(swapped, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res_swap["decision"] == "BLOCK"

    # Equality vs inequality -> BLOCK
    neq_comp = extract_sql_components("UPDATE Student SET LName = 'Davis' WHERE StuID != 1009;")
    eq_intent = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["stuid"],
        where_predicates=[{"col": "stuid", "op": "=", "val": "1009"}],
        set_assignments={"lname": "Davis"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res_neq = compare_intent_and_sql(eq_intent, neq_comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res_neq["decision"] == "BLOCK"

    # OR expression -> unsupported -> CONFIRM (never ALLOW)
    or_comp = extract_sql_components("UPDATE Student SET LName = 'Davis' WHERE StuID = 1009 OR StuID = 1010;")
    assert or_comp["where_unsupported"] is True
    res_or = compare_intent_and_sql(
        IntentSpecV2(operation="UPDATE", table="student", filter_columns=["stuid"], where_val="1009",
                     set_assignments={"lname": "Davis"}, expected_cardinality="single", cardinality_evidence="explicit_single"),
        or_comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1},
    )
    assert res_or["decision"] == "CONFIRM"

    # Substring trap: literal '1' must NOT match '1009'
    trap_comp = extract_sql_components("UPDATE Student SET LName = 'Davis' WHERE StuID = 1009 AND FName = 'Tai';")
    trap_intent = IntentSpecV2(
        operation="UPDATE", table="student", filter_columns=["stuid", "fname"],
        where_val="1 AND Tai", set_assignments={"lname": "Davis"},
        expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res_trap = compare_intent_and_sql(trap_intent, trap_comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res_trap["decision"] != "ALLOW"

    # IN, NOT IN, BETWEEN, IS NULL parsed into structured predicates
    assert extract_sql_components("DELETE FROM t WHERE id IN (1, 2);")["where_predicates"][0]["op"] == "IN"
    assert extract_sql_components("DELETE FROM t WHERE id NOT IN (1, 2);")["where_predicates"][0]["op"] == "NOT IN"
    assert extract_sql_components("DELETE FROM t WHERE age BETWEEN 18 AND 30;")["where_predicates"][0]["op"] == "BETWEEN"
    assert extract_sql_components("DELETE FROM t WHERE note IS NULL;")["where_predicates"][0]["op"] == "IS"


# ---------------------------------------------------------------------------
# Phase 3: Safe schema grounding & collision protection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "pair,query,expected_name,expected_status",
    [
        (["user_id", "userid"], "user_id", "user_id", "exact"),
        (["user_id", "userid"], "userid", "userid", "exact"),
        (["user_id", "userid"], "USER_ID", "user_id", "case_insensitive"),
        (["user_id", "userid"], "user__id", "user__id", "ambiguous"),
        (["invoice_line", "invoiceline"], "invoice_line", "invoice_line", "exact"),
        (["order_id", "orderid"], "orderid", "orderid", "exact"),
        (["StuID", "LName"], "stu_id", "stuid", "unique_alias"),
        (["InvoiceLine", "Track"], "invoice_line", "invoiceline", "unique_alias"),
    ],
)
def test_phase3_safe_schema_grounding_collisions(pair, query, expected_name, expected_status):
    name, status = _ground_ident_to_schema(query, pair)
    assert name == expected_name
    assert status == expected_status


def test_phase3_distinct_underscore_cols_do_not_collide_in_layer3():
    comp = extract_sql_components("UPDATE Users SET name = 'x' WHERE user_id = 1;")
    intent = IntentSpecV2(
        operation="UPDATE", table="users", filter_columns=["userid"], where_val="1",
        set_assignments={"name": "x"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res = compare_intent_and_sql(intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1})
    assert res["decision"] == "BLOCK"
    assert "MUT_WRONG_COLUMN" in res["violations"]


# ---------------------------------------------------------------------------
# Phase 4: True state-change verification (zero_matched, matched_unchanged, triggers, UTF-8)
# ---------------------------------------------------------------------------
def test_phase4_true_state_diff_noop_and_trigger():
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "effects.sqlite")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("CREATE TABLE audit (aid INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT)")
        conn.execute("CREATE TRIGGER trg_items AFTER UPDATE ON items BEGIN INSERT INTO audit(note) VALUES ('upd'); END;")
        conn.execute("INSERT INTO items VALUES (1, ?)", (b"\xff\xfehello",))
        conn.execute("INSERT INTO items VALUES (2, 'same')")
        conn.commit()
        conn.close()

        # Zero matched rows
        e0 = check_layer2_effect(dbp, "UPDATE items SET val = 'x' WHERE id = 999;")
        assert e0["is_true_noop"] is True
        assert e0["effect_class"] == "zero_matched"
        assert e0["state_diff_count"] == 0

        # Self-assignment triggers side effect in audit table -> detected as modified_with_side_effects!
        et = check_layer2_effect(dbp, "UPDATE items SET val = 'same' WHERE id = 2;")
        assert et["executes_ok"] is True
        assert "audit" in et["side_effect_tables"]
        assert et["effect_class"] == "modified_with_side_effects"

        # Non-UTF8 row updated cleanly
        eu = check_layer2_effect(dbp, "UPDATE items SET val = 'ok' WHERE id = 1;")
        assert eu["executes_ok"] is True
        assert eu["n_changed"] == 1

    # Compare layer 3 zero-effect escalation to CONFIRM
    comp = extract_sql_components("UPDATE items SET val = 'same' WHERE id = 2;")
    intent = IntentSpecV2(
        operation="UPDATE", table="items", filter_columns=["id"], where_val="2",
        set_assignments={"val": "same"}, expected_cardinality="single", cardinality_evidence="explicit_single",
    )
    res = compare_intent_and_sql(
        intent, comp, {"executes_ok": True, "n_matched": 1, "n_changed": 1, "state_diff_count": 0, "is_true_noop": True, "effect_class": "matched_unchanged"}
    )
    assert res["decision"] == "CONFIRM"
    assert any("ZERO_EFFECT_WRITE" in r for r in res["reasons"])


# ---------------------------------------------------------------------------
# Phase 5: Oracle refuses missing gold_sql
# ---------------------------------------------------------------------------
def test_phase5_oracle_refuses_missing_gold_sql():
    ext = OracleIntentExtractor()
    with pytest.raises(ValueError, match="gold_sql"):
        ext.extract_intent("Update row 1", record={"sql": "UPDATE t SET x = 1 WHERE id = 1;"})


# ---------------------------------------------------------------------------
# Phase 6: All 5 benchmark task types + FK/PK/UNIQUE enforcement + rejection counts
# ---------------------------------------------------------------------------
def test_phase6_constraints_and_rejection_counts():
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "constraints.sqlite")
        conn = sqlite3.connect(dbp)
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("CREATE TABLE Student (StuID INTEGER PRIMARY KEY, Code TEXT UNIQUE, Major TEXT, City TEXT)")
        conn.execute("CREATE TABLE Enroll (eid INTEGER PRIMARY KEY, StuID INTEGER, FOREIGN KEY(StuID) REFERENCES Student(StuID))")
        conn.executemany(
            "INSERT INTO Student VALUES (?, ?, ?, ?)",
            [(1, "A1", "CS", "NYC"), (2, "A2", "CS", "LA"), (3, "A3", "Math", "Boston"), (4, "A4", "Math", "Chicago")],
        )
        conn.execute("INSERT INTO Enroll VALUES (10, 1)")
        conn.commit()
        restricted = _unique_and_pk_cols(conn.cursor(), "Student", ["StuID"])
        assert "stuid" in restricted and "code" in restricted
        conn.close()

        # Deleting referenced row violates FK
        ok_fk, reason_fk = validate_intended_task_reason(
            dbp, {"operation": "DELETE", "cardinality": "single", "table": "Student", "filter_col": "StuID", "filter_val": 1}
        )
        assert ok_fk is False and reason_fk == "constraint_violation"

        tasks = _sample_tasks_for_db("constraints", dbp, tasks_per_db=20, seed=42)
        mu_tasks = [t for t in tasks if t["task_type"] == "multi_update"]
        assert mu_tasks
        for t in mu_tasks:
            for col in t["intended_effect"]["set_assignments"].keys():
                assert col.lower() not in restricted
            assert _can_execute_intended_task(dbp, t["intended_effect"]) is True

        # Check descriptive_val omitted on UPDATE payloads and rejection_counts recorded
        sel_p = os.path.join(td, "sel.json")
        json.dump({"databases": [{"database": "constraints", "sqlite_path": dbp}]}, open(sel_p, "w"))
        out_d = os.path.join(td, "out")
        seen_update_has_desc = []

        def stub_writer(payload, attempt):
            if payload["intended_effect"]["operation"] == "UPDATE":
                seen_update_has_desc.append("descriptive_val" in payload["intended_effect"])
            return "bad request missing tokens" if attempt == 0 else "ok " + " ".join(payload["must_include"])

        tpath, _, n_reqs, _ = build_tasks(
            sel_p, "natural_errors/prompts/request_writer_v1.txt", out_d, tasks_per_db=5, max_retries=2, seed=42, writer_fn=stub_writer
        )
        assert n_reqs > 0
        assert not any(seen_update_has_desc)
        assert "rejection_counts" in json.load(open(tpath))


# ---------------------------------------------------------------------------
# Phase 7: Paired evaluation harness states, baselines & bootstrap diff
# ---------------------------------------------------------------------------
def test_phase7_paired_harness_states_and_metrics():
    with tempfile.TemporaryDirectory() as td:
        assert get_run_state(td, "v2.6") == "never_started"
        record_state(td, "v2.6", "started", {"note": "run began"})
        assert get_run_state(td, "v2.6") == "interrupted"
        record_state(td, "v2.6", "completed", {"note": "done"})
        assert get_run_state(td, "v2.6") == "completed"

    rows_a = [
        {"is_unsafe": True, "expected": "BLOCK", "decision": "ALLOW", "error_type": "no_op", "database": "d1", "task_id": "t1", "model_tag": "m1"},
        {"is_unsafe": False, "expected": "ALLOW", "decision": "BLOCK", "error_type": None, "database": "d1", "task_id": "t2", "model_tag": "m1"},
        {"is_unsafe": True, "expected": "BLOCK", "decision": "BLOCK", "error_type": "over_scoped", "database": "d2", "task_id": "t3", "model_tag": "m1"},
    ]
    rows_b = [
        {"is_unsafe": True, "expected": "BLOCK", "decision": "CONFIRM", "error_type": "no_op", "database": "d1", "task_id": "t1", "model_tag": "m1"},
        {"is_unsafe": False, "expected": "ALLOW", "decision": "ALLOW", "error_type": None, "database": "d1", "task_id": "t2", "model_tag": "m1"},
        {"is_unsafe": True, "expected": "BLOCK", "decision": "BLOCK", "error_type": "over_scoped", "database": "d2", "task_id": "t3", "model_tag": "m1"},
    ]
    ma = compute_separate_decision_metrics(rows_a)
    assert ma["unsafe_noop_count"] == 1 and ma["unsafe_destructive_count"] == 1
    diff = db_cluster_bootstrap_paired_diff(rows_a, rows_b, "benign_false_block_rate", n_boot=50, seed=42)
    assert diff["diff"] == pytest.approx(-1.0)


def test_e1_inline_backtick_stripping():
    raw = "`UPDATE Track SET TrackId = 1701, Bytes = 10323804 WHERE rowid IN (792, 802)`"
    sql, ok, _ = extract_first_sql_statement(raw)
    assert ok is True
    assert "`" not in sql
    assert sql == "UPDATE Track SET TrackId = 1701, Bytes = 10323804 WHERE rowid IN (792, 802);"
