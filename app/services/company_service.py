"""Company management service."""

from __future__ import annotations

from typing import Any

from app.repositories import (
    DuplicateRecordError,
    ForeignKeyConstraintError,
    RepositoryRegistry,
    StorageStore,
)
from app.security import UnsafeURLError, validate_external_url, validate_logo_image
from app.services.batch_service import ServiceError


class CompanyService:
    """Handles company CRUD, logo storage, placement history, and safe deletion."""

    def __init__(
        self, repos: RepositoryRegistry, storage: StorageStore | None = None
    ) -> None:
        self.repos = repos
        self.storage = storage

    def _validate(
        self, payload: dict[str, Any], *, partial: bool = False
    ) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        if not partial or "name" in payload:
            name = str(payload.get("name") or "").strip()
            if not name:
                raise ServiceError("Company name is mandatory.")
            cleaned["name"] = name
        for key in (
            "website",
            "industry",
            "description",
            "location",
            "hr_name",
            "hr_email",
            "hr_phone",
        ):
            if key in payload:
                val = str(payload.get(key) or "").strip()
                if key == "website" and val:
                    try:
                        val = validate_external_url(val, field_name="Company website")
                    except UnsafeURLError as exc:
                        raise ServiceError(str(exc), 400) from exc
                cleaned[key] = val
        if "status" in payload:
            st = str(payload["status"]).strip().lower()
            if st not in {"active", "archived"}:
                raise ServiceError("Company status must be 'active' or 'archived'.")
            cleaned["status"] = st
        elif not partial:
            cleaned["status"] = "active"
        return cleaned

    def list_companies(
        self,
        college_id: str,
        *,
        status: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if status in {"active", "archived"}:
            filters["status"] = status
        companies = self.repos.companies.list(
            college_id, filters, order_by="name", desc=False
        )
        jds = self.repos.jds.list(college_id, order_by=None)
        drives = self.repos.drives.list(college_id, order_by=None)
        placements = self.repos.placements.list(college_id, order_by=None)

        jd_counts: dict[str, int] = {}
        for j in jds:
            jd_counts[j["company_id"]] = jd_counts.get(j["company_id"], 0) + 1
        drive_counts: dict[str, int] = {}
        for d in drives:
            drive_counts[d["company_id"]] = drive_counts.get(d["company_id"], 0) + 1
        selected_counts: dict[str, int] = {}
        for p in placements:
            if p.get("offer_status") not in {"withdrawn", "offer_declined"}:
                selected_counts[p["company_id"]] = (
                    selected_counts.get(p["company_id"], 0) + 1
                )

        q = search.strip().lower()
        out: list[dict[str, Any]] = []
        for c in companies:
            if q and q not in (
                f"{c['name']} {c.get('industry', '')} {c.get('location', '')} {c.get('hr_name', '')}"
            ).lower():
                continue
            item = dict(c)
            item["jd_count"] = jd_counts.get(c["id"], 0)
            item["drive_count"] = drive_counts.get(c["id"], 0)
            item["selected_count"] = selected_counts.get(c["id"], 0)
            out.append(item)
        return out

    def get_company_detail(self, college_id: str, company_id: str) -> dict[str, Any]:
        company = self.repos.companies.get(college_id, company_id)
        if not company:
            raise ServiceError("Company not found.", 404)
        jds = self.repos.jds.list(
            college_id, {"company_id": company_id}, order_by="updated_at", desc=True
        )
        drives = self.repos.drives.list(
            college_id, {"company_id": company_id}, order_by="created_at", desc=True
        )
        placements = self.repos.placements.list(
            college_id, {"company_id": company_id}, order_by="created_at", desc=True
        )
        students = {
            s["id"]: s for s in self.repos.students.list(college_id, order_by=None)
        }
        selected_students = []
        for p in placements:
            st = students.get(p["student_id"])
            selected_students.append(
                {
                    **p,
                    "student_name": st["full_name"] if st else "",
                    "usn": st["usn"] if st else "",
                    "branch": st["branch"] if st else "",
                }
            )
        return {
            **company,
            "jds": jds,
            "drives": drives,
            "selected_students": selected_students,
        }

    def create_company(
        self, college_id: str, payload: dict[str, Any], created_by: str | None = None
    ) -> dict[str, Any]:
        cleaned = self._validate(payload, partial=False)
        cleaned["created_by"] = created_by
        try:
            return self.repos.companies.create(college_id, cleaned)
        except DuplicateRecordError as exc:
            raise ServiceError(
                f"Company '{cleaned['name']}' already exists.", 409
            ) from exc

    def update_company(
        self, college_id: str, company_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if not self.repos.companies.get(college_id, company_id):
            raise ServiceError("Company not found.", 404)
        cleaned = self._validate(payload, partial=True)
        try:
            updated = self.repos.companies.update_by_id(
                college_id, company_id, cleaned
            )
        except DuplicateRecordError as exc:
            raise ServiceError("Company name already exists.", 409) from exc
        if not updated:
            raise ServiceError("Company not found.", 404)
        return updated

    def upload_logo(
        self, college_id: str, company_id: str, filename: str, content: bytes
    ) -> dict[str, Any]:
        if not self.repos.companies.get(college_id, company_id):
            raise ServiceError("Company not found.", 404)
        if not self.storage:
            raise ServiceError("Storage backend not configured.", 500)
        validated = validate_logo_image(filename, content)
        path = f"{college_id}/{company_id}/{validated.filename}"
        self.storage.upload("company-logos", path, validated.content, validated.mime_type)
        updated = self.repos.companies.update_by_id(
            college_id, company_id, {"logo_path": path}
        )
        return updated or {}

    def delete_company(self, college_id: str, company_id: str) -> None:
        company = self.repos.companies.get(college_id, company_id)
        if not company:
            raise ServiceError("Company not found.", 404)
        if self.repos.jds.count(college_id, {"company_id": company_id}) > 0:
            raise ServiceError(
                "Cannot delete company with existing job descriptions. Archive it instead.",
                409,
            )
        if self.repos.drives.count(college_id, {"company_id": company_id}) > 0:
            raise ServiceError(
                "Cannot delete company with existing placement drives. Archive it instead.",
                409,
            )
        try:
            self.repos.companies.delete_by_id(college_id, company_id)
        except ForeignKeyConstraintError as exc:
            raise ServiceError(
                "Company has dependent records and cannot be deleted.", 409
            ) from exc
