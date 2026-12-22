"""Text to vectors with bge-small (ADR 0002). Ingestion and the API must share this code."""

from functools import cached_property
from pathlib import Path

from fastembed import TextEmbedding
from huggingface_hub import snapshot_download
from tokenizers import Tokenizer

MODEL = "BAAI/bge-small-en-v1.5"
REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"  # a name alone can point to new weights
EMBEDDING_MODEL = f"{MODEL}@{REVISION[:12]}"
MAX_TOKENS = 512  # including the two special tokens; the model silently ignores the rest


class Embedder:
    """Downloads the model on first use, about 70 MB."""

    @cached_property
    def _folder(self) -> Path:
        return Path(
            snapshot_download(REPO, revision=REVISION, allow_patterns=["*.json", "*.txt", "*.onnx"])
        )

    @cached_property
    def _tokenizer(self) -> Tokenizer:
        tokenizer = Tokenizer.from_file(str(self._folder / "tokenizer.json"))
        tokenizer.no_truncation()  # the file sets a limit, which would hide text that is too long
        tokenizer.no_padding()
        return tokenizer

    @cached_property
    def _model(self) -> TextEmbedding:
        return TextEmbedding(MODEL, specific_model_path=str(self._folder), threads=4)

    def token_starts(self, text: str) -> list[int]:
        return [
            start for start, _ in self._tokenizer.encode(text, add_special_tokens=False).offsets
        ]

    def embed(self, texts: list[str]) -> list[list[float]]:
        for text in texts:
            if (tokens := len(self.token_starts(text)) + 2) > MAX_TOKENS:
                raise ValueError(f"text has {tokens} tokens, the model reads only {MAX_TOKENS}")
        return [vector.tolist() for vector in self._model.embed(texts, batch_size=32)]
