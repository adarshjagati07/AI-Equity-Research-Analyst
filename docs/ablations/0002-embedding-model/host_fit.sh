#!/bin/sh
# Run host_fit.py under a free cloud host's limits.
# Usage: ./host_fit.sh <cpus> <model> [--rerank]     e.g. ./host_fit.sh 0.1 BAAI/bge-small-en-v1.5
set -eu
cd "$(dirname "$0")"
root=$(cd ../../.. && pwd)
cpus=$1
shift

# Download outside the limited container, so only loading and running are measured.
uv run --no-project --with huggingface_hub python -c \
    "import sys; from sources import model_dir, RERANKER; [model_dir(m) for m in (sys.argv[1], RERANKER)]" "$1"

docker build -q -t embedding-host-fit - >/dev/null <<'DOCKERFILE'
FROM python:3.12-slim
RUN pip install -q --no-cache-dir fastembed==0.10.0 fastapi sqlalchemy "psycopg[binary]"
DOCKERFILE

# Only these two folders are mounted, never the repo root, which holds .env.
# Exit code 137 means the model did not fit in 512 MB.
docker run --rm --network none --memory 512m --memory-swap 512m --cpus "$cpus" \
    -e HF_HUB_OFFLINE=1 -e HF_HUB_DISABLE_PROGRESS_BARS=1 \
    -v "$root/evals/cache:/repo/evals/cache:ro" \
    -v "$PWD:/repo/docs/ablations/0002-embedding-model:ro" \
    -w /repo/docs/ablations/0002-embedding-model \
    embedding-host-fit python host_fit.py "$@"
