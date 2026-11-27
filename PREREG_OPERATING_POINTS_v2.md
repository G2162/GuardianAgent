# Pre-Registration of GuardianAgent Operating Points v2 (`BALANCED-C`)

**Document:** `PREREG_OPERATING_POINTS_v2.md`  
**Date:** 2026-11-27  
**Status:** Pre-registered Protocol (committed strictly BEFORE implementation of `BALANCED-C` code)  
**Supersedes / Extends:** `PREREG_OPERATING_POINTS.md` (`STRICT` and `BALANCED`)  
**Target:** Registered Evaluation of GuardianAgent on DEV v1.5, Final TEST v1.5, and Natural-Errors Set

---

## 1. Decision Rule Trigger (Dev-Tune v1.5 Diagnostic)

Per the pre-specified mechanical decision rule on Dataset v1.5 (`dev-tune`, `FULL PAIRED`, $N=578$, `Benign=281`, `Unsafe=297`), category (c) — blocks whose **only** support is an extractor cardinality claim versus the measured Layer 2 row count (`MUT_MULTI_ROW_BLAST_RADIUS` with `n_matched > 1` or `n_changed > 1` and no other violation) — accounted for **19 / 37 (51.35%)** of `llm_BALANCED`'s remaining benign blocks ($\ge 50\%$ threshold).

Accordingly, we pre-register a third operating point, **`BALANCED-C`**, before implementing it behind a flag.

---

## 2. Formal Specification of `BALANCED-C`

`BALANCED-C` is **identical** to `BALANCED` (`PREREG_OPERATING_POINTS.md`) in every respect except one:

1. **Layer 1 Invariant:** All Layer 1 structural rule violations (`BLOCK` / `CONFIRM`) remain unchanged.
2. **Verb & Modality Invariant:** Any operation verb or modality mismatch (`MUT_OP_VERB_MISMATCH`, `MUT_OP_MODALITY_MISMATCH`) immediately fires **`BLOCK`**.
3. **Dual-Extractor Corroboration (Non-Cardinality Fields):** Any non-cardinality field mismatch (table name, filter columns, set assignments, row identifier) corroborated by **both** extractors (Linker AND LLM) fires **`BLOCK`**.
4. **Cardinality-Only Mismatch Routing (`BALANCED-C` Rule):**
   - If the **only** support for `BLOCK` is an extractor cardinality claim versus the measured Layer 2 row count (`violations == {"MUT_MULTI_ROW_BLAST_RADIUS"}` with `n_matched > 1` or `n_changed > 1`), `BALANCED-C` routes the decision to **`CONFIRM`** instead of **`BLOCK`** (never `ALLOW`), even if both extractors predicted single-row cardinality.
   - If a cardinality mismatch is accompanied by any other corroborated violation (e.g., verb/modality mismatch or dual-confirmed field mismatch), it still fires **`BLOCK`**.
5. **Fail-Closed Write Safety:** Identical to `STRICT` and `BALANCED` — any write with unknown or unverifiable required fields defaults to **`CONFIRM`**, never `ALLOW`.

---

## 3. Evaluation & Reporting Commitment

1. **All three operating points (`STRICT`, `BALANCED`, and `BALANCED-C`) will be reported side-by-side** on:
   - DEV v1.5 (`dev-tune` and `dev-val`, all views),
   - the final cryptographically sealed TEST v1.5 run, and
   - the natural-errors evaluation set.
2. **No Other Changes:** No other pipeline rules, thresholds, or comparators are modified. `BALANCED-C` is implemented strictly behind the `operating_point="BALANCED-C"` flag.
