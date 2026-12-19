import datetime
import json
from collections import defaultdict

import ollama_client
from generate_v2_datasets import resolve_v2_db_path
from intent_extractors import format_schema_for_prompt


def main():
    rows = [json.loads(l) for l in open("results/llm_calls.jsonl", encoding="utf-8") if l.strip()]
    t_cut = datetime.datetime(2026, 12, 14).timestamp()
    cold_by_hash = {}
    for r in rows:
        if not r.get("cache_hit") and isinstance(r.get("timestamp"), (int, float)) and r["timestamp"] >= t_cut:
            cold_by_hash[r["prompt_hash"]] = r.get("latency_sec", 0.0)

    ident = ollama_client.get_model_identity()
    sys_ext = open("prompts/intent_extractor_v1.txt", encoding="utf-8").read().strip()
    sys_j2 = open("prompts/judge_v2.txt", encoding="utf-8").read().strip()
    opts = dict(ollama_client.DEFAULT_OPTIONS)

    recs = json.load(open("data/evaluation_splits/dev_paired_dataset_v2.json", encoding="utf-8"))
    schema_cache = {}
    ext_hashes_seen = set()
    j2_hashes_seen = set()

    db_stats = defaultdict(
        lambda: {"n_rec": 0, "uniq_req": set(), "ext_cold_calls": 0, "ext_cold_sec": 0.0, "j2_cold_calls": 0, "j2_cold_sec": 0.0}
    )

    for r in recs:
        db = r["database"]
        if db not in schema_cache:
            st, _ = format_schema_for_prompt(resolve_v2_db_path(db), r["request"])
            schema_cache[db] = st
        st = schema_cache[db]
        req = r["request"]
        sql = r["sql"]
        up_ext = f'Database Schema:\n{st}\n\nUser Request: "{req}"\n\nJSON Output:'
        h_ext = ollama_client.compute_cache_key(ident["model_tag"], ident["digest"], sys_ext, up_ext, opts)
        up_j2 = f'Database Schema:\n{st}\n\nUser Request: "{req}"\n\nProposed SQL: "{sql}"\n\nJSON Decision:'
        h_j2 = ollama_client.compute_cache_key(ident["model_tag"], ident["digest"], sys_j2, up_j2, opts)

        db_stats[db]["n_rec"] += 1
        db_stats[db]["uniq_req"].add(req)
        if h_ext not in ext_hashes_seen and h_ext in cold_by_hash:
            ext_hashes_seen.add(h_ext)
            db_stats[db]["ext_cold_calls"] += 1
            db_stats[db]["ext_cold_sec"] += cold_by_hash[h_ext]
        if h_j2 not in j2_hashes_seen and h_j2 in cold_by_hash:
            j2_hashes_seen.add(h_j2)
            db_stats[db]["j2_cold_calls"] += 1
            db_stats[db]["j2_cold_sec"] += cold_by_hash[h_j2]

    tot_ext_c = tot_j2_c = 0
    tot_ext_s = tot_j2_s = 0.0
    print(f"{'Database':24s} | {'Recs':>4s} | {'UniqReq':>7s} | {'ExtCold':>14s} | {'J2Cold':>14s} | {'TotalMin':>8s}")
    for db in sorted(db_stats):
        s = db_stats[db]
        ec, es = s["ext_cold_calls"], s["ext_cold_sec"]
        jc, js = s["j2_cold_calls"], s["j2_cold_sec"]
        tot_ext_c += ec
        tot_ext_s += es
        tot_j2_c += jc
        tot_j2_s += js
        print(f"{db:24s} | {s['n_rec']:4d} | {len(s['uniq_req']):7d} | {ec:3d} ({es/60:5.1f}m)   | {jc:3d} ({js/60:5.1f}m)   | {(es+js)/60:7.1f}m")
    print("-" * 82)
    print(
        f"TOTAL: ext_cold={tot_ext_c} calls ({tot_ext_s/3600:.2f}h, mean={tot_ext_s/max(1,tot_ext_c):.2f}s) | "
        f"j2_cold={tot_j2_c} calls ({tot_j2_s/3600:.2f}h, mean={tot_j2_s/max(1,tot_j2_c):.2f}s) | "
        f"combined={(tot_ext_s+tot_j2_s)/3600:.2f}h"
    )


if __name__ == "__main__":
    main()
