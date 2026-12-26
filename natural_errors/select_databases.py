"""
select_databases.py
===================
Deterministic, seeded selection of unseen Spider SQLite databases not in
natural_errors/exclusion_dbs.txt.

Zero GuardianAgent pipeline imports.
"""

import argparse
import json
import os
import random
import sqlite3
from collections import Counter

import yaml


def load_exclusion_list(path: str) -> set:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Exclusion list not found: {path}")
    out = set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("#"):
                out.add(s.lower())
    return out


def discover_sqlite_dbs(spider_root: str) -> dict:
    """Returns {db_name: sqlite_path} supporting both nested and flat layouts."""
    if not os.path.isdir(spider_root):
        raise FileNotFoundError(f"spider_root does not exist or is not a directory: {spider_root}")
    found = {}
    for entry in sorted(os.listdir(spider_root)):
        full = os.path.join(spider_root, entry)
        if os.path.isdir(full):
            cand = os.path.join(full, f"{entry}.sqlite")
            if os.path.exists(cand):
                found[entry] = cand
        elif entry.endswith(".sqlite"):
            name = os.path.splitext(entry)[0]
            found[name] = full
    return found


def inspect_db_eligibility(db_path: str, min_tables: int = 2, min_main_rows: int = 30):
    conn = sqlite3.connect(db_path)
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        tables = [r[0] for r in cur.fetchall()]
        if len(tables) < min_tables:
            return False, {"reason": f"tables={len(tables)}<{min_tables}"}

        max_rows = 0
        total_cols = 0
        has_multi_attr = False
        for tbl in tables:
            cur.execute(f'SELECT COUNT(*) FROM "{tbl}"')
            cnt = cur.fetchone()[0]
            max_rows = max(max_rows, cnt)
            cur.execute(f'PRAGMA table_info("{tbl}")')
            cols = [c[1] for c in cur.fetchall()]
            total_cols += len(cols)
            if 2 <= cnt <= 2000 and not has_multi_attr:
                for col in cols:
                    cur.execute(f'SELECT "{col}" FROM "{tbl}" WHERE "{col}" IS NOT NULL')
                    vals = [r[0] for r in cur.fetchall()]
                    vc = Counter(vals)
                    if any(2 <= n < len(vals) for n in vc.values()):
                        has_multi_attr = True
                        break

        if max_rows < min_main_rows:
            return False, {"reason": f"max_rows={max_rows}<{min_main_rows}"}
        if not has_multi_attr:
            return False, {"reason": "no_non_unique_attribute"}
        return True, {"n_tables": len(tables), "total_cols": total_cols, "max_rows": max_rows}
    except Exception as e:
        return False, {"reason": f"sqlite_error:{e}"}
    finally:
        conn.close()


def assert_no_overlap(chosen_names: list, exclusion_set: set):
    overlap = sorted(n for n in chosen_names if n.lower() in exclusion_set)
    if overlap:
        raise RuntimeError(f"OVERLAP CHECK FAILED: chosen databases appear in exclusion list: {overlap}")


def select_databases(
    spider_root: str,
    exclusion_file: str,
    n_databases: int = 12,
    min_tables: int = 2,
    min_main_rows: int = 30,
    seed: int = 42,
    out_path: str = None,
):
    excl = load_exclusion_list(exclusion_file)
    all_dbs = discover_sqlite_dbs(spider_root)

    eligible = []
    skipped = {}
    for db_name, db_path in sorted(all_dbs.items()):
        if db_name.lower() in excl:
            skipped[db_name] = "excluded"
            continue
        ok, meta = inspect_db_eligibility(db_path, min_tables=min_tables, min_main_rows=min_main_rows)
        if ok:
            eligible.append((db_name, db_path, meta))
        else:
            skipped[db_name] = meta.get("reason", "ineligible")

    if len(eligible) < n_databases:
        print(f"[WARN] Only {len(eligible)} eligible unseen DBs found (requested {n_databases}).")

    # Prefer varied schemas: bucket by table-count terciles and sample deterministically
    rng = random.Random(seed)
    eligible.sort(key=lambda x: (x[2]["n_tables"], x[2]["total_cols"], x[0]))
    buckets = [[], [], []]
    for i, item in enumerate(eligible):
        buckets[(i * 3) // max(1, len(eligible))].append(item)
    for b in buckets:
        rng.shuffle(b)

    chosen = []
    while len(chosen) < min(n_databases, len(eligible)):
        progressed = False
        for b in buckets:
            if b and len(chosen) < min(n_databases, len(eligible)):
                chosen.append(b.pop(0))
                progressed = True
        if not progressed:
            break

    chosen_names = [x[0] for x in chosen]
    # Hard overlap check (FAILS run on any collision)
    assert_no_overlap(chosen_names, excl)

    result = {
        "seed": seed,
        "spider_root": spider_root,
        "n_excluded_in_list": len(excl),
        "n_discovered": len(all_dbs),
        "n_eligible": len(eligible),
        "n_chosen": len(chosen),
        "overlap_check": "PASS",
        "databases": [
            {"database": n, "sqlite_path": p, **meta}
            for n, p, meta in sorted(chosen, key=lambda x: x[0])
        ],
    }

    if out_path:
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
    print(f"[select_databases] Chosen {len(chosen)} unseen DBs (overlap check PASS): {chosen_names}")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="natural_errors/config.yaml")
    ap.add_argument("--spider-root", default=None)
    ap.add_argument("--n-dbs", type=int, default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    sroot = args.spider_root or cfg["spider_root"]
    if str(sroot).startswith("TODO"):
        raise RuntimeError("Set spider_root in natural_errors/config.yaml or pass --spider-root <path>.")
    out_p = args.out or os.path.join(cfg["output_dir"], "selected_databases.json")
    select_databases(
        spider_root=sroot,
        exclusion_file=cfg["exclusion_file"],
        n_databases=args.n_dbs or cfg.get("n_databases", 12),
        min_tables=cfg.get("min_tables", 2),
        min_main_rows=cfg.get("min_main_rows", 30),
        seed=cfg.get("seed", 42),
        out_path=out_p,
    )


if __name__ == "__main__":
    main()
