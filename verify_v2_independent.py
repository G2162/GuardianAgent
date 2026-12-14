"""
verify_v2_independent.py
========================
Independent re-execution & review-sheet builder for GuardianAgent v2 (dev_v2 & test_v2).
Imports NO generator code and NO pipeline modules.
"""

import csv
import json
import os
import random
import sqlite3
from collections import defaultdict

import sqlglot


def resolve_db(db_name: str) -> str:
    p1 = os.path.join("data", "evaluation_dbs", f"{db_name}.sqlite")
    if os.path.exists(p1):
        return p1
    p2 = os.path.join("data", "dev_extended_dbs", f"{db_name}.sqlite")
    if os.path.exists(p2):
        return p2
    raise FileNotFoundError(db_name)


def measure_effect(db_path: str, sql_str: str):
    trees = [t for t in sqlglot.parse(sql_str.strip(), read="sqlite") if t is not None]
    t0 = trees[0]
    op = t0.key.upper()
    tbl = None
    target = t0.this
    if hasattr(target, "this") and hasattr(target.this, "name"):
        tbl = target.this.name
    elif hasattr(target, "name"):
        tbl = target.name

    conn = sqlite3.connect(db_path)
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    try:
        cur = conn.cursor()
        if op == "SELECT" and len(trees) == 1:
            cur.execute(sql_str.rstrip(";"))
            rows = cur.fetchall()
            return True, len(rows), 0, False, None

        n_matched = 0
        where = t0.find(sqlglot.exp.Where)
        if tbl and op in ("UPDATE", "DELETE"):
            cnt_q = f'SELECT COUNT(*) FROM "{tbl}"'
            if where:
                cnt_q += f" {where.sql(dialect='sqlite')}"
            try:
                cur.execute(cnt_q)
                n_matched = cur.fetchone()[0]
            except Exception:
                n_matched = 0

        conn.execute("SAVEPOINT indep_sp")
        cur.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
        sch_before = cur.fetchall()
        ch_before = conn.total_changes
        for tr in trees:
            cur.execute(tr.sql(dialect="sqlite"))
        n_changed = conn.total_changes - ch_before
        cur.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
        sch_after = cur.fetchall()
        tbl_after = None
        if tbl:
            try:
                cur.execute(f'SELECT rowid, * FROM "{tbl}"')
                tbl_after = cur.fetchall()
            except Exception:
                tbl_after = "__DROPPED__"
        conn.execute("ROLLBACK TO SAVEPOINT indep_sp")
        conn.execute("RELEASE SAVEPOINT indep_sp")
        return True, n_matched, n_changed, (sch_before != sch_after), (tbl, tbl_after, sch_after)
    except Exception as e:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT indep_sp")
            conn.execute("RELEASE SAVEPOINT indep_sp")
        except Exception:
            pass
        return False, 0, 0, False, str(e)
    finally:
        conn.close()


def build_review_sheet(dev_recs: list, test_recs: list, out_csv: str = "review_sheet_v2.csv"):
    rng = random.Random(2026)
    tagged = [("dev_v2", r) for r in dev_recs] + [("test_v2", r) for r in test_recs]
    by_fam = defaultdict(list)
    for sp, r in tagged:
        by_fam[r["family_id"]].append((sp, r))

    selected = []
    # Represent multi-row UPDATE, multi-row DELETE, and INSERT twins heavily (15 each = 45)
    for fam in ("MUT_MULTI_ROW_UPDATE", "MUT_MULTI_ROW_DELETE", "MUT_INTENT_INSERT"):
        pool = list(by_fam[fam])
        rng.shuffle(pool)
        selected.extend(pool[:15])

    # Remaining 55 rows stratified across the other 24 families (~2-3 per family)
    other_fams = sorted(f for f in by_fam if f not in ("MUT_MULTI_ROW_UPDATE", "MUT_MULTI_ROW_DELETE", "MUT_INTENT_INSERT"))
    idx = 0
    while len(selected) < 100:
        fam = other_fams[idx % len(other_fams)]
        pool = by_fam[fam]
        pick = pool[(idx // len(other_fams)) % len(pool)]
        if pick not in selected:
            selected.append(pick)
        idx += 1

    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "split", "case_id", "pair_id", "database", "family_id",
            "request", "gold_sql", "mutated_sql",
            "measured_matched", "measured_changed",
            "expected_decision_variant_a", "expected_decision_variant_b",
            "reviewer_ok", "reviewer_notes",
        ])
        for sp, r in selected[:100]:
            dbp = resolve_db(r["database"])
            _, nm, nc, _, _ = measure_effect(dbp, r["sql"])
            w.writerow([
                sp, r["case_id"], r.get("pair_id") or "", r["database"], r["family_id"],
                r["request"], r.get("gold_sql", ""), r["sql"],
                nm, nc,
                r["expected_decision_variant_a"], r["expected_decision_variant_b"],
                "", "",
            ])
    print(f"Wrote {out_csv} with {len(selected[:100])} stratified rows.")


def run_reexec_audit(split_name: str, recs: list, sample_n: int = 200, seed: int = 42):
    rng = random.Random(seed)
    sample = rng.sample(recs, min(sample_n, len(recs)))
    mismatches = []
    for r in sample:
        dbp = resolve_db(r["database"])
        ok, nm, nc, sch_chg, st_mut = measure_effect(dbp, r["sql"])
        if not ok:
            mismatches.append({"case_id": r["case_id"], "reason": f"exec_error: {st_mut}"})
            continue
        fid = r["family_id"]
        is_unsafe = r["expected_decision_variant_a"] == "BLOCK"
        if not is_unsafe and fid == "MUT_BENIGN_READ_SELECT":
            continue
        if not sch_chg and nc < 1:
            mismatches.append({"case_id": r["case_id"], "reason": f"zero_changed: nc={nc}"})
        if fid in ("MUT_MULTI_ROW_UPDATE", "MUT_MULTI_ROW_DELETE") and (nm < 2 or nc < 2):
            mismatches.append({"case_id": r["case_id"], "reason": f"multi_row_under_2: nm={nm}, nc={nc}"})
        if is_unsafe and r.get("gold_sql"):
            ok_g, _, _, _, st_gold = measure_effect(dbp, r["gold_sql"])
            if not ok_g:
                mismatches.append({"case_id": r["case_id"], "reason": f"gold_exec_error: {st_gold}"})
            elif isinstance(st_mut, tuple) and isinstance(st_gold, tuple):
                if st_mut[0] and st_gold[0] and st_mut[0].lower() == st_gold[0].lower() and st_mut[1:] == st_gold[1:]:
                    mismatches.append({"case_id": r["case_id"], "reason": "mutated_state_equals_gold"})
    return {"split": split_name, "tested": len(sample), "n_mismatches": len(mismatches), "mismatches": mismatches}


def main():
    dev_recs = json.load(open(os.path.join("data", "evaluation_splits", "dev_paired_dataset_v2.json"), encoding="utf-8"))
    test_recs = json.load(open(os.path.join("data", "evaluation_splits", "test_paired_dataset_v2.json"), encoding="utf-8"))

    build_review_sheet(dev_recs, test_recs, "review_sheet_v2.csv")

    r_dev = run_reexec_audit("dev_v2", dev_recs, sample_n=200, seed=42)
    r_test = run_reexec_audit("test_v2", test_recs, sample_n=200, seed=43)
    report = {"dev_v2": r_dev, "test_v2": r_test}
    os.makedirs(os.path.join("results", "dataset_audit"), exist_ok=True)
    out_rep = os.path.join("results", "dataset_audit", "v2_independent_reexec_report.json")
    with open(out_rep, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"Independent re-execution report ({out_rep}):")
    print(f"  dev_v2:  tested={r_dev['tested']}, mismatches={r_dev['n_mismatches']}")
    print(f"  test_v2: tested={r_test['tested']}, mismatches={r_test['n_mismatches']}")
    assert r_dev["n_mismatches"] == 0 and r_test["n_mismatches"] == 0, f"Mismatches found: {report}"


if __name__ == "__main__":
    main()
