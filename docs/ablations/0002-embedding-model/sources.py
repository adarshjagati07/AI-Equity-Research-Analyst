"""Pinned models and datasets, so a re-run uses exactly the same files."""

from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

CACHE = Path(__file__).parents[3] / "evals" / "cache" / "embedding-model"  # gitignored

# fastembed model name -> (Hugging Face repo holding the ONNX file, revision)
MODELS = {
    "BAAI/bge-small-en-v1.5": (
        "Qdrant/bge-small-en-v1.5-onnx-Q",
        "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    ),
    "BAAI/bge-base-en-v1.5": (
        "Qdrant/bge-base-en-v1.5-onnx-Q",
        "199291fdd1aa89faf9c20b722dc72ad5e17aa0d0",
    ),
    "ibm-granite/granite-embedding-small-english-r2": (
        "onnx-community/granite-embedding-small-english-r2-ONNX",
        "1dc7835ba0cb9c76a3618d0bf0c427c97671b3c8",
    ),
    "google/embeddinggemma-300m": (
        "onnx-community/embeddinggemma-300m-ONNX",
        "5090578d9565bb06545b4552f76e6bc2c93e4a66",
    ),
    "Xenova/ms-marco-MiniLM-L-6-v2": (
        "Xenova/ms-marco-MiniLM-L-6-v2",
        "a09144355adeed5f58c8ed011d209bf8ee5a1fec",
    ),
}

RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"

DATASETS = {
    "FinanceBench": "4738010357e3dda4b337abbde86d5b36c3118c8f",
    "TATQA": "11b15221dd850044dc2261ce633e692851c8b7e2",
    "FinQA": "1d4500eefb223c2977187649928561e14108042a",
}


def model_dir(name: str) -> str:
    repo, revision = MODELS[name]
    return snapshot_download(
        repo,
        revision=revision,
        cache_dir=CACHE,
        # Only the full-precision export; some repos also hold several quantised copies.
        allow_patterns=[
            "*.json",
            "*.txt",
            "model*.onnx",
            "onnx/model.onnx",
            "onnx/model.onnx_data",
        ],
    )


def dataset_file(name: str, part: str) -> str:
    return hf_hub_download(
        f"FinanceMTEB/{name}",
        f"{part}/train-00000-of-00001.parquet",
        repo_type="dataset",
        revision=DATASETS[name],
        cache_dir=CACHE,
    )
