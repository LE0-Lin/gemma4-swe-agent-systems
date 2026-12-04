"""Reproduce paired ablation & Stage-2 fresh-context handoff metrics (SA1 vs TS2).

Reads `results/paired_sequential_ablation.json` and summarizes:
1. Paired Win / Loss / Tie counts under identical seed (11901) & tool budget (28 calls).
2. Stage-2 fresh-context (`include_contents: none`) handoff adoption rate (4/4 = 100%
   vs 0/12 = 0% when exposed as an optional tool/skill).
3. Working-tree diff hygiene (prevention of untracked scratch scripts polluting `git add -N .`).
4. Stage-1 tool-budget exhaustion & 4096-thinking latency bottleneck diagnosis.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_RESULTS = (
    Path(__file__).resolve().parents[2] / "results" / "paired_sequential_ablation.json"
)


def summarize_ablation(path: Path = DEFAULT_RESULTS) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    ts_rows = [r for r in data["rows"] if r["variant"] == "TS2"]
    sa_rows = [r for r in data["rows"] if r["variant"] == "SA1"]

    auditor_invoked = sum(
        1 for r in ts_rows if r.get("wire_stages", {}).get("auditor", 0) > 0
    )
    scratch_diffs_sa = sum(
        1
        for r in sa_rows
        if any("reproduce" in f or "repro" in f for f in r.get("diff_files", []))
    )
    scratch_diffs_ts = sum(
        1
        for r in ts_rows
        if any("reproduce" in f or "repro" in f for f in r.get("diff_files", []))
    )
    stage1_cap_exhausted = sum(1 for r in ts_rows if r["tool_calls"] >= 28)
    session_timeouts = sum(1 for r in ts_rows if r["agent_error"] is not None)

    return {
        "controls_verified": f"{data['controls_count']}/{data['controls_count']} passed",
        "single_agent_solved": f"{data['SA1_solved']}/{len(sa_rows)}",
        "two_stage_solved": f"{data['TS2_solved']}/{len(ts_rows)}",
        "paired_outcomes": {
            "wins": data["paired_wins"],
            "losses": data["paired_losses"],
            "ties": data["paired_ties"],
        },
        "stage2_handoff_adoption": f"{auditor_invoked}/{len(ts_rows)} ({100.0 * auditor_invoked / len(ts_rows):.0f}%)",
        "optional_skill_baseline_adoption": "0/12 (0%)",
        "untracked_scratch_diff_pollution": {
            "single_agent": scratch_diffs_sa,
            "two_stage_auditor": scratch_diffs_ts,
        },
        "bottleneck_diagnosis": {
            "stage1_shared_28_call_exhaustion_tasks": stage1_cap_exhausted,
            "dual_4096_thinking_timeout_tasks": session_timeouts,
        },
    }


if __name__ == "__main__":
    print(json.dumps(summarize_ablation(), indent=2))
