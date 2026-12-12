"""Repository package exports."""

from app.repositories.base import (
    AppendOnlyRepository,
    BaseRepository,
    CollegeRepository,
    RepositoryRegistry,
)
from app.repositories.db import (
    DatabaseError,
    DatabaseStore,
    DuplicateRecordError,
    ForeignKeyConstraintError,
    SQLiteStore,
    SupabaseStore,
    create_database_store,
    new_uuid,
    utc_now_iso,
)
from app.repositories.storage import (
    LocalStorageStore,
    StorageError,
    StorageStore,
    SupabaseStorageStore,
    create_storage_store,
)

__all__ = [
    "AppendOnlyRepository",
    "BaseRepository",
    "CollegeRepository",
    "DatabaseError",
    "DatabaseStore",
    "DuplicateRecordError",
    "ForeignKeyConstraintError",
    "LocalStorageStore",
    "RepositoryRegistry",
    "SQLiteStore",
    "StorageError",
    "StorageStore",
    "SupabaseStorageStore",
    "SupabaseStore",
    "create_database_store",
    "create_storage_store",
    "new_uuid",
    "utc_now_iso",
]
