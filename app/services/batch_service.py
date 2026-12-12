"""Dynamic Batch Management service (zero hardcoded batch names)."""

from __future__ import annotations

from typing import Any

from app.repositories import (
    DuplicateRecordError,
    ForeignKeyConstraintError,
    RepositoryRegistry,
)


class ServiceError(ValueError):
    """Domain validation error carrying an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class BatchService:
    """Admin-controlled batch CRUD, student counts, archival, and safe deletion."""

    def __init__(self, repos: RepositoryRegistry) -> None:
        self.repos = repos

    def _validate_batch_fields(
        self, payload: dict[str, Any], *, partial: bool = False
    ) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}
        if not partial or "name" in payload:
            name = str(payload.get("name", "")).strip()
            if not name:
                raise ServiceError("Batch name is mandatory.")
            if len(name) > 80:
                raise ServiceError("Batch name must be 80 characters or fewer.")
            cleaned["name"] = name

        if not partial or "academic_year" in payload:
            ay = str(payload.get("academic_year", "")).strip()
            if not ay and not partial:
                ay = cleaned.get("name", "")
            if not ay:
                raise ServiceError("Academic year is mandatory.")
            cleaned["academic_year"] = ay

        for yr_key in ("graduation_year", "start_year", "end_year"):
            if not partial or yr_key in payload:
                raw_yr = payload.get(yr_key)
                if raw_yr is None or str(raw_yr).strip() == "":
                    raise ServiceError(f"{yr_key.replace('_', ' ').title()} is mandatory.")
                try:
                    yr = int(raw_yr)
                except (TypeError, ValueError) as exc:
                    raise ServiceError(f"{yr_key} must be a valid integer year.") from exc
                if yr < 2000 or yr > 2100:
                    raise ServiceError(f"{yr_key} must be between 2000 and 2100.")
                cleaned[yr_key] = yr

        if "start_year" in cleaned and "end_year" in cleaned:
            if cleaned["end_year"] < cleaned["start_year"]:
                raise ServiceError("End year cannot be earlier than start year.")

        if "description" in payload:
            cleaned["description"] = str(payload.get("description") or "").strip()

        if "status" in payload:
            status = str(payload.get("status", "active")).strip().lower()
            if status not in {"active", "archived"}:
                raise ServiceError("Batch status must be 'active' or 'archived'.")
            cleaned["status"] = status
        elif not partial:
            cleaned["status"] = "active"

        return cleaned

    def _ensure_unique_name(
        self, college_id: str, name: str, exclude_id: str | None = None
    ) -> None:
        existing = self.repos.batches.list(college_id, order_by="created_at")
        target = name.strip().lower()
        for row in existing:
            if exclude_id and row["id"] == exclude_id:
                continue
            if str(row["name"]).strip().lower() == target:
                raise ServiceError(
                    f"Batch '{name}' already exists for this institution.", 409
                )

    def list_batches(
        self,
        college_id: str,
        *,
        status: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if status and status in {"active", "archived"}:
            filters["status"] = status
        batches = self.repos.batches.list(
            college_id, filters, order_by="graduation_year", desc=True
        )
        students = self.repos.students.list(college_id, order_by=None)
        counts: dict[str, int] = {}
        active_counts: dict[str, int] = {}
        for st in students:
            bid = st["batch_id"]
            counts[bid] = counts.get(bid, 0) + 1
            if st.get("status") == "active":
                active_counts[bid] = active_counts.get(bid, 0) + 1

        drive_links = self.repos.drive_batches.list(college_id, order_by=None)
        drive_counts: dict[str, int] = {}
        for dl in drive_links:
            bid = dl["batch_id"]
            drive_counts[bid] = drive_counts.get(bid, 0) + 1

        q = search.strip().lower()
        enriched: list[dict[str, Any]] = []
        for b in batches:
            if q and q not in (
                f"{b['name']} {b['academic_year']} {b['graduation_year']} {b.get('description', '')}"
            ).lower():
                continue
            item = dict(b)
            item["student_count"] = counts.get(b["id"], 0)
            item["active_student_count"] = active_counts.get(b["id"], 0)
            item["drive_count"] = drive_counts.get(b["id"], 0)
            enriched.append(item)
        return enriched

    def get_batch(self, college_id: str, batch_id: str) -> dict[str, Any]:
        batch = self.repos.batches.get(college_id, batch_id)
        if not batch:
            raise ServiceError("Batch not found.", 404)
        item = dict(batch)
        item["student_count"] = self.repos.students.count(
            college_id, {"batch_id": batch_id}
        )
        item["drive_count"] = self.repos.drive_batches.count(
            college_id, {"batch_id": batch_id}
        )
        return item

    def create_batch(
        self, college_id: str, payload: dict[str, Any], created_by: str | None = None
    ) -> dict[str, Any]:
        cleaned = self._validate_batch_fields(payload, partial=False)
        self._ensure_unique_name(college_id, cleaned["name"])
        cleaned["created_by"] = created_by
        try:
            batch = self.repos.batches.create(college_id, cleaned)
        except DuplicateRecordError as exc:
            raise ServiceError("Duplicate batch name.", 409) from exc
        batch["student_count"] = 0
        batch["drive_count"] = 0
        return batch

    def update_batch(
        self, college_id: str, batch_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        existing = self.repos.batches.get(college_id, batch_id)
        if not existing:
            raise ServiceError("Batch not found.", 404)
        cleaned = self._validate_batch_fields(payload, partial=True)
        if "name" in cleaned:
            self._ensure_unique_name(college_id, cleaned["name"], exclude_id=batch_id)
        if "start_year" in cleaned or "end_year" in cleaned:
            s_yr = cleaned.get("start_year", existing["start_year"])
            e_yr = cleaned.get("end_year", existing["end_year"])
            if e_yr < s_yr:
                raise ServiceError("End year cannot be earlier than start year.")
        try:
            updated = self.repos.batches.update_by_id(college_id, batch_id, cleaned)
        except DuplicateRecordError as exc:
            raise ServiceError("Duplicate batch name.", 409) from exc
        if not updated:
            raise ServiceError("Batch not found.", 404)
        return self.get_batch(college_id, batch_id)

    def set_status(
        self, college_id: str, batch_id: str, status: str
    ) -> dict[str, Any]:
        if status not in {"active", "archived"}:
            raise ServiceError("Invalid batch status.")
        return self.update_batch(college_id, batch_id, {"status": status})

    def delete_batch(self, college_id: str, batch_id: str) -> None:
        existing = self.repos.batches.get(college_id, batch_id)
        if not existing:
            raise ServiceError("Batch not found.", 404)
        student_count = self.repos.students.count(college_id, {"batch_id": batch_id})
        if student_count > 0:
            raise ServiceError(
                f"Cannot delete batch '{existing['name']}' because {student_count} student record(s) belong to it. Archive it instead.",
                409,
            )
        drive_count = self.repos.drive_batches.count(
            college_id, {"batch_id": batch_id}
        )
        if drive_count > 0:
            raise ServiceError(
                f"Cannot delete batch '{existing['name']}' because {drive_count} placement drive(s) reference it. Archive it instead.",
                409,
            )
        try:
            self.repos.batches.delete_by_id(college_id, batch_id)
        except ForeignKeyConstraintError as exc:
            raise ServiceError(
                "Cannot delete batch with existing dependent records.", 409
            ) from exc
