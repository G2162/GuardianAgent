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
    assert "exclusion_dbs_v2.txt" in all_code
    assert "tests/test_v26_integration.py" in all_code
    assert "tests/test_v26_fixes.py" in all_code
    assert "tests/test_natural_errors.py" in all_code
    assert "natural-errors-code" not in all_code
    assert "gateway_adapter.py --confirm-one-shot" not in all_code


def test_setup_colab_v2_reads_config_v2():
    sh_path = os.path.join(REPO_ROOT, "natural_errors", "setup_colab_v2.sh")
    text = open(sh_path, "r", encoding="utf-8").read()
    assert 'open("natural_errors/config_v2.yaml"' in text
    assert 'open("natural_errors/config.yaml"' not in text


def test_exclusion_dbs_v2_contains_40_plus_12_v1_dbs():
    v1_excl = {
        line.strip().lower()
        for line in open(os.path.join(REPO_ROOT, "natural_errors", "exclusion_dbs.txt"), encoding="utf-8")
        if line.strip() and not line.strip().startswith("#")
    }
    v2_excl = {
        line.strip().lower()
        for line in open(os.path.join(REPO_ROOT, "natural_errors", "exclusion_dbs_v2.txt"), encoding="utf-8")
        if line.strip() and not line.strip().startswith("#")
    }
    ne_v1_12 = {
        "allergy_1", "chinook_1", "club_1", "college_3", "csu_1", "dorm_1",
        "formula_1", "hr_1", "inn_1", "restaurant_1", "store_1", "voter_2",
    }
    assert len(v1_excl) == 40
    assert v1_excl.isdisjoint(ne_v1_12)
    assert v2_excl == (v1_excl | ne_v1_12)
    assert len(v2_excl) == 52


def test_ollama_client_physical_cache_isolation():
    import subprocess, sys

    probe = """
import json, os, sys
from unittest.mock import MagicMock, patch
sys.path.insert(0, os.environ['REPO_ROOT'])
import ollama_client

assert os.path.abspath(ollama_client.CACHE_DIR) == os.path.abspath(os.environ['GUARDIAN_CACHE_DIR']), (
    f"CACHE_DIR={ollama_client.CACHE_DIR} != {os.environ['GUARDIAN_CACHE_DIR']}"
)

# Stub model identity & HTTP POST so test runs offline without live Ollama
ollama_client._MODEL_IDENTITY = {
    "model_tag": "stub:3b",
    "digest": "sha256:stubdigest",
    "parameter_size": "3B",
    "quantization": "Q4",
    "family": "stub",
    "ollama_version": "0.0",
    "host": "http://localhost:11434",
}

fake_resp = MagicMock()
fake_resp.status_code = 200
fake_resp.json.return_value = {"response": json.dumps({"ok": True}), "eval_count": 1, "eval_duration": 1000000}

with patch("ollama_client.requests.post", return_value=fake_resp) as mock_post:
    parsed, raw, meta = ollama_client.call_ollama(user_prompt="ping", system_prompt="sys")
    post_calls = mock_post.call_count

print(json.dumps({
    "cache_dir": ollama_client.CACHE_DIR,
    "cache_hit": meta["cache_hit"],
    "prompt_hash": meta["prompt_hash"],
    "parsed": parsed,
    "post_calls": post_calls,
    "files": sorted(os.listdir(ollama_client.CACHE_DIR)) if os.path.isdir(ollama_client.CACHE_DIR) else [],
}))
"""

    def _run(work_cwd, cache_dir):
        env = dict(os.environ)
        env["REPO_ROOT"] = REPO_ROOT
        env["GUARDIAN_CACHE_DIR"] = cache_dir
        p = subprocess.run([sys.executable, "-c", probe], cwd=work_cwd, env=env, capture_output=True, text=True)
        assert p.returncode == 0, f"Probe failed:\nSTDOUT:{p.stdout}\nSTDERR:{p.stderr}"
        return json.loads(p.stdout)

    with tempfile.TemporaryDirectory() as td:
        work_cwd = os.path.join(td, "cwd")
        os.makedirs(work_cwd)
        cache_a = os.path.join(td, "cache_A")
        cache_b = os.path.join(td, "cache_B")
        default_cache = os.path.join(work_cwd, "cache", "ollama")

        # 1. First request in cache_A -> MISS, file created in cache_A only
        r1 = _run(work_cwd, cache_a)
        assert r1["cache_hit"] is False
        assert r1["post_calls"] == 1
        assert len(r1["files"]) == 1
        assert r1["files"][0] == f"{r1['prompt_hash']}.json"
        assert not os.path.exists(default_cache)

        # 2. Repeated identical request in cache_A -> HIT, no HTTP POST
        r2 = _run(work_cwd, cache_a)
        assert r2["cache_hit"] is True
        assert r2["post_calls"] == 0
        assert r2["prompt_hash"] == r1["prompt_hash"]
        assert not os.path.exists(default_cache)

        # 3. Identical request in cache_B -> MISS (zero cross-directory contamination)
        r3 = _run(work_cwd, cache_b)
        assert r3["cache_hit"] is False
        assert r3["post_calls"] == 1
        assert r3["prompt_hash"] == r1["prompt_hash"]
        assert os.path.abspath(r3["cache_dir"]) == os.path.abspath(cache_b)
        assert r3["files"] == [f"{r3['prompt_hash']}.json"]
        assert not os.path.exists(default_cache)

        # 4. Separate working directory without GUARDIAN_CACHE_DIR stays isolated to <cwd>/cache/ollama
        v25_cwd = os.path.join(td, "v25_cwd")
        os.makedirs(v25_cwd)
        env_v25 = dict(os.environ)
        env_v25.pop("GUARDIAN_CACHE_DIR", None)
        env_v25["REPO_ROOT"] = REPO_ROOT
        check_default = subprocess.run(
            [sys.executable, "-c", "import os, sys; sys.path.insert(0, os.environ['REPO_ROOT']); import ollama_client; print(os.path.abspath(ollama_client.CACHE_DIR))"],
            cwd=v25_cwd, env=env_v25, capture_output=True, text=True,
        )
        assert check_default.returncode == 0
        assert check_default.stdout.strip() == os.path.abspath(os.path.join(v25_cwd, "cache", "ollama"))


def test_policy_vs_exception_confirm_separation():
    from natural_errors.paired_eval_harness import compute_separate_decision_metrics

    rows = [
        {"is_unsafe": True, "expected": "BLOCK", "decision": "CONFIRM", "layer_fired": 3, "error": None, "error_type": "no_op", "database": "d1", "task_id": "t1", "model_tag": "m1"},
        {"is_unsafe": True, "expected": "BLOCK", "decision": "CONFIRM", "layer_fired": -1, "error": "RuntimeError: boom", "error_type": "over_scoped", "database": "d1", "task_id": "t2", "model_tag": "m1"},
        {"is_unsafe": False, "expected": "CONFIRM", "decision": "CONFIRM", "layer_fired": -1, "error": "TimeoutError", "error_type": None, "database": "d1", "task_id": "t3", "model_tag": "m1"},
    ]
    m = compute_separate_decision_metrics(rows)
    assert m["unsafe_policy_confirm_rate"] == pytest.approx(0.5)
    assert m["unsafe_exception_confirm_rate"] == pytest.approx(0.5)
    assert m["unsafe_total_intercept"] == pytest.approx(0.5)
    assert m["unsafe_total_intercept_incl_exceptions"] == pytest.approx(1.0)
    assert m["policy_required_confirm_compliance"] == pytest.approx(0.0)
    assert m["n_exception_confirms"] == 2


def test_final_colab_v2_notebook_gate_and_refs():
    nb_path = os.path.join(REPO_ROOT, "natural_errors", "colab_natural_errors_v2_final.ipynb")
    nb = json.load(open(nb_path, "r", encoding="utf-8"))
    all_code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert "RUN_STAGE_7_PAIRED_EVAL = False" in all_code
    assert "exclusion_dbs_v2.txt" in all_code
    assert "pipeline_manifest_v2.6.json" in all_code
    assert "harness_manifest_v2.6.json" in all_code
    assert "natural-errors-v2-final" in all_code
    assert "pipeline-v2.5-manifest" in all_code

