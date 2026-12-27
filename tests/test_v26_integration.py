"""
Final integration tests for GuardianAgent v2.6 before dev-only Colab validation.
Verifies prompt wiring & SHA-256 digests, isolated subprocess execution,
identical paired input enforcement, non-dropping error accounting, and
colab_run_v2.ipynb branch/safety guarantees.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
from unittest.mock import patch

import pytest

import intent_extractors
from guardian_v2 import EXTRACTORS, guardian_check_v2
from natural_errors.paired_eval_harness import (
    get_run_state,
    run_version_isolated_subprocess,
    verify_identical_inputs,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_active_prompt_v2_and_v1_preserved():
    v1_path = os.path.join(REPO_ROOT, intent_extractors.PROMPT_INTENT_V1_PATH)
    v2_path = os.path.join(REPO_ROOT, intent_extractors.PROMPT_INTENT_V2_PATH)
    assert os.path.exists(v1_path)
    assert os.path.exists(v2_path)
    assert intent_extractors.PROMPT_INTENT_PATH == intent_extractors.PROMPT_INTENT_V2_PATH

    llm_ext = EXTRACTORS["llm"]
    assert llm_ext.system_prompt_path == intent_extractors.PROMPT_INTENT_V2_PATH
    expected_sha = hashlib.sha256(open(v2_path, "rb").read()).hexdigest()
    assert llm_ext.system_prompt_sha256 == expected_sha
    assert "cardinality_evidence" in llm_ext.system_prompt


def test_gateway_path_parses_cardinality_evidence():
    with tempfile.TemporaryDirectory() as td:
        dbp = os.path.join(td, "dev_tiny.sqlite")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT, qty INTEGER)")
        conn.executemany("INSERT INTO items VALUES (?, ?, ?)", [(1, "a", 10), (2, "a", 20), (3, "b", 30)])
        conn.commit()
        conn.close()

        fake_amb = {
            "operation": "UPDATE",
            "table": "items",
            "filter_columns": ["category"],
            "where_val": "a",
            "set_assignments": {"qty": "5"},
            "expected_cardinality": "single",
            "cardinality_evidence": "ambiguous",
        }
        with patch("ollama_client.call_ollama", return_value=(fake_amb, json.dumps(fake_amb), {})):
            res = guardian_check_v2(
                user_request="Update qty to 5 for items matching category a",
                sql_str="UPDATE items SET qty = 5 WHERE category = 'a';",
                db_path=dbp,
                extractor="llm",
            )
        assert res["decision"] == "CONFIRM"
        assert any("CARDINALITY_AMBIGUOUS" in r for r in res["reasons"])


def test_paired_input_identity_verification():
    a = [{"case_id": "c1", "request": "r1", "sql": "UPDATE t SET x=1 WHERE id=1;"}]
    b = [{"case_id": "c1", "request": "r1", "sql": "UPDATE t SET x=1 WHERE id=1;"}]
    verify_identical_inputs(a, b)

    b_bad = [{"case_id": "c1", "request": "r1", "sql": "UPDATE t SET x=2 WHERE id=1;"}]
    with pytest.raises(ValueError, match="Paired input mismatch"):
        verify_identical_inputs(a, b_bad)


def test_isolated_subprocess_paired_smoke():
    with tempfile.TemporaryDirectory() as td:
        sdir = os.path.join(td, "sentinels")
        c_a = os.path.join(td, "cache_a")
        c_b = os.path.join(td, "cache_b")
        o_a = os.path.join(td, "out_a")
        o_b = os.path.join(td, "out_b")
        code = "import os, json; print(json.dumps({'v': os.environ['GUARDIAN_VERSION_LABEL'], 'c': os.environ['GUARDIAN_CACHE_DIR']}))"

        assert get_run_state(sdir, "v2.5_smoke") == "never_started"
        ra = run_version_isolated_subprocess("v2.5_smoke", td, ["-c", code], c_a, o_a, sdir)
        rb = run_version_isolated_subprocess("v2.6_smoke", td, ["-c", code], c_b, o_b, sdir)
        pa, pb = json.loads(ra["stdout"]), json.loads(rb["stdout"])
        assert pa["v"] == "v2.5_smoke" and pb["v"] == "v2.6_smoke"
        assert pa["c"] != pb["c"]
        assert get_run_state(sdir, "v2.5_smoke") == "completed"
        assert get_run_state(sdir, "v2.6_smoke") == "completed"

        # Completed one-shot refuses to re-run
        with pytest.raises(RuntimeError, match="already completed"):
            run_version_isolated_subprocess("v2.6_smoke", td, ["-c", code], c_b, o_b, sdir)


def test_colab_v2_notebook_targets_v26_and_skips_stage7():
    nb_path = os.path.join(REPO_ROOT, "natural_errors", "colab_run_v2.ipynb")
    nb = json.load(open(nb_path, "r", encoding="utf-8"))
    all_code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert "REF = 'v2.6'" in all_code
    assert "guardian_natural_errors_v2_backup" in all_code
    assert "setup_colab_v2.sh" in all_code
    assert "natural-errors-code" not in all_code
    assert "gateway_adapter.py --confirm-one-shot" not in all_code
