# /// script
# requires-python = "==3.12.*"
# dependencies = ["numpy"]
# ///
"""Print the quality tables from ranks/. Takes a second; needs no model or dataset."""

import json
from pathlib import Path

import numpy as np

METRICS = {
    "recall@5": lambda r: (r <= 5) * 1.0,
    "recall@20": lambda r: (r <= 20) * 1.0,
    "mrr@10": lambda r: np.where(r <= 10, 1 / r, 0),
}
PAIRS = [
    ("granite-embedding-small-english-r2-plain", "bge-small-en-v1.5-prefix"),
    ("bge-base-en-v1.5-prefix", "bge-small-en-v1.5-prefix"),
]

rows = {
    path.stem: json.loads(path.read_text())
    for path in sorted((Path(__file__).parent / "ranks").glob("*.json"))
}
ranks = {run: np.array([rank for _, rank in row]) for run, row in rows.items()}

for run, row in rows.items():
    names = np.array([name for name, _ in row])
    for subset in ("FinanceBench", "TATQA", "FinQA", "all"):
        r = ranks[run] if subset == "all" else ranks[run][names == subset]
        scores = "  ".join(f"{m}={f(r).mean():.3f}" for m, f in METRICS.items())
        print(f"{run:42} {subset:12} n={len(r):3}  {scores}")

print("\nDifference with 95% bootstrap interval (same questions, resampled 4,000 times)")
rng = np.random.default_rng(0)
for left, right in PAIRS:
    for metric, f in METRICS.items():
        diff = f(ranks[left]) - f(ranks[right])
        means = diff[rng.integers(0, len(diff), (4000, len(diff)))].mean(1)
        low, high = np.quantile(means, [0.025, 0.975])
        print(f"{left} - {right}  {metric:9} {diff.mean():+.3f} [{low:+.3f}, {high:+.3f}]")
