"""Semantic embedding caching & matching service."""

from __future__ import annotations

import hashlib
from typing import Any

from app.ai.llm.gemini_client import LLMGateway, cosine_similarity
from app.repositories import RepositoryRegistry


class SemanticMatcher:
    """Generates, caches, and compares Gemini embeddings for resumes and JDs."""

    def __init__(self, repos: RepositoryRegistry, gateway: LLMGateway) -> None:
        self.repos = repos
        self.gateway = gateway

    def get_or_create_embedding(
        self,
        college_id: str,
        *,
        entity_type: str,
        entity_id: str,
        text: str,
    ) -> list[float]:
        content_hash = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        existing = self.repos.embeddings.find_one(
            college_id, {"entity_type": entity_type, "entity_id": entity_id}
        )
        if existing and existing.get("content_hash") == content_hash:
            emb = existing.get("embedding")
            if isinstance(emb, list) and emb:
                return [float(x) for x in emb]

        # Reuse identical content embedding across resume copies to skip redundant API calls
        same_hash = self.repos.embeddings.find_one(
            college_id, {"entity_type": entity_type, "content_hash": content_hash}
        )
        vec: list[float] = []
        if same_hash and isinstance(same_hash.get("embedding"), list) and same_hash.get("embedding"):
            vec = [float(x) for x in same_hash["embedding"]]
        else:
            vec = self.gateway.embed_text(text)

        if not vec:
            return []
        if existing:
            self.repos.embeddings.update_by_id(
                college_id,
                existing["id"],
                {
                    "content_hash": content_hash,
                    "embedding": vec,
                    "model_name": self.gateway.embedding_model_name,
                },
            )
        else:
            self.repos.embeddings.create(
                college_id,
                {
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "content_hash": content_hash,
                    "embedding": vec,
                    "model_name": self.gateway.embedding_model_name,
                },
            )
        return vec

    def compute_similarity(
        self,
        college_id: str,
        *,
        resume_id: str,
        resume_text: str,
        jd_id: str,
        jd_text: str,
    ) -> float:
        r_vec = self.get_or_create_embedding(
            college_id, entity_type="resume", entity_id=resume_id, text=resume_text
        )
        j_vec = self.get_or_create_embedding(
            college_id, entity_type="job_description", entity_id=jd_id, text=jd_text
        )
        return cosine_similarity(r_vec, j_vec)
