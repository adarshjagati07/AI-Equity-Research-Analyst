# /// script
# requires-python = "==3.12.*"
# dependencies = ["fastembed==0.10.0", "numpy", "pyarrow"]
# ///
"""Rank the pages of company filings for 950 questions with one embedding model.

Usage: uv run quality.py BAAI/bge-small-en-v1.5
Writes ranks/<model>-<plain|prefix>.json; compare.py turns those into metrics.
"""

import json
import random
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from fastembed import TextEmbedding
from sources import dataset_file, model_dir

SEED = 7
THREADS = 3
# dataset -> (unique pages to sample, questions to sample); None keeps every page
SAMPLE = {"FinanceBench": (None, 150), "TATQA": (None, 400), "FinQA": (400, 400)}
CHUNK_WORDS, OVERLAP_WORDS = 200, 30
BGE_PREFIX = "Represent this sentence for searching relevant passages: "


def load() -> tuple[dict[str, int], list[tuple[str, str, set[int]]]]:
    """Return {page text: page number} and [(dataset, question, correct page numbers)]."""
    rng = random.Random(SEED)  # noqa: S311 - reproducible sampling, not security
    pages: dict[str, int] = {}
    questions = []
    for name, (n_pages, n_questions) in SAMPLE.items():
        corpus, queries, links = (
            pq.read_table(dataset_file(name, part)).to_pylist()
            for part in ("corpus", "queries", "data")
        )
        text = {row["_id"]: row["text"] for row in corpus}
        question = {row["_id"]: row["text"] for row in queries}
        # The corpora repeat a page once per question, so identical pages are merged.
        unique = sorted(set(text.values()))
        kept = set(rng.sample(unique, n_pages) if n_pages else unique)
        for page in sorted(kept):
            pages.setdefault(page, len(pages))
        gold: dict[int, set[int]] = {}
        for link in links:
            page = text[link["corpus-id"]]
            if page in kept:
                gold.setdefault(link["query-id"], set()).add(pages[page])
        ids = sorted(gold)
        for i in rng.sample(ids, min(n_questions, len(ids))):
            questions.append((name, question[i], gold[i]))
    return pages, questions


def unit_vectors(vectors) -> np.ndarray:
    matrix = np.array(list(vectors))
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def main(model_name: str) -> None:
    pages, questions = load()
    chunks, owner = [], []
    for page, number in pages.items():
        words = page.split()
        step = CHUNK_WORDS - OVERLAP_WORDS
        for start in range(0, max(1, len(words) - OVERLAP_WORDS), step):
            chunks.append(" ".join(words[start : start + CHUNK_WORDS]))
            owner.append(number)
    print(f"{len(pages)} pages, {len(chunks)} chunks, {len(questions)} questions", flush=True)

    model = TextEmbedding(model_name, specific_model_path=model_dir(model_name), threads=THREADS)
    order = np.argsort([len(chunk) for chunk in chunks])  # similar lengths together: less padding
    chunk_vectors = np.zeros((len(chunks), model.embedding_size))
    chunk_vectors[order] = unit_vectors(model.embed([chunks[i] for i in order], batch_size=16))

    owner = np.array(owner)
    for label, prefix in {"plain": "", "prefix": BGE_PREFIX}.items():
        if prefix and "bge" not in model_name:
            continue
        scores = unit_vectors(model.embed([prefix + q for _, q, _ in questions])) @ chunk_vectors.T
        # A page scores as well as its best chunk.
        page_scores = np.stack([scores[:, owner == p].max(1) for p in range(len(pages))], axis=1)
        ranks = [
            [name, min(int((row > row[page]).sum()) for page in gold) + 1]
            for row, (name, _, gold) in zip(page_scores, questions, strict=True)
        ]
        out = Path(__file__).parent / "ranks" / f"{model_name.split('/')[1]}-{label}.json"
        out.write_text(json.dumps(ranks) + "\n")
        print("wrote", out.name, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
