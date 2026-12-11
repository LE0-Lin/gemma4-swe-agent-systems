<p align="center">
  <img src="assets/repo-banner.svg" alt="Gemma 4 SWE Agent Systems — Kaggle Silver Medal" width="100%">
</p>

<h1 align="center">Gemma 4 SWE Agent Systems & Empirical Study</h1>

<p align="center">
  <strong>Kaggle Competition Silver Medal (Ranked 144th / 7,142 Teams · Top 2.0%) — Google: The Gemma 4 Developer Agent Competition</strong><br>
  <sub>Solo Entry · <strong>4× NVIDIA L4 (96 GB VRAM)</strong> · <code>vLLM 0.19.1 (TP=4)</code> · <code>gemma-4-31b-it-qat-w4a16-ct</code> · Declarative Google ADK</sub>
</p>

<p align="center">
  <a href="https://www.kaggle.com/competitions/gemma-4-developer-agent"><img src="https://img.shields.io/badge/Kaggle-Silver%20Medal%20(Top%202.0%25)-C0C0C0?style=flat-square&logo=kaggle&logoColor=white" alt="Kaggle Silver Medal"></a>
  <img src="https://img.shields.io/badge/Rank-144%20%2F%207%2C142-0b7285?style=flat-square" alt="Rank 144 of 7,142">
  <a href="https://www.kaggle.com/certification/competitions/leolin05/gemma-4-developer-agent"><img src="https://img.shields.io/badge/Certificate-Verified%20on%20Kaggle-20BEFF?style=flat-square&logo=kaggle&logoColor=white" alt="Official Kaggle Certificate"></a>
  <img src="https://img.shields.io/badge/Stack-Python%20%C2%B7%20vLLM%20%C2%B7%20Google%20ADK-3776AB?style=flat-square" alt="Python vLLM Google ADK">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#1-root-causing-google-adk-1361-compaction-tool-loss--declarative-sequentialagent">ADK Handoff</a> ·
  <a href="#2-os-level-hermetic-sandbox-chroot--uid-65534--verifier-soundness-audit">Chroot Sandbox</a> ·
  <a href="#3-31b-w4a16-compressed-tensors-native-lora-serving--1e-3-drift-gate">W4A16 LoRA Gate</a> ·
  <a href="#4-statistical-variance-modeling--repeat-validated-selection-144th--7142">Variance Study</a> ·
  <a href="#quick-verification-python-310--pyyaml">Quick Verification</a> ·
  <a href="https://www.kaggle.com/certification/competitions/leolin05/gemma-4-developer-agent">Official Certificate</a>
</p>

---

## Overview & Official Standing

| Field | Detail |
| :--- | :--- |
| Competition | **Google — The Gemma 4 Developer Agent Competition** (Kaggle Featured Code Competition) |
| Final Standing | **144th / 7,142 teams (Top 2.0%, Solo Silver Medal)** · [Verified Kaggle Certificate](https://www.kaggle.com/certification/competitions/leolin05/gemma-4-developer-agent) |
| Execution Budget | **4× NVIDIA L4 GPUs (96 GB VRAM)** · `vLLM 0.19.1` (`TP=4`) · `gemma-4-31b-it-qat-w4a16-ct` · 9-hour evaluation cap |
| Core Systems Artifacts | Declarative `SequentialAgent` handoff · unprivileged `chroot` verifier · `vLLM` W4A16 LoRA drift gate · 18-run variance study |

![System Architecture](assets/fig1_system_architecture.png)

This repository contains the multi-stage `google-adk` agent architecture, OS-level hermetic `chroot` evaluation sandbox, 31B W4A16 LoRA serving verification gates, and controlled empirical studies developed for autonomous Python repository repair under strict hardware and wall-clock limits.

> **Reproducibility & Scope**  
> All source modules, declarative multi-stage ADK configurations, static validators, architecture/empirical figures, and aggregated result tables in this repository are self-authored and strictly free of proprietary competition task snapshots, held-out test patches, or third-party baseline archives.

---

## Key Engineering & Empirical Contributions

### 1. Root-Causing `google-adk 1.36.1` Compaction Tool-Loss & Declarative `SequentialAgent`
Static analysis of the pinned competition runtime (`google_adk-1.36.1/google/adk/apps/llm_event_summarizer.py`) uncovered a critical long-horizon failure mode: once trajectory length exceeds `14,336` tokens (`compaction_interval=20`), the built-in event summarizer serializes **only `part.text`** and drops `function_call` / `function_response` payloads—causing tool-history amnesia mid-repair. Simultaneously, exposing review checklists as optional ADK skills yielded **`0 / 12` (`0%`)** voluntary invocations by the 31B QAT model.

Without monkey-patching the locked host harness, we architected a declarative `Solver -> Fresh-Context Auditor` pipeline (`configs/two_stage_asym_v3/`):
- **Exclusive `submit_patch` Gate & Clean Window (`include_contents: none`)**: Stage 1 (`solver`) localizes the root cause, applies a minimal edit, and writes `output_key: solver_report`; Stage 2 (`auditor`) starts with **zero accumulated conversation/tool history** (`include_contents: none`), inspecting the live `/workspace` via `git status --short && git diff` before calling `submit_patch()`.
- **100% Independent Verification & Diff Hygiene**: In same-seed (`11901`) paired 4×L4 GPU generation + independent official V31 CPU verification (`8/8` fresh `no_patch` / `gold_patch` controls passed), Stage-2 audit adoption rose from **`0%` (0/12)** to **`100%` (4/4)** and eliminated untracked reproduction scripts (`b/reproduce_issue.py` under `git add -N .`) on `fastapi_14512`.
- **Asymmetric Compute Allocation (`2048 -> 4096`)**: Wire-level telemetry isolated Stage-1 shared-call exhaustion (`28/28` calls on FastAPI tasks) and dual-`4096` thinking timeout (`483.7s` on `rich_3953`), motivating fast Stage-1 localization (`thinking_budget: 2048`, `<=15` calls) paired with deep Stage-2 verification (`thinking_budget: 4096`, `40` shared calls).

![Paired Ablation and LoRA Drift Gate](assets/fig3_paired_ablation_and_lora_gate.png)

| Task ID | Variant | Resolved | Tool Calls | LLM Calls | Wall Time (s) | Wire Stages | Final Diff Target |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `fastapi_14512` | `SA1` | `False` | `28 / 28` | 31 | 400.2 | `single: 33` | `b/reproduce_issue.py` *(polluted)* |
| `fastapi_14512` | `TS2` | `False` | `28 / 28` | 34 | 348.0 | `solver: 29, auditor: 5` | `b/fastapi/params.py` *(clean)* |
| `rich_3953` | `SA1` | `False` | `22 / 28` | 24 | 323.5 | `single: 26` | `b/rich/cells.py` |
| `rich_3953` | `TS2` | `False` | `20 / 28` | 21 | 483.7 | `solver: 19, auditor: 3` | `b/rich/cells.py` *(8m cap)* |
| `fastapi_14459` | `SA1` | **`True`** | `22 / 28` | 24 | 428.8 | `single: 27` | `b/fastapi/dependencies/models.py` |
| `fastapi_14459` | `TS2` | **`True`** | `28 / 28` | 32 | 408.3 | `solver: 28, auditor: 4` | `b/fastapi/dependencies/models.py` |
| `rich_3894` | `SA1` | **`True`** | `14 / 28` | 16 | 159.0 | `single: 16` | `b/rich/_inspect.py` |
| `rich_3894` | `TS2` | **`True`** | `19 / 28` | 22 | 214.4 | `solver: 10, auditor: 12` | `b/rich/_inspect.py` |

---

### 2. OS-Level Hermetic Sandbox (`chroot` + `uid 65534`) & Verifier Soundness Audit
To guarantee zero host/metadata leakage during local evaluation and trajectory collection without breaking `swegemma`'s parent-process file tools, `ChrootManager` (`src/sandbox/chroot_runtime.py`) enforces:
- **Privilege Drop & Namespace Confinement**: `prctl(PR_SET_NO_NEW_PRIVS, 1)`, `chroot(jail)`, `setuid/setgid(65534)`, and `os.closerange(3, 65536)` over a SHA-256-verified ELF + `ldd` + stdlib cache (**6/6** adversarial host-escape probes blocked; zero `/proc` or `/root` mounts).
- **Shared-Inode Nominal Symlink**: Moves `/tmp/swegemma_sandbox_<id>` inside `jail` and symlinks the nominal host path so parent `edit_file` tools and jailed `nobody` child commands mutate identical filesystem inodes.
- **Benchmark Soundness Discovery (`results/grader_soundness_audit.json`)**: Auditing 10 `no_patch` / `gold_patch` controls across both `SubprocessManager` and `ChrootManager` proved that benchmark task `rich_3469` fails (`AssertionError`, exit code `1`) even under the official `gold_patch` in both environments—preventing corrupted reward signals from entering training.

---

### 3. 31B W4A16 `compressed-tensors` Native LoRA Serving & `1e-3` Drift Gate
Before spending GPU quota or submission slots on PEFT LoRA checkpoints for `gemma-4-31b-it-qat-w4a16-ct` (`vLLM TP=4`), we built a four-route verification gate (`results/qat_lora_activation_gate.json`):
- **Exact Zero-Step Parity (`0.0` Drift)**: Verified `0.0` token-probability drift and `14/16` identical paired passes (`16/16` `<|thought|>` blocks intact) between base W4A16 weights and a `neutral_zero` LoRA route, ruling out `TP=4` adapter-loader corruption.
- **Sub-Noise Rejection (`< 1e-3` Gate)**: Confirmed conservative 1-step updates yield `2.1e-5 – 2.8e-5` L1 probability drift and `16/16` identical trajectories, whereas active diagnostic adapters produce `1.34 – 2.42` drift—filtering out no-op checkpoints in `~436s`.

---

### 4. Statistical Variance Modeling & Repeat-Validated Selection (144th / 7,142)
Under `vLLM` continuous dynamic batching (`TP=4`, `temperature=0.2`), minor prefill/decode scheduling jitter branches early tool trajectories. Across **18 official leaderboard evaluations** (`results/submission_variance_study.json`), submitting an identical ZIP archive (`sha256: 451ff6833a79`) 6 times yielded **`0.12, 0.13, 0.13, 0.15, 0.18`** on Public LB ($\hat{\mu} = 0.142, \hat{\sigma} = 0.024$) plus 1 queue timeout—demonstrating that single-run `0.20–0.22` Public LB spikes lie inside the $+2\sigma$ sampling tail.

![Variance Modeling and Private LB Shake-up](assets/fig2_variance_and_shakeup.png)

By enforcing `SHA-256` archive locking and selecting variance-tested 28-call structured workflows (`0.18` Private) alongside Rank-16 adapter configurations (`0.17` Private) instead of chasing single-run Public LB outliers, the final submission finished **144th of 7,142 teams (Top 2.0%, Silver Medal)**.

---

## Repository Structure

```text
gemma4-swe-agent-systems/
├── assets/
│   ├── fig1_system_architecture.png
│   ├── fig2_variance_and_shakeup.png
│   └── fig3_paired_ablation_and_lora_gate.png
├── configs/
│   ├── two_stage_asym_v3/              # Declarative ADK SequentialAgent (Solver 2048 -> Fresh Auditor 4096)
│   │   ├── agent.yaml
│   │   ├── eval_config.yaml
│   │   ├── configs/
│   │   ├── prompts/
│   │   └── sub_agents/
│   └── validate_bundle.py              # Static YAML !include & ADK state-placeholder validator + deterministic ZIP builder
├── src/
│   ├── sandbox/
│   │   └── chroot_runtime.py           # Hermetic chroot + PR_SET_NO_NEW_PRIVS + uid 65534 SubprocessManager adapter
│   └── eval/
│       ├── analyze_paired_ablation.py  # Reproduces Stage-2 adoption, diff hygiene & paired ablation metrics
│       └── variance_and_selection.py   # Reproduces 4xL4 vLLM repeat variance & shake-up statistics
├── results/
│   ├── paired_sequential_ablation.json
│   ├── qat_lora_activation_gate.json
│   ├── grader_soundness_audit.json
│   └── submission_variance_study.json
└── LICENSE
```

## Quick Verification (Python 3.10+ & PyYAML)

```bash
# 1. Validate declarative ADK SequentialAgent YAML !include tags & template placeholders
python configs/validate_bundle.py

# 2. Reproduce paired SequentialAgent ablation & Stage-2 fresh-context handoff report
python src/eval/analyze_paired_ablation.py

# 3. Reproduce 18-run 4xL4 vLLM repeat variance & Public->Private shake-up statistics
python src/eval/variance_and_selection.py
```

## License

Released under the [MIT License](LICENSE).
