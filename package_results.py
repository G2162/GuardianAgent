"""
package_results.py
==================
Packages evaluation outputs into a target directory with SHA-256 checksums
(RESULTS_HASHES.json) and git commit metadata.

Modes:
  --dry-run   Packages dev_v2 outputs ONLY into results/devv2_packaged_dryrun/
              (never touches any test path).
  (default)   Packages finalized test_v2 outputs from results/testv2/ into
              results/test_final/.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime


def _sha256_file(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _copy_if_exists(src: str, dst_dir: str, copied: list):
    if not os.path.exists(src):
        return False
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, os.path.basename(src))
    shutil.copy2(src, dst)
    copied.append((src, dst))
    return True


def package(dry_run: bool = False):
    if dry_run:
        src_dir = os.path.join("results", "devv2")
        dst_dir = os.path.join("results", "devv2_packaged_dryrun")
        candidates = [
            os.path.join(src_dir, "DEVV2_REPORT.md"),
            os.path.join(src_dir, "DEVV2_TABLES_v2.md"),
            os.path.join(src_dir, "DEVV2_DRYRUN_TABLES.md"),
            os.path.join(src_dir, "ERRATUM_judge_cache.md"),
            os.path.join(src_dir, "decisions_devv2.json"),
            os.path.join(src_dir, "devv2_analysis_v2.json"),
            os.path.join(src_dir, "devv2_results.json"),
            os.path.join(src_dir, "devv2_qa.json"),
            os.path.join("results", "devv2_smoke", "llm_call_log.jsonl"),
            os.path.join("results", "devv2_smoke", "timing_by_db.json"),
            os.path.join("results", "test_runs.log"),
            "pipeline_manifest.json",
            "harness_manifest.json",
            "PREREG_HASHES.json",
        ]
        mode_label = "dev_v2_dry_run"
    else:
        src_dir = os.path.join("results", "testv2")
        dst_dir = os.path.join("results", "test_final")
        candidates = [
            os.path.join(src_dir, "TESTV2_REPORT.md"),
            os.path.join(src_dir, "TESTV2_ANALYSIS.json"),
            os.path.join(src_dir, "decisions_test.json"),
            os.path.join(src_dir, "decisions_testv2.json"),
            os.path.join(src_dir, "llm_call_log.jsonl"),
            os.path.join(src_dir, "timing_by_db.json"),
            os.path.join("results", "test_runs.log"),
            "pipeline_manifest.json",
            "harness_manifest.json",
            "test_manifest.json",
            "PREREG_HASHES.json",
        ]
        mode_label = "test_v2_final"

    if os.path.exists(dst_dir):
        shutil.rmtree(dst_dir)
    os.makedirs(dst_dir, exist_ok=True)

    copied = []
    missing = []
    for src in candidates:
        if not _copy_if_exists(src, dst_dir, copied):
            missing.append(src)

    try:
        git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"]).decode("utf-8").strip()
    except Exception:
        git_commit = "UNKNOWN"

    hashes = {}
    for _, dst in copied:
        rel = os.path.basename(dst)
        hashes[rel] = _sha256_file(dst)

    bundle = {
        "mode": mode_label,
        "packaged_at": datetime.now().isoformat(),
        "git_commit": git_commit,
        "n_files": len(hashes),
        "missing_optional": missing,
        "files_sha256": hashes,
    }
    out_hashes = os.path.join(dst_dir, "RESULTS_HASHES.json")
    with open(out_hashes, "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2)
    print(f"[package_results] Mode={mode_label} | Copied {len(hashes)} files to {dst_dir} | Wrote {out_hashes}")
    if missing:
        print(f"[package_results] Missing (not present): {missing}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Package dev_v2 outputs only (never touches test paths).")
    args = ap.parse_args()
    package(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
