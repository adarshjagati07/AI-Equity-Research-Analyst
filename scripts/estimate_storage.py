# /// script
# requires-python = "==3.12.*"
# dependencies = ["psycopg[binary]", "pymupdf"]
# ///
"""Measure Postgres storage per page for one filing, in the layouts compared in ADR 0003.

Usage: uv run scripts/estimate_storage.py report.pdf postgresql://user:password@host/scratch_db
It creates and drops its own tables, prefixed "estimate_".
"""

import random
import re
import sys

import psycopg
import pymupdf

# Same chunk size as the benchmark in ADR 0002; the real size is an open decision (M3).
CHUNK_WORDS, OVERLAP_WORDS = 200, 30
KEYS = "document_id int, page_number int, chunk_index int"
LAYOUTS = {
    "text + vector": ("chunk text, embedding vector(384)", True, "vector"),
    "text + halfvec": ("chunk text, embedding halfvec(384)", True, "halfvec"),
    "offsets + vector": ("s int, e int, embedding vector(384)", False, "vector"),
    "offsets + halfvec": ("s int, e int, embedding halfvec(384)", False, "halfvec"),
}


def size(connection: psycopg.Connection, table: str) -> int:
    """Table, its indexes and out-of-line (TOAST) data."""
    return connection.execute("SELECT pg_total_relation_size(%s)", [table]).fetchone()[0]


def main(pdf: str, url: str) -> None:
    # Postgres text cannot hold NUL characters, which some PDFs contain.
    pages = [page.get_text().replace("\0", "") for page in pymupdf.open(pdf)]
    chunks = []
    for number, page in enumerate(pages, 1):
        words = list(re.finditer(r"\S+", page))
        starts = range(0, max(1, len(words) - OVERLAP_WORDS), CHUNK_WORDS - OVERLAP_WORDS)
        for index, first in enumerate(starts):
            if words:
                last = words[min(first + CHUNK_WORDS, len(words)) - 1]
                chunks.append((number, index, words[first].start(), last.end()))
    n_words = sum(len(page.split()) for page in pages)
    print(f"{len(pages)} pages, {n_words / len(pages):.0f} words/page, {len(chunks)} chunks")

    # Random vectors: real ones do not compress either, and only the size matters here.
    rng = random.Random(7)  # noqa: S311
    with psycopg.connect(url) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute(
            "CREATE TEMP TABLE estimate_pages "
            "(document_id int, page_number int, text text, PRIMARY KEY (document_id, page_number))"
        )
        cursor = connection.cursor()
        cursor.executemany(
            "INSERT INTO estimate_pages VALUES (1, %s, %s)", list(enumerate(pages, 1))
        )
        page_bytes = size(connection, "estimate_pages") / len(pages)
        print(f"pages: {page_bytes / 1024:.1f} KB per page")

        for name, (columns, with_text, kind) in LAYOUTS.items():
            connection.execute(
                f"CREATE TEMP TABLE estimate_chunks (id bigserial PRIMARY KEY, {KEYS}, {columns}, "
                "embedding_model text, UNIQUE (document_id, page_number, chunk_index))"
            )
            rows = []
            for number, index, start, end in chunks:
                body = [pages[number - 1][start:end]] if with_text else [start, end]
                vector = "[" + ",".join(f"{rng.gauss(0, 0.05):.6f}" for _ in range(384)) + "]"
                rows.append((1, number, index, *body, vector, "BAAI/bge-small-en-v1.5"))
            marks = ", ".join(["%s"] * (len(rows[0]) - 2))
            cursor.executemany(
                f"INSERT INTO estimate_chunks VALUES (DEFAULT, {marks}, %s::{kind}, %s)",  # noqa: S608
                rows,
            )
            chunk_bytes = size(connection, "estimate_chunks") / len(chunks)
            per_page = page_bytes + chunk_bytes * len(chunks) / len(pages)
            print(f"{name}: {chunk_bytes / 1024:.2f} KB per chunk, {per_page / 1024:.1f} KB/page")
            connection.execute("DROP TABLE estimate_chunks")


if __name__ == "__main__":
    main(*sys.argv[1:])
