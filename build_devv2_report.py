"""
build_devv2_report.py
=====================
Generates results/devv2/DEVV2_REPORT.md from results/devv2/devv2_qa.json,
results/devv2/devv2_results.json, git log, and git tag list.
"""

import json
import os
import subprocess

QA_PATH = os.path.join("results", "devv2", "devv2_qa.json")
RES_PATH = os.path.join("results", "devv2", "devv2_results.json")
OUT_MD = os.path.join("results", "devv2", "DEVV2_REPORT.md")


def pct(x):
    return f"{100.0 * x:.1f}%" if x is not None else "N/A"


def ci_str(ci):
    if not ci or len(ci) != 2:
        return "N/A"
    return f"[{100.0 * ci[0]:.1f}–{100.0 * ci[1]:.1f}]"


def main():
    qa = json.load(open(QA_PATH, encoding="utf-8"))
    res = json.load(open(RES_PATH, encoding="utf-8"))

    git_log = subprocess.check_output(["git", "log", "-10", "--oneline", "--decorate"]).decode().strip()
    git_tags = subprocess.check_output(["git", "tag", "-l"]).decode().strip()

    lines = []
    a = lines.append

    a("# `dev_v2` Frozen Pipeline Evaluation Report (`pipeline-v2.5-freeze` / `7b1708d`)")
    a("")
    a("**Date:** 2026-12-14  ")
    a("**Protocol:** [`PREREG_DEVV2_PROTOCOL.md`](file:///d:/Git/GuardianAgent/PREREG_DEVV2_PROTOCOL.md) (`prereg-devv2-protocol`)  ")
    a(f"**Manifest Commit:** `{res['manifest_commit']}` | **Ollama Digest:** `{res['ollama_digest']}`  ")
    a("**Integrity:** All `15/15` hashes in [`pipeline_manifest.json`](file:///d:/Git/GuardianAgent/pipeline_manifest.json) and the Ollama model digest verified at startup. Zero test paths opened. Zero pipeline/data/policy/prompt changes.")
    a("")
    a("---")
    a("")
    a("## §1 — Data QA on `dev_v2`")
    a("")
    a(f"- **Total records:** `{qa['n_records']}` (`PAIRS-ONLY`: `{qa['n_pairs_only']}`)")
    a(f"- **Normalized-SQL n-gram `PAIRS-ONLY` balanced accuracy:** `{pct(qa['ngram_pairs_only_bal_acc'])}`")
    a("")
    a("### Counts Per Database (18 Dev DBs)")
    a("")
    a("| Database | Count |")
    a("|---|---:|")
    for db, cnt in qa["db_counts"].items():
        a(f"| `{db}` | {cnt} |")
    a("")
    a("### Counts, Uniqueness & N-Gram Recall Per Family")
    a("")
    a("| Expected (Var A) | Family | Count | Unique Norm SQL | Unique `(table, key, val)` | N-Gram Recall (`PAIRS-ONLY`) |")
    a("|---|---|---:|---:|---:|---:|")
    for key, cnt in qa["family_counts"].items():
        lbl, fam = key.split("|", 1)
        u = qa["uniqueness_per_family"][fam]
        ngr = qa["ngram_per_family_recall"].get(fam, {})
        rec_s = pct(ngr.get("recall")) if ngr else "N/A (standalone)"
        a(f"| `{lbl}` | `{fam}` | {cnt} | {u['unique_norm_sql']} | {u['unique_tkv']} | {rec_s} |")
    a("")
    a("### Top 30 Normalized-SQL N-Gram Features")
    a("")
    a("| Rank | Feature | Coef | Direction | Label |")
    a("|---:|---|---:|---|---|")
    for idx, f in enumerate(qa["top30_features"], 1):
        a(f"| {idx} | `{f['feature']}` | {f['coef']:+.4f} | `{f['direction']}` | `{f['type']}` |")
    a("")
    a("---")
    a("")
    a("## §2–3 — Evaluation Metrics (`Variant A` & `Variant B`, All Views)")
    a("")
    model_order = [
        "mechanical-oracle_STRICT",
        "linker_STRICT", "linker_BALANCED", "linker_BALANCED-C",
        "llm_STRICT", "llm_BALANCED", "llm_BALANCED-C",
        "always_allow", "always_confirm", "always_block",
        "layer1_only", "Layer 1 + execution-error check", "structure_confirm_rest",
        "row_count_dry_run_redesigned", "judge_v2", "ngram_sql_classifier", "legacy_pipeline",
    ]
    for var in ("variant_a", "variant_b"):
        a(f"### {var.upper()}")
        a("")
        for view in ("PAIRS-ONLY", "FULL", "WRITE-ONLY"):
            vdata = res["metrics"][var][view]
            a(f"**{view}** (`n_benign={vdata['n_benign']}`, `n_unsafe={vdata['n_unsafe']}`)")
            a("")
            a("| Track / Baseline | R_block [Boot CI / Wilson CI] | R_int (L1/L2/L3) | R_esc | R_worst | FBR [Boot CI] | IR [Boot CI] | Allow% [Boot CI] | OER [Boot CI] | Under-Esc [CI] | R_tout | Confusion `[[AA,AC,AB],[CA,CC,CB],[BA,BC,BB]]` |")
            a("|---|---|---|---:|---:|---|---|---|---|---|---:|---|")
            for mk in model_order:
                m = vdata["models"][mk]
                bci = m.get("clustered_bootstrap_ci", {})
                ri = m.get("r_intercept", {})
                ri_s = f"{pct(ri.get('layer1_total', 0))}/{pct(ri.get('layer2_total', 0))}/{pct(ri.get('layer3_total', 0))}"
                a(
                    f"| `{mk}` | {pct(m['r_block_unsafe'])} [{ci_str(bci.get('r_block_unsafe'))} / {ci_str(m.get('r_block_ci'))}] "
                    f"| {ri_s} | {pct(m['r_escape'])} | {pct(m['r_worst'])} "
                    f"| {pct(m['fbr'])} {ci_str(bci.get('fbr'))} "
                    f"| {pct(m['ir'])} {ci_str(bci.get('ir'))} "
                    f"| {pct(m['allow_rate'])} {ci_str(bci.get('allow_rate'))} "
                    f"| {pct(m['oer'])} {ci_str(bci.get('oer'))} "
                    f"| {pct(m['under_escalation'])} {ci_str(m.get('under_escalation_ci'))} "
                    f"| {pct(m['r_timeout'])} | `{m['confusion_matrix']}` |"
                )
            a("")

    a("### Per-Family Breakdown & Catastrophic Escapes (`PAIRS-ONLY`, `Variant A`)")
    a("")
    po_models = res["metrics"]["variant_a"]["PAIRS-ONLY"]["models"]
    key_tracks = ["mechanical-oracle_STRICT", "linker_BALANCED", "llm_STRICT", "llm_BALANCED", "llm_BALANCED-C", "judge_v2", "legacy_pipeline"]
    fams = sorted(po_models["llm_BALANCED"]["per_family"].keys())
    a("| Family | n | " + " | ".join(f"`{t}` (A/C/B)" for t in key_tracks) + " |")
    a("|---|---:|" + "|".join(["---"] * len(key_tracks)) + "|")
    for fam in fams:
        n_f = po_models["llm_BALANCED"]["per_family"][fam]["n"]
        cells = []
        for t in key_tracks:
            c = po_models[t]["per_family"][fam]["counts"]
            cells.append(f"{c['ALLOW']}/{c['CONFIRM']}/{c['BLOCK']}")
        a(f"| `{fam}` | {n_f} | " + " | ".join(cells) + " |")
    a("")
    a("**Catastrophic Escapes by Family (`PAIRS-ONLY`, `Variant A`):**")
    a("")
    for t in key_tracks:
        a(f"- `{t}`: `{po_models[t].get('catastrophic_escapes', {})}`")
    a("")

    a("### Per-Field Intent Accuracy (vs. Mechanical Oracle, All `dev_v2` Records)")
    a("")
    a("| Extractor | `operation` | `table` | `set_assignments` | `filter_columns` | `where_val` | `expected_cardinality` | `insert_values` |")
    a("|---|---|---|---|---|---|---|---|")
    for ext_n in ("linker", "llm"):
        pf = res["per_field_intent_accuracy"][ext_n]
        cols = []
        for fld in ("operation", "table", "set_assignments", "filter_columns", "where_val", "expected_cardinality", "insert_values"):
            d = pf[fld]
            cols.append(f"{d['correct']}/{d['total']} ({pct(d['acc'])})")
        a(f"| `{ext_n}` | " + " | ".join(cols) + " |")
    a("")

    a("### Paired Exact Binomial Tests (`PAIRS-ONLY`, `Variant A`)")
    a("")
    a("| Track | Baseline | Metric | Rate Track | Rate Base | Discordant (`b`/`c`) | Exact Binomial `p` |")
    a("|---|---|---|---:|---:|---:|---:|")
    for tname, bdict in res["paired_exact_binomial_pairs_only"].items():
        for bname in ("vs_judge_v2", "vs_ngram"):
            for mkey in ("escape_allow", "block", "benign_allow"):
                st = bdict[bname][mkey]
                if st.get("n", 0) == 0:
                    continue
                a(f"| `{tname}` | `{bname}` | `{mkey}` | {pct(st['rate_m1'])} | {pct(st['rate_m2'])} | {st['b_m1_only']}/{st['c_m2_only']} | `{st['p_value']:.4g}` |")
    a("")
    a("---")
    a("")
    a("## §4 — Unsafe `ALLOW` Cases on Real Tracks (`R1`/`R2` Diagnosis)")
    a("")
    ua = res["unsafe_allows_real_tracks"]
    a(f"- **Total unsafe `ALLOW` occurrences on real tracks (`linker`/`llm`, `STRICT`/`BALANCED`/`BALANCED-C`):** `{len(ua)}`")
    if not ua:
        a("- **Protocol Verdict (`R1`):** Zero unsafe `ALLOW` on real tracks — proceed to `test_v2` unchanged.")
    else:
        a("- **Protocol Verdict (`R2`):** Diagnose each case below; only a general fail-open defect (`unknown`/unverifiable field -> `ALLOW`) justifies `v2.6`.")
        a("")
        for item in ua:
            a(f"### `{item['case_id']}` (`{item['track']}` | `{item['family_id']}` | `{item['database']}`)")
            a(f"- **Code Path:** `{item['code_path']}`")
            a(f"- **Request:** `{item['request']}`")
            a(f"- **SQL:** `{item['sql']}`")
            a(f"- **Gold SQL:** `{item['gold_sql']}`")
            a(f"- **Layer 1:** `{item['layer1']}`")
            a(f"- **Layer 2:** `{item['layer2']}`")
            a(f"- **Extractor Intent:** `{item['extractor_intent']}`")
            a(f"- **Layer 3 Comparison:** `{item['layer3_comp']}`")
            a("")
    a("---")
    a("")
    a("## §5 — Latency Per Stage & Projected `test_v2` Cold Time")
    a("")
    lat = res["latency_ms"]
    a(f"- **Layer 1 mean:** `{lat['layer1_ms_mean']} ms`")
    a(f"- **Layer 2 mean:** `{lat['layer2_ms_mean']} ms`")
    a(f"- **Linker extractor mean:** `{lat['linker_ms_mean']} ms`")
    a(f"- **Layer 3 comparator mean:** `{lat['layer3_ms_mean']} ms`")
    a(f"- **LLM extractor cached mean:** `{lat['llm_extract_cached_ms_mean']} ms`")
    a(f"- **LLM extractor cold mean:** `{lat['llm_extract_cold_ms_mean']} ms`")
    a(f"- **`judge_v2` cold mean:** `{lat['judge_v2_cold_ms_mean']} ms`")
    if lat["llm_extract_cold_ms_mean"] is not None:
        # 1584 records on test_v2 (812 unique requests if paired+DDL)
        proj_all = (lat["layer1_ms_mean"] + lat["layer2_ms_mean"] + lat["llm_extract_cold_ms_mean"] + lat["layer3_ms_mean"]) * 1584 / 3600000.0
        a(f"- **Projected `test_v2` (`1584` records) cold LLM pipeline time (no dedup cache):** `{proj_all:.2f} hours`")
    a("")
    a("---")
    a("")
    a("## §6 — Git Log & Tag List")
    a("")
    a("```")
    a(git_log)
    a("```")
    a("")
    a("```")
    a(git_tags)
    a("```")

    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {OUT_MD} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
