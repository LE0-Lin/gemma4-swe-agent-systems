"""Quantify 4xL4 vLLM evaluation variance and Public-to-Private shake-up resilience.

Reads `results/submission_variance_study.json` (18 official Kaggle evaluation runs)
and computes:
1. Exact-ZIP repeat mean, sample standard deviation, score range, and timeout rate
   for the primary single-agent control (`sha256: 451ff6833a79`).
2. Public vs. Private score correlation and family-level generalization across
   distinct configuration families.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

DEFAULT_STUDY = (
    Path(__file__).resolve().parents[2] / "results" / "submission_variance_study.json"
)


def _mean_std(values: list[float]) -> tuple[float, float]:
    n = len(values)
    mean = sum(values) / n
    var = sum((x - mean) ** 2 for x in values) / (n - 1) if n > 1 else 0.0
    return round(mean, 4), round(math.sqrt(var), 4)


def analyze_variance(path: Path = DEFAULT_STUDY) -> dict[str, object]:
    study = json.loads(path.read_text(encoding="utf-8"))
    runs = study["submissions"]

    by_zip: dict[str, list[dict]] = defaultdict(list)
    for row in runs:
        by_zip[row["zip_sha256_prefix"]].append(row)

    repeat_families: dict[str, dict[str, object]] = {}
    for zip_prefix, items in sorted(by_zip.items(), key=lambda kv: -len(kv[1])):
        if len(items) < 2:
            continue
        scored = [r for r in items if r["public_score"] is not None]
        timeouts = len(items) - len(scored)
        pub_vals = [float(r["public_score"]) for r in scored]
        priv_vals = [float(r["private_score"]) for r in scored]
        pub_mean, pub_sd = _mean_std(pub_vals)
        priv_mean, priv_sd = _mean_std(priv_vals)
        repeat_families[f"{items[0]['family']} ({zip_prefix})"] = {
            "total_submissions": len(items),
            "scored_runs": len(scored),
            "runtime_timeouts": timeouts,
            "public_mean": pub_mean,
            "public_std": pub_sd,
            "public_min_max": [min(pub_vals), max(pub_vals)],
            "private_mean": priv_mean,
            "private_std": priv_sd,
            "private_min_max": [min(priv_vals), max(priv_vals)],
        }

    return {
        "competition": study["competition"],
        "preliminary_private_rank": f"{study['preliminary_private_rank']} / {study['total_teams']} (Top {100.0 * study['preliminary_private_rank'] / study['total_teams']:.2f}%)",
        "public_to_private_rank_delta": f"+{study['public_rank_before_reveal'] - study['preliminary_private_rank']} places (#{study['public_rank_before_reveal']} -> #{study['preliminary_private_rank']})",
        "total_official_submissions": len(runs),
        "exact_archive_repeat_statistics": repeat_families,
    }


if __name__ == "__main__":
    print(json.dumps(analyze_variance(), indent=2))
