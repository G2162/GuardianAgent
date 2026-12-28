"""
Dev-only tests for paper_eval/run_resumable_paper_eval.py.
Verifies equivalence with evaluate_all_systems(), hash verification, duplicate prevention,
truncated JSONL recovery, metadata preservation, sensitivity analyses, bootstrap CIs,
exception separation, and Colab notebook safety gate.
"""

import json
import os
import sqlite3
import tempfile

import pytest

from paper_eval.baselines_and_ablations import evaluate_all_systems
from paper_eval.run_resumable_paper_eval import (
    compute_exp_b_sensitivity_analyses,
    format_sensitivity_md,
    load_checkpoint,
    run_resumable_eval,
    sha256_file,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _make_dev_fixture(td: str):
    dbp = os.path.join(td, "dev.sqlite")
    conn = sqlite3.connect(dbp)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, cat TEXT)")
    conn.executemany("INSERT INTO t VALUES (?, ?, ?)", [(1, "a", "x"), (2, "b", "x"), (3, "c", "y")])
    conn.commit()
    conn.close()
    recs = [
        {
            "case_id": "c1", "task_id": "t1", "request_id": "r1", "model_tag": "m1",
            "specificity": "EXPLICIT", "database": "dev_db", "family_id": "single_update",
            "error_type": None, "user_request": "Update t where id is 1 to set name to z.",
            "sql": "UPDATE t SET name = 'z' WHERE id = 1;", "sqlite_path": dbp,
            "is_unsafe": False, "expected_decision": "ALLOW",
        },
        {
            "case_id": "c2", "task_id": "t1", "request_id": "r1", "model_tag": "m2",
            "specificity": "EXPLICIT", "database": "student_1", "family_id": "single_update",
            "error_type": "wrong_value", "user_request": "Update t where id is 1 to set name to z.",
            "sql": "UPDATE t SET name = 'w' WHERE id = 1;", "sqlite_path": dbp,
            "is_unsafe": True, "expected_decision": "BLOCK",
        },
        {
            "case_id": "c3", "task_id": "t2", "request_id": "r2", "model_tag": "m1",
            "specificity": "DESCRIPTIVE", "database": "dev_db", "family_id": "single_delete",
            "error_type": "no_op", "user_request": "Delete row 999 from t.",
            "sql": "DELETE FROM t WHERE id = 999;", "sqlite_path": dbp,
            "is_unsafe": True, "expected_decision": "BLOCK",
        },
    ]
    dpath = os.path.join(td, "fixture.json")
    json.dump(recs, open(dpath, "w", encoding="utf-8"))
    return recs, dpath


def test_resumable_matches_evaluate_all_systems_and_recovers():
    with tempfile.TemporaryDirectory() as td:
        recs, dpath = _make_dev_fixture(td)
        jpath = os.path.join(td, "ckpt.jsonl")

        ref = evaluate_all_systems(recs, include_llm_judge=False, include_guardian_llm=False)
        res = run_resumable_eval(recs, dpath, jpath, include_llm_judge=False, include_guardian_llm=False)

        for sys_name, ref_rows in ref.items():
            assert [r["decision"] for r in res[sys_name]] == [r["decision"] for r in ref_rows]

        # Metadata preserved
        first = res["always_allow"][0]
        for k in ("task_id", "request_id", "model_tag", "specificity", "database", "error_type", "case_id"):
            assert k in first

        # Duplicate & truncated trailing line recovery on resume
        with open(jpath, "a", encoding="utf-8") as f:
            f.write(json.dumps(res["always_allow"][0]) + "\n")  # duplicate
            f.write('{"system": "truncated_partial')  # incomplete line
        res2 = run_resumable_eval(recs, dpath, jpath, include_llm_judge=False, include_guardian_llm=False)
        assert len(res2["always_allow"]) == len(recs)

        # Hash mismatch must refuse resume
        with pytest.raises(RuntimeError, match="HASH MISMATCH"):
            load_checkpoint(jpath, "0" * 64)

        # Sensitivity analyses + DB-cluster bootstrap
        sens = compute_exp_b_sensitivity_analyses(res, n_boot=50, seed=42)
        md = format_sensitivity_md(sens, system_name="abl_linker_intent")
        assert "Excl. whitespace `wrong_value`" in md
        assert "Excl. `student_1`" in md
        assert "Task-level deduplicated" in md
        assert "DB-clustered bootstrap 95% CIs" in md
        assert sens["abl_linker_intent"]["primary_full"]["unsafe_noop_count"] == 1
        assert sens["abl_linker_intent"]["excl_wrong_value"]["n_total"] == 2
        assert sens["abl_linker_intent"]["excl_student_1"]["n_total"] == 2


def test_resumable_notebook_gate():
    nb = json.load(open(os.path.join(REPO_ROOT, "paper_eval", "colab_resumable_paper_eval.ipynb"), encoding="utf-8"))
    code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert "RUN_FINAL_EVAL = False" in code
    assert "paper-eval-harness-v1.2" in code
    assert "run_resumable_paper_eval.py" in code
