"""LangChain Embeddings adapter delegating to PlaceMind's LLMGateway."""

from __future__ import annotations

from langchain_core.embeddings import Embeddings

from app.ai.llm.gemini_client import LLMGateway


class GatewayLangChainEmbeddings(Embeddings):
    """Bridges LLMGateway.embed_text into LangChain's Embeddings interface for FAISS."""

    def __init__(self, gateway: LLMGateway) -> None:
        self.gateway = gateway

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for txt in texts:
            vec = self.gateway.embed_text(txt)
            vectors.append(vec if vec else [0.0] * 768)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vec = self.gateway.embed_text(text)
        return vec if vec else [0.0] * 768
