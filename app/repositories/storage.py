"""Private file storage abstraction (Supabase Storage and local filesystem parity)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class StorageError(RuntimeError):
    """Raised when storage upload/download/delete fails."""


class StorageStore:
    """Abstract private bucket storage."""

    def upload(
        self, bucket: str, path: str, content: bytes, content_type: str
    ) -> str:
        raise NotImplementedError

    def download(self, bucket: str, path: str) -> bytes:
        raise NotImplementedError

    def delete(self, bucket: str, path: str) -> None:
        raise NotImplementedError


class LocalStorageStore(StorageStore):
    """Private filesystem storage used in local dev/testing."""

    def __init__(self, root_dir: str) -> None:
        self.root = Path(root_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, bucket: str, path: str) -> Path:
        clean_bucket = Path(bucket).name
        target = (self.root / clean_bucket / path.lstrip("/")).resolve()
        bucket_root = (self.root / clean_bucket).resolve()
        if not str(target).startswith(str(bucket_root)):
            raise StorageError("Invalid storage path traversal attempt.")
        return target

    def upload(
        self, bucket: str, path: str, content: bytes, content_type: str
    ) -> str:
        target = self._safe_path(bucket, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return path

    def download(self, bucket: str, path: str) -> bytes:
        target = self._safe_path(bucket, path)
        if not target.exists():
            raise StorageError(f"File not found: {bucket}/{path}")
        return target.read_bytes()

    def delete(self, bucket: str, path: str) -> None:
        target = self._safe_path(bucket, path)
        if target.exists():
            target.unlink()


class SupabaseStorageStore(StorageStore):
    """Supabase private bucket storage."""

    def __init__(self, url: str, service_role_key: str) -> None:
        from supabase import create_client

        self.client = create_client(url, service_role_key)

    def upload(
        self, bucket: str, path: str, content: bytes, content_type: str
    ) -> str:
        try:
            self.client.storage.from_(bucket).upload(
                path=path,
                file=content,
                file_options={"content-type": content_type, "upsert": "true"},
            )
            return path
        except Exception as exc:
            raise StorageError(f"Supabase upload failed: {exc}") from exc

    def download(self, bucket: str, path: str) -> bytes:
        try:
            data = self.client.storage.from_(bucket).download(path)
            if not isinstance(data, (bytes, bytearray)):
                raise StorageError("Unexpected download payload type.")
            return bytes(data)
        except Exception as exc:
            raise StorageError(f"Supabase download failed: {exc}") from exc

    def delete(self, bucket: str, path: str) -> None:
        try:
            self.client.storage.from_(bucket).remove([path])
        except Exception as exc:
            raise StorageError(f"Supabase delete failed: {exc}") from exc


def create_storage_store(config: Any) -> StorageStore:
    """Instantiate configured private storage backend."""
    if config.DB_BACKEND == "supabase":
        return SupabaseStorageStore(
            config.SUPABASE_URL, config.SUPABASE_SERVICE_ROLE_KEY
        )
    return LocalStorageStore(config.LOCAL_STORAGE_DIR)
