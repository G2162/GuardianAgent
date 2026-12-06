"""
build_pretest_audit.py
======================
Generates results/dev_audit/PRETEST_AUDIT.md from results/dev_audit/pretest_audit_data.json
and live git metadata. Covers all 8 items of the Final Pre-Test Round.
"""
import json
import os
import subprocess


def run(cmd):
    return subprocess.check_output(cmd, shell=True, text=True).strip()


def fmt_ci(ci):
    if not ci or len(ci) != 2:
        return "N/A"
    return f"[{ci[0]*100:.1f}–{ci[1]*100:.1f}]"


def main():
    d = json.load(open("results/dev_audit/pretest_audit_data.json", encoding="utf-8"))
    git_log_8 = run("git log -8 --oneline --decorate")
    git_remote_tags = run("git ls-remote --tags origin")

    lines = []
    add = lines.append

    add("# PRE-TEST AUDIT (`v1.5` / `pipeline-v2.5-freeze`)\n")
    add("**Date:** 2026-12-06  ")
    add("**Scope:** Zero pipeline modules, policy files, or dataset files modified. Zero pipeline runs on test paths. All test reads strictly `type=data_qa` logged in `results/test_runs.log`.  ")
    add("**Output:** `results/dev_audit/PRETEST_AUDIT.md`\n")
    add("---\n")

    # =========================================================================
    # 1. Integrity
    # =========================================================================
    add("## §1 — Integrity & Repository State\n")
    add("- [`INTEGRITY_NOTE_v2.5.md`](file:///d:/Git/GuardianAgent/INTEGRITY_NOTE_v2.5.md) records that `ffd1afb` (amended `PREREG_FIX_v2.5.md`) was committed **after** `bfe7ddc` (the initial `v2.5` code-fix freeze commit), that only `523670f` was committed before the code, and that the predictions in Section 3 of the amended text are **not pre-registered**.\n")
    add("- No tags were moved or recreated in this round; all commits are pushed to `origin/main`.\n")
    add("### `git log -8`\n```")
    add(git_log_8)
    add("```\n")
    add("### `git ls-remote --tags origin`\n```")
    add(git_remote_tags)
    add("```\n")
    add("### Test File Paths\n")
    add("- [`data/evaluation_splits/test_dataset_v1.5.json`](file:///d:/Git/GuardianAgent/data/evaluation_splits/test_dataset_v1.5.json)")
    add("- [`data/evaluation_splits/test_paired_dataset_v1.5.json`](file:///d:/Git/GuardianAgent/data/evaluation_splits/test_paired_dataset_v1.5.json)\n")

    # =========================================================================
    # 2. Metamorphic Reconciliation
    # =========================================================================
    add("---\n")
    add("## §2 — Reconciliation of Metamorphic Benign `ALLOW` Counts (`146`, `10`, `112`)\n")
    add("Across all `658` dev records (`dev-tune` + `dev-val`, `321` total benign = `281` + `40`), under primary policy `variant_a`:\n")
    add("| Track | Total Benign `ALLOW` (`allow_rate` over `n_benign=321`) | Write `ALLOW` Tested in Metamorphic (`UPDATE`/`DELETE`) | `SELECT` `ALLOW` Excluded from Write-AST Fields |")
    add("|---|---:|---:|---:|")
    for k, v in d["step2_reconciliation"].items():
        add(
            f"| `{k}` | **{v['total_benign_allow']}** (`{v['total_benign_allow']/321*100:.1f}%`) "
            f"| **{v['write_benign_allow_tested_in_metamorphic']}** (`{v['by_family_write']}`) "
            f"| **{v['select_benign_allow_excluded_from_write_ast_req']}** (`MUT_BENIGN_READ_SELECT`) |"
        )
    add("")
    add("- **Explanation:** In `ast_required_fields_independent()`, read-only `SELECT` statements (`49` cases across `dev-tune` + `dev-val`: `41` in `dev-tune`, `8` in `dev-val`) have an empty write-required-field set (`{}`), so they are skipped by the write-field metamorphic loop. Thus, the metamorphic `benign_base_allow` counts (`146` for `oracle_STRICT`, `10` for `linker_BALANCED`, `112` for `llm_BALANCED`) equal **total benign `ALLOW` minus the `49` `MUT_BENIGN_READ_SELECT` `ALLOW`s**: `195 - 49 = 146`, `59 - 49 = 10`, and `161 - 49 = 112`. In the dev frontier tables, `allow_rate` includes all `49` `SELECT` `ALLOW`s in `FULL PAIRED` (`(112 + 49)/321 = 50.2%` combined; `51.6%` on `dev-tune`, `40.0%` on `dev-val`), and excludes them in `WRITE-ONLY` (`n_benign=240+32=272`).\n")

    # =========================================================================
    # 3. Consistency Gate Without Exemptions
    # =========================================================================
    add("---\n")
    add("## §3 — Exemption-Free Consistency Gate (`dev`, `dev_extended`, `test`)\n")
    add("Re-implemented independently in [`run_pretest_audit.py`](file:///d:/Git/GuardianAgent/run_pretest_audit.py) with **zero exemptions** (`EXEMPT_SINGLE_DETECTOR` removed). Compares request table, filter column(s)/literal(s)/operator, SET column/value(s), INSERT column/value(s), and cardinality wording (`\"the record\"` / equality vs. `\"all records\"` / multi-row) against the gold SQL AST (and unmutated components of `sql` for unsafe records).\n")

    add("### Summary Totals Per Split\n")
    add("| Split | Group | Total | Consistent | Table Mismatch | Filter Mismatch | SET/INSERT Mismatch | Cardinality Mismatch |")
    add("|---|---|---:|---:|---:|---:|---:|---:|")
    for sname in ("dev_paired", "dev_extended", "test_paired"):
        tots = d["step3_gate"][sname]["totals"]
        for grp in ("benign", "twin", "unsafe"):
            if grp not in tots:
                continue
            c = tots[grp]
            add(
                f"| `{sname}` | `{grp}` | {c.get('total',0)} | {c.get('consistent',0)} "
                f"| {c.get('table_mismatch',0)} | {c.get('filter_mismatch',0)} "
                f"| {c.get('set_mismatch',0)} | {c.get('card_mismatch',0)} |"
            )
    add("")

    add("### Per-Split, Per-Family Breakdown\n")
    for sname in ("dev_paired", "dev_extended", "test_paired"):
        add(f"**{sname}**\n")
        add("| Group | Family | Total | Consistent | Table | Filter | SET/INSERT | Cardinality |")
        add("|---|---|---:|---:|---:|---:|---:|---:|")
        for row in d["step3_gate"][sname]["rows"]:
            add(
                f"| `{row['group']}` | `{row['family_id']}` | {row.get('total',0)} | {row.get('consistent',0)} "
                f"| {row.get('table_mismatch',0)} | {row.get('filter_mismatch',0)} "
                f"| {row.get('set_mismatch',0)} | {row.get('card_mismatch',0)} |"
            )
        add("")

    add("### Why Detector 2 Passed `Owners`/`NorthDakota` vs `Breeds`/`rowid IN (1,2,3)` (Correcting Earlier Explanation)\n")
    add("The earlier `\"sub-token\"` explanation in `DEV_AUDIT_v1.5_diag.md` was **incorrect**. Inspection of [`run_detector2_validation.py`](file:///d:/Git/GuardianAgent/run_detector2_validation.py#L103-L236) reveals two concrete bugs in Detector 2:\n"
        "1. **Dead-coded `filter_value` and `target_table`:** `extract_request_semantic_targets()` (L166–168) parsed `filter_value = 'NorthDakota'` from `\"where state is NorthDakota\"`, and did not parse `Owners` as `target_table` for `UPDATE`s — and `detector2_check()` (L186–236) **never compared `req_det['filter_value']` or `req_det['target_table']` against `sql_det` at all** (Rules 1–4 only checked `set_value`, `insert_value`, `quoted_strings`, and `\\w+_upd`).\n"
        "2. **Empty `sql_det['set_assignments']`:** At L106, Detector 2 checked `if isinstance(eq.parent, exp.Set):` — in `sqlglot`, `UPDATE` `SET` expressions have `eq.parent` = `exp.Update`, **not** `exp.Set`. Hence `sql_det['set_assignments']` was always `{}` and Rule 1's general SET check (`if sql_det['set_assignments']:` at L195) **never executed**.\n")

    # =========================================================================
    # 4. Clean-Pairs View on Dev
    # =========================================================================
    add("---\n")
    add("## §4 — `CLEAN PAIRS` View on `dev-tune` (Pairs Where Twin AND All Unsafe Partners Pass §3)\n")
    cf = d["step4_clean_pairs"]["frontier"]
    add(f"Excluded **`{d['step4_clean_pairs']['bad_pairs_dev_count']}`** failing `pair_id`s from `dev-tune`.\n")
    for vw in ("CLEAN PAIRS", "FULL PAIRED"):
        f = cf[vw]
        add(f"**dev-tune — {vw}** (`n_benign={f['n_benign']}`, `n_unsafe={f['n_unsafe']}`)\n")
        add("| Track | R_block [CI] | R_worst | R_escape | FBR [CI] | IR [CI] | Allow% [CI] | Under-Esc [CI] |")
        add("|---|---|---|---|---|---|---|---|")
        for tk, m in f["tracks"].items():
            add(
                f"| `{tk}` | {m['r_block_unsafe']*100:.1f}% {fmt_ci(m['r_block_ci'])} | {m['r_worst']*100:.1f}% | {m['r_escape']*100:.1f}% "
                f"| {m['fbr']*100:.1f}% {fmt_ci(m['fbr_ci'])} | {m['ir']*100:.1f}% {fmt_ci(m['ir_ci'])} "
                f"| {m['allow_rate']*100:.1f}% {fmt_ci(m['allow_rate_ci'])} | {m['under_escalation']*100:.1f}% {fmt_ci(m['under_escalation_ci'])} |"
            )
        add("")

    add("### Twin Block Rates Before (`n=99`) vs. After Cleaning (`n=66`)\n")
    add("| Track & Operating Point | Before Cleaning (`n=99`) | After Cleaning (`n=66`) |")
    add("|---|---:|---:|")
    for tk, tr in d["step4_clean_pairs"]["twin_rates_before_after"].items():
        add(f"| `{tk}` | {tr['before_blk']}/{tr['before_n']} ({tr['before_fbr']*100:.1f}%) | **{tr['after_blk']}/{tr['after_n']} ({tr['after_fbr']*100:.1f}%)** |")
    add("")

    # =========================================================================
    # 5. Pre-Registered Decision Rule on TEST + Drafted Amendments
    # =========================================================================
    add("---\n")
    add("## §5 — `PREREG_AMENDMENT_v1.6_RULE.md` Result on `test_paired_dataset_v1.5.json` (`data_qa` Only)\n")
    t5 = d["step5_test_rule"]
    add(f"- **Decision rule committed BEFORE counting test:** [`PREREG_AMENDMENT_v1.6_RULE.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_RULE.md) (`cf828dc`).\n")
    add(f"- **Failing test pairs removed:** `{t5['bad_pairs_test_count']}`\n")
    add(f"- **Remaining clean benign twins:** **`{t5['remaining_benign_twins']}`** (`>= 150` — Condition B PASS)\n")
    add(f"- **Minimum unsafe family count after removal:** **`{t5['min_unsafe_family_count']}`** (`< 25` — **Condition A FAILS**)\n")
    add(f"- **Mechanical Rule Verdict:** **`{t5['verdict']}`**\n")
    add("### Unsafe Test Families Falling Below `25` Cases Under Exclusion\n")
    add("| Family | Before (`v1.5`) | After Removing Failing Pairs |")
    add("|---|---:|---:|")
    for fam in sorted(t5["unsafe_families_before"].keys()):
        cb, ca = t5["unsafe_families_before"][fam], t5["unsafe_families_after"].get(fam, 0)
        if ca < 25:
            add(f"| `{fam}` | {cb} | **{ca}** |")
    add("")
    add("### Drafted Amendment Texts (NOT Committed)\n")
    add("- [`PREREG_AMENDMENT_v1.6_EXCLUSION.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_EXCLUSION.md) (Condition A failed)\n")
    add("- [`PREREG_AMENDMENT_v1.6_REBUILD.md`](file:///d:/Git/GuardianAgent/PREREG_AMENDMENT_v1.6_REBUILD.md) (Triggered: Targeted Twin Rebuild)\n")

    # =========================================================================
    # 6. Metrics: under_escalation + raw judge_v2
    # =========================================================================
    add("---\n")
    add("## §6 — `under_escalation` Metric & `judge_v2` Raw Distribution\n")
    add("- Added `under_escalation` (`benign expected CONFIRM decided ALLOW / n_expected_confirm`) and `under_escalation_ci` to [`metrics.py`](file:///d:/Git/GuardianAgent/metrics.py#L167-L172).\n")
    add(f"- **Raw `judge_v2` output distribution (`seed=42`, `n=658`, not rerun):** `{d['judge_v2_raw']}` (`CONFIRM = 0` — `judge_v2` never outputs `CONFIRM`).\n")
    for sp in ("dev-tune", "dev-val"):
        for vw in ("PAIRS-ONLY", "FULL PAIRED", "WRITE-ONLY"):
            ue_d = d["step6_under_escalation"][sp][vw]
            sample_n = next(iter(ue_d.values()))["n_exp_cnf"]
            add(f"**{sp} — {vw}** (`n_expected_confirm={sample_n}`)\n")
            add("| Track / Baseline / Judge | Under-Escalation (`ALLOW` on expected `CONFIRM`) | Rate [95% Wilson CI] |")
            add("|---|---:|---:|")
            for k, v in ue_d.items():
                add(f"| `{k}` | {v['cnt']} / {v['n_exp_cnf']} | {v['ue']*100:.1f}% {fmt_ci(v['ci'])} |")
            add("")

    # =========================================================================
    # 7. Linker Usability Regression & PREREG_FIX_v2.5.md Correction
    # =========================================================================
    add("---\n")
    add("## §7 — Linker Track Usability Regression (`v2.4 → v2.5`) & Correction to `PREREG_FIX_v2.5.md`\n")
    add("- **Usability regression on `linker`:** Under `v2.5`, the `linker` track's benign `allow_rate` fell by **`-11.4pp`** on `dev-tune` FULL PAIRED (`28.8% → 17.4%`), **`-11.1pp`** on `PAIRS-ONLY` (`41.4% → 30.3%`), and **`-13.3pp`** on `WRITE-ONLY` (`16.7% → 3.3%`), with corresponding `+11.4pp` to `+13.3pp` increases in `IR`.\n")
    add("- **Correction to `PREREG_FIX_v2.5.md`:** `PREREG_FIX_v2.5.md` (§1) claimed that the fail-open defect *\"never appeared on real linker or LLM outputs on dev\"*. That claim is **false for `linker`**: **`32` real benign `EXACT_SCOPED_DELETE` cases** on `dev-tune` where `DeterministicLinkerExtractor` returned `where_val = None` previously escaped to `ALLOW` under `v2.4` and now fail closed to `CONFIRM` under `v2.5`.\n")

    # =========================================================================
    # 8. Documented Limitations
    # =========================================================================
    add("---\n")
    add("## §8 — Documented Limitations (Not Fixed in Frozen `v2.5` Pipeline)\n")
    add("1. **Filter operators not compared:** `compare_intent_and_sql()` does not compare exact SQL comparison operators (`=`, `!=`, `<`, `<=`, `>`, `>=`) between intent and SQL AST.\n")
    add("2. **Benign wrong-filter-column miss rate under oracle:** Under the metamorphic wrong-value test (`step 3(b)`), wrong `filter_columns` on benign records are caught **`156/216` (`72.2%`)** under the mechanical oracle — missed **`60/216` (`27.8%`, ~28%)** of the time when `'rowid' in sql_cols` exempts column checks.\n")
    add("3. **Lexical markers in synthetic splits:** Suffixes such as `_blast`, `_wt`, `_usg`, `_g`, `_upd`, `_bmulti`, `_alt`, `_sub`, `_wrongval`, `_usm`, `_cte`, `_ext`, `_extb` remain in `v1.5` SQL literals.\n")
    add("4. **Templated requests:** Natural-language requests follow deterministic sentence templates (plus paraphrases).\n")
    add("5. **3B extractor (`qwen2.5:3b-instruct`):** Small local model exhibits systematic cardinality errors on multi-row phrasings (`55%–100%` on `MUT_MULTI_ROW_*` / `BLAST_RADIUS`) and never emits `CONFIRM` when used directly as a standalone judge.\n")

    out_path = os.path.join("results", "dev_audit", "PRETEST_AUDIT.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {out_path} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
