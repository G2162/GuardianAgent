"""
run_colab.py
============
Linux / Google Colab launcher wrapper for run_test_eval.py.

Keeps run_test_eval.py and all hashes in harness_manifest.json and
pipeline_manifest.json 100% unmodified by patching get_peak_rss_mb()
in memory on non-Windows platforms (using resource.getrusage).

Usage (same flags as run_test_eval.py):
    python -u run_colab.py --dry-run
    python -u run_colab.py --split test --dbs dog_kennels,flight_company
    python -u run_colab.py --split test --finalize
"""

import sys

import run_test_eval


def _install_linux_peak_rss():
    if sys.platform.startswith("win"):
        return
    import resource

    def _linux_peak_rss_mb() -> float:
        # On Linux, ru_maxrss is in KiB.
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)

    run_test_eval.get_peak_rss_mb = _linux_peak_rss_mb


def main():
    _install_linux_peak_rss()
    run_test_eval.main()


if __name__ == "__main__":
    main()
