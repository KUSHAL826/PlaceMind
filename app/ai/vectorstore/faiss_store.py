"""Tenant-isolated FAISS vector store manager for semantic search over chunked documents."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

from app.ai.chunking import DocumentChunker
from app.ai.embeddings.gemini_embeddings import GatewayLangChainEmbeddings
from app.ai.llm.gemini_client import LLMGateway


class FAISSVectorStoreManager:
    """Manages per-tenant, per-entity-type persistent FAISS indexes with chunk-level semantic search."""

    def __init__(
        self,
        *,
        index_dir: str,
        gateway: LLMGateway,
        chunk_size: int = 600,
        chunk_overlap: int = 100,
    ) -> None:
        self.root_dir = Path(index_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.embeddings = GatewayLangChainEmbeddings(gateway)
        self.chunker = DocumentChunker(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap
        )
        self._lock = threading.RLock()
        self._stores: dict[tuple[str, str], FAISS] = {}

    def _index_path(self, college_id: str, entity_type: str) -> Path:
        safe_cid = "".join(c for c in college_id if c.isalnum() or c in "-_")
        safe_type = "".join(c for c in entity_type if c.isalnum() or c in "-_")
        return self.root_dir / f"{safe_cid}_{safe_type}"

    def _manifest_path(self, college_id: str, entity_type: str) -> Path:
        return self._index_path(college_id, entity_type) / "manifest.json"

    def _load_manifest(self, college_id: str, entity_type: str) -> dict[str, Any]:
        mp = self._manifest_path(college_id, entity_type)
        if mp.exists():
            try:
                return json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_manifest(
        self, college_id: str, entity_type: str, manifest: dict[str, Any]
    ) -> None:
        idx_dir = self._index_path(college_id, entity_type)
        idx_dir.mkdir(parents=True, exist_ok=True)
        self._manifest_path(college_id, entity_type).write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )

    def _get_store(self, college_id: str, entity_type: str) -> Any | None:
        key = (college_id, entity_type)
        if key in self._stores:
            return self._stores[key]
        idx_dir = self._index_path(college_id, entity_type)
        if (idx_dir / "index.faiss").exists():
            from langchain_community.vectorstores import FAISS

            store = FAISS.load_local(
                str(idx_dir),
                self.embeddings,
                allow_dangerous_deserialization=True,
            )
            self._stores[key] = store
            return store
        return None

    def _persist_store(
        self, college_id: str, entity_type: str, store: Any
    ) -> None:
        idx_dir = self._index_path(college_id, entity_type)
        idx_dir.mkdir(parents=True, exist_ok=True)
        store.save_local(str(idx_dir))
        self._stores[(college_id, entity_type)] = store

    def index_document(
        self,
        *,
        college_id: str,
        entity_type: str,
        entity_id: str,
        text: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Chunk, embed, and upsert a document into the tenant's FAISS index."""
        cleaned = (text or "").strip()
        if not cleaned:
            return {"indexed": False, "reason": "empty_text", "chunks": 0}

        content_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        with self._lock:
            manifest = self._load_manifest(college_id, entity_type)
            prev = manifest.get(entity_id)
            if prev and prev.get("content_hash") == content_hash:
                return {
                    "indexed": False,
                    "reason": "unchanged_cached",
                    "chunks": prev.get("chunks", 0),
                    "content_hash": content_hash,
                }

            docs: list[Document] = self.chunker.chunk_text(
                college_id=college_id,
                entity_type=entity_type,
                entity_id=entity_id,
                text=cleaned,
                extra_metadata=metadata,
            )
            if not docs:
                return {"indexed": False, "reason": "no_chunks", "chunks": 0}

            store = self._get_store(college_id, entity_type)
            if prev and store is not None and prev.get("docstore_ids"):
                try:
                    store.delete(prev["docstore_ids"])
                except Exception:
                    pass

            if store is None:
                from langchain_community.vectorstores import FAISS

                store = FAISS.from_documents(docs, self.embeddings)
                docstore_ids = list(store.index_to_docstore_id.values())
            else:
                docstore_ids = store.add_documents(docs)

            self._persist_store(college_id, entity_type, store)
            manifest[entity_id] = {
                "content_hash": content_hash,
                "chunks": len(docs),
                "docstore_ids": docstore_ids,
            }
            self._save_manifest(college_id, entity_type, manifest)
            return {
                "indexed": True,
                "chunks": len(docs),
                "content_hash": content_hash,
            }

    def delete_document(
        self, *, college_id: str, entity_type: str, entity_id: str
    ) -> bool:
        """Remove all chunks belonging to entity_id from the tenant's FAISS index."""
        with self._lock:
            manifest = self._load_manifest(college_id, entity_type)
            prev = manifest.pop(entity_id, None)
            if not prev:
                return False
            store = self._get_store(college_id, entity_type)
            if store is not None and prev.get("docstore_ids"):
                try:
                    store.delete(prev["docstore_ids"])
                    self._persist_store(college_id, entity_type, store)
                except Exception:
                    pass
            self._save_manifest(college_id, entity_type, manifest)
            return True

    def semantic_search(
        self,
        *,
        college_id: str,
        entity_type: str,
        query: str,
        k: int = 5,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Search chunked vectors and return ranked document-level matches with chunk snippets."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            return []

        with self._lock:
            store = self._get_store(college_id, entity_type)
            if store is None or store.index.ntotal == 0:
                return []

            raw_k = min(max(k * 4, 10), max(1, store.index.ntotal))
            hits = store.similarity_search_with_score(cleaned_query, k=raw_k)

        aggregated: dict[str, dict[str, Any]] = {}
        for doc, l2_dist in hits:
            meta = doc.metadata or {}
            if meta.get("college_id") != college_id:
                continue
            if metadata_filter:
                mismatch = False
                for fk, fv in metadata_filter.items():
                    if fv is not None and fv != "" and meta.get(fk) != fv:
                        mismatch = True
                        break
                if mismatch:
                    continue

            eid = str(meta.get("entity_id", ""))
            if not eid:
                continue
            # Convert L2 distance into a bounded [0, 100] similarity score
            sim_score = round(100.0 * math.exp(-max(0.0, float(l2_dist)) / 2.0), 2)
            entry = aggregated.setdefault(
                eid,
                {
                    "entity_id": eid,
                    "entity_type": entity_type,
                    "score": sim_score,
                    "matched_chunks": [],
                    "metadata": meta,
                },
            )
            if sim_score > entry["score"]:
                entry["score"] = sim_score
            entry["matched_chunks"].append(
                {
                    "chunk_index": meta.get("chunk_index", 0),
                    "score": sim_score,
                    "snippet": doc.page_content[:280],
                }
            )

        ranked = sorted(
            aggregated.values(), key=lambda x: x["score"], reverse=True
        )
        return ranked[:k]

    def stats(self, college_id: str, entity_type: str) -> dict[str, Any]:
        """Return index statistics from manifest without loading binary FAISS index into RAM."""
        with self._lock:
            manifest = self._load_manifest(college_id, entity_type)
            total_chunks = sum(int(v.get("chunks", 0)) for v in manifest.values())
            return {
                "indexed_documents": len(manifest),
                "total_vectors": total_chunks,
            }
