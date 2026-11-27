---
name: integrity-ops-coding-agent
description: Build, validate, tune, and package the "Integrity Ops 5.5 Coding Agent 2" declarative submission for the Kaggle Gemma 4 Developer Agent (swegemma) competition. Use whenever the task involves agent.yaml, prompts, sub-agents, eval_config.yaml, swegemma eval, tasks.jsonl, or producing submission.zip.
---

# Integrity Ops 5.5 Coding Agent 2

Goal: maximize **Resolution Rate** on hidden SWE-style tasks (fastapi, rich, requests, httpx and similar). A task counts only if the hidden `pytest` run exits 0 with every required test passing. Hidden tests are applied after the agent finishes, so the agent must fix **library code**, never tests.

This skill ships a working baseline in `submission/`. Your job is to validate it, improve it with evidence, and package it. Do not claim a score you have not measured.

## 0. Hard constraints (from HARNESS_README.md)

- Submissions are **declarative YAML only**. No Python entrypoints, no `agent.py`.
- Allowed file types only: `.yaml .yml .md .txt .py .json .safetensors`. No symlinks, no `..` or absolute paths.
- Exactly one root config in the zip root: `agent.yaml` (`agent.yml`, `root_agent.yaml`, or `root_agent.yml` also work).
- **One base model for every agent**, one of:
  `gemma-4-31b-it-qat-w4a16-ct`, `gemma-4-12b-it-qat-w4a16-ct`, `gemma-4-e4b-it-qat-w4a16-ct`, `gemma-4-e2b-it-qat-w4a16-ct`.
- Unpacked size under 3 GiB. Context window is 32,768 tokens: `max_output_tokens` and `thinking_budget` must each be at most 32,768 and should leave room for the prompt.
- Tools are a closed set: `run_command, read_file, edit_file, write_file, submit_patch, get_status, get_code_neighbors, search_similar_code, get_code_subgraph`.
- Limits inside the sandbox: `read_file` returns at most 150 lines or 10,000 chars; command output is cut at 5,000 chars; sandbox is offline with 4 GiB RAM and 2 vCPUs.
- Edits to tests or runner config (`conftest.py`, `pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`, `test_*.py`, files under `tests/`) are stripped from the patch. Scratch files placed in `/workspace` leak into the patch, so scratch work belongs in `/tmp`.
- ADK templates `{name}` inside `instruction` from session state. A stray curly brace in a prompt can raise a KeyError. Keep prompts free of curly braces.

## 1. Layout

```
submission/
  agent.yaml                 root LlmAgent, model + tools + !include prompt/config
  eval_config.yaml           per-task budgets (tool calls, minutes, turns)
  configs/sampling.yaml      temperature, thinking budget, max tokens
  prompts/system.md          the main policy prompt
  sub_agents/code_analyzer.yaml   read-only investigator exposed as an agent_tool
scripts/validate_and_package.py   validator + zip builder
scripts/run_local_eval.sh         wrapper around `swegemma eval`
```

## 2. Workflow

1. **Validate the baseline**
   `python scripts/validate_and_package.py submission --out submission.zip`
   Fix every ERROR. Read every WARN. One known uncertainty: whether `!include` and `config_path` resolve from the submission root or from the including file. The baseline uses root-relative paths and inlines the sub-agent prompt to avoid the question. If a real harness run reports a path error, switch to the other convention.

2. **Smoke test locally if the environment allows it** (needs Docker, the `swebench-sandbox:latest` image, task snapshots, and a served Gemma 4 model; the competition hardware is 4x L4 GPUs).
   `bash scripts/run_local_eval.sh <tasks.jsonl> <snapshots_dir> 3`
   Start with 3 tasks, read the traces, then widen. If the machine cannot serve the model, say so plainly and rely on static validation plus Kaggle's own submission check. Do not invent results.

3. **Triage failures by category** using `results/<run>/`:
   - `patches/<id>.patch` empty or missing: agent never edited or never reached `submit_patch`. Raise tool-call budget or tighten the prompt.
   - `logs/` or `traces/` show a cut-off `<|tool_call>`: reduce `thinking_budget` or `max_output_tokens` pressure and keep edits small.
   - Patch exists but `test_outputs/<id>.log` fails to apply: the diff is malformed or touches protected files.
   - Patch applies but tests fail: the fix is wrong or incomplete. Compare behavior against the issue text, not against the gold patch.
   - Many tasks hit the time or call budget: the agent explores too much. Shorten the workflow, push search into `code_analyzer`.

4. **Change one thing at a time**, rerun the same task subset, keep a table of (change, tasks resolved, tool calls used). Revert changes that do not help. With 129 sample tasks, a difference of one or two tasks is noise, so judge on the whole set when you can.

5. **Package**: rerun the validator. It writes a zip whose root is the submission root (not a nested folder).

## 3. Tuning levers (ordered by expected payoff)

1. `prompts/system.md`: workflow discipline, how to read noisy PR-style problem statements, verifying before `submit_patch`, repo-specific hints. Add a hint only when a failure pattern in the traces justifies it.
2. `eval_config.yaml`: `max_tool_calls` (baseline 50), `max_time_minutes` (9), `max_turns` (80), `timeout_seconds` (180). Kaggle enforces a 12-hour (720-minute) total runtime limit across the entire evaluation set (inclusive of sandbox setup), so per-task time limits must stay around 8-10 minutes to prevent a `Notebook Timeout` if several tasks stall.
3. `configs/sampling.yaml`: baseline is temperature 0.2, `thinking_budget` 4096, `max_output_tokens` 16384 (the harness README's recommended pairing). Use `include_thoughts: true` with a numeric budget; avoid `thinking_level` on vLLM.
4. Sub-agents: keep file exploration in a read-only `agent_tool` with `skip_summarization: true` so raw `read_file` output stays out of the main context.
5. Model size: the 31B quantized model is the strongest allowed. Switching to a smaller one is only worthwhile if runtime is the binding limit.
6. LoRA adapters under `adapters/<name>/` (rank at most 128, under 3 GiB total) are possible but require GPU fine-tuning. Out of scope unless the user supplies trained weights.

## 4. Integrity rules for this project

- Never copy `patch` or `test_patch` text from `tasks.jsonl` into prompts. Those are gold answers for public tasks; hidden-set tasks differ, and embedding them is memorization, not capability.
- Use `tasks.jsonl` for evaluation and for learning *categories* of problems (what the problem statements look like, which files get touched), not for answer lookup.
- Never make the agent modify tests, conftest, or runner config, and never add logic that detects the evaluation harness.
- Report results honestly: say which tasks were actually run, on which model, and with what budget.

## 5. Submitting to Kaggle

Kaggle code-style competitions have their own submission flow, and the person submitting must do the final upload:
1. Open the competition's **Submit** / **Submissions** page (`https://www.kaggle.com/competitions/gemma-4-developer-agent/submissions`) while signed in.
2. Upload `submission.zip` as described on that page. Follow the page's instructions if they differ from this skill (for example, if it requires a notebook or the Kaggle CLI instead of a direct file upload).
3. Check the submission status and fix any validation message the platform shows, then rerun the validator.

Do not attempt to log in to Kaggle or upload on the user's behalf.

## 6. Definition of done

- `validate_and_package.py` prints `OK` with no ERROR lines.
- `submission.zip` has `agent.yaml` at its root.
- A short report lists: model, budgets, number of local tasks run (could be zero), resolved count, and the top failure categories with what was changed in response.
