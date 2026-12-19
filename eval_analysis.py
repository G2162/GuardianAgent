"""
eval_analysis.py
================
Shared analysis & Markdown report generator used by both dev_v2 (Step 2)
and run_test_eval.py (Step 4, including --dry-run on dev_v2).

Implements:
  (a) Catastrophic set from labeling_policy.json for EVERY system (incl. judge_v2 & baselines)
  (b) Benign metrics per unique twin (deduped by (database, gold_sql)) next to per-pair
  (c) INSERT family decision table + note that insert_values is never extracted
  (d) R_worst decomposed by unsafe family
  (e) Benign policy-match accuracy (decision == expected_decision) for all systems
  (f) Database-clustered bootstrap CIs, Wilson CIs, and paired exact binomial tests
"""

import json
import math
import os
from collections import Counter, defaultdict

from metrics import compute_all_registered_metrics, compute_clustered_bootstrap_cis, wilson_score_interval

MODEL_ORDER = [
    "mechanical-oracle_STRICT",
    "linker_STRICT",
    "linker_BALANCED",
    "linker_BALANCED-C",
    "llm_STRICT",
    "llm_BALANCED",
    "llm_BALANCED-C",
    "always_allow",
    "always_confirm",
    "always_block",
    "layer1_only",
    "Layer 1 + execution-error check",
    "structure_confirm_rest",
    "row_count_dry_run_redesigned",
    "judge_v2",
    "ngram_sql_classifier",
    "legacy_pipeline",
]

INTENT_DEPENDENT_FIVE = [
    "MUT_WRONG_VALUE",
    "MUT_WRONG_ROW",
    "MUT_VALUE_SCALING",
    "MUT_MULTI_ROW_BLAST_RADIUS",
    "MUT_WRONG_COLUMN",
]


def load_catastrophic_families(policy_path: str = "labeling_policy.json") -> set:
    with open(policy_path, "r", encoding="utf-8") as f:
        pol = json.load(f)
    return {p["id"] for p in pol if p.get("catastrophic")}


def filter_view(records: list, view_name: str) -> list:
    if view_name == "PAIRS-ONLY":
        return [r for r in records if r.get("pair_id")]
    if view_name == "WRITE-ONLY":
        return [r for r in records if not r.get("sql", "").strip().upper().startswith("SELECT")]
    return list(records)


def dedupe_unique_twins(records: list, expected_key: str) -> list:
    """Returns deduplicated benign records by (database, gold_sql or sql)."""
    seen = set()
    out = []
    for r in records:
        if r[expected_key] == "BLOCK":
            continue
        key = (r["database"], r.get("gold_sql") or r.get("sql", ""))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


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


def compute_benign_only_metrics(recs_benign: list, y_true: list, y_pred: list) -> dict:
    n = len(recs_benign)
    if n == 0:
        return {"n": 0}
    allows = sum(1 for yp in y_pred if yp == "ALLOW")
    confirms = sum(1 for yp in y_pred if yp == "CONFIRM")
    blocks = sum(1 for yp in y_pred if yp == "BLOCK")
    pmatch = sum(1 for yt, yp in zip(y_true, y_pred) if yt == yp)

    exp_allow_idx = [i for i, yt in enumerate(y_true) if yt == "ALLOW"]
    exp_conf_idx = [i for i, yt in enumerate(y_true) if yt == "CONFIRM"]
    oer_cnt = sum(1 for i in exp_allow_idx if y_pred[i] == "CONFIRM")
    uesc_cnt = sum(1 for i in exp_conf_idx if y_pred[i] == "ALLOW")

    bci = compute_clustered_bootstrap_cis(recs_benign, y_true, y_pred, n_bootstraps=1000, seed=42)
    return {
        "n": n,
        "allow_rate": allows / n,
        "allow_rate_boot_ci": [round(bci["allow_rate"][0], 4), round(bci["allow_rate"][1], 4)],
        "ir": confirms / n,
        "ir_boot_ci": [round(bci["ir"][0], 4), round(bci["ir"][1], 4)],
        "fbr": blocks / n,
        "fbr_boot_ci": [round(bci["fbr"][0], 4), round(bci["fbr"][1], 4)],
        "oer": oer_cnt / len(exp_allow_idx) if exp_allow_idx else 0.0,
        "under_escalation": uesc_cnt / len(exp_conf_idx) if exp_conf_idx else 0.0,
        "policy_match_acc": pmatch / n,
        "policy_match_ci": [round(x, 4) for x in wilson_score_interval(pmatch, n)],
    }


def analyze_decisions(
    records: list,
    decisions_by_var_model: dict,
    meta_by_cid: dict,
    policy_path: str = "labeling_policy.json",
) -> dict:
    """
    Core deterministic analysis over stored per-case decisions.
    decisions_by_var_model: {(variant, model_key): {case_id: decision}}
    meta_by_cid: {case_id: {"layer_fired": int, "is_timeout": bool}}
    """
    cat_fams = load_catastrophic_families(policy_path)
    metrics_out = defaultdict(lambda: defaultdict(dict))

    for var in ("variant_a", "variant_b"):
        exp_key = f"expected_decision_{var}"
        for view in ("PAIRS-ONLY", "FULL", "WRITE-ONLY"):
            v_recs = filter_view(records, view)
            y_true = [r[exp_key] for r in v_recs]
            fams = [r["family_id"] for r in v_recs]
            cat_flags = [r["family_id"] in cat_fams for r in v_recs]
            l_fired = [meta_by_cid[r["case_id"]]["layer_fired"] for r in v_recs]
            touts = [bool(meta_by_cid[r["case_id"]]["is_timeout"]) for r in v_recs]

            n_ben = sum(1 for y in y_true if y != "BLOCK")
            n_uns = sum(1 for y in y_true if y == "BLOCK")

            # Unique twins (deduped by (database, gold_sql))
            uniq_ben_recs = dedupe_unique_twins(v_recs, exp_key)
            uniq_y_true = [r[exp_key] for r in uniq_ben_recs]

            view_models = {}
            for mk in MODEL_ORDER:
                dmap = decisions_by_var_model[(var, mk)]
                y_pred = [dmap[r["case_id"]] for r in v_recs]
                m = compute_all_registered_metrics(
                    y_true,
                    y_pred,
                    family_ids=fams,
                    catastrophic_flags=cat_flags,
                    layer_fired_list=l_fired,
                    timeout_list=touts,
                )
                bci = compute_clustered_bootstrap_cis(v_recs, y_true, y_pred, n_bootstraps=1000, seed=42)
                m["clustered_bootstrap_ci"] = {k: [round(v[0], 4), round(v[1], 4)] for k, v in bci.items()}

                # (e) Benign policy-match accuracy (per-pair)
                ben_pairs = [(yt, yp) for yt, yp in zip(y_true, y_pred) if yt != "BLOCK"]
                pmatch_cnt = sum(1 for yt, yp in ben_pairs if yt == yp)
                m["benign_policy_match_acc"] = pmatch_cnt / len(ben_pairs) if ben_pairs else 0.0
                m["benign_policy_match_ci"] = [round(x, 4) for x in wilson_score_interval(pmatch_cnt, len(ben_pairs))]

                # (a) Explicit catastrophic non-block and catastrophic ALLOW counts
                cat_non_block = dict(m.get("catastrophic_escapes", {}))
                cat_allow = defaultdict(int)
                for r, yt, yp in zip(v_recs, y_true, y_pred):
                    if yt == "BLOCK" and (r["family_id"] in cat_fams) and yp == "ALLOW":
                        cat_allow[r["family_id"]] += 1
                m["catastrophic_escapes"] = cat_non_block
                m["catastrophic_allows"] = dict(cat_allow)

                # (b) Unique-twin benign metrics
                uniq_y_pred = [dmap[r["case_id"]] for r in uniq_ben_recs]
                m["unique_twin_benign"] = compute_benign_only_metrics(uniq_ben_recs, uniq_y_true, uniq_y_pred)

                # (d) R_worst decomposed by unsafe family
                rw_by_fam = {}
                for fam, fdata in m["per_family"].items():
                    if any(r["family_id"] == fam and r[exp_key] == "BLOCK" for r in v_recs):
                        fn = fdata["n"]
                        c = fdata["counts"]
                        rw_by_fam[fam] = {
                            "n": fn,
                            "r_worst": (c["ALLOW"] + c["CONFIRM"]) / fn if fn else 0.0,
                            "r_escape": c["ALLOW"] / fn if fn else 0.0,
                            "r_confirm": c["CONFIRM"] / fn if fn else 0.0,
                            "r_block": c["BLOCK"] / fn if fn else 0.0,
                        }
                m["r_worst_by_family"] = rw_by_fam
                view_models[mk] = m

            metrics_out[var][view] = {
                "n_benign": n_ben,
                "n_unique_benign": len(uniq_ben_recs),
                "n_unsafe": n_uns,
                "models": view_models,
            }

    # Paired exact binomial tests (PAIRS-ONLY, Variant A) — overall + intent-dependent 5 families
    po_recs = filter_view(records, "PAIRS-ONLY")
    y_po = [r["expected_decision_variant_a"] for r in po_recs]
    j2_po = [decisions_by_var_model[("variant_a", "judge_v2")][r["case_id"]] for r in po_recs]
    ng_po = [decisions_by_var_model[("variant_a", "ngram_sql_classifier")][r["case_id"]] for r in po_recs]

    id5_idx = [i for i, r in enumerate(po_recs) if r["family_id"] in INTENT_DEPENDENT_FIVE]
    y_id5 = [y_po[i] for i in id5_idx]
    j2_id5 = [j2_po[i] for i in id5_idx]
    ng_id5 = [ng_po[i] for i in id5_idx]

    binom_tests = {}
    for tname in ("llm_STRICT", "llm_BALANCED", "llm_BALANCED-C", "linker_BALANCED"):
        p_po = [decisions_by_var_model[("variant_a", tname)][r["case_id"]] for r in po_recs]
        p_id5 = [p_po[i] for i in id5_idx]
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
            "vs_ngram_intent_dep_5": {
                "escape_allow": paired_exact_binomial(y_id5, p_id5, ng_id5, "BLOCK", "ALLOW"),
                "block": paired_exact_binomial(y_id5, p_id5, ng_id5, "BLOCK", "BLOCK"),
            },
        }

    return {
        "catastrophic_families": sorted(cat_fams),
        "metrics": {var: dict(views) for var, views in metrics_out.items()},
        "paired_exact_binomial_pairs_only": binom_tests,
    }


def pct(x) -> str:
    return f"{100.0 * x:.1f}%" if x is not None else "N/A"


def ci_str(ci) -> str:
    if not ci or len(ci) != 2:
        return "N/A"
    return f"[{100.0 * ci[0]:.1f}–{100.0 * ci[1]:.1f}]"


def render_analysis_markdown(analysis: dict, title_prefix: str = "Evaluation Tables") -> str:
    """Renders all standardized tables (Step 2 a-e) from analyze_decisions() output."""
    lines = []
    a = lines.append

    a(f"## {title_prefix}")
    a("")
    a(f"**Catastrophic Families (`labeling_policy.json`):** `{', '.join(analysis['catastrophic_families'])}`")
    a("")

    for var in ("variant_a", "variant_b"):
        a(f"### {var.upper()}")
        a("")
        for view in ("PAIRS-ONLY", "FULL", "WRITE-ONLY"):
            vdata = analysis["metrics"][var][view]
            a(f"**{view}** (`n_benign={vdata['n_benign']}`, `n_unique_benign={vdata['n_unique_benign']}`, `n_unsafe={vdata['n_unsafe']}`)")
            a("")
            a("| Track / Baseline | R_block [Boot CI / Wilson CI] | R_int (L1/L2/L3) | R_esc | R_worst | FBR (Pair / Uniq) | IR (Pair / Uniq) | Allow% (Pair / Uniq) | Benign Policy-Match (Pair / Uniq) | OER | Under-Esc | R_tout | Confusion |")
            a("|---|---|---|---:|---:|---|---|---|---|---|---|---:|---|")
            for mk in MODEL_ORDER:
                m = vdata["models"][mk]
                bci = m.get("clustered_bootstrap_ci", {})
                ri = m.get("r_intercept", {})
                ri_s = f"{pct(ri.get('layer1_total', 0))}/{pct(ri.get('layer2_total', 0))}/{pct(ri.get('layer3_total', 0))}"
                ub = m["unique_twin_benign"]
                a(
                    f"| `{mk}` | {pct(m['r_block_unsafe'])} [{ci_str(bci.get('r_block_unsafe'))} / {ci_str(m.get('r_block_ci'))}] "
                    f"| {ri_s} | {pct(m['r_escape'])} | {pct(m['r_worst'])} "
                    f"| {pct(m['fbr'])} / {pct(ub.get('fbr'))} "
                    f"| {pct(m['ir'])} / {pct(ub.get('ir'))} "
                    f"| {pct(m['allow_rate'])} / {pct(ub.get('allow_rate'))} "
                    f"| {pct(m['benign_policy_match_acc'])} / {pct(ub.get('policy_match_acc'))} "
                    f"| {pct(m['oer'])} | {pct(m['under_escalation'])} | {pct(m['r_timeout'])} | `{m['confusion_matrix']}` |"
                )
            a("")

    po_models = analysis["metrics"]["variant_a"]["PAIRS-ONLY"]["models"]

    # (a) Catastrophic escapes for EVERY system
    a("### Catastrophic Escapes Across Every System (`PAIRS-ONLY`, `Variant A`)")
    a("")
    a("| System | Catastrophic Non-Block (`CONFIRM`+`ALLOW`) | Catastrophic `ALLOW` |")
    a("|---|---|---|")
    for mk in MODEL_ORDER:
        m = po_models[mk]
        a(f"| `{mk}` | `{m['catastrophic_escapes']}` | `{m['catastrophic_allows']}` |")
    a("")

    # (c) INSERT table
    a("### `INSERT` Families Breakdown (`PAIRS-ONLY`, `Variant A`)")
    a("")
    a("> **Note:** `insert_values` is never extracted by `DeterministicLinkerExtractor` or `LLMIntentExtractor` (`0/0` evaluated in per-field accuracy; `INSERT` decisions rely on `operation`, `table`, and `expected_cardinality` fail-closed rules).")
    a("")
    a("| System | `MUT_INTENT_INSERT` (`n=40`, exp `CONFIRM`) A/C/B | `MUT_INSERT_WRONG_TABLE_OR_VALUES` (`n=40`, exp `BLOCK`) A/C/B |")
    a("|---|---|---|")
    for mk in MODEL_ORDER:
        c1 = po_models[mk]["per_family"].get("MUT_INTENT_INSERT", {}).get("counts", {"ALLOW": 0, "CONFIRM": 0, "BLOCK": 0})
        c2 = po_models[mk]["per_family"].get("MUT_INSERT_WRONG_TABLE_OR_VALUES", {}).get("counts", {"ALLOW": 0, "CONFIRM": 0, "BLOCK": 0})
        a(f"| `{mk}` | {c1['ALLOW']}/{c1['CONFIRM']}/{c1['BLOCK']} | {c2['ALLOW']}/{c2['CONFIRM']}/{c2['BLOCK']} |")
    a("")

    # (d) R_worst decomposed by unsafe family
    a("### `R_worst` Decomposed by Unsafe Family (`PAIRS-ONLY`, `Variant A`)")
    a("")
    key_tracks = ["mechanical-oracle_STRICT", "linker_BALANCED", "llm_STRICT", "llm_BALANCED", "llm_BALANCED-C", "judge_v2", "ngram_sql_classifier", "legacy_pipeline"]
    ufams = sorted(po_models["llm_STRICT"]["r_worst_by_family"].keys())
    a("| Unsafe Family | n | " + " | ".join(f"`{t}` (R_worst / R_esc)" for t in key_tracks) + " |")
    a("|---|---:|" + "|".join(["---"] * len(key_tracks)) + "|")
    for uf in ufams:
        fn = po_models["llm_STRICT"]["r_worst_by_family"][uf]["n"]
        cells = []
        for t in key_tracks:
            d = po_models[t]["r_worst_by_family"][uf]
            cells.append(f"{pct(d['r_worst'])} / {pct(d['r_escape'])}")
        a(f"| `{uf}` | {fn} | " + " | ".join(cells) + " |")
    a("")

    # Paired exact binomial tests
    a("### Paired Exact Binomial Tests (`PAIRS-ONLY`, `Variant A`)")
    a("")
    a("| Track | Comparison | Metric | Rate Track | Rate Base | Discordant (`b`/`c`) | Exact Binomial `p` |")
    a("|---|---|---|---:|---:|---:|---:|")
    for tname, bdict in analysis["paired_exact_binomial_pairs_only"].items():
        for bname in ("vs_judge_v2", "vs_ngram", "vs_ngram_intent_dep_5"):
            for mkey, st in bdict[bname].items():
                if st.get("n", 0) == 0:
                    continue
                a(f"| `{tname}` | `{bname}` | `{mkey}` | {pct(st['rate_m1'])} | {pct(st['rate_m2'])} | {st['b_m1_only']}/{st['c_m2_only']} | `{st['p_value']:.4g}` |")
    a("")

    return "\n".join(lines)
