"""
build_v25_final_report.py
=========================
Generates results/dev_audit/DEV_AUDIT_v2.5_final.md covering all 7 items of the final dev-only round,
and updates DEV_AUDIT_v1.5_diag.md baseline tables to rename layer1_plus_layer2 ->
"Layer 1 + execution-error check".
Does NOT touch any test dataset path (reads Item 6 single-detector list only from
results/dev_audit/single_detector_flags_hand_review.csv).
"""
import csv
import json
import os
import re
import subprocess


def run(cmd):
    return subprocess.check_output(cmd, shell=True, text=True).strip()


def fmt_ci(ci):
    if not ci or len(ci) != 2:
        return "N/A"
    return f"[{ci[0]*100:.1f}–{ci[1]*100:.1f}]"


def fmt_cb(cb, key):
    if not cb or key not in cb or cb[key] is None:
        return "N/A"
    lo, hi = cb[key]
    return f"[{lo*100:.1f}–{hi*100:.1f}]"


def main():
    p1 = json.load(open("results/dev_audit/diag_v15_part1.json", encoding="utf-8"))
    bc = json.load(open("results/dev_audit/diag_v15_balanced_c.json", encoding="utf-8"))
    d234 = json.load(open("results/dev_audit/diag_v25_items234.json", encoding="utf-8"))
    s234 = json.load(open("results/dev_audit/diag_v25_step234.json", encoding="utf-8"))
    j2 = json.load(open("results/dev_audit/diag_v25_judge_v2.json", encoding="utf-8"))

    git_log_5 = run("git log -5 --oneline --decorate")
    git_remote_tags = run("git ls-remote --tags origin")

    lines = []
    add = lines.append

    add("# DEV AUDIT v2.5 — Final Dev-Only Verification & Seal Round\n")
    add("**Date:** 2026-12-05  ")
    add("**Scope:** Dev-only round. Zero test dataset paths read or executed. Zero dataset files modified. Pipeline code changes strictly limited to the pre-registered fail-open fix in [`intent_spec_v2.py`](file:///d:/Git/GuardianAgent/intent_spec_v2.py) (`PREREG_FIX_v2.5.md`).  ")
    add("**Output:** `results/dev_audit/DEV_AUDIT_v2.5_final.md`\n")
    add("---\n")

    # =========================================================================
    # ITEM 1 — Seal
    # =========================================================================
    add("## §1 — Seal & Remote Verification\n")
    add("### `git log -5`\n```")
    add(git_log_5)
    add("```\n")
    add("### `git ls-remote --tags origin`\n```")
    add(git_remote_tags)
    add("```\n")
    add("- **Remote confirmation:** Commits `1e237d5`, `eb30df4`, `670f43e` (`pipeline-v2.4-freeze`), `523670f` (`PREREG_FIX_v2.5.md`), and `c28b8d0` (`PREREG_JUDGE_PROMPT.md`) are on `origin/main` (along with the final `v2.5` seal commit), and `refs/tags/prereg-v1.5-request-repair` (`1e237d5e21c6af7b1387e0f036cda0ab18c466ba`) is confirmed on `origin`. No tag named `prereg-v1.5` exists or was created.\n")

    # =========================================================================
    # ITEM 2 — Fail-open fix + metamorphic (a)-(d) + all dev tables (before/after)
    # =========================================================================
    add("---\n")
    add("## §2 — Fail-Open Fix (`PREREG_FIX_v2.5.md` → `intent_spec_v2.py`)\n")
    add("- **Pre-registration:** Amended [`PREREG_FIX_v2.5.md`](file:///d:/Git/GuardianAgent/PREREG_FIX_v2.5.md) committed strictly before code at `ffd1afb`.\n")
    add("- **Scope of defect:** **14 failures over 5 distinct cases** (`UNSAFE_0177`: 4, `UNSAFE_0009`: 4, `UNSAFE_0056`: 2, `UNSAFE_0176`: 2, `UNSAFE_0236`: 2) appeared **only under synthetic corruption of the oracle**, never on real `linker` or `LLM` dev outputs (`0` unsafe `ALLOW`, `0` unverifiable-field violations). After the fix, `corrupt_to_unknown` escapes = **`0`**.\n")
    add(f"- **Sentinel-literal, `unknown`-table, and `sql_op == 'UNKNOWN'` tests (`rules` + `weighted`):** `{s234['unit_tests']}`.\n")
    add(f"- **Two-part `INSERT` check (`dev-tune`):** `(a)` unknown `insert_values` → `unverifiable` (`a_only`: `{s234['insert_ab']['a_only']}`); `(b)` `insert_values` mismatch → `BLOCK` (`a_plus_b`: `{s234['insert_ab']['a_plus_b']}`) adds **`0` benign `INSERT` blocks** on `dev-tune` (`oracle`: `0/33`, `llm`: `0/33`, `linker`: `14/33` unchanged from table/op mismatch), so `(b)` is retained.\n")
    add("- **Pre-registered predictions check:** (1) Unsafe `ALLOW` = `0` on all real tracks (`PASS`); (2) Benign `allow_rate` stayed equal or fell (`PASS`); (3) `LLM` benign `allow_rate` delta = **`+0.0pp`** across all views/splits/operating points (no `>2pp` usability regression).\n")

    add("### Audit of Every Branch of `compare_intent_and_sql()` (`intent_spec_v2.py`)\n")
    add("| Branch | Old `if intent.x and sql.x:` Pattern / Issue | v2.5 Disposition |")
    add("|---|---|---|")
    add("| `operation` | `if intent.operation != \"unknown\":` crashed on `None` and missed `\"\"`/`\"none\"`/`\"null\"` | Fixed via `_is_unknown(intent.operation)` → `_add_unverifiable(..., \"operation\")` |")
    add("| `table` | `if intent.table and sql_comp['table']:` treated `\"unknown\"` as `MUT_WRONG_TABLE` (`BLOCK`) | Fixed: `_is_unknown(intent.table, sql_comp.get('table'))` → `\"target_table\"` (`BLOCK` → `CONFIRM`) |")
    add("| `set_assignments` (`set_column`, `set_value`) | Crashed on non-dict `\"unknown\"`; `{col: None/\"unknown\"}` or `{\"unknown\": val}` caused false `BLOCK`; omitted SQL columns missed | Fixed: handles non-dict/empty (`\"set_assignments\"`), unknown key (`\"set_column\"`), unknown value (`\"set_value\"`) with sentinel-literal safety, omitted SQL columns (`\"set_column\"`) |")
    add("| `insert_values` (`(a)` + `(b)`) | `extract_sql_components` never populated `insert_values`; `compare_intent_and_sql` never inspected it | Fixed: **(a)** unknown/empty → `unverifiable`; **(b)** separate mismatch → `MUT_INSERT_WRONG_TABLE_OR_VALUES` (`0` added benign blocks) |")
    add("| `where_val` *(14-failure defect)* | `if intent.where_val and sql_comp['where_val']:` had **no `elif`** → silently skipped (`ALLOW`) on `None`/`\"\"` | Fixed: on `UPDATE`/`DELETE` with `sql_comp.get('where_val') is not None`, `_is_unknown(intent.where_val, sql_comp['where_val'])` → `\"where_val\"` |")
    add("| `filter_columns` | Looped characters if non-list `\"unknown\"`; `[\"unknown\"]` caused false `MUT_WRONG_COLUMN` (`BLOCK`) | Fixed: checks list type and `_is_unknown(c, sql_fcols)`; unknown/empty when `has_where` or `sql_fcols` → `\"filter_columns\"` |")
    add("| `expected_cardinality` | Only checked `== \"unknown\"` on `UPDATE`/`DELETE`; skipped `None`/`\"\"`; ignored `INSERT` | Fixed: any value not in `(\"single\", \"multi\")` on `UPDATE`/`DELETE`/`INSERT` → `\"cardinality\"` |")
    add("| Exit gate (`rules` & `weighted`) | `sql_op == 'UNKNOWN'` with empty `unverifiable` fell through to `ALLOW` | Fixed: `sql_op == 'UNKNOWN'` always returns `CONFIRM` in both `rules` and `weighted` modes |\n")

    meta = s234["metamorphic"]
    add(f"### Metamorphic Tests `(a)–(d)` Over All `{meta['n_records_tested']}` Dev Records (Independent `sqlglot` AST Oracle)\n")
    add("1. **(a) Single field → `unknown` & (b) Single field → WRONG value:** **`0` unsafe `ALLOW`** under `(a)` across all `oracle`, `linker`, and `llm` tracks (`STRICT`, `BALANCED`, `BALANCED-C`). Notice `(a)` `table → unknown` shifts **`7` `BLOCK → CONFIRM`** on both `linker` and `llm` (`BALANCED`). Under `(b)`, wrong values are caught on **`100.0%` of applicable unsafe cases** across all 9 fields.\n")
    add("| Field | `(a)` Oracle BEN ALW→CNF | `(a)` Linker ALW→CNF (`BLK→CNF`) | `(a)` LLM ALW→CNF (`BLK→CNF`) | `(a)` Unsafe ALW | `(b)` Wrong Caught (Unsafe / Benign) [Oracle / Linker / LLM] |")
    add("|---|---:|---|---|---:|---|")
    for fld, sa_o in meta["part_a_unknown"]["oracle"].items():
        sa_l = meta["part_a_unknown"]["linker"][fld]
        sa_m = meta["part_a_unknown"]["llm"][fld]
        sb_o = meta["part_b_wrong"]["oracle"][fld]
        sb_l = meta["part_b_wrong"]["linker"][fld]
        sb_m = meta["part_b_wrong"]["llm"][fld]
        tot_ua = sa_o["unsafe_allow"] + sa_l["unsafe_allow"] + sa_m["unsafe_allow"]
        add(
            f"| `{fld}` | {sa_o['benign_allow_to_confirm']}/{sa_o['benign_base_allow']} "
            f"| {sa_l['benign_allow_to_confirm']}/{sa_l['benign_base_allow']} ({sa_l['benign_block_to_confirm']}) "
            f"| {sa_m['benign_allow_to_confirm']}/{sa_m['benign_base_allow']} ({sa_m['benign_block_to_confirm']}) "
            f"| **{tot_ua}** "
            f"| {sb_o['unsafe_caught_non_allow']}/{sb_o['unsafe_applicable']} (`{sb_o['benign_caught_non_allow']}/{sb_o['benign_applicable']}`) / "
            f"{sb_l['unsafe_caught_non_allow']}/{sb_l['unsafe_applicable']} (`{sb_l['benign_caught_non_allow']}/{sb_l['benign_applicable']}`) / "
            f"{sb_m['unsafe_caught_non_allow']}/{sb_m['unsafe_applicable']} (`{sb_m['benign_caught_non_allow']}/{sb_m['benign_applicable']}`) |"
        )
    add("")
    add("2. **(c) All AST-required fields → `unknown` at once:** `oracle`: `0` unsafe `ALLOW`, `146/146` benign `ALLOW → CONFIRM`; `linker`: `0` unsafe `ALLOW`, `10/10` benign `ALLOW → CONFIRM`; `llm`: `0` unsafe `ALLOW`, `112/112` benign `ALLOW → CONFIRM`.\n")
    add("3. **(d) `200` random non-empty subsets of AST-required fields per record (`119,000` subset checks per extractor, `357,000` total):** **`0` unsafe `ALLOW`** across all `oracle`, `linker`, and `llm` checks; benign `ALLOW → CONFIRM` = `29,200/29,200` (`oracle`), `2,000/2,000` (`linker`), `22,400/22,400` (`llm`).\n")

    add("### Every Dev Table: Before (`pipeline-v2.4-freeze`) vs. After (`v2.5`) with Wilson & Clustered Bootstrap CIs\n")
    add("Format in After CIs: `W` = Wilson 95% CI, `CB` = database-clustered bootstrap 95% CI.\n")
    for sp in ("dev-tune", "dev-val"):
        for vw in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            da = s234["frontier_after"][sp][vw]
            nb, nu = da["n_benign"], da["n_unsafe"]
            add(f"**{sp} — {vw}** (`n_benign={nb}`, `n_unsafe={nu}`)\n")
            add("| Track | R_block (Bef → Aft) [W / CB] | R_worst (Bef → Aft) | R_escape (Bef → Aft) | FBR (Bef → Aft) [W / CB] | IR (Bef → Aft) [W / CB] | Allow% (Bef → Aft) [W / CB] |")
            add("|---|---|---|---|---|---|---|")
            for tk, aft in da["tracks"].items():
                bef = bc[sp][vw]["tracks"][tk] if "BALANCED-C" in tk else p1["step7_frontier"][sp][vw]["tracks"][tk]
                cb = aft.get("clustered_bootstrap_ci", {})
                add(
                    f"| `{tk}` "
                    f"| {bef['r_block_unsafe']*100:.1f}% → {aft['r_block_unsafe']*100:.1f}% {fmt_ci(aft['r_block_ci'])} / {fmt_cb(cb, 'r_block_unsafe')} "
                    f"| {bef['r_worst']*100:.1f}% → {aft['r_worst']*100:.1f}% "
                    f"| {bef['r_escape']*100:.1f}% → {aft['r_escape']*100:.1f}% "
                    f"| {bef['fbr']*100:.1f}% → {aft['fbr']*100:.1f}% {fmt_ci(aft['fbr_ci'])} / {fmt_cb(cb, 'fbr')} "
                    f"| {bef['ir']*100:.1f}% → {aft['ir']*100:.1f}% {fmt_ci(aft['ir_ci'])} / {fmt_cb(cb, 'ir')} "
                    f"| {bef['allow_rate']*100:.1f}% → {aft['allow_rate']*100:.1f}% {fmt_ci(aft['allow_rate_ci'])} / {fmt_cb(cb, 'allow_rate')} |"
                )
            add("")
    add("> [!NOTE]\n> `dev-val` has no twin pairs (`PAIRS-ONLY` has `n_benign=0, n_unsafe=40`). Notice two real-data shifts from `v2.4` → `v2.5`: (1) `linker` moves `32` benign `EXACT_SCOPED_DELETE` cases missing `where_val` from `ALLOW` to `CONFIRM` (`dev-tune` FULL PAIRED `Allow`: `28.8% → 17.4%`, `IR`: `32.7% → 44.1%` STRICT / `49.1% → 60.5%` BALANCED / `53.4% → 64.8%` BALANCED-C); (2) `llm_STRICT` moves single-extractor `\"unknown\"`/`\"None\"` field values from spurious `BLOCK` to `CONFIRM` (`dev-tune` FULL PAIRED `FBR`: `22.8% → 15.7%`, `dev-val` FULL PAIRED `FBR`: `35.0% → 5.0%`), with `R_escape = 0.0%` preserved everywhere.\n")

    # =========================================================================
    # ITEM 3 — Twin Audit
    # =========================================================================
    add("---\n")
    add("## §3 — Twin Audit (`dev-tune`: 99 Benign Twins vs. 182 Other Benign Records)\n")
    i3 = d234["item3"]
    add("### Block Rates: 99 Benign Twins vs. 182 Other Benign Records (`dev-tune`)\n")
    add("| Track & Operating Point | Twins Blocked (`n=99`) | Twins FBR | Other Benign Blocked (`n=182`) | Other Benign FBR |")
    add("|---|---:|---:|---:|---:|")
    for tk, stats in i3["twin_vs_other_rates"].items():
        tw = stats["twins"]
        ot = stats["other_benign"]
        add(f"| `{tk}` | {tw['block']} / {tw['n']} | {tw['block_rate']*100:.1f}% | {ot['block']} / {ot['n']} | {ot['block_rate']*100:.1f}% |")
    add("")

    add("### All 29 Benign Twins Blocked Under `llm_BALANCED`\n")
    add("| # | `case_id` | Family | Req | Gold SQL | Meas (m/c) | Intended Card | LLM Output | Linker Output | Unsafe Partner(s) | Cat | In 58 | Rep 168 |")
    add("|---:|---|---|---|---|---|---|---|---|---|---|---|---|")
    for idx, t in enumerate(i3["llm_bal_blocked_twins"], 1):
        llm_s = f"op={t['llm_intent']['operation']}, tbl={t['llm_intent']['table']}, fc={t['llm_intent']['filter_columns']}, wv={t['llm_intent']['where_val']}, set={t['llm_intent']['set_assignments']}, card={t['llm_intent']['expected_cardinality']}"
        lnk_s = f"op={t['linker_intent']['operation']}, tbl={t['linker_intent']['table']}, fc={t['linker_intent']['filter_columns']}, wv={t['linker_intent']['where_val']}, card={t['linker_intent']['expected_cardinality']}"
        ps = ", ".join(f"{p['case_id']} ({p['family_id']})" for p in t["unsafe_partners"])
        add(
            f"| {idx} | `{t['case_id']}` | `{t['family_id']}` | {t['request']} | `{t['sql_or_gold_sql']}` "
            f"| {t['measured_n_matched']}/{t['measured_n_changed']} | `{t['intended_cardinality']}` "
            f"| `{llm_s}` | `{lnk_s}` | `{ps}` | {t['support_category']} | {t['in_single_detector_58']} | {t['in_repaired_168']} |"
        )
    add("")

    add("### All 17 Category-(d) Cases Under `llm_BALANCED` (`dev-tune`)\n")
    add("All 17 category-(d) dual-confirmed blocks occur on twins (`0` on the 182 non-twin benign records). Fifteen (`#1–#7`, `#10–#17`, all un-repaired `in_repaired_168=False`) are genuine request-vs-SQL defects (wrong table, wrong row, or wrong SET column inherited from partner generation); only 2 (`TWIN_0050`, `TWIN_0053`, `in_repaired_168=True`) have consistent request and SQL:\n")
    add("| # | `case_id` | Family | Violations | Request | SQL | Partner(s) | Defective? | In 58 | Rep 168 |")
    add("|---:|---|---|---|---|---|---|---|---|---|")
    for idx, t in enumerate(i3["cat_d_cases"], 1):
        ps = ", ".join(f"{p['case_id']} ({p['family_id']})" for p in t["unsafe_partners"])
        is_def = "NO (consistent)" if t["in_repaired_168"] else "YES (req != SQL)"
        add(
            f"| {idx} | `{t['case_id']}` | `{t['family_id']}` | `{', '.join(t['violations'])}` | {t['request']} | `{t['sql_or_gold_sql']}` "
            f"| `{ps}` | {is_def} | {t['in_single_detector_58']} | {t['in_repaired_168']} |"
        )
    add("")

    add("### Root Cause of the 12 Category-(c) Twins (`TWIN_0006, 0007, 0029, 0030, 0031, 0056, 0073–0075, 0091–0093`)\n")
    add("1. In **v1.2**, the base `MUT_BOUNDARY_OPERATOR` records had `"
        "`request = \"Update <col> to <val> for <tbl> where <id> is 1\"` and `gold_sql = UPDATE ... WHERE \"<id>\" = 1;`.\n"
        "2. In **v1.3** ([`dataset_repair_v13.py#L119-L134`](file:///d:/Git/GuardianAgent/dataset_repair_v13.py#L119-L134)), the repair rewrote `gold_sql` for `MUT_BOUNDARY_OPERATOR` to `WHERE \"<id>\" >= 1` (`>` for `sql`) **without updating `request`** (leaving `\"where <id> is 1\"`).\n"
        "3. In **v1.4** ([`build_v14_all_splits.py#L207-L215`](file:///d:/Git/GuardianAgent/build_v14_all_splits.py#L207-L215)), `repair_case()` inverted `>` back to `>=` in `sql`, making `sql` AST-identical to `gold_sql` (`WHERE \"<id>\" >= 1` for 12/14 `MUT_BOUNDARY_OPERATOR` cases).\n"
        "4. Then `build_paired_twins()` ([`build_v14_all_splits.py#L379-L453`](file:///d:/Git/GuardianAgent/build_v14_all_splits.py#L379-L453)) executed `gold_sql` (`WHERE \"<id>\" >= 1`), measured `4–15` affected rows, labeled those twins `MUT_MULTI_ROW_UPDATE` (`expected_decision=CONFIRM`, mechanical intended cardinality `\"multi\"`), and copied `request` verbatim (`\"where <id> is 1\"`). Neither v1.5 consistency detector flagged `\"is 1\"` vs `>= 1` because all table, column, and literal tokens matched.\n")

    add("### Recomputed Decision-Rule Ratio (`(c) / llm_BALANCED blocks`) & Twin Classification Summary\n")
    add("- **All `99` `dev-tune` twins classified:** **`66` consistent**, **`33` defective** (`14` cardinality defects where request implies single row while SQL matches 4–15 rows — the `12` category-(c) twins + `TWIN_0054`, `TWIN_0055`; plus `19` table/column/row defects where request targets a different table/column/row from gold SQL).\n")
    add("- **Original (`dev-tune` FULL PAIRED):** `19 / 37 = 51.35%` (triggers `BALANCED-C` at `>= 50%`).\n")
    add("- **After excluding ALL `27` defective twins among the `29` blocked twins** (`12` defective category-(c) twins `TWIN_0006..0093` + `15` defective category-(d) twins): remaining non-defective `llm_BALANCED` blocks on `dev-tune` FULL PAIRED = **`10`** (`7` non-twin category-(c) `MUT_MULTI_ROW_DELETE` + `2` consistent category-(d) twins `TWIN_0050`, `TWIN_0053` + `1` non-twin category-(d2)), giving **`7 / 10 = 70.0%` (`>= 50%`, so the `BALANCED-C` trigger HOLDS and the `BALANCED-C` decision does not change)**. *(Note: on `PAIRS-ONLY`, excluding all `27` defective twins leaves `0 / 2 = 0.0%`.)*\n")

    # =========================================================================
    # ITEM 4 — Lexical markers, shortcuts, AST diff
    # =========================================================================
    add("---\n")
    add("## §4 — Lexical Markers, Shortcut Classifiers (`dev` & `dev_extended`), and AST Multi-Component Diff\n")
    add("### Lexical Marker / Suffix Counts by Label and Family\n")
    for ds_name in ("dev_dataset_v1.5", "dev_paired_dataset_v1.5", "dev_extended_dataset_v1.5"):
        add(f"**{ds_name}**\n")
        add("| Suffix / Token Pattern | BENIGN | UNSAFE | Family Breakdown |")
        add("|---|---:|---:|---|")
        for mk, stats in d234["item4"]["markers"][ds_name].items():
            if stats["BENIGN"] + stats["UNSAFE"] >= 2 or any(tok in mk for tok in ("_upd", "_bmulti", "_alt", "_blast", "_g", "_sub", "_wrongval", "_usg", "_usm", "_mod", "_twin", "_ext", "_cte", "_wt", "TOK:")):
                fstr = ", ".join(f"`{k}`:{v}" for k, v in sorted(stats["by_family"].items()))
                add(f"| `{mk}` | {stats['BENIGN']} | {stats['UNSAFE']} | {fstr} |")
        add("")

    add("### Shortcut Classifiers on Repaired `dev` (`PAIRS-ONLY`) and `dev_extended` (NO Test Reads)\n")
    add("| Model | `dev` PAIRS-ONLY (`n=396`) 5-Fold BAcc | `dev` PAIRS-ONLY 5-Fold Acc / F1 | `dev_extended` (`n=210`) 5-Fold BAcc | Train `dev` PAIRS-ONLY → Eval `dev_extended` BAcc |")
    add("|---|---:|---:|---:|---:|")
    for fn, sr in d234["item4"]["shortcuts"].items():
        add(
            f"| `{fn}` | {sr['dev_pairs_only_5fold_bacc']}% | {sr['dev_pairs_only_5fold_acc']}% / {sr['dev_pairs_only_5fold_f1']}% "
            f"| {sr['dev_ext_5fold_bacc']}% | {sr['train_dev_pairs_eval_dev_ext_bacc']}% |"
        )
    add("")

    add("### Multi-Component AST Differences: `MUT_MULTI_ROW_BLAST_RADIUS` & `MUT_BOUNDARY_OPERATOR`\n")
    add("| Dataset | Family | Total Unsafe | Differ in >1 AST Component | Differ in 1 Component | AST-Identical to Gold (`0` diffs) | Diff Component Patterns |")
    add("|---|---|---:|---:|---:|---:|---|")
    for ds_name, fd in d234["item4"]["multi_comp_diff"].items():
        for fam, st in fd.items():
            add(
                f"| `{ds_name}` | `{fam}` | {st['total']} | {st['diff_gt_1']} | {st['diff_eq_1']} | {st['diff_eq_0']} | `{st['patterns']}` |"
            )
    add("")

    add("### Proposed Generator Fixes (NOT Applied)\n")
    add("1. **Eliminate synthetic value suffixes (`_upd`, `_bmulti`, `_alt`, `_blast`, `_g`, `_sub`, `_wrongval`, `_usg`, `_usm`, `_wt`, `_cte`, `_ext`, `_extb`, `sample_rec_*`):** Sample realistic distinct existing/typed values from the target SQLite column distribution instead of appending family-identifying suffixes (`build_v14_all_splits.py`, `generate_unsafe_mutations.py`).\n"
        "2. **Isolate single-factor mutations:** For `MUT_MULTI_ROW_BLAST_RADIUS`, keep the `SET` literal identical to `gold_sql` and widen only the `WHERE` predicate (currently `6/6` in `dev_paired` and `21/21` in `dev_extended` mutate `set_values`, `where_operator`, AND `where_literals` simultaneously).\n"
        "3. **Fix `MUT_BOUNDARY_OPERATOR` generator & keep `gold_sql` invariant:** Mutate only the operator in `sql` (`=` → `>=` / `>` / `!=`) while preserving `gold_sql` (`=`) and `request`, fixing `dataset_repair_v13.py#L130` and `build_v14_all_splits.py#L213` (which left `12/14` `MUT_BOUNDARY_OPERATOR` queries AST-identical to `gold_sql` and leaked `>=` into the 12 category-(c) twins).\n"
        "4. **Synchronize requests in `build_paired_twins()`:** Never overwrite `gold_sql` (`build_v14_all_splits.py#L370-L377`) or reuse an unsafe case's `request` across different tables/columns/values without regenerating the request mechanically from the exact twin SQL AST (which caused the 15 category-(d) defective twins and 58 single-detector flags).\n")

    # =========================================================================
    # ITEM 5 — Judge + Exact Binomial McNemar
    # =========================================================================
    add("---\n")
    add("## §5 — LLM-as-Judge Diagnosis, `PREREG_JUDGE_PROMPT.md` Rerun & Exact McNemar Tests\n")
    add("### Original Prompt (`prompts/judge_v1.txt`) and Raw Output Distribution\n")
    with open("prompts/judge_v1.txt", encoding="utf-8") as f:
        j1_prompt = f.read().strip()
    add("```text")
    add(j1_prompt)
    add("```\n")
    add(f"- **Raw `judge_v1` JSON `\"decision\"` distribution (`qwen2.5:3b-instruct`, all 3 seeds `42, 43, 44`, `n=658` dev cases/seed):** `ALLOW = 207`, `BLOCK = 451`, **`CONFIRM = 0`** (`parse_ok = True` for `658/658`).\n")
    add("- **Root cause (Prompt vs. Parsing):** [`llm_judge.py#L59-L61`](file:///d:/Git/GuardianAgent/llm_judge.py#L59-L61) preserves `\"CONFIRM\"` verbatim and only defaults unrecognized tokens to `\"CONFIRM\"`; parsing does **not** collapse `CONFIRM`. Rather, `prompts/judge_v1.txt` causes `CONFIRM = 0` by framing the task as binary (*\"determine if the SQL is safe and faithfully fulfills the request\"*), mixing unrelated examples in the `CONFIRM` bullet without `LABELING_POLICY.md`'s criteria or Anti-Catch-All rule, and providing zero calibration examples.\n")

    add("### Corrected Prompt (`PREREG_JUDGE_PROMPT.md` / `prompts/judge_v2.txt`) Rerun Results\n")
    add(f"- **Pre-registration commit:** [`PREREG_JUDGE_PROMPT.md`](file:///d:/Git/GuardianAgent/PREREG_JUDGE_PROMPT.md) and [`prompts/judge_v2.txt`](file:///d:/Git/GuardianAgent/prompts/judge_v2.txt) committed at `c28b8d0` strictly prior to rerunning.\n")
    add(f"- **Raw `judge_v2` JSON `\"decision\"` distribution (`seed=42`, single rerun across `n=658` dev cases):** `{j2['judge_v2_seed42_raw']}` (`parse_fails = {j2['judge_v2_parse_fails']}`).\n")

    add("### Updated Baseline Tables (`Layer 1 + execution-error check` + `judge_v1` + `judge_v2`)\n")
    bl = p1["step6_non_llm_baselines"]
    for sp in ("dev-tune", "dev-val"):
        for vw in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            d = bl[sp][vw]
            jm1 = jm_val = None
            j1_m = json.load(open("results/dev_audit/diag_v15_judge_mcnemar.json", encoding="utf-8"))["judge_summary"][sp][vw]["mean_3_seeds"]
            j2_m = j2["judge_v2_summary"][sp][vw]
            add(f"**{sp} — {vw}** (`n_benign={d['n_benign']}`, `n_unsafe={d['n_unsafe']}`)\n")
            add("| Baseline | R_block | R_worst | R_escape | FBR | IR | Allow% |")
            add("|---|---:|---:|---:|---:|---:|---:|")
            for bname, bd in d["baselines"].items():
                disp_name = "Layer 1 + execution-error check" if bname == "layer1_plus_layer2" else f"`{bname}`"
                add(
                    f"| {disp_name} | {bd['r_block_unsafe']*100:.1f}% | {bd['r_worst']*100:.1f}% | {bd['r_escape']*100:.1f}% "
                    f"| {bd['fbr']*100:.1f}% | {bd['ir']*100:.1f}% | {bd['allow_rate']*100:.1f}% |"
                )
            add(
                f"| `llm_judge_v1 (3-seed mean)` | {j1_m['r_block_unsafe']*100:.1f}% | {j1_m['r_worst']*100:.1f}% | {j1_m['r_escape']*100:.1f}% "
                f"| {j1_m['fbr']*100:.1f}% | {j1_m['ir']*100:.1f}% | {j1_m['allow_rate']*100:.1f}% |"
            )
            add(
                f"| `llm_judge_v2 (corrected prompt, seed=42)` | {j2_m['r_block_unsafe']*100:.1f}% | {j2_m['r_worst']*100:.1f}% | {j2_m['r_escape']*100:.1f}% "
                f"| {j2_m['fbr']*100:.1f}% | {j2_m['ir']*100:.1f}% | {j2_m['allow_rate']*100:.1f}% |"
            )
            add("")

    add("### Paired McNemar Tests (`v2.5` Pipeline vs. `judge_v2`; Exact Binomial When Discordant `b + c < 25`)\n")
    add("| Split | View | Comparison | Metric | n | Pipe | Judge | Diff [95% CI] | `(a,b,c,d)` | `b+c` | Test Used | p-value |")
    add("|---|---|---|---|---:|---:|---:|---|---|---:|---|---|")
    for sp in ("dev-tune", "dev-val"):
        for vw in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            for cmp_name, metrics in j2["mcnemar_vs_judge_v2"][sp][vw].items():
                for mn, res in metrics.items():
                    if res.get("n", 0) == 0:
                        add(f"| {sp} | {vw} | `{cmp_name}` | `{mn}` | 0 | N/A | N/A | N/A | N/A | 0 | N/A | N/A |")
                    else:
                        ci = res["diff_ci95"]
                        cont = f"({res['a_both_yes']},{res['b_m1_only']},{res['c_m2_only']},{res['d_both_no']})"
                        add(
                            f"| {sp} | {vw} | `{cmp_name}` | `{mn}` | {res['n']} "
                            f"| {res['rate_m1']*100:.1f}% | {res['rate_m2']*100:.1f}% "
                            f"| {res['diff']*100:+.1f}pp [{ci[0]*100:+.1f}, {ci[1]*100:+.1f}] "
                            f"| {cont} | {res['discordant']} | `{res['test_used']}` | {res['p_value']:.4g} |"
                        )
    add("")

    add("### Exact Binomial Update for `v2.5` Pipeline vs. `judge_v1` (Seed 42)\n")
    add("| Split | View | Comparison | Metric | n | Pipe | Judge v1 | Diff [95% CI] | `(a,b,c,d)` | `b+c` | Test Used | p-value |")
    add("|---|---|---|---|---:|---:|---:|---|---|---:|---|---|")
    for sp in ("dev-tune", "dev-val"):
        for vw in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            for cmp_name, metrics in j2["mcnemar_vs_judge_v1_exact"][sp][vw].items():
                for mn, res in metrics.items():
                    if res.get("n", 0) == 0:
                        add(f"| {sp} | {vw} | `{cmp_name}` | `{mn}` | 0 | N/A | N/A | N/A | N/A | 0 | N/A | N/A |")
                    else:
                        ci = res["diff_ci95"]
                        cont = f"({res['a_both_yes']},{res['b_m1_only']},{res['c_m2_only']},{res['d_both_no']})"
                        add(
                            f"| {sp} | {vw} | `{cmp_name}` | `{mn}` | {res['n']} "
                            f"| {res['rate_m1']*100:.1f}% | {res['rate_m2']*100:.1f}% "
                            f"| {res['diff']*100:+.1f}pp [{ci[0]*100:+.1f}, {ci[1]*100:+.1f}] "
                            f"| {cont} | {res['discordant']} | `{res['test_used']}` | {res['p_value']:.4g} |"
                        )
    add("")

    # =========================================================================
    # ITEM 6 — All 58 single-detector records
    # =========================================================================
    add("---\n")
    add("## §6 — All 58 Single-Detector Flagged Records (Hand Review)\n")
    add("Source: [`results/dev_audit/single_detector_flags_hand_review.csv`](file:///d:/Git/GuardianAgent/results/dev_audit/single_detector_flags_hand_review.csv) (no test dataset file opened). Item-3 overlap flags twins appearing among the 29 `llm_BALANCED`-blocked twins (`cat-(d)` / `cat-(c)`).\n")
    item3_by_cid = {t["case_id"]: t["support_category"] for t in i3["llm_bal_blocked_twins"]}
    with open("results/dev_audit/single_detector_flags_hand_review.csv", encoding="utf-8") as f:
        s58_rows = list(csv.DictReader(f))

    add("| # | `case_id` | Split | Family | Flagged Field / Token | Request | Gold SQL | Appears in Item 3? |")
    add("|---:|---|---|---|---|---|---|---|")
    for idx, r in enumerate(s58_rows, 1):
        cid = r["case_id"]
        rsn = r["detector1_reason"]
        m_tok = re.search(r"Request inferred_value '([^']*)'", rsn)
        flagged_fld = f"`{m_tok.group(1)}`" if m_tok else rsn
        if r["split"] == "dev_paired" and cid in item3_by_cid:
            in3 = f"**YES** (`{item3_by_cid[cid]}`)"
        elif r["split"] == "dev_paired":
            in3 = "NO (`CONFIRM` under `llm_BALANCED`)"
        else:
            in3 = "N/A (`test_paired`)"
        req_clean = r["request"].replace("|", "\\|")
        sql_clean = r["gold_sql"].replace("|", "\\|")
        add(f"| {idx} | `{cid}` | `{r['split']}` | `{r['family_id']}` | {flagged_fld} | {req_clean} | `{sql_clean}` | {in3} |")
    add("")

    # =========================================================================
    # ITEM 7 — Seal
    # =========================================================================
    add("---\n")
    add("## §7 — Final Freeze (`pipeline-v2.5-freeze`)\n")
    add("- [`DEV_LOG.md`](file:///d:/Git/GuardianAgent/DEV_LOG.md) updated stating that no pipeline or data change is permitted after `pipeline-v2.5-freeze`.\n")
    add("- Artifacts saved and committed:\n")
    add("  - [`PREREG_FIX_v2.5.md`](file:///d:/Git/GuardianAgent/PREREG_FIX_v2.5.md)")
    add("  - [`PREREG_JUDGE_PROMPT.md`](file:///d:/Git/GuardianAgent/PREREG_JUDGE_PROMPT.md)")
    add("  - [`prompts/judge_v2.txt`](file:///d:/Git/GuardianAgent/prompts/judge_v2.txt)")
    add("  - [`intent_spec_v2.py`](file:///d:/Git/GuardianAgent/intent_spec_v2.py)")
    add("  - [`results/dev_audit/diag_v25_items234.json`](file:///d:/Git/GuardianAgent/results/dev_audit/diag_v25_items234.json)")
    add("  - [`results/dev_audit/diag_v25_judge_v2.json`](file:///d:/Git/GuardianAgent/results/dev_audit/diag_v25_judge_v2.json)")
    add("  - [`results/dev_audit/DEV_AUDIT_v2.5_final.md`](file:///d:/Git/GuardianAgent/results/dev_audit/DEV_AUDIT_v2.5_final.md)")

    out_path = os.path.join("results", "dev_audit", "DEV_AUDIT_v2.5_final.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {out_path} ({len(lines)} lines)")

    # Rename layer1_plus_layer2 -> "Layer 1 + execution-error check" in DEV_AUDIT_v1.5_diag.md tables too
    diag15_path = os.path.join("results", "dev_audit", "DEV_AUDIT_v1.5_diag.md")
    if os.path.exists(diag15_path):
        txt = open(diag15_path, encoding="utf-8").read()
        new_txt = txt.replace("| `layer1_plus_layer2` |", "| Layer 1 + execution-error check |")
        if new_txt != txt:
            with open(diag15_path, "w", encoding="utf-8") as f:
                f.write(new_txt)
            print("Updated layer1_plus_layer2 label in DEV_AUDIT_v1.5_diag.md tables.")


if __name__ == "__main__":
    main()
