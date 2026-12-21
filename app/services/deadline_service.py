"""Automatic submission-deadline ATS evaluation, top-N selection, and relevance reporting."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
from typing import Any

from app.repositories import RepositoryRegistry, utc_now_iso
from app.services.batch_service import ServiceError


def _parse_deadline(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


class DeadlineService:
    """Processes expired placement drive deadlines: ATS score -> select top N -> notify students & warn admin."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        drive_service: Any,
        ai_service: Any,
        notification_service: Any,
    ) -> None:
        self.repos = repos
        self.drive_service = drive_service
        self.ai_service = ai_service
        self.notification_service = notification_service
        self._lock = threading.Lock()
        self._in_flight_drives: set[str] = set()
        self._last_scan: dict[str, float] = {}

    def invalidate(self, college_id: str) -> None:
        with self._lock:
            self._last_scan.pop(college_id, None)

    def process_due_drives(
        self, college_id: str | None = None, *, min_interval_seconds: float = 0.0
    ) -> list[dict[str, Any]]:
        """Find and process all drives whose application deadline has passed."""
        reports: list[dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        now_mono = time.monotonic()
        college_ids = (
            [college_id]
            if college_id
            else [c["id"] for c in self.repos.colleges.list_active()]
        )
        for cid in college_ids:
            if min_interval_seconds > 0:
                with self._lock:
                    prev = self._last_scan.get(cid, 0.0)
                    if (now_mono - prev) < min_interval_seconds:
                        continue
                    self._last_scan[cid] = now_mono
            drives = self.repos.drives.list(cid, order_by=None)
            for dr in drives:
                if dr.get("status") not in {"published", "applications_closed"}:
                    continue
                if dr.get("deadline_processed_at"):
                    continue
                if not dr.get("auto_select_on_deadline", True):
                    continue
                dl_dt = _parse_deadline(dr.get("application_deadline"))
                if dl_dt and now >= dl_dt:
                    with self._lock:
                        if dr["id"] in self._in_flight_drives:
                            continue
                        self._in_flight_drives.add(dr["id"])
                    try:
                        reports.append(
                            self.process_drive_deadline(cid, dr["id"], force=False)
                        )
                    except Exception:
                        continue
                    finally:
                        with self._lock:
                            self._in_flight_drives.discard(dr["id"])
        return reports

    def process_drive_deadline(
        self,
        college_id: str,
        drive_id: str,
        *,
        force: bool = False,
        admin_id: str | None = None,
    ) -> dict[str, Any]:
        """Run ATS scoring for applicants and select the top N candidates with relevance reporting."""
        drive = self.drive_service.get_drive(college_id, drive_id)
        if drive.get("deadline_processed_at") and not force:
            return drive.get("deadline_selection_report") or {}

        dl_dt = _parse_deadline(drive.get("application_deadline"))
        if not force and dl_dt and datetime.now(timezone.utc) < dl_dt:
            raise ServiceError(
                "Submission deadline has not elapsed yet.", 400
            )

        jd = drive.get("jd") or self.repos.jds.get(college_id, drive["jd_id"]) or {}
        target_count = (
            drive.get("openings_count")
            or jd.get("target_candidates_count")
        )
        threshold = float(
            drive.get("min_ats_relevance_score")
            if drive.get("min_ats_relevance_score") is not None
            else jd.get("min_ats_relevance_score", 50.0)
        )

        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_id}, order_by="applied_at", desc=False
        )
        active_apps = [a for a in apps if a.get("status") != "withdrawn"]

        scored_entries: list[dict[str, Any]] = []
        scoring_errors: list[dict[str, str]] = []
        for app_row in active_apps:
            st = self.repos.students.get(college_id, app_row["student_id"])
            if not st:
                continue
            ats_score = 0.0
            try:
                assessment = self.ai_service.run_ats_for_candidate(
                    college_id,
                    drive_id=drive_id,
                    student_id=app_row["student_id"],
                    application_id=app_row["id"],
                    resume_id=app_row.get("resume_id"),
                )
                ats_score = float(assessment.get("ats_score", 0.0))
            except Exception as exc:
                scoring_errors.append(
                    {"student_id": app_row["student_id"], "error": str(exc)}
                )
                existing_ai = self.repos.ai_assessments.find_one(
                    college_id,
                    {"drive_id": drive_id, "student_id": app_row["student_id"]},
                )
                if existing_ai:
                    ats_score = float(existing_ai.get("ats_score", 0.0))

            scored_entries.append(
                {
                    "application": app_row,
                    "student": st,
                    "ats_score": round(ats_score, 2),
                    "cgpa": float(st.get("cgpa", 0.0)),
                }
            )

        scored_entries.sort(
            key=lambda x: (x["ats_score"], x["cgpa"]), reverse=True
        )
        select_n = (
            min(int(target_count), len(scored_entries))
            if target_count and int(target_count) > 0
            else len(scored_entries)
        )
        selected_entries = scored_entries[:select_n]
        rejected_entries = scored_entries[select_n:]

        relevant_selected: list[dict[str, Any]] = []
        irrelevant_selected: list[dict[str, Any]] = []
        now_iso = utc_now_iso()

        for entry in selected_entries:
            app_row = entry["application"]
            st = entry["student"]
            is_rel = entry["ats_score"] >= threshold
            cand_summary = {
                "student_id": st["id"],
                "usn": st["usn"],
                "id_card_number": st.get("id_card_number", st["usn"]),
                "full_name": st["full_name"],
                "branch": st["branch"],
                "cgpa": entry["cgpa"],
                "ats_score": entry["ats_score"],
                "is_relevant": is_rel,
            }
            if is_rel:
                relevant_selected.append(cand_summary)
            else:
                irrelevant_selected.append(cand_summary)

            self.repos.applications.update_by_id(
                college_id,
                app_row["id"],
                {
                    "status": "selected",
                    "ai_recommended": True,
                    "shortlisted_at": now_iso,
                    "shortlisted_by": admin_id,
                },
            )
            if self.notification_service:
                self.notification_service.notify_student(
                    college_id,
                    st,
                    category="selection_offer",
                    title=f"Selected: {drive['company_name']} — {drive['drive_name']}",
                    message=(
                        f"Congratulations! You are selected in {drive['drive_name']} ({drive['jd_title']}) "
                        f"with an ATS compatibility score of {entry['ats_score']}%."
                    ),
                    dedup_key=f"deadline_selected:{drive_id}:{st['id']}",
                )

        for entry in rejected_entries:
            app_row = entry["application"]
            st = entry["student"]
            self.repos.applications.update_by_id(
                college_id,
                app_row["id"],
                {"status": "not_shortlisted", "ai_recommended": False},
            )
            if self.notification_service:
                self.notification_service.notify_student(
                    college_id,
                    st,
                    category="shortlist",
                    title=f"Application Update: {drive['company_name']} — {drive['drive_name']}",
                    message=(
                        f"Selection for {drive['drive_name']} is complete. View your ATS compatibility report ({entry['ats_score']}%) in your portal."
                    ),
                    dedup_key=f"deadline_not_selected:{drive_id}:{st['id']}",
                )

        rel_count = len(relevant_selected)
        irrel_count = len(irrelevant_selected)
        requested_n = int(target_count) if target_count else len(selected_entries)
        warning_msg = (
            f"{requested_n} candidate(s) required; {len(selected_entries)} selected: "
            f"{rel_count} relevant to job (ATS >= {threshold}%), "
            f"{irrel_count} irrelevant to job (ATS < {threshold}%) but selected."
            if irrel_count > 0
            else (
                f"All {len(selected_entries)} selected candidate(s) are relevant to the job (ATS >= {threshold}%)."
            )
        )

        report = {
            "drive_id": drive_id,
            "drive_name": drive["drive_name"],
            "processed_at": now_iso,
            "target_count": requested_n,
            "total_applicants": len(scored_entries),
            "selected_count": len(selected_entries),
            "relevant_threshold": threshold,
            "relevant_count": rel_count,
            "irrelevant_count": irrel_count,
            "has_irrelevant_selections": irrel_count > 0,
            "warning_message": warning_msg,
            "selected_candidates": relevant_selected + irrelevant_selected,
            "irrelevant_selected_candidates": irrelevant_selected,
            "scoring_errors": scoring_errors,
        }

        self.repos.drives.update_by_id(
            college_id,
            drive_id,
            {
                "status": "applications_closed",
                "deadline_processed_at": now_iso,
                "deadline_selection_report": report,
            },
        )
        self.repos.audit_logs.create(
            college_id,
            {
                "actor_type": "system",
                "actor_id": admin_id,
                "actor_email": "deadline-automation",
                "action": "deadline_auto_selection",
                "entity_type": "placement_drive",
                "entity_id": drive_id,
                "details": {
                    "target_count": requested_n,
                    "selected_count": len(selected_entries),
                    "relevant_count": rel_count,
                    "irrelevant_count": irrel_count,
                    "warning_message": warning_msg,
                },
                "ip_address": "system",
            },
        )
        return report
