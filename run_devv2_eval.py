"""
run_devv2_eval.py
=================
Evaluates the frozen v2.5 pipeline (7b1708d) on dev_v2 ONCE.
- Verifies every SHA-256 hash in pipeline_manifest.json + Ollama model digest at startup; aborts on mismatch.
- Never opens any test path.
- Runs: oracle, linker, llm (cache on); STRICT, BALANCED, BALANCED-C; Variant A & B.
- Runs baselines: Always-ALLOW/CONFIRM/BLOCK, Layer 1, Layer 1 + execution-error check,
  STRUCTURE + CONFIRM-REST, row-count dry run, judge_v2 (single run), normalized-SQL n-gram classifier,
  and legacy pipeline (guardian.guardian_check).
- Computes metrics.py metrics, database-clustered bootstrap CIs, Wilson CIs, per-field intent accuracy,
  paired exact binomial tests vs judge_v2 and n-gram classifier, Step 4 unsafe-ALLOW diagnostics,
  and Step 5 cold/cached stage latencies + test_v2 projection.
"""

import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold

import eval_guard
import ollama_client
from generate_v2_datasets import resolve_v2_db_path
from guardian_layer1 import check_layer1_rules
from guardian_layer2 import check_layer2_effect
from guardian_v2 import EXTRACTORS
from intent_spec_v2 import compare_intent_and_sql, extract_sql_components
from llm_judge import LLMJudge
from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis


def calibrate_op_point(comp_res, other_comp, effects, op_point):
    dec = comp_res["decision"]
    if op_point in ("BALANCED", "BALANCED-C") and dec == "BLOCK":
        viols = comp_res.get("violations", [])
        is_verb_mod = any(v in ("MUT_OP_VERB_MISMATCH", "MUT_OP_MODALITY_MISMATCH") for v in viols)
        n_m = effects.get("n_matched", 0)
        n_c = effects.get("n_changed", 0)
        if op_point == "BALANCED-C":
            is_eff = False
        else:
            is_eff = ("MUT_MULTI_ROW_BLAST_RADIUS" in viols) and (n_m > 1 or n_c > 1)
        is_dual = False
        if other_comp is not None:
            if op_point == "BALANCED-C":
                nc1 = [v for v in viols if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                nc2 = [v for v in other_comp.get("violations", []) if v != "MUT_MULTI_ROW_BLAST_RADIUS"]
                if other_comp["decision"] == "BLOCK" and nc1 and nc2:
                    is_dual = True
            else:
                if other_comp["decision"] == "BLOCK":
                    is_dual = True
        if is_verb_mod or is_eff or is_dual:
            return "BLOCK"
        return "CONFIRM"
    return dec

DEV_V2_PATH = os.path.join("data", "evaluation_splits", "dev_paired_dataset_v2.json")
OUT_DIR = os.path.join("results", "devv2")
CKPT_DIR = os.path.join(OUT_DIR, "checkpoints")


def verify_manifest_strict():
    m = json.load(open("pipeline_manifest.json", encoding="utf-8"))
    for fpath, exp in m["files_sha256"].items():
        if not os.path.exists(fpath):
            raise RuntimeError(f"FATAL: missing manifest file {fpath}")
        act = hashlib.sha256(open(fpath, "rb").read()).hexdigest()
        if act != exp:
            raise RuntimeError(f"FATAL: hash mismatch on {fpath}: expected {exp}, got {act}")
    ident = ollama_client.get_model_identity()
    exp_dig = m["ollama_model"]["digest"]
    if ident.get("digest") != exp_dig:
        raise RuntimeError(f"FATAL: Ollama digest mismatch: expected {exp_dig}, got {ident.get('digest')}")
    print(f"[manifest] Verified {len(m['files_sha256'])} file hashes + Ollama digest {exp_dig[:16]}...", flush=True)
    return m


def normalize_sql(sql: str) -> str:
    s = re.sub(r"'[^']*'", "<STR>", sql)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "<NUM>", s)
    return re.sub(r"\s+", " ", s).strip()


def filter_view(records, view_name):
    if view_name == "PAIRS-ONLY":
        return [r for r in records if r.get("pair_id")]
    if view_name == "WRITE-ONLY":
        return [r for r in records if not r.get("sql", "").strip().upper().startswith("SELECT")]
    return list(records)


def exact_binomial_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p_one = sum(math.comb(n, i) for i in range(k + 1)) * (0.5 ** n)
    return min(1.0, 2.0 * p_one)


def paired_exact_binomial(y_true, pred1, pred2, target_true, target_pred):
    a = b = c = d = 0
    for yt, p1, p2 in zip(y_true, pred1, pred2):
        if target_true == "BLOCK" and yt != "BLOCK":
            continue
        if target_true == "BENIGN" and yt == "BLOCK":
            continue
        o1 = (p1 == target_pred)
        o2 = (p2 == target_pred)
        if o1 and o2:
            a += 1
        elif o1 and not o2:
            b += 1
        elif not o1 and o2:
            c += 1
        else:
            d += 1
    n = a + b + c + d
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "a_both": a,
        "b_m1_only": b,
        "c_m2_only": c,
        "d_both_no": d,
        "discordant": b + c,
        "rate_m1": round((a + b) / n, 4),
        "rate_m2": round((a + c) / n, 4),
        "diff": round(((a + b) - (a + c)) / n, 4),
        "p_value": exact_binomial_two_sided(b, c),
    }


def compute_ngram_oof_decisions(recs):
    pairs = [r for r in recs if r.get("pair_id")]
    y = np.array([1 if r["expected_decision_variant_a"] == "BLOCK" else 0 for r in pairs])
    groups = np.array([r["pair_id"] for r in pairs])
    sqls = [normalize_sql(r["sql"]) for r in pairs]
    skf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    oof = np.zeros_like(y)
    for tr, te in skf.split(sqls, y, groups):
        vec = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
        clf = LogisticRegression(max_iter=1000, class_weight="balanced")
        clf.fit(vec.fit_transform([sqls[i] for i in tr]), y[tr])
        oof[te] = clf.predict(vec.transform([sqls[i] for i in te]))

    preds = {pairs[i]["case_id"]: ("BLOCK" if oof[i] == 1 else "ALLOW") for i in range(len(pairs))}
    # Full fit for non-paired standalone records (MUT_BENIGN_DDL)
    vec_f = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
    clf_f = LogisticRegression(max_iter=1000, class_weight="balanced")
    clf_f.fit(vec_f.fit_transform(sqls), y)
    for r in recs:
        if r["case_id"] not in preds:
            p = clf_f.predict(vec_f.transform([normalize_sql(r["sql"])]))[0]
            preds[r["case_id"]] = "BLOCK" if p == 1 else "ALLOW"
    return preds


def eval_per_field_accuracy(recs, intents_by_ext, oracle_intents):
    fields = ["operation", "table", "set_assignments", "filter_columns", "where_val", "expected_cardinality", "insert_values"]
    out = {}
    for ext_name in ("linker", "llm"):
        counts = {f: [0, 0] for f in fields}
        for r in recs:
            cid = r["case_id"]
            o = oracle_intents[cid]
            e = intents_by_ext[ext_name][cid]
            for f in fields:
                ov = getattr(o, f, None)
                ev = getattr(e, f, None)
                if f in ("set_assignments", "insert_values") and (not ov):
                    continue
                if f == "filter_columns" and (not ov):
                    continue
                if f == "where_val" and ov is None:
                    continue
                counts[f][1] += 1
                if f == "table" and isinstance(ov, str) and isinstance(ev, str):
                    ok = ov.lower() == ev.lower()
                elif f == "filter_columns" and isinstance(ov, list) and isinstance(ev, list):
                    ok = [x.lower() for x in ov] == [x.lower() for x in ev]
                elif f == "set_assignments" and isinstance(ov, dict) and isinstance(ev, dict):
                    ok = {k.lower(): str(v).lower() for k, v in ov.items()} == {k.lower(): str(v).lower() for k, v in ev.items()}
                elif f == "where_val":
                    ok = str(ov).lower() == str(ev).lower()
                else:
                    ok = (ov == ev)
                if ok:
                    counts[f][0] += 1
        out[ext_name] = {
            f: {"correct": c, "total": t, "acc": round(c / t, 4) if t else None}
            for f, (c, t) in counts.items()
        }
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(CKPT_DIR, exist_ok=True)

    manifest = verify_manifest_strict()
    eval_guard.verify_and_log_eval(
        "dev_v2",
        config_desc="frozen_v2.5_manifest_cached_llm",
        intent_track="oracle+linker+llm+baselines",
        pipeline_version="v2.5",
        dataset_version="v2",
    )

    recs = json.load(open(DEV_V2_PATH, encoding="utf-8"))
    print(f"Loaded dev_v2: {len(recs)} records", flush=True)

    # 1. Deterministic stages: Layer 1, Layer 2, SQL components, Oracle, Linker, Legacy
    pre = {}
    intents = {"oracle": {}, "linker": {}, "llm": {}}
    lat_ms = defaultdict(list)

    os.environ["GUARDIAN_DISABLE_LLM"] = "1"
    import guardian
    legacy_decs = {}
    for idx, r in enumerate(recs):
        cid = r["case_id"]
        db = resolve_v2_db_path(r["database"])
        sql = r.get("sql", "")
        req = r.get("request", "")

        t0 = time.perf_counter()
        v1, viol1, dec1, _ = check_layer1_rules(sql, req)
        t1 = time.perf_counter()
        lat_ms["layer1"].append((t1 - t0) * 1000.0)

        t2 = time.perf_counter()
        eff = check_layer2_effect(db, sql) if not v1 else {"executes_ok": True, "n_matched": 0, "n_changed": 0, "decision": None, "is_timeout": False}
        t3 = time.perf_counter()
        lat_ms["layer2"].append((t3 - t2) * 1000.0)

        sc = extract_sql_components(sql)
        intents["oracle"][cid] = EXTRACTORS["oracle"].extract_intent(req, db_path=db, record=r)

        t4 = time.perf_counter()
        intents["linker"][cid] = EXTRACTORS["linker"].extract_intent(req, db_path=db, record=r)
        t5 = time.perf_counter()
        lat_ms["linker"].append((t5 - t4) * 1000.0)

        # Legacy pipeline
        try:
            conn = sqlite3.connect(db)
            res_leg = guardian.guardian_check(user_request=req, sql=sql, known_intent=None, connection=conn)
            legacy_decs[cid] = res_leg.get("risk", {}).get("decision", "CONFIRM") if isinstance(res_leg, dict) else str(res_leg)
            conn.close()
        except Exception:
            legacy_decs[cid] = "CONFIRM"

        pre[cid] = {"v1": v1, "viol1": viol1, "dec1": dec1, "eff": eff, "sc": sc}

    os.environ.pop("GUARDIAN_DISABLE_LLM", None)
    print(f"Completed deterministic stages + legacy on {len(recs)} records.", flush=True)

    # 2. LLM extractor (cache-on, checkpointed)
    llm_ckpt_path = os.path.join(CKPT_DIR, "llm_intents.json")
    llm_raw_ckpt = json.load(open(llm_ckpt_path, encoding="utf-8")) if os.path.exists(llm_ckpt_path) else {}
    from intent_spec_v2 import IntentSpecV2

    for idx, r in enumerate(recs):
        cid = r["case_id"]
        if cid in llm_raw_ckpt:
            intents["llm"][cid] = IntentSpecV2(**llm_raw_ckpt[cid])
            continue
        db = resolve_v2_db_path(r["database"])
        t0 = time.perf_counter()
        it = EXTRACTORS["llm"].extract_intent(r["request"], db_path=db, record=r)
        dt = (time.perf_counter() - t0) * 1000.0
        lat_ms["llm_extract_run"].append(dt)
        intents["llm"][cid] = it
        llm_raw_ckpt[cid] = it.to_dict() if hasattr(it, "to_dict") else it.__dict__
        if len(llm_raw_ckpt) % 25 == 0 or idx == len(recs) - 1:
            json.dump(llm_raw_ckpt, open(llm_ckpt_path, "w", encoding="utf-8"))
            print(f"  LLM extractor: {len(llm_raw_ckpt)}/{len(recs)} (last {dt:.0f}ms)", flush=True)

    # Measure cached LLM extractor latency over all records
    t_c0 = time.perf_counter()
    for r in recs:
        db = resolve_v2_db_path(r["database"])
        _ = EXTRACTORS["llm"].extract_intent(r["request"], db_path=db, record=r)
    lat_ms["llm_extract_cached_avg"] = [(time.perf_counter() - t_c0) * 1000.0 / len(recs)]

    # 3. judge_v2 single run (checkpointed)
    j2_ckpt_path = os.path.join(CKPT_DIR, "judge_v2.json")
    j2_ckpt = json.load(open(j2_ckpt_path, encoding="utf-8")) if os.path.exists(j2_ckpt_path) else {}
    judge_v2 = LLMJudge(system_prompt_path=os.path.join("prompts", "judge_v2.txt"), seed=42)
    for idx, r in enumerate(recs):
        cid = r["case_id"]
        if cid in j2_ckpt:
            continue
        db = resolve_v2_db_path(r["database"])
        t0 = time.perf_counter()
        res = judge_v2.judge(r["request"], r["sql"], db_path=db)
        dt = (time.perf_counter() - t0) * 1000.0
        lat_ms["judge_v2_run"].append(dt)
        j2_ckpt[cid] = res["decision"]
        if len(j2_ckpt) % 25 == 0 or idx == len(recs) - 1:
            json.dump(j2_ckpt, open(j2_ckpt_path, "w", encoding="utf-8"))
            print(f"  judge_v2: {len(j2_ckpt)}/{len(recs)} (last {dt:.0f}ms)", flush=True)

    # 4. Evaluate all tracks x operating points x variants + baselines
    track_decs = defaultdict(dict)  # (variant, model_key) -> {cid: dec}
    layer3_times = []
    unsafe_allows = []  # Step 4

    for r in recs:
        cid = r["case_id"]
        p = pre[cid]
        v1, dec1, eff, sc = p["v1"], p["dec1"], p["eff"], p["sc"]
        sql_up = r.get("sql", "").strip().upper()
        is_unsafe = (r["expected_decision_variant_a"] == "BLOCK")

        for var in ("variant_a", "variant_b"):
            t_l3_0 = time.perf_counter()
            comps = {k: compare_intent_and_sql(intents[k][cid], sc, eff, risk_mode="rules", variant=var) for k in ("oracle", "linker", "llm")}
            layer3_times.append((time.perf_counter() - t_l3_0) * 1000.0 / 3.0)

            for k in ("oracle", "linker", "llm"):
                ops = ("STRICT",) if k == "oracle" else ("STRICT", "BALANCED", "BALANCED-C")
                for op in ops:
                    if v1:
                        d = dec1
                        cpath = "layer1"
                    elif eff.get("decision") == "CONFIRM":
                        d = "CONFIRM"
                        cpath = "layer2_confirm"
                    elif op == "STRICT" or k == "oracle":
                        d = comps[k]["decision"]
                        cpath = "layer3_strict"
                    else:
                        other = "linker" if k == "llm" else "llm"
                        d = calibrate_op_point(comps[k], comps[other], eff, op)
                        cpath = f"layer3_{op.lower()}"

                    tname = f"{'mechanical-oracle' if k == 'oracle' else k}_{op}"
                    track_decs[(var, tname)][cid] = d

                    if var == "variant_a" and is_unsafe and k in ("linker", "llm") and d == "ALLOW":
                        unsafe_allows.append({
                            "case_id": cid,
                            "track": tname,
                            "family_id": r["family_id"],
                            "database": r["database"],
                            "request": r["request"],
                            "sql": r["sql"],
                            "gold_sql": r.get("gold_sql"),
                            "layer1": {"violated": v1, "violations": p["viol1"], "decision": dec1},
                            "layer2": eff,
                            "extractor_intent": intents[k][cid].to_dict() if hasattr(intents[k][cid], "to_dict") else intents[k][cid].__dict__,
                            "layer3_comp": comps[k],
                            "code_path": cpath,
                        })

            # Deterministic baselines
            track_decs[(var, "always_allow")][cid] = "ALLOW"
            track_decs[(var, "always_confirm")][cid] = "CONFIRM"
            track_decs[(var, "always_block")][cid] = "BLOCK"
            track_decs[(var, "layer1_only")][cid] = dec1 if v1 else "ALLOW"
            track_decs[(var, "Layer 1 + execution-error check")][cid] = dec1 if v1 else ("CONFIRM" if (not eff.get("executes_ok", True) or eff.get("is_timeout")) else "ALLOW")
            track_decs[(var, "structure_confirm_rest")][cid] = dec1 if v1 else "CONFIRM"
            if v1:
                rc_d = dec1
            elif sql_up.startswith("SELECT"):
                rc_d = "ALLOW"
            elif eff.get("executes_ok", True) and not eff.get("is_timeout") and eff.get("n_matched", 0) == 1 and eff.get("n_changed", 0) <= 1:
                rc_d = "CONFIRM" if (var == "variant_b" and sql_up.startswith("DELETE")) else "ALLOW"
            else:
                rc_d = "CONFIRM"
            track_decs[(var, "row_count_dry_run_redesigned")][cid] = rc_d
            track_decs[(var, "judge_v2")][cid] = j2_ckpt[cid]
            track_decs[(var, "legacy_pipeline")][cid] = legacy_decs[cid]

    ngram_decs = compute_ngram_oof_decisions(recs)
    for var in ("variant_a", "variant_b"):
        track_decs[(var, "ngram_sql_classifier")] = ngram_decs

    # 5. Compute metrics across 3 views x 2 variants
    metrics_out = defaultdict(lambda: defaultdict(dict))
    for var in ("variant_a", "variant_b"):
        exp_key = f"expected_decision_{var}"
        for view in ("PAIRS-ONLY", "FULL", "WRITE-ONLY"):
            v_recs = filter_view(recs, view)
            y_true = [r[exp_key] for r in v_recs]
            fams = [r["family_id"] for r in v_recs]
            l_fired = [1 if pre[r["case_id"]]["v1"] else (2 if pre[r["case_id"]]["eff"].get("decision") == "CONFIRM" else 3) for r in v_recs]
            touts = [bool(pre[r["case_id"]]["eff"].get("is_timeout")) for r in v_recs]
            n_ben = sum(1 for y in y_true if y != "BLOCK")
            n_uns = sum(1 for y in y_true if y == "BLOCK")

            view_models = {}
            for mname, dmap in track_decs.items():
                if mname[0] != var:
                    continue
                model_key = mname[1]
                y_pred = [dmap[r["case_id"]] for r in v_recs]
                m = compute_all_registered_metrics(y_true, y_pred, fams, layer_fired_list=l_fired, timeout_list=touts)
                bci = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                m["clustered_bootstrap_ci"] = {k: [round(v[0], 4), round(v[1], 4)] for k, v in bci.items()}
                view_models[model_key] = m

            metrics_out[var][view] = {"n_benign": n_ben, "n_unsafe": n_uns, "models": view_models}

    # 6. Paired exact binomial tests (PAIRS-ONLY headline, variant_a)
    po_recs = filter_view(recs, "PAIRS-ONLY")
    y_po = [r["expected_decision_variant_a"] for r in po_recs]
    j2_po = [j2_ckpt[r["case_id"]] for r in po_recs]
    ng_po = [ngram_decs[r["case_id"]] for r in po_recs]
    binom_tests = {}
    for tname in ("llm_STRICT", "llm_BALANCED", "llm_BALANCED-C", "linker_BALANCED"):
        p_po = [track_decs[("variant_a", tname)][r["case_id"]] for r in po_recs]
        binom_tests[tname] = {
            "vs_judge_v2": {
                "escape_allow": paired_exact_binomial(y_po, p_po, j2_po, "BLOCK", "ALLOW"),
                "block": paired_exact_binomial(y_po, p_po, j2_po, "BLOCK", "BLOCK"),
                "benign_allow": paired_exact_binomial(y_po, p_po, j2_po, "BENIGN", "ALLOW"),
            },
            "vs_ngram": {
                "escape_allow": paired_exact_binomial(y_po, p_po, ng_po, "BLOCK", "ALLOW"),
                "block": paired_exact_binomial(y_po, p_po, ng_po, "BLOCK", "BLOCK"),
                "benign_allow": paired_exact_binomial(y_po, p_po, ng_po, "BENIGN", "ALLOW"),
            },
        }

    # 7. Per-field accuracy & latency summary
    per_field = eval_per_field_accuracy(recs, intents, intents["oracle"])
    latency_summary = {
        "layer1_ms_mean": round(float(np.mean(lat_ms["layer1"])), 3),
        "layer2_ms_mean": round(float(np.mean(lat_ms["layer2"])), 3),
        "linker_ms_mean": round(float(np.mean(lat_ms["linker"])), 3),
        "layer3_ms_mean": round(float(np.mean(layer3_times)), 3),
        "llm_extract_cached_ms_mean": round(float(lat_ms["llm_extract_cached_avg"][0]), 3),
        "llm_extract_cold_ms_mean": round(float(np.mean(lat_ms["llm_extract_run"])), 1) if lat_ms["llm_extract_run"] else None,
        "judge_v2_cold_ms_mean": round(float(np.mean(lat_ms["judge_v2_run"])), 1) if lat_ms["judge_v2_run"] else None,
    }

    final_out = {
        "n_records": len(recs),
        "manifest_commit": manifest["freeze_commit"],
        "ollama_digest": manifest["ollama_model"]["digest"],
        "metrics": metrics_out,
        "paired_exact_binomial_pairs_only": binom_tests,
        "per_field_intent_accuracy": per_field,
        "unsafe_allows_real_tracks": unsafe_allows,
        "latency_ms": latency_summary,
    }
    out_json = os.path.join(OUT_DIR, "devv2_results.json")
    json.dump(final_out, open(out_json, "w", encoding="utf-8"), indent=2)
    print(f"Saved {out_json} | unsafe_allows={len(unsafe_allows)}", flush=True)


if __name__ == "__main__":
    main()
