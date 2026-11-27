#!/usr/bin/env python3
"""Validate a swegemma/adk-submission directory and zip it for Kaggle.

Usage:
    python validate_and_package.py <submission_dir> [--out submission.zip]

Checks mirror HARNESS_README.md (sections 2-3, 7):
  * exactly one root config (agent.yaml / agent.yml / root_agent.yaml / root_agent.yml)
  * only allowed extensions (.yaml .yml .md .txt .py .json .safetensors)
  * no symlinks, no path traversal, no absolute paths in !include
  * total unpacked size < 3 GiB, file count < 10,000
  * single declared base model, from the allowed list
  * every !include target exists; every config_path target exists
  * tool names are known built-ins
  * generation limits (max_output_tokens, thinking_budget <= 32768)
  * ADK templating hazard: curly braces inside instruction text
"""
import argparse
import os
import sys
import zipfile
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: pip install pyyaml")

ALLOWED_MODELS = {
    "gemma-4-31b-it-qat-w4a16-ct",
    "gemma-4-12b-it-qat-w4a16-ct",
    "gemma-4-e4b-it-qat-w4a16-ct",
    "gemma-4-e2b-it-qat-w4a16-ct",
}
ALLOWED_EXT = {".yaml", ".yml", ".md", ".txt", ".py", ".json", ".safetensors"}
ROOT_NAMES = ["agent.yaml", "agent.yml", "root_agent.yaml", "root_agent.yml"]
KNOWN_TOOLS = {
    "run_command", "submit_patch", "get_status", "read_file", "edit_file",
    "write_file", "get_code_neighbors", "search_similar_code", "get_code_subgraph",
}
MAX_BYTES = 3 * 1024 ** 3
MAX_FILES = 10_000
MAX_TOKENS = 32768
PREFIXES = ("openai/", "google/", "hosted_vllm/", "custom/")

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


class IncludeLoader(yaml.SafeLoader):
    pass


def _safe_rel(root: Path, rel: str, origin: str):
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts or "\x00" in rel:
        err(f"{origin}: unsafe include/path {rel!r}")
        return None
    return root / p


def make_loader(root: Path, origin: Path, seen: set, depth: int = 0):
    class L(IncludeLoader):
        pass

    def include(loader, node):
        rel = loader.construct_scalar(node)
        target = _safe_rel(root, rel, str(origin.relative_to(root)))
        if target is None:
            return None
        if not target.exists():
            # also try relative to the including file, to flag ambiguity
            alt = origin.parent / rel
            if alt.exists():
                warn(f"{origin.name}: include {rel!r} resolves only relative to the file, not the root")
                target = alt
            else:
                err(f"{origin.relative_to(root)}: !include target missing: {rel}")
                return None
        if target in seen or depth >= 10:
            err(f"include cycle/depth at {rel}")
            return None
        if target.suffix in (".md", ".txt"):
            return target.read_text(encoding="utf-8")
        if target.suffix in (".yaml", ".yml"):
            return yaml.load(target.read_text(encoding="utf-8"),
                             Loader=make_loader(root, target, seen | {target}, depth + 1))
        err(f"include of unsupported type: {rel}")
        return None

    L.add_constructor("!include", include)
    return L


def load_yaml(root: Path, path: Path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=make_loader(root, path, {path}))


def norm_model(m: str) -> str:
    for p in PREFIXES:
        if m.startswith(p):
            return m[len(p):]
    return m


def check_gen(cfg, where):
    if cfg is None:
        return
    if not isinstance(cfg, dict):
        err(f"{where}: generate_content_config must be a mapping")
        return
    for banned in ("tools", "system_instruction", "http_options", "safety_settings", "response_schema"):
        if banned in cfg:
            err(f"{where}: generate_content_config.{banned} is not allowed")
    mot = cfg.get("max_output_tokens")
    if mot is not None and not (1 <= int(mot) <= MAX_TOKENS):
        err(f"{where}: max_output_tokens {mot} outside 1..{MAX_TOKENS}")
    tc = cfg.get("thinking_config") or {}
    tb = tc.get("thinking_budget")
    if tb is not None and not (0 <= int(tb) <= MAX_TOKENS):
        err(f"{where}: thinking_budget {tb} outside 0..{MAX_TOKENS}")
    if "thinking_level" in tc:
        warn(f"{where}: thinking_level can misbehave on vLLM /v1; prefer include_thoughts + thinking_budget")
    if mot and tb and int(mot) + int(tb) > MAX_TOKENS:
        warn(f"{where}: max_output_tokens + thinking_budget exceeds the 32768 context window")


def walk_agent(root: Path, cfg, where, models, visited):
    if not isinstance(cfg, dict):
        err(f"{where}: agent config must be a mapping")
        return
    cls = cfg.get("agent_class", "LlmAgent")
    if cls not in {"LlmAgent", "SequentialAgent", "ParallelAgent", "LoopAgent"}:
        err(f"{where}: unknown agent_class {cls}")
    if not cfg.get("name"):
        err(f"{where}: missing name")
    if cls == "LlmAgent":
        m = cfg.get("model")
        if m:
            models.add(norm_model(str(m)))
        else:
            err(f"{where}: LlmAgent without model")
        instr = cfg.get("instruction")
        if isinstance(instr, str):
            if len(instr) > 1_000_000:
                err(f"{where}: instruction too long")
            if "{" in instr or "}" in instr:
                warn(f"{where}: curly braces in instruction are treated by ADK as state variables "
                     f"and can raise KeyError; remove them unless they are {{problem_description}} / {{hints}}")
        check_gen(cfg.get("generate_content_config"), where)
    for t in cfg.get("tools", []) or []:
        if isinstance(t, str):
            if t not in KNOWN_TOOLS:
                err(f"{where}: unknown tool {t!r}")
        elif isinstance(t, dict) and "agent_tool" in t:
            follow(root, t["agent_tool"].get("config_path"), where, models, visited)
        elif isinstance(t, dict):
            walk_agent(root, t, f"{where}.inline", models, visited)
        else:
            err(f"{where}: bad tools entry {t!r}")
    for s in cfg.get("sub_agents", []) or []:
        if isinstance(s, dict) and "config_path" in s:
            follow(root, s["config_path"], where, models, visited)
        elif isinstance(s, dict):
            walk_agent(root, s, f"{where}.sub", models, visited)
    for sk in cfg.get("skills", []) or []:
        d = _safe_rel(root, str(sk), where)
        if d is not None and not (d / "SKILL.md").exists():
            err(f"{where}: skill {sk} has no SKILL.md")


def follow(root: Path, rel, where, models, visited):
    if not rel:
        err(f"{where}: missing config_path")
        return
    p = _safe_rel(root, rel, where)
    if p is None:
        return
    if not p.exists():
        err(f"{where}: config_path not found: {rel}")
        return
    if p in visited:
        return
    visited.add(p)
    walk_agent(root, load_yaml(root, p), str(p.relative_to(root)), models, visited)


def validate(root: Path):
    roots = [n for n in ROOT_NAMES if (root / n).is_file()]
    if len(roots) != 1:
        err(f"need exactly one root config, found {roots or 'none'}")
        return
    total, count = 0, 0
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames + dirnames:
            fp = Path(dirpath) / name
            if fp.is_symlink():
                err(f"symlink not allowed: {fp.relative_to(root)}")
        for name in filenames:
            fp = Path(dirpath) / name
            count += 1
            total += fp.stat().st_size
            if fp.suffix.lower() not in ALLOWED_EXT:
                err(f"disallowed file type: {fp.relative_to(root)}")
    if total >= MAX_BYTES:
        err(f"total size {total} >= 3 GiB")
    if count > MAX_FILES:
        err(f"{count} files exceeds {MAX_FILES}")
    ev = root / "eval_config.yaml"
    if ev.exists():
        data = yaml.safe_load(ev.read_text()) or {}
        keys = set((data.get("evaluation") or {}).keys())
        extra = keys - {"timeout_seconds", "max_tool_calls", "max_time_minutes", "max_turns"}
        if extra:
            warn(f"eval_config.yaml: unknown keys {sorted(extra)}")
    models, visited = set(), {root / roots[0]}
    walk_agent(root, load_yaml(root, root / roots[0]), roots[0], models, visited)
    if len(models) != 1:
        err(f"exactly one base model required, found {sorted(models)}")
    elif next(iter(models)) not in ALLOWED_MODELS:
        err(f"model {next(iter(models))} not allowed in Kaggle scoring")
    return sorted(models), count, total


def package(root: Path, out: Path):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for fp in sorted(root.rglob("*")):
            if fp.is_file():
                z.write(fp, fp.relative_to(root).as_posix())  # root of zip == submission root


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("submission_dir")
    ap.add_argument("--out", default="submission.zip")
    ap.add_argument("--no-zip", action="store_true")
    a = ap.parse_args()
    root = Path(a.submission_dir).resolve()
    res = validate(root)
    for w in warnings:
        print("WARN :", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        print(f"\nFAILED with {len(errors)} error(s).")
        sys.exit(1)
    models, count, total = res
    print(f"OK: model={models[0]} files={count} size={total/1024:.1f} KiB")
    if not a.no_zip:
        out = Path(a.out).resolve()
        package(root, out)
        print(f"Wrote {out}")


if __name__ == "__main__":
    main()
