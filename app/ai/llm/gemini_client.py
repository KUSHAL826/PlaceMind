"""LangChain + Google Gemini LLM and embedding gateway with retry handling."""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any, Protocol, Type, TypeVar

from pydantic import BaseModel

logger = logging.getLogger("placemind.ai")

T = TypeVar("T", bound=BaseModel)


class AIServiceError(RuntimeError):
    """Raised when Gemini API or AI workflow execution fails."""


class LLMGateway(Protocol):
    """Abstraction over Gemini LangChain calls for production and testability."""

    model_name: str
    embedding_model_name: str

    def invoke_structured(
        self, prompt: Any, variables: dict[str, Any], schema: Type[T]
    ) -> T:
        ...

    def embed_text(self, text: str) -> list[float]:
        ...


class GeminiLangChainGateway:
    """Production Gemini gateway built on langchain-google-genai."""

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-2.5-flash",
        embedding_model_name: str = "gemini-embedding-001",
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.embedding_model_name = embedding_model_name
        self.max_retries = max_retries
        self._llm = None
        self._embeddings = None
        self._client_lock = threading.Lock()

    def _ensure_client(self) -> None:
        if not self.api_key:
            raise AIServiceError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env to run AI workflows."
            )
        with self._client_lock:
            if self._llm is None:
                from langchain_google_genai import (
                    ChatGoogleGenerativeAI,
                    GoogleGenerativeAIEmbeddings,
                )

                try:
                    self._llm = ChatGoogleGenerativeAI(
                        model=self.model_name,
                        google_api_key=self.api_key,
                        temperature=0.1,
                        timeout=30,
                    )
                except TypeError:
                    self._llm = ChatGoogleGenerativeAI(
                        model=self.model_name,
                        google_api_key=self.api_key,
                        temperature=0.1,
                    )
                self._embeddings = GoogleGenerativeAIEmbeddings(
                    model=self.embedding_model_name,
                    google_api_key=self.api_key,
                )

    def invoke_structured(
        self, prompt: Any, variables: dict[str, Any], schema: Type[T]
    ) -> T:
        self._ensure_client()
        chain = prompt | self._llm.with_structured_output(schema)
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                result = chain.invoke(variables)
                if isinstance(result, schema):
                    return result
                return schema.model_validate(result)
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Gemini structured call failed (attempt %d/%d): %s",
                    attempt + 1,
                    self.max_retries + 1,
                    exc,
                )
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
        raise AIServiceError(f"Gemini API call failed after retries: {last_exc}")

    def embed_text(self, text: str) -> list[float]:
        self._ensure_client()
        cleaned = (text or "").strip()[:8000]
        if not cleaned:
            return []
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                vec = self._embeddings.embed_query(
                    cleaned, output_dimensionality=768
                )
                return [float(x) for x in vec]
            except TypeError:
                # Fallback if older embed_query signature doesn't accept output_dimensionality
                vec = self._embeddings.embed_query(cleaned)
                return [float(x) for x in vec[:768]]
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.4 * (attempt + 1))
        raise AIServiceError(f"Gemini embedding call failed: {last_exc}")


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity scaled to 0-100."""
    if not vec_a or not vec_b:
        return 0.0
    n = min(len(vec_a), len(vec_b))
    dot = sum(vec_a[i] * vec_b[i] for i in range(n))
    norm_a = math.sqrt(sum(vec_a[i] * vec_a[i] for i in range(n)))
    norm_b = math.sqrt(sum(vec_b[i] * vec_b[i] for i in range(n)))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    sim = max(0.0, min(1.0, dot / (norm_a * norm_b)))
    return round(sim * 100, 2)
