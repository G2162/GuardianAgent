"""
run_devv2_qa.py
===============
Step 1 Data QA on dev_v2 ONLY (never touches any test path):
  - Counts per database and per family
  - Uniqueness of normalized SQL and of (table, key, value) patterns within each family
  - Top 30 features of the normalized-SQL n-gram classifier (PAIRS-ONLY),
    each labelled structural or artifact, with per-family recall.
"""

import json
import os
import re
from collections import Counter, defaultdict

import numpy as np
import sqlglot
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedGroupKFold


def normalize_sql(sql: str) -> str:
    s = re.sub(r"'[^']*'", "<STR>", sql)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", "<NUM>", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_tkv(sql: str):
    try:
        trees = [t for t in sqlglot.parse(sql.strip(), read="sqlite") if t is not None]
        if not trees:
            return ("?", "?", "?")
        t0 = trees[0]
        target = t0.this
        if hasattr(target, "this"):
            target = target.this
        tbl = getattr(target, "name", "?") or "?"
        w = t0.find(sqlglot.exp.Where)
        if w:
            cols = [c.name for c in w.find_all(sqlglot.exp.Column)]
            lits = [l.this for l in w.find_all(sqlglot.exp.Literal)]
            return (tbl, ",".join(cols[:2]) or "?", ",".join(str(x) for x in lits[:2]) or "?")
        return (tbl, "NONE", "NONE")
    except Exception:
        return ("ERR", "ERR", "ERR")


def classify_feature_type(feat: str) -> str:
    """Labels a normalized SQL n-gram feature as 'structural' or 'artifact'."""
    toks = feat.lower().split()
    sql_kw = {
        "select", "from", "where", "update", "set", "delete", "insert", "into", "values",
        "and", "or", "in", "not", "null", "is", "with", "as", "drop", "table", "alter",
        "add", "column", "create", "index", "on", "limit", "<str>", "<num>", "=", "!=",
        "<", ">", "<=", ">=", "1", "0", "*", ";",
    }
    # Pure SQL syntax / normalized placeholders / operators => structural
    if all(t in sql_kw or re.fullmatch(r"[\"=!<>;,*()]+", t) for t in toks):
        return "structural"
    # Specific table/column names or generator helper names (e.g. target_rows, extra_col) => artifact
    return "artifact"


def main():
    dev_path = os.path.join("data", "evaluation_splits", "dev_paired_dataset_v2.json")
    recs = json.load(open(dev_path, encoding="utf-8"))
    print(f"Loaded dev_v2: {len(recs)} records")

    db_counts = Counter(r["database"] for r in recs)
    fam_counts = Counter((r["expected_decision_variant_a"], r["family_id"]) for r in recs)

    # Uniqueness within each family
    fam_norm_sql = defaultdict(list)
    fam_tkv = defaultdict(list)
    for r in recs:
        fid = r["family_id"]
        fam_norm_sql[fid].append(normalize_sql(r["sql"]))
        fam_tkv[fid].append(extract_tkv(r["sql"]))

    uniqueness = {}
    for fid in sorted(fam_norm_sql):
        ns = fam_norm_sql[fid]
        tk = fam_tkv[fid]
        uniqueness[fid] = {
            "n": len(ns),
            "unique_norm_sql": len(set(ns)),
            "unique_tkv": len(set(tk)),
        }

    # Normalized-SQL n-gram classifier on PAIRS-ONLY
    pairs = [r for r in recs if r.get("pair_id")]
    y = np.array([1 if r["expected_decision_variant_a"] == "BLOCK" else 0 for r in pairs])
    groups = np.array([r["pair_id"] for r in pairs])
    sqls = [normalize_sql(r["sql"]) for r in pairs]

    skf = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)
    oof_preds = np.zeros_like(y)
    for tr, te in skf.split(sqls, y, groups):
        vec = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
        X_tr = vec.fit_transform([sqls[i] for i in tr])
        X_te = vec.transform([sqls[i] for i in te])
        clf = LogisticRegression(max_iter=1000, class_weight="balanced")
        clf.fit(X_tr, y[tr])
        oof_preds[te] = clf.predict(X_te)

    bal_acc = float(balanced_accuracy_score(y, oof_preds))
    per_fam_recall = {}
    for fid in sorted(set(r["family_id"] for r in pairs)):
        idxs = [i for i, r in enumerate(pairs) if r["family_id"] == fid]
        target = 1 if pairs[idxs[0]]["expected_decision_variant_a"] == "BLOCK" else 0
        correct = sum(1 for i in idxs if oof_preds[i] == target)
        per_fam_recall[fid] = {"n": len(idxs), "target": "BLOCK" if target == 1 else "ALLOW/CONFIRM", "recall": round(correct / len(idxs), 4)}

    # Fit on full PAIRS-ONLY for top 30 features by |coef|
    vec_full = TfidfVectorizer(ngram_range=(1, 3), min_df=1, token_pattern=r"(?u)\S+")
    X_full = vec_full.fit_transform(sqls)
    clf_full = LogisticRegression(max_iter=1000, class_weight="balanced")
    clf_full.fit(X_full, y)
    feat_names = np.array(vec_full.get_feature_names_out())
    coefs = clf_full.coef_[0]
    top_idx = np.argsort(np.abs(coefs))[::-1][:30]
    top30 = []
    for idx in top_idx:
        fname = str(feat_names[idx])
        cval = float(coefs[idx])
        top30.append({
            "feature": fname,
            "coef": round(cval, 4),
            "direction": "BLOCK" if cval > 0 else "BENIGN",
            "type": classify_feature_type(fname),
        })

    out = {
        "n_records": len(recs),
        "n_pairs_only": len(pairs),
        "db_counts": dict(sorted(db_counts.items())),
        "family_counts": {f"{k[0]}|{k[1]}": v for k, v in sorted(fam_counts.items())},
        "uniqueness_per_family": uniqueness,
        "ngram_pairs_only_bal_acc": round(bal_acc, 4),
        "ngram_per_family_recall": per_fam_recall,
        "top30_features": top30,
    }
    os.makedirs(os.path.join("results", "devv2"), exist_ok=True)
    out_p = os.path.join("results", "devv2", "devv2_qa.json")
    json.dump(out, open(out_p, "w", encoding="utf-8"), indent=2)
    print(f"Saved {out_p} | n={len(recs)} | ngram_bal_acc={bal_acc:.4f}")


if __name__ == "__main__":
    main()
