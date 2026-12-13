"""Base tenant-isolated repository and domain repositories."""

from __future__ import annotations

from typing import Any

from app.repositories.db import DatabaseStore, new_uuid, utc_now_iso


class BaseRepository:
    """Tenant-scoped CRUD repository backed by DatabaseStore."""

    has_updated_at: bool = True
    has_created_at: bool = True

    def __init__(self, db: DatabaseStore, table: str) -> None:
        self.db = db
        self.table = table

    def list(
        self,
        college_id: str,
        filters: dict[str, Any] | None = None,
        *,
        order_by: str | None = "created_at",
        desc: bool = True,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        scoped = dict(filters or {})
        scoped["college_id"] = college_id
        return self.db.find_all(
            self.table,
            scoped,
            order_by=order_by,
            desc=desc,
            limit=limit,
            offset=offset,
        )

    def get(self, college_id: str, record_id: str) -> dict[str, Any] | None:
        return self.db.find_one(
            self.table, {"id": record_id, "college_id": college_id}
        )

    def find_one(
        self, college_id: str, filters: dict[str, Any]
    ) -> dict[str, Any] | None:
        scoped = dict(filters)
        scoped["college_id"] = college_id
        return self.db.find_one(self.table, scoped)

    def count(
        self, college_id: str, filters: dict[str, Any] | None = None
    ) -> int:
        scoped = dict(filters or {})
        scoped["college_id"] = college_id
        return self.db.count(self.table, scoped)

    def create(self, college_id: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        payload["college_id"] = college_id
        payload.setdefault("id", new_uuid())
        now = utc_now_iso()
        if self.has_created_at:
            payload.setdefault("created_at", now)
        if self.has_updated_at:
            payload.setdefault("updated_at", now)
        return self.db.insert(self.table, payload)

    def update_by_id(
        self, college_id: str, record_id: str, data: dict[str, Any]
    ) -> dict[str, Any] | None:
        payload = dict(data)
        if self.has_updated_at:
            payload["updated_at"] = utc_now_iso()
        rows = self.db.update(
            self.table, {"id": record_id, "college_id": college_id}, payload
        )
        return rows[0] if rows else None

    def delete_by_id(self, college_id: str, record_id: str) -> int:
        return self.db.delete(
            self.table, {"id": record_id, "college_id": college_id}
        )


class AppendOnlyRepository(BaseRepository):
    """Repository for immutable/timestamped log or child tables without updated_at."""

    has_updated_at = False


class CollegeRepository:
    """Root tenant repository for colleges."""

    def __init__(self, db: DatabaseStore) -> None:
        self.db = db

    def get_by_id(self, college_id: str) -> dict[str, Any] | None:
        return self.db.find_one("colleges", {"id": college_id})

    def get_by_code(self, code: str) -> dict[str, Any] | None:
        return self.db.find_one("colleges", {"code": code.upper()})

    def list_active(self) -> list[dict[str, Any]]:
        return self.db.find_all("colleges", {"is_active": True}, order_by="name")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        payload = dict(data)
        payload.setdefault("id", new_uuid())
        payload["code"] = str(payload["code"]).strip().upper()
        payload.setdefault("created_at", now)
        payload.setdefault("updated_at", now)
        return self.db.insert("colleges", payload)

    def update_settings(
        self, college_id: str, settings: dict[str, Any]
    ) -> dict[str, Any] | None:
        rows = self.db.update(
            "colleges",
            {"id": college_id},
            {"settings": settings, "updated_at": utc_now_iso()},
        )
        return rows[0] if rows else None


class RepositoryRegistry:
    """Container bundling all domain repositories for a request/app context."""

    def __init__(self, db: DatabaseStore) -> None:
        self.db = db
        self.colleges = CollegeRepository(db)
        self.admins = BaseRepository(db, "admin_users")
        self.batches = BaseRepository(db, "batches")
        self.students = BaseRepository(db, "students")
        self.companies = BaseRepository(db, "companies")
        self.jds = BaseRepository(db, "job_descriptions")
        self.jd_versions = AppendOnlyRepository(db, "jd_versions")
        self.drives = BaseRepository(db, "placement_drives")
        self.drive_batches = AppendOnlyRepository(db, "drive_batches")
        self.drive_branches = AppendOnlyRepository(db, "drive_branches")
        self.drive_eligibility = BaseRepository(db, "drive_eligibility")
        self.drive_eligibility.has_created_at = False
        self.resumes = AppendOnlyRepository(db, "resumes")
        self.resumes.has_created_at = False
        self.resume_analyses = AppendOnlyRepository(db, "resume_analyses")
        self.applications = BaseRepository(db, "applications")
        self.applications.has_created_at = False
        self.ai_assessments = BaseRepository(db, "ai_assessments")
        self.rounds = BaseRepository(db, "drive_rounds")
        self.documents = AppendOnlyRepository(db, "drive_documents")
        self.app_documents = AppendOnlyRepository(db, "application_documents")
        self.app_documents.has_created_at = False
        self.placements = BaseRepository(db, "student_placements")
        self.offer_history = AppendOnlyRepository(db, "offer_history")
        self.offer_history.has_created_at = False
        self.notifications = AppendOnlyRepository(db, "notifications")
        self.announcements = AppendOnlyRepository(db, "announcements")
        self.audit_logs = AppendOnlyRepository(db, "audit_logs")
        self.ai_executions = AppendOnlyRepository(db, "ai_workflow_executions")
        self.jobs = BaseRepository(db, "background_jobs")
        self.embeddings = AppendOnlyRepository(db, "document_embeddings")
