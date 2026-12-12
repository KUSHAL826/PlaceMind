"""LangChain text chunking utilities for resumes and job descriptions."""

from __future__ import annotations

import hashlib
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


class DocumentChunker:
    """Splits resumes and JDs into overlapping LangChain Documents with metadata."""

    def __init__(self, *, chunk_size: int = 600, chunk_overlap: int = 100) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ". ", "; ", " ", ""],
            length_function=len,
        )

    def chunk_text(
        self,
        *,
        college_id: str,
        entity_type: str,
        entity_id: str,
        text: str,
        extra_metadata: dict[str, Any] | None = None,
    ) -> list[Document]:
        """Split raw document text into LangChain Documents carrying tenant & entity metadata."""
        cleaned = (text or "").strip()
        if not cleaned:
            return []

        content_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        raw_chunks = self._splitter.split_text(cleaned)
        total = len(raw_chunks)
        docs: list[Document] = []
        base_meta = dict(extra_metadata or {})
        for idx, chunk in enumerate(raw_chunks):
            meta = {
                **base_meta,
                "college_id": college_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "content_hash": content_hash,
                "chunk_index": idx,
                "total_chunks": total,
            }
            docs.append(Document(page_content=chunk, metadata=meta))
        return docs
