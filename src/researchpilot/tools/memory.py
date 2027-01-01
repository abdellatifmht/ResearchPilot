"""Local ChromaDB storage. Only the question is embedded, the report stays intact."""

import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from researchpilot.tools.citations import is_source_url, normalize_url

COLLECTION = "researchpilot_minilm_v1"
MIN_SIMILARITY = 0.72
MAX_REPORTS = 3
MAX_SOURCES = 3


def _directory() -> Path:
    path = os.getenv("RESEARCHPILOT_MEMORY_DIR", "").strip()
    return Path(path or ".researchpilot/chroma").expanduser().resolve()


@contextmanager
def _collection():
    # Keep native dependencies lazy for runs with memory disabled.
    if sys.platform == "win32" and (Path(sys.prefix) / "msvcp140.dll").is_file():
        # uv installs the runtime DLLs in the virtual environment root.
        with os.add_dll_directory(sys.prefix):
            import msvc_runtime  # noqa: F401

    import chromadb
    from chromadb.api.client import Client
    from chromadb.config import Settings

    client = chromadb.PersistentClient(
        path=str(_directory()), settings=Settings(anonymized_telemetry=False)
    )
    # PersistentClient returns Client, whose context manager releases SQLite locks.
    if not isinstance(client, Client):
        raise TypeError("Expected a persistent Chroma client.")
    with client:
        yield client.get_or_create_collection(
            COLLECTION,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
        )


@lru_cache(maxsize=1)
def _embedding(question: str) -> list[float]:
    """Reuse the same question vector for lookup and storage in one worker."""
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    return DefaultEmbeddingFunction()([question])[0].tolist()


def _key(question: str) -> str:
    return " ".join(question.casefold().split())


def store_report(
    question: str, language: str, report: str, sources: list[dict[str, str]]
) -> None:
    """Replace an earlier answer to the same normalized question and language."""
    key = _key(question)
    identifier = sha256(json.dumps([language, key]).encode()).hexdigest()
    with _collection() as collection:
        collection.upsert(
            ids=[identifier],
            embeddings=[_embedding(key)],
            documents=[report],
            metadatas=[
                {
                    "question": question,
                    "language": language,
                    "saved_at": datetime.now(UTC).isoformat(),
                    "sources": json.dumps(sources, ensure_ascii=False),
                }
            ],
        )


def search_reports(question: str, language: str | None = None) -> list[dict[str, Any]]:
    """Find up to three related reports, filtering distant vectors."""
    if not _directory().exists() or not question.strip():
        return []
    with _collection() as collection:
        count = collection.count()
        if not count:
            return []
        results = collection.query(
            query_embeddings=[_embedding(_key(question))],
            n_results=min(count, MAX_REPORTS),
            where={"language": language} if language else None,
            include=["documents", "metadatas", "distances"],
        )
    matches = []
    for metadata, report, distance in zip(
        (results["metadatas"] or [[]])[0],
        (results["documents"] or [[]])[0],
        (results["distances"] or [[]])[0],
        strict=True,
    ):
        if 1 - distance >= MIN_SIMILARITY:
            if not isinstance(metadata["sources"], str):
                continue
            matches.append(
                {
                    "question": metadata["question"],
                    "language": metadata["language"],
                    "saved_at": metadata["saved_at"],
                    "sources": json.loads(metadata["sources"]),
                    "report": report,
                    "similarity": min(1.0, 1 - distance),
                }
            )
    return matches


def merge_sources(
    fresh: list[dict[str, Any]], remembered: list[dict[str, str]], *, limit: int = 20
) -> tuple[list[dict[str, Any]], int]:
    """Reserve up to three initial page slots for distinct prior URLs."""
    fresh = fresh[:limit]
    seen = {normalize_url(entry["url"]) for entry in fresh}
    extra = []
    for source in remembered:
        if not isinstance(source, dict):
            continue
        url, title = source.get("url"), source.get("title")
        if not isinstance(url, str) or not isinstance(title, str):
            continue
        if not is_source_url(url):
            continue
        key = normalize_url(url)
        if key in seen:
            continue
        seen.add(key)
        extra.append({"url": url, "title": title})
        if len(extra) == MAX_SOURCES:
            break
    return fresh[: limit - len(extra)] + extra, len(extra)
