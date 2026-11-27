#!/usr/bin/env bash
# Usage: run_local_eval.sh <tasks.jsonl> <snapshots_dir> [num_tasks] [submission_dir]
# Runs the first N tasks through `swegemma eval` with the Docker sandbox.
# Requires: swegemma CLI, Docker with swebench-sandbox:latest, and a served Gemma 4 model.
set -euo pipefail

TASKS="${1:?tasks.jsonl path}"
SNAPS="${2:?snapshots dir}"
N="${3:-3}"
SUB="${4:-$(dirname "$0")/../submission}"

command -v swegemma >/dev/null || { echo "swegemma CLI not found; install the harness first."; exit 2; }

IDS=$(python3 - "$TASKS" "$N" <<'PY'
import json, sys
n = int(sys.argv[2])
ids = [json.loads(l)["instance_id"] for l in open(sys.argv[1])][:n]
print(" ".join(ids))
PY
)

RUN="results/run_$(date +%Y%m%d_%H%M%S)"
echo "Running: $IDS -> $RUN"
swegemma eval \
  --tasks "$TASKS" \
  --snapshots-dir "$SNAPS" \
  --submission-dir "$SUB" \
  --results-dir "$RUN" \
  --sandbox docker \
  --task-ids $IDS \
  --concurrency 1 \
  --display auto

echo; echo "Summary:"; cat "$RUN/summary.json"
