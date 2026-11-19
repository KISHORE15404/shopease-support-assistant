"""Persistent, explicitly embedded knowledge retrieval."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from filelock import FileLock
from pydantic import BaseModel, Field

from app.config import Settings, get_settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

INDEX_SCHEMA = 1


class IndexNotReadyError(RuntimeError):
    """No compatible completed index is available."""


class Chunk(BaseModel):
    doc: str
    chunk_id: str
    text: str
    section: str


class SearchResult(BaseModel):
    doc: str
    chunk_id: str
    score: float = Field(ge=-1.0, le=1.0)
    text: str


@lru_cache(maxsize=1)
def load_encoder(model_name: str, cache_dir: str) -> SentenceTransformer:
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, cache_folder=cache_dir, device="cpu")


def embedding_signature(settings: Settings) -> dict[str, object]:
    return {
        "schema": INDEX_SCHEMA,
        "model": settings.embedding_model,
        "chunk_tokens": settings.chunk_tokens,
        "overlap_tokens": settings.chunk_overlap_tokens,
    }


def read_documents(directory: Path) -> list[tuple[str, str]]:
    if not directory.is_dir():
        raise ValueError("KB directory does not exist.")
    root = directory.resolve()
    documents: list[tuple[str, str]] = []
    for path in sorted(directory.rglob("*.md")):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        text = path.read_text(encoding="utf-8").strip()
        if text:
            documents.append((path.relative_to(directory).as_posix(), text))
    if not documents:
        raise ValueError("KB contains no nonempty Markdown documents; index was not changed.")
    return documents


def chunk_document(
    doc: str, text: str, encoder: SentenceTransformer, settings: Settings
) -> list[Chunk]:
    title_match = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    title = title_match.group(1) if title_match else Path(doc).stem
    parts = re.split(r"^##\s+(.+)$", text, flags=re.MULTILINE)
    sections: list[tuple[str, str]] = [("Overview", re.sub(r"^#\s+.+$", "", parts[0], flags=re.MULTILINE))]
    sections.extend((parts[i], parts[i + 1]) for i in range(1, len(parts), 2))
    tokenizer = encoder.tokenizer
    chunks: list[Chunk] = []
    for section_number, (heading, body) in enumerate(sections):
        body = " ".join(body.split())
        if not body:
            continue
        prefix = f"{title}\n{heading}\n"
        prefix_tokens = len(tokenizer.encode(prefix, add_special_tokens=False))
        token_limit = min(settings.chunk_tokens, encoder.max_seq_length)
        budget = token_limit - prefix_tokens - tokenizer.num_special_tokens_to_add(pair=False)
        if budget <= settings.chunk_overlap_tokens:
            raise ValueError("Document heading leaves insufficient room for chunk content.")
        offsets = tokenizer(
            body, add_special_tokens=False, return_offsets_mapping=True,
            truncation=False, verbose=False,
        )["offset_mapping"]
        start = 0
        while start < len(offsets):
            end = min(start + budget, len(offsets))
            content = prefix + body[offsets[start][0]:offsets[end - 1][1]]
            while len(tokenizer.encode(content)) > token_limit and end > start + 1:
                end -= 1
                content = prefix + body[offsets[start][0]:offsets[end - 1][1]]
            if len(tokenizer.encode(content)) > token_limit:
                raise ValueError("Document content cannot fit the configured token budget.")
            identity = f"{doc}\0{section_number}\0{start}\0{content}"
            chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
            chunks.append(Chunk(doc=doc, chunk_id=chunk_id, text=content, section=heading))
            if end == len(offsets):
                break
            start = max(start + 1, end - settings.chunk_overlap_tokens)
    return chunks


class RetrievalService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.directory = self.settings.resolved_chroma_dir
        self.manifest_path = self.directory / "active_index.json"

    def _encoder(self) -> SentenceTransformer:
        return load_encoder(
            self.settings.embedding_model,
            str(self.settings.resolved_embedding_cache_dir),
        )

    def _client(self) -> Any:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        return chromadb.PersistentClient(
            path=str(self.directory),
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    def _manifest(self) -> dict[str, Any]:
        try:
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if manifest["embedding"] != embedding_signature(self.settings):
                raise IndexNotReadyError("Index settings changed; run ingestion again.")
            if not isinstance(manifest["collection"], str) or manifest["chunks"] < 1:
                raise ValueError("Invalid index metadata")
            return manifest
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise IndexNotReadyError("No valid index is available; run ingestion first.") from exc

    def _activate(self, manifest: dict[str, Any]) -> None:
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.directory, suffix=".tmp", delete=False
            ) as stream:
                temporary = stream.name
                json.dump(manifest, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.manifest_path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)

    def ingest(self) -> dict[str, Any]:
        documents = read_documents(self.settings.resolved_kb_dir)
        encoder = self._encoder()
        chunks = [
            chunk
            for doc, text in documents
            for chunk in chunk_document(doc, text, encoder, self.settings)
        ]
        if not chunks:
            raise ValueError("KB produced no chunks; index was not changed.")
        signature = embedding_signature(self.settings)
        fingerprint = hashlib.sha256(
            json.dumps({"embedding": signature, "documents": documents}, sort_keys=True).encode("utf-8")
        ).hexdigest()
        collection_name = f"kb-{fingerprint[:32]}"
        self.directory.mkdir(parents=True, exist_ok=True)
        with FileLock(str(self.directory / "ingest.lock"), timeout=300):
            collection = self._client().get_or_create_collection(
                name=collection_name,
                embedding_function=None,
                metadata={"hnsw:space": "cosine", "embedding_model": self.settings.embedding_model},
            )
            if collection.count() != len(chunks):
                for offset in range(0, len(chunks), 64):
                    batch = chunks[offset:offset + 64]
                    vectors = encoder.encode(
                        [chunk.text for chunk in batch],
                        normalize_embeddings=True,
                        show_progress_bar=False,
                    ).tolist()
                    collection.upsert(
                        ids=[chunk.chunk_id for chunk in batch],
                        documents=[chunk.text for chunk in batch],
                        metadatas=[{"doc": chunk.doc, "section": chunk.section} for chunk in batch],
                        embeddings=vectors,
                    )
            if collection.count() != len(chunks):
                raise RuntimeError("Index build incomplete; previous active index preserved.")
            manifest = {
                "collection": collection_name,
                "fingerprint": fingerprint,
                "embedding": signature,
                "documents": len(documents),
                "chunks": len(chunks),
            }
            self._activate(manifest)
        return manifest

    def status(self) -> dict[str, Any]:
        manifest = self._manifest()
        collection = self._client().get_collection(manifest["collection"], embedding_function=None)
        return {**manifest, "stored_chunks": collection.count()}

    def search(self, question: str, top_k: int | None = None) -> list[SearchResult]:
        from app.services.qa_scenarios import input_limit

        query = " ".join(question.casefold().split())
        limit_chars = input_limit()
        if not query or (limit_chars is not None and len(query) > limit_chars):
            raise ValueError("Search question must contain 1-1000 non-whitespace characters.")
        limit = self.settings.retrieval_top_k if top_k is None else top_k
        if not 1 <= limit <= 20:
            raise ValueError("top_k must be between 1 and 20.")
        manifest = self._manifest()
        collection = self._client().get_collection(manifest["collection"], embedding_function=None)
        vector = self._encoder().encode(
            [query], normalize_embeddings=True, show_progress_bar=False
        ).tolist()
        result = collection.query(
            query_embeddings=vector,
            n_results=min(limit, collection.count()),
            include=["documents", "metadatas", "distances"],
        )
        hits = [
            SearchResult(
                doc=metadata["doc"],
                chunk_id=chunk_id,
                score=round(max(-1.0, min(1.0, 1.0 - distance)), 6),
                text=text,
            )
            for chunk_id, text, metadata, distance in zip(
                result["ids"][0], result["documents"][0],
                result["metadatas"][0], result["distances"][0],
                strict=True,
            )
        ]
        return sorted(hits, key=lambda hit: (-hit.score, hit.chunk_id))
