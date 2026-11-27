![Autonomous Coding Agent Banner](assets/banner.jpg)

# Autonomous Coding Agent (`swe_agent`)

Agent configuration, system prompts, QLoRA fine-tuning notebooks, and local/TPU evaluation harness for an autonomous software engineering agent powered by `gemma-4-31b-it-qat-w4a16-ct`.

## Structure
- `agent.yaml` — Agent definition and tool surface (`run_command`, `read_file`, `edit_file`, `write_file`, `get_status`, `submit_patch`)
- `prompts/system.md` — System prompt instructions
- `configs/sampling.yaml` — Generation sampling parameters
- `sub_agents/code_analyzer.yaml` — Code analyzer sub-agent configuration
- `colab_a100_qlora_31b.ipynb`, `colab_tpu_31b_eval.ipynb`, `colab_local_eval.ipynb` — Fine-tuning & evaluation notebooks
- `scripts/run_local_eval.sh`, `scripts/validate_and_package.py` — Evaluation and packaging scripts
- `HARNESS_README (2).md` & `SKILL.md` — Evaluation harness documentation

> **Note:** Large submission archives and LoRA adapter weights (>100 MB) are excluded via `.gitignore`.
