"""Recruitment rounds scheduling and private drive document management."""

from __future__ import annotations

from typing import Any

from app.repositories import RepositoryRegistry, StorageStore, utc_now_iso
from app.security import UnsafeURLError, validate_drive_document, validate_external_url
from app.services.batch_service import ServiceError


class RoundService:
    """Manages drive recruitment rounds, schedule history, and authorized documents."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        storage: StorageStore | None = None,
        notification_service: Any = None,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.notification_service = notification_service

    def list_rounds(
        self, college_id: str, drive_id: str, *, published_only: bool = False
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {"drive_id": drive_id}
        if published_only:
            filters["status"] = "published"
        return self.repos.rounds.list(
            college_id, filters, order_by="display_order", desc=False
        )

    def create_round(
        self, college_id: str, drive_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        drive = self.repos.drives.get(college_id, drive_id)
        if not drive:
            raise ServiceError("Placement drive not found.", 404)
        title = str(payload.get("title") or "").strip()
        if not title:
            raise ServiceError("Round title is mandatory.")
        existing_count = self.repos.rounds.count(college_id, {"drive_id": drive_id})
        status = str(payload.get("status") or "draft").strip().lower()
        if status not in {"draft", "published", "completed", "cancelled"}:
            raise ServiceError("Invalid round status.")

        history_entry = {
            "timestamp": utc_now_iso(),
            "action": "created",
            "round_date": payload.get("round_date") or None,
            "start_time": str(payload.get("start_time") or "").strip(),
            "venue": str(payload.get("venue") or "").strip(),
        }
        raw_link = str(payload.get("assessment_link") or "").strip()
        try:
            safe_link = validate_external_url(raw_link, field_name="Assessment link")
        except UnsafeURLError as exc:
            raise ServiceError(str(exc), 400) from exc

        created = self.repos.rounds.create(
            college_id,
            {
                "drive_id": drive_id,
                "title": title,
                "description": str(payload.get("description") or "").strip(),
                "round_date": payload.get("round_date") or None,
                "start_time": str(payload.get("start_time") or "").strip(),
                "end_time": str(payload.get("end_time") or "").strip(),
                "venue": str(payload.get("venue") or "").strip(),
                "instructions": str(payload.get("instructions") or "").strip(),
                "assessment_link": safe_link,
                "status": status,
                "display_order": int(payload.get("display_order") or (existing_count + 1)),
                "schedule_history": [history_entry],
            },
        )
        if status == "published":
            self._notify_drive_applicants(
                college_id,
                drive_id,
                title=f"Round Scheduled: {created['title']}",
                message=(
                    f"{created['title']} for {drive['drive_name']} is scheduled on "
                    f"{created.get('round_date') or 'TBA'} {created.get('start_time', '')} at {created.get('venue') or 'TBA'}."
                ),
                dedup_key=f"round_pub:{created['id']}:{len(created['schedule_history'])}",
            )
        return created

    def update_round(
        self, college_id: str, round_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        existing = self.repos.rounds.get(college_id, round_id)
        if not existing:
            raise ServiceError("Recruitment round not found.", 404)

        updates: dict[str, Any] = {}
        for key in (
            "title",
            "description",
            "start_time",
            "end_time",
            "venue",
            "instructions",
            "assessment_link",
        ):
            if key in payload:
                val = str(payload.get(key) or "").strip()
                if key == "title" and not val:
                    raise ServiceError("Round title cannot be empty.")
                if key == "assessment_link" and val:
                    try:
                        val = validate_external_url(val, field_name="Assessment link")
                    except UnsafeURLError as exc:
                        raise ServiceError(str(exc), 400) from exc
                updates[key] = val

        if "round_date" in payload:
            updates["round_date"] = payload.get("round_date") or None
        if "display_order" in payload:
            updates["display_order"] = int(payload["display_order"])
        if "status" in payload:
            st = str(payload["status"]).strip().lower()
            if st not in {"draft", "published", "completed", "cancelled"}:
                raise ServiceError("Invalid round status.")
            updates["status"] = st

        schedule_keys = {"round_date", "start_time", "end_time", "venue", "status"}
        history = list(existing.get("schedule_history") or [])
        if schedule_keys.intersection(updates.keys()):
            history.append(
                {
                    "timestamp": utc_now_iso(),
                    "action": "updated",
                    "round_date": updates.get("round_date", existing.get("round_date")),
                    "start_time": updates.get("start_time", existing.get("start_time")),
                    "venue": updates.get("venue", existing.get("venue")),
                    "status": updates.get("status", existing.get("status")),
                }
            )
            updates["schedule_history"] = history

        updated = self.repos.rounds.update_by_id(college_id, round_id, updates) or existing
        if updated.get("status") == "published" and schedule_keys.intersection(updates.keys()):
            drive = self.repos.drives.get(college_id, updated["drive_id"])
            drive_name = drive["drive_name"] if drive else ""
            self._notify_drive_applicants(
                college_id,
                updated["drive_id"],
                title=f"Schedule Update: {updated['title']}",
                message=(
                    f"{updated['title']} ({drive_name}) updated: Date {updated.get('round_date') or 'TBA'}, "
                    f"Time {updated.get('start_time') or 'TBA'}, Venue {updated.get('venue') or 'TBA'}."
                ),
                dedup_key=f"round_upd:{round_id}:{len(history)}",
            )
        return updated

    def reorder_rounds(
        self, college_id: str, drive_id: str, ordered_round_ids: list[str]
    ) -> list[dict[str, Any]]:
        for idx, rid in enumerate(ordered_round_ids, start=1):
            row = self.repos.rounds.get(college_id, rid)
            if row and row["drive_id"] == drive_id:
                self.repos.rounds.update_by_id(
                    college_id, rid, {"display_order": idx}
                )
        return self.list_rounds(college_id, drive_id)

    def delete_round(self, college_id: str, round_id: str) -> None:
        if not self.repos.rounds.get(college_id, round_id):
            raise ServiceError("Recruitment round not found.", 404)
        self.repos.rounds.delete_by_id(college_id, round_id)

    def upload_document(
        self,
        college_id: str,
        *,
        drive_id: str,
        round_id: str | None,
        title: str,
        category: str,
        filename: str,
        content: bytes,
        declared_mime: str = "",
        uploaded_by: str | None = None,
    ) -> dict[str, Any]:
        if not self.repos.drives.get(college_id, drive_id):
            raise ServiceError("Placement drive not found.", 404)
        if not self.storage:
            raise ServiceError("Storage backend not configured.", 500)
        validated = validate_drive_document(filename, content, declared_mime)
        path = f"{college_id}/drives/{drive_id}/{validated.sha256[:12]}_{validated.filename}"
        self.storage.upload(
            "drive-documents", path, validated.content, validated.mime_type
        )
        doc = self.repos.documents.create(
            college_id,
            {
                "drive_id": drive_id,
                "round_id": round_id or None,
                "title": title.strip() or validated.filename,
                "category": category.strip() or "general",
                "file_name": validated.filename,
                "storage_bucket": "drive-documents",
                "storage_path": path,
                "mime_type": validated.mime_type,
                "file_size_bytes": validated.size_bytes,
                "uploaded_by": uploaded_by,
            },
        )
        self._notify_drive_applicants(
            college_id,
            drive_id,
            title=f"New Document: {doc['title']}",
            message=f"A new document ({doc['file_name']}) was uploaded for your placement drive.",
            dedup_key=f"doc:{doc['id']}",
        )
        return doc

    def download_document(
        self, college_id: str, doc_id: str
    ) -> tuple[dict[str, Any], bytes]:
        doc = self.repos.documents.get(college_id, doc_id)
        if not doc:
            raise ServiceError("Document not found.", 404)
        if not self.storage:
            raise ServiceError("Storage backend not configured.", 500)
        data = self.storage.download(doc["storage_bucket"], doc["storage_path"])
        return doc, data

    def _notify_drive_applicants(
        self,
        college_id: str,
        drive_id: str,
        *,
        title: str,
        message: str,
        dedup_key: str,
    ) -> None:
        if not self.notification_service:
            return
        drive = self.repos.drives.get(college_id, drive_id)
        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_id}, order_by=None
        )
        selected_statuses = {
            "selected",
            "admin_shortlisted",
            "offer_received",
            "offer_accepted",
            "joined",
        }
        has_selection = bool(drive and drive.get("deadline_processed_at")) or any(
            a.get("status") in (selected_statuses | {"not_shortlisted"})
            for a in apps
        )
        for app in apps:
            st_status = app.get("status")
            if st_status == "withdrawn":
                continue
            if has_selection and st_status not in selected_statuses:
                continue
            st = self.repos.students.get(college_id, app["student_id"])
            if st:
                self.notification_service.notify_student(
                    college_id,
                    st,
                    category="round_schedule",
                    title=title,
                    message=message,
                    dedup_key=dedup_key,
                )
