"""Measure RAM and query time of one model. Runs inside the container started by host_fit.sh."""

import statistics
import sys
import time
from pathlib import Path

start = time.perf_counter()

# Loaded only so the RAM figure includes what the real API will also hold.
import fastapi  # noqa: E402, F401
import psycopg  # noqa: E402, F401
import sqlalchemy  # noqa: E402, F401
from fastembed import TextEmbedding  # noqa: E402
from fastembed.rerank.cross_encoder import TextCrossEncoder  # noqa: E402
from sources import RERANKER, model_dir  # noqa: E402

QUERIES = [
    "What was the company's consolidated revenue from operations in FY25?",
    "How did management explain the fall in operating margin?",
    "contingent liabilities and pending tax disputes",
    "What guidance was given on capital expenditure for next year?",
    "segment results for retail and digital services",
]
PASSAGE = (
    "Revenue from operations for the year stood at Rs 1,23,456 crore, an increase of 8% "
    "over the previous year, led by the retail segment. "
) * 6


def ram_mb(field: str) -> int:
    status = Path("/proc/self/status").read_text().splitlines()
    return int(next(line for line in status if line.startswith(field)).split()[1]) // 1024


def timed(action) -> float:
    began = time.perf_counter()
    action()
    return time.perf_counter() - began


name = sys.argv[1]
imports = time.perf_counter() - start
began = time.perf_counter()
model = TextEmbedding(name, specific_model_path=model_dir(name), threads=1)
load = time.perf_counter() - began
first, *rest = [timed(lambda q=q: list(model.embed([q]))) * 1000 for q in QUERIES + QUERIES[:2]]
print(
    f"{name}: imports {imports:.1f}s, load {load:.1f}s, first query {first:.0f}ms, "
    f"median {statistics.median(rest):.0f}ms, RAM {ram_mb('VmRSS')}MB",
    flush=True,
)

if "--rerank" in sys.argv:
    reranker = TextCrossEncoder(RERANKER, specific_model_path=model_dir(RERANKER), threads=1)
    seconds = timed(lambda: list(reranker.rerank(QUERIES[0], [PASSAGE] * 20)))
    print(f"  + rerank 20 passages: {seconds:.1f}s, peak RAM {ram_mb('VmHWM')}MB", flush=True)
