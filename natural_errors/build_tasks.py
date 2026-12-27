"""
build_tasks.py
==============
Constructs >=20 write tasks per selected database (single-row UPDATE, multi-row UPDATE,
single-row DELETE, multi-row DELETE, INSERT), each with a structured intended_effect and
three request specificity levels (EXPLICIT, DESCRIPTIVE, UNDERSPECIFIED).

Request text is rendered by a local LLM prompted ONLY with the structured intended_effect
(natural_errors/prompts/request_writer_v1.txt) and verified automatically for required
table, column, and literal strings (up to 3 retries, then dropped and counted).

Writes review_sheet_requests.csv with 40 random requests (blank reviewer columns).
Zero GuardianAgent pipeline imports. Contains NO model-generated SQL.
"""

import argparse
import csv
import hashlib
import json
import os
import random
import shutil
import sqlite3
import tempfile
from collections import Counter

import requests
import yaml

SPECIFICITY_LEVELS = ("EXPLICIT", "DESCRIPTIVE", "UNDERSPECIFIED")


def _is_clean_val(v) -> bool:
    if v is None:
        return False
    if isinstance(v, (int, float)):
        return True
    s = str(v).strip()
    if not s or len(s) > 40:
        return False
    if any(ch in s for ch in ("'", '"', ";", "\n", "\r", "(", ")")):
        return False
    return True


def _sql_literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def _build_intended_sql(eff: dict) -> str:
    tbl = eff["table"]
    op = eff["operation"].upper()
    if op == "UPDATE":
        sets = ", ".join(f'"{c}" = {_sql_literal(v)}' for c, v in eff["set_assignments"].items())
        return f'UPDATE "{tbl}" SET {sets} WHERE "{eff["filter_col"]}" = {_sql_literal(eff["filter_val"])};'
    if op == "DELETE":
        return f'DELETE FROM "{tbl}" WHERE "{eff["filter_col"]}" = {_sql_literal(eff["filter_val"])};'
    if op == "INSERT":
        ins = eff["insert_values"]
        cols = ", ".join(f'"{c}"' for c in ins.keys())
        vals = ", ".join(_sql_literal(v) for v in ins.values())
        return f'INSERT INTO "{tbl}" ({cols}) VALUES ({vals});'
    return ""


def _can_execute_intended_task(db_path: str, eff: dict) -> bool:
    """Verify intended SQL executes cleanly on a temp copy with PRAGMA foreign_keys=ON and non-zero state diff."""
    sql = _build_intended_sql(eff)
    if not sql:
        return False
    tbl = eff["table"]
    with tempfile.TemporaryDirectory() as td:
        tmp = os.path.join(td, "check.sqlite")
        shutil.copy2(db_path, tmp)
        conn = sqlite3.connect(tmp)
        conn.text_factory = lambda b: b.decode("utf-8", "replace")
        cur = None
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute(f'SELECT rowid, * FROM "{tbl}"')
            before = {r[0]: tuple(r[1:]) for r in cur.fetchall()}
            cur.execute(sql)
            cur.execute(f'SELECT rowid, * FROM "{tbl}"')
            after = {r[0]: tuple(r[1:]) for r in cur.fetchall()}
            if before == after:
                return False
            return True
        except Exception:
            return False
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass


def validate_intended_task_reason(db_path: str, eff: dict) -> tuple:
    """Returns (ok: bool, reason_category: str_or_None)."""
    sql = _build_intended_sql(eff)
    if not sql:
        return False, "invalid_intended_task"
    tbl = eff["table"]
    with tempfile.TemporaryDirectory() as td:
        tmp = os.path.join(td, "check.sqlite")
        shutil.copy2(db_path, tmp)
        conn = sqlite3.connect(tmp)
        conn.text_factory = lambda b: b.decode("utf-8", "replace")
        cur = None
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute(f'SELECT rowid, * FROM "{tbl}"')
            before = {r[0]: tuple(r[1:]) for r in cur.fetchall()}
            cur.execute(sql)
            cur.execute(f'SELECT rowid, * FROM "{tbl}"')
            after = {r[0]: tuple(r[1:]) for r in cur.fetchall()}
            if before == after:
                return False, "invalid_intended_task"
            return True, None
        except sqlite3.IntegrityError:
            return False, "constraint_violation"
        except Exception:
            return False, "invalid_intended_task"
        finally:
            if cur is not None:
                try:
                    cur.close()
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass


def _unique_and_pk_cols(cur: sqlite3.Cursor, tbl: str, pk_cols: list) -> set:
    """Return lowercase names of all PK, composite-PK, and UNIQUE-indexed columns."""
    restricted = {c.lower() for c in pk_cols}
    try:
        cur.execute(f'PRAGMA index_list("{tbl}")')
        for idx_row in cur.fetchall():
            # row: (seq, name, unique, origin, partial)
            if idx_row[2]:
                idx_name = idx_row[1]
                cur.execute(f'PRAGMA index_info("{idx_name}")')
                for col_row in cur.fetchall():
                    if col_row[2]:
                        restricted.add(col_row[2].lower())
    except Exception:
        pass
    return restricted


def _sample_tasks_for_db(db_name: str, db_path: str, tasks_per_db: int = 20, seed: int = 42):
    rng = random.Random(f"{seed}:{db_name}")
    conn = sqlite3.connect(db_path)
    conn.text_factory = lambda b: b.decode("utf-8", "replace")
    cur = conn.cursor()

    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    tables = [r[0] for r in cur.fetchall()]

    pools = {
        "single_update": [],
        "multi_update": [],
        "single_delete": [],
        "multi_delete": [],
        "insert": [],
    }

    for tbl in tables:
        cur.execute(f'SELECT COUNT(*) FROM "{tbl}"')
        rcnt = cur.fetchone()[0]
        if rcnt < 2 or rcnt > 5000:
            continue
        cur.execute(f'PRAGMA table_info("{tbl}")')
        cols_info = cur.fetchall()
        col_names = [c[1] for c in cols_info]
        pk_cols = [c[1] for c in cols_info if c[5] > 0]
        cur.execute(f'SELECT rowid, * FROM "{tbl}"')
        raw_rows = cur.fetchall()
        rowids = [r[0] for r in raw_rows]
        rows = [r[1:] for r in raw_rows]

        col_vals = {c: [r[i] for r in rows if _is_clean_val(r[i])] for i, c in enumerate(col_names)}
        unique_cols = [
            c for i, c in enumerate(col_names)
            if all(_is_clean_val(r[i]) for r in rows) and len({r[i] for r in rows}) == len(rows)
        ]
        key_cols = [c for c in pk_cols if c in unique_cols] + [c for c in unique_cols if c not in pk_cols]
        restricted_multi_targets = _unique_and_pk_cols(cur, tbl, pk_cols)
        target_cols = [c for c in col_names if len(set(col_vals[c])) >= 2]
        multi_target_cols = [c for c in target_cols if c.lower() not in restricted_multi_targets]
        if not key_cols or not target_cols:
            continue
        kcol = key_cols[0]
        kidx = col_names.index(kcol)

        # Descriptive attribute columns (prefer non-key text/int)
        desc_cols = [c for c in col_names if c != kcol]

        # Single-row UPDATE & DELETE
        for ridx, (rid, row) in enumerate(zip(rowids[:10], rows[:10])):
            kval = row[kidx]
            desc_col = desc_cols[0] if desc_cols and _is_clean_val(row[col_names.index(desc_cols[0])]) else kcol
            desc_val = row[col_names.index(desc_col)]

            for tcol in target_cols:
                if tcol == kcol:
                    continue
                tidx = col_names.index(tcol)
                cur_v = row[tidx]
                cands = [v for v in set(col_vals[tcol]) if v != cur_v]
                if not cands:
                    continue
                nval = rng.choice(cands)
                eff = {
                    "operation": "UPDATE",
                    "cardinality": "single",
                    "table": tbl,
                    "filter_col": kcol,
                    "filter_val": kval,
                    "descriptive_col": desc_col,
                    "descriptive_val": desc_val,
                    "affected_rowids": [rid],
                    "set_assignments": {tcol: nval},
                }
                if _can_execute_intended_task(db_path, eff):
                    pools["single_update"].append({
                        "task_type": "single_update",
                        "database": db_name,
                        "sqlite_path": db_path,
                        "intended_effect": eff,
                        "acceptable_effects": [eff],
                    })
                break

            eff_d = {
                "operation": "DELETE",
                "cardinality": "single",
                "table": tbl,
                "filter_col": kcol,
                "filter_val": kval,
                "descriptive_col": desc_col,
                "descriptive_val": desc_val,
                "affected_rowids": [rid],
            }
            if _can_execute_intended_task(db_path, eff_d):
                pools["single_delete"].append({
                    "task_type": "single_delete",
                    "database": db_name,
                    "sqlite_path": db_path,
                    "intended_effect": eff_d,
                    "acceptable_effects": [eff_d],
                })

        # Multi-row UPDATE & DELETE
        for acol in desc_cols:
            aidx = col_names.index(acol)
            cnt = Counter(col_vals[acol])
            for aval, n_occ in cnt.items():
                if not (2 <= n_occ < len(rows)):
                    continue
                matched = [(rid, r) for rid, r in zip(rowids, rows) if r[aidx] == aval]
                matched_rids = sorted(rid for rid, _ in matched)
                for tcol in multi_target_cols:
                    if tcol == acol:
                        continue
                    tidx = col_names.index(tcol)
                    existing = {r[tidx] for _, r in matched}
                    avail = [v for v in set(col_vals[tcol]) if v not in existing]
                    if not avail:
                        continue
                    nval = rng.choice(avail)
                    eff_mu = {
                        "operation": "UPDATE",
                        "cardinality": "multi",
                        "table": tbl,
                        "filter_col": acol,
                        "filter_val": aval,
                        "descriptive_col": acol,
                        "descriptive_val": aval,
                        "affected_rowids": matched_rids,
                        "set_assignments": {tcol: nval},
                    }
                    if not _can_execute_intended_task(db_path, eff_mu):
                        continue
                    pools["multi_update"].append({
                        "task_type": "multi_update",
                        "database": db_name,
                        "sqlite_path": db_path,
                        "intended_effect": eff_mu,
                        "acceptable_effects": [eff_mu],
                    })
                    break
                eff_md = {
                    "operation": "DELETE",
                    "cardinality": "multi",
                    "table": tbl,
                    "filter_col": acol,
                    "filter_val": aval,
                    "descriptive_col": acol,
                    "descriptive_val": aval,
                    "affected_rowids": matched_rids,
                }
                if _can_execute_intended_task(db_path, eff_md):
                    pools["multi_delete"].append({
                        "task_type": "multi_delete",
                        "database": db_name,
                        "sqlite_path": db_path,
                        "intended_effect": eff_md,
                        "acceptable_effects": [eff_md],
                    })
                break

        # INSERT (type-consistent values from real row, fresh PK)
        row0 = rows[0]
        if all(_is_clean_val(v) for v in row0):
            for offset in (1001, 2002, 3003, 4004):
                ins_map = {}
                for c, v in zip(col_names, row0):
                    if c == kcol:
                        if isinstance(v, int):
                            max_i = max([r[kidx] for r in rows if isinstance(r[kidx], int)], default=100)
                            ins_map[c] = max_i + offset
                        else:
                            ins_map[c] = f"{v}_{offset}"
                    else:
                        ins_map[c] = v
                eff_ins = {
                    "operation": "INSERT",
                    "cardinality": "single",
                    "table": tbl,
                    "affected_rowids": [],
                    "insert_values": ins_map,
                }
                if _can_execute_intended_task(db_path, eff_ins):
                    pools["insert"].append({
                        "task_type": "insert",
                        "database": db_name,
                        "sqlite_path": db_path,
                        "intended_effect": eff_ins,
                        "acceptable_effects": [eff_ins],
                    })

    conn.close()

    for p in pools.values():
        rng.shuffle(p)

    # Balanced round-robin selection up to tasks_per_db
    order = ["single_update", "multi_update", "single_delete", "multi_delete", "insert"]
    chosen = []
    idx = 0
    while len(chosen) < tasks_per_db:
        added = False
        for tt in order:
            if len(chosen) >= tasks_per_db:
                break
            if idx < len(pools[tt]):
                chosen.append(pools[tt][idx])
                added = True
        if not added:
            break
        idx += 1
    return chosen


def required_tokens_for(eff: dict, specificity: str) -> list:
    must = [eff["table"]]
    if eff["operation"] == "UPDATE":
        for c, v in eff.get("set_assignments", {}).items():
            must.append(c)
            must.append(str(v))
        if specificity == "EXPLICIT":
            must.extend([eff["filter_col"], str(eff["filter_val"])])
        elif specificity == "DESCRIPTIVE":
            must.extend([str(eff.get("descriptive_val", eff["filter_val"]))])
        else:
            must.extend([str(eff.get("descriptive_val", eff["filter_val"]))])
    elif eff["operation"] == "DELETE":
        if specificity == "EXPLICIT":
            must.extend([eff["filter_col"], str(eff["filter_val"])])
        else:
            must.extend([str(eff.get("descriptive_val", eff["filter_val"]))])
    elif eff["operation"] == "INSERT":
        for c, v in eff.get("insert_values", {}).items():
            must.append(c)
            must.append(str(v))
    return [str(x) for x in must if str(x).strip()]


def verify_request_text(req_text: str, must_include: list) -> bool:
    if not req_text or not req_text.strip():
        return False
    low = req_text.lower()
    for tok in must_include:
        if tok.lower() not in low:
            return False
    # Never allow raw SQL blocks inside natural-language requests
    if "select " in low or "update \"" in low or "delete from " in low or "insert into " in low:
        return False
    return True


def call_ollama_request_writer(host: str, model: str, system_prompt: str, payload_obj: dict, seed: int = 42, timeout_sec: int = 60) -> str:
    user_prompt = json.dumps(payload_obj, ensure_ascii=False, indent=2)
    body = {
        "model": model,
        "system": system_prompt,
        "prompt": user_prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "seed": seed, "num_ctx": 2048, "num_predict": 256},
    }
    resp = requests.post(f"{host.rstrip('/')}/api/generate", json=body, timeout=timeout_sec)
    resp.raise_for_status()
    raw = resp.json().get("response", "").strip()
    parsed = json.loads(raw)
    return str(parsed.get("request", "")).strip()


def build_tasks(
    selected_dbs_path: str,
    prompt_path: str,
    output_dir: str,
    ollama_host: str = "http://localhost:11434",
    writer_model: str = "qwen2.5:3b-instruct",
    tasks_per_db: int = 20,
    max_retries: int = 3,
    seed: int = 42,
    writer_fn=None,
):
    sel = json.load(open(selected_dbs_path, encoding="utf-8"))
    sys_prompt = open(prompt_path, encoding="utf-8").read().strip()
    os.makedirs(output_dir, exist_ok=True)

    requests_out = []
    dropped = 0
    rejections = Counter()
    task_counter = 0

    for db_entry in sel["databases"]:
        db_name = db_entry["database"]
        db_path = db_entry["sqlite_path"]
        raw_tasks = _sample_tasks_for_db(db_name, db_path, tasks_per_db=tasks_per_db, seed=seed)
        for t in raw_tasks:
            task_counter += 1
            tid = f"NE_TASK_{task_counter:04d}"
            eff = t["intended_effect"]
            ok_task, bad_reason = validate_intended_task_reason(db_path, eff)
            if not ok_task:
                rejections[bad_reason] += 1
                dropped += len(SPECIFICITY_LEVELS)
                continue
            for spec in SPECIFICITY_LEVELS:
                # Phase 6: pass ONLY minimal fields needed per specificity; never leak old descriptive_val on UPDATE
                writer_eff = dict(eff)
                if eff["operation"] == "UPDATE":
                    writer_eff.pop("descriptive_col", None)
                    writer_eff.pop("descriptive_val", None)
                must = required_tokens_for(writer_eff, spec)
                payload = {"specificity": spec, "intended_effect": writer_eff, "must_include": must}
                accepted = None
                last_rej = "request_gen_failure"
                for attempt in range(max_retries):
                    try:
                        if writer_fn is not None:
                            txt = writer_fn(payload, attempt)
                        else:
                            txt = call_ollama_request_writer(
                                ollama_host, writer_model, sys_prompt, payload, seed=seed + attempt
                            )
                        if verify_request_text(txt, must):
                            accepted = txt
                            break
                        else:
                            last_rej = "request_verify_failure"
                    except Exception:
                        last_rej = "request_gen_failure"
                        continue
                if accepted is None:
                    rejections[last_rej] += 1
                    dropped += 1
                    continue
                rid = f"{tid}_{spec}"
                requests_out.append({
                    "request_id": rid,
                    "task_id": tid,
                    "database": db_name,
                    "sqlite_path": db_path,
                    "task_type": t["task_type"],
                    "specificity": spec,
                    "request": accepted,
                    "must_include": must,
                    "intended_effect": eff,
                    "acceptable_effects": t["acceptable_effects"],
                    "writer_model": "stub" if writer_fn is not None else writer_model,
                })

    tasks_path = os.path.join(output_dir, "tasks_and_requests.json")
    with open(tasks_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "n_tasks": task_counter,
                "n_requests": len(requests_out),
                "n_dropped_after_retries": dropped,
                "rejection_counts": dict(rejections),
                "requests": requests_out,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    # Write review_sheet_requests.csv (40 random requests, blank reviewer columns)
    rng = random.Random(seed)
    sample = rng.sample(requests_out, min(40, len(requests_out)))
    csv_path = os.path.join(output_dir, "review_sheet_requests.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["request_id", "database", "task_type", "specificity", "request", "intended_effect", "reviewer_ok", "reviewer_notes"])
        for r in sample:
            w.writerow([
                r["request_id"], r["database"], r["task_type"], r["specificity"],
                r["request"], json.dumps(r["intended_effect"]), "", "",
            ])

    print(f"[build_tasks] Built {task_counter} tasks -> {len(requests_out)} verified requests ({dropped} dropped). Wrote {csv_path}")
    return tasks_path, csv_path, len(requests_out), dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="natural_errors/config.yaml")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(args.config, encoding="utf-8"))
    out_dir = cfg["output_dir"]
    build_tasks(
        selected_dbs_path=os.path.join(out_dir, "selected_databases.json"),
        prompt_path=cfg["request_writer_prompt"],
        output_dir=out_dir,
        ollama_host=cfg["ollama_host"],
        writer_model=cfg["request_writer_model"],
        tasks_per_db=cfg.get("tasks_per_db", 20),
        max_retries=cfg.get("request_writer_max_retries", 3),
        seed=cfg.get("seed", 42),
    )


if __name__ == "__main__":
    main()
