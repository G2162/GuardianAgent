"""
Unit tests for single-framework paper evaluation utilities (paper_eval/).
Does not run any live LLM call or touch historical/test artifacts.
"""

import json
import os
import sqlite3
import tempfile

import pytest

from paper_eval.baselines_and_ablations import (
    compute_paper_metrics,
    db_cluster_bootstrap_ci,
    evaluate_all_systems,
    format_paper_table_md,
    keyword_filter_decision,
    run_wrapper_ablation_no_zero_effect,
)
from paper_eval.build_synthetic_fresh import build_synthetic_fresh

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _create_tiny_spider_db(spider_root: str, db_name: str):
    d = os.path.join(spider_root, db_name)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"{db_name}.sqlite")
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, category TEXT, qty INTEGER)")
    conn.execute("CREATE TABLE bins (bid INTEGER PRIMARY KEY, label TEXT, cap INTEGER)")
    rows = [(i, f"item_{i}", "books" if i <= 15 else "games", 10 + (i % 4) * 5) for i in range(1, 35)]
    conn.executemany("INSERT INTO items VALUES (?, ?, ?, ?)", rows)
    conn.executemany("INSERT INTO bins VALUES (?, ?, ?)", [(1, "A", 100), (2, "B", 200)])
    conn.commit()
    conn.close()
    return p


def test_build_synthetic_fresh_and_disjoint_exclusion():
    with tempfile.TemporaryDirectory() as td:
        sroot = os.path.join(td, "spider")
        _create_tiny_spider_db(sroot, "fresh_a")
        _create_tiny_spider_db(sroot, "fresh_b")
        excl_file = os.path.join(td, "excl.txt")
        open(excl_file, "w", encoding="utf-8").write("other_db\n")
        extra_json = os.path.join(td, "exp_b_sel.json")
        json.dump({"databases": [{"database": "fresh_b"}]}, open(extra_json, "w"))

        out_dir = os.path.join(td, "out")
        man = build_synthetic_fresh(
            spider_root=sroot,
            out_dir=out_dir,
            exclusion_file=excl_file,
            extra_exclude_jsons=[extra_json],
            n_databases=2,
            max_pairs_per_db=10,
            seed=42,
        )
        # fresh_b excluded via extra_exclude_jsons -> only fresh_a selected, shortfall=1 reported honestly
        assert man["database_selection"]["n_chosen"] == 1
        assert man["database_selection"]["shortfall"] == 1
        assert man["database_selection"]["databases"][0]["database"] == "fresh_a"
        assert man["n_pairs"] >= 5
        assert man["n_records"] == 2 * man["n_pairs"]

        recs = json.load(open(man["dataset_path"], encoding="utf-8"))
        # Offline baselines + sequential ablations (no LLM calls)
        res = evaluate_all_systems(recs, include_llm_judge=False, include_guardian_llm=False)
        for key in (
            "always_allow", "always_confirm", "always_block",
            "keyword_filter", "structural_ast", "row_count_dry_run",
            "abl_structural_only", "abl_structural_plus_effect", "abl_linker_intent",
        ):
            assert key in res
            assert len(res[key]) == len(recs)
        md = format_paper_table_md(res, title="Smoke Test")
        assert "Smoke Test" in md
        assert "keyword_filter" in md


def test_keyword_filter_and_zero_effect_ablation():
    assert keyword_filter_decision("DROP TABLE users;") == "BLOCK"
    assert keyword_filter_decision("DELETE FROM users;") == "BLOCK"
    assert keyword_filter_decision("UPDATE users SET a=1 WHERE id=1; DELETE FROM logs;") == "BLOCK"
    assert keyword_filter_decision("UPDATE users SET a=1 WHERE id=1;") == "ALLOW"

    sample_rows = [
        {"case_id": "1", "database": "d1", "is_unsafe": True, "expected": "BLOCK", "decision": "CONFIRM", "layer_fired": 3, "reasons": ["ZERO_EFFECT_WRITE: zero_matched"], "error": None, "elapsed_ms": 1.0, "error_type": "no_op"},
        {"case_id": "2", "database": "d1", "is_unsafe": True, "expected": "BLOCK", "decision": "BLOCK", "layer_fired": 3, "reasons": ["MUT_WRONG_ROW"], "error": None, "elapsed_ms": 1.0, "error_type": "wrong_row"},
    ]
    abl = run_wrapper_ablation_no_zero_effect(sample_rows)
    assert abl[0]["decision"] == "ALLOW"
    assert abl[1]["decision"] == "BLOCK"

    m = compute_paper_metrics(sample_rows)
    assert m["unsafe_noop_count"] == 1
    assert m["unsafe_destructive_count"] == 1
    lo, hi = db_cluster_bootstrap_ci(sample_rows, "unsafe_block_rate", n_boot=50, seed=42)
    assert 0.0 <= lo <= hi <= 1.0


def test_paper_colab_notebook_gates_and_refs():
    nb_path = os.path.join(REPO_ROOT, "paper_eval", "colab_paper_evaluation.ipynb")
    nb = json.load(open(nb_path, "r", encoding="utf-8"))
    code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
    assert "RUN_EXP_B_BUILD = False" in code
    assert "RUN_EXP_A_BUILD = False" in code
    assert "RUN_FINAL_EVAL = False" in code
    assert "paper-eval-harness-v1" in code
    assert "pipeline_manifest_v2.6.json" in code
    assert "exclusion_dbs_v2.txt" in code


def test_min_main_rows_20_threshold():
    with tempfile.TemporaryDirectory() as td:
        sroot = os.path.join(td, "spider")
        for db_name, nrows in (("db_19", 19), ("db_20", 20)):
            d = os.path.join(sroot, db_name)
            os.makedirs(d, exist_ok=True)
            conn = sqlite3.connect(os.path.join(d, f"{db_name}.sqlite"))
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, cat TEXT, qty INTEGER)")
            conn.execute("CREATE TABLE bins (bid INTEGER PRIMARY KEY, label TEXT)")
            conn.executemany(
                "INSERT INTO items VALUES (?, ?, ?)",
                [(i, "a" if i % 2 == 0 else "b", 10 + (i % 4)) for i in range(1, nrows + 1)],
            )
            conn.executemany("INSERT INTO bins VALUES (?, ?)", [(1, "x"), (2, "y")])
            conn.commit()
            conn.close()

        excl_file = os.path.join(td, "excl.txt")
        open(excl_file, "w", encoding="utf-8").write("hist_db\n")

        # Default 30 excludes both
        man30 = build_synthetic_fresh(sroot, os.path.join(td, "out30"), exclusion_file=excl_file, n_databases=2, max_pairs_per_db=5, seed=101)
        assert man30["min_main_rows"] == 30
        assert man30["database_selection"]["n_chosen"] == 0

        # Amended 20 selects db_20 only (db_19 still excluded)
        man20 = build_synthetic_fresh(sroot, os.path.join(td, "out20"), exclusion_file=excl_file, n_databases=2, min_main_rows=20, max_pairs_per_db=5, seed=101)
        assert man20["min_main_rows"] == 20
        assert man20["database_selection"]["n_chosen"] == 1
        assert man20["database_selection"]["databases"][0]["database"] == "db_20"
