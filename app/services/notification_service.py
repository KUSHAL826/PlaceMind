"""In-app notification and announcement service with deduplication."""

from __future__ import annotations

from typing import Any

from app.repositories import DuplicateRecordError, RepositoryRegistry


class NotificationService:
    """Dispatches deduplicated in-app notifications to students."""

    def __init__(self, repos: RepositoryRegistry) -> None:
        self.repos = repos

    def notify_student(
        self,
        college_id: str,
        student: dict[str, Any],
        *,
        category: str,
        title: str,
        message: str,
        link_url: str = "",
        dedup_key: str = "",
    ) -> dict[str, Any] | None:
        """Create an in-app student notification, skipping duplicates when dedup_key matches."""
        if dedup_key:
            existing = self.repos.notifications.find_one(
                college_id,
                {
                    "recipient_type": "student",
                    "recipient_id": student["id"],
                    "dedup_key": dedup_key,
                },
            )
            if existing:
                return existing

        try:
            return self.repos.notifications.create(
                college_id,
                {
                    "recipient_type": "student",
                    "recipient_id": student["id"],
                    "category": category,
                    "title": title,
                    "message": message,
                    "link_url": link_url,
                    "dedup_key": dedup_key,
                    "is_read": False,
                },
            )
        except DuplicateRecordError:
            return None

    def broadcast_announcement(
        self,
        college_id: str,
        *,
        title: str,
        body: str,
        target_scope: str,
        target_ids: list[str],
        created_by: str | None,
        category: str = "announcement",
    ) -> dict[str, Any]:
        """Persist announcement and fan out in-app notifications to targeted students."""
        ann = self.repos.announcements.create(
            college_id,
            {
                "title": title,
                "body": body,
                "target_scope": target_scope,
                "target_ids": target_ids,
                "created_by": created_by,
            },
        )
        students = self._resolve_target_students(college_id, target_scope, target_ids)
        delivered = 0
        for st in students:
            res = self.notify_student(
                college_id,
                st,
                category=category,
                title=title,
                message=body,
                dedup_key=f"ann:{ann['id']}",
            )
            if res:
                delivered += 1
        ann["delivered_count"] = delivered
        return ann

    def _resolve_target_students(
        self, college_id: str, scope: str, target_ids: list[str]
    ) -> list[dict[str, Any]]:
        all_active = self.repos.students.list(
            college_id, {"status": "active"}, order_by="full_name", desc=False
        )
        if scope == "all" or not target_ids:
            return all_active
        targets = set(target_ids)
        if scope == "batches":
            return [s for s in all_active if s.get("batch_id") in targets]
        if scope == "branches":
            upper_targets = {t.strip().upper() for t in targets}
            return [
                s
                for s in all_active
                if str(s.get("branch", "")).strip().upper() in upper_targets
            ]
        if scope == "drive":
            apps = self.repos.applications.list(
                college_id, {"drive_id": list(targets)}
            )
            student_ids = {a["student_id"] for a in apps}
            return [s for s in all_active if s["id"] in student_ids]
        return all_active
