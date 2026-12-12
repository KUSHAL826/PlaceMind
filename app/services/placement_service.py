"""Official student selection & multi-offer tracking service."""

from __future__ import annotations

from typing import Any

from app.repositories import RepositoryRegistry, utc_now_iso
from app.services.batch_service import ServiceError

VALID_EMPLOYMENT_TYPES = {"Full-time", "Part-time", "Internship", "Contract"}
VALID_OPPORTUNITY_CATEGORIES = {
    "Permanent job",
    "Internship",
    "Internship + full-time conversion",
}
VALID_OFFER_STATUSES = {
    "selected",
    "offer_received",
    "offer_accepted",
    "offer_declined",
    "joined",
    "withdrawn",
}


class PlacementService:
    """Admin-controlled official selection, multi-offer support, and offer history."""

    def __init__(
        self, repos: RepositoryRegistry, notification_service: Any = None
    ) -> None:
        self.repos = repos
        self.notification_service = notification_service

    def list_placements(
        self,
        college_id: str,
        *,
        batch_id: str | None = None,
        branch: str | None = None,
        company_id: str | None = None,
        drive_id: str | None = None,
        offer_status: str | None = None,
        employment_type: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if company_id:
            filters["company_id"] = company_id
        if drive_id:
            filters["drive_id"] = drive_id
        if offer_status and offer_status in VALID_OFFER_STATUSES:
            filters["offer_status"] = offer_status
        if employment_type and employment_type in VALID_EMPLOYMENT_TYPES:
            filters["employment_type"] = employment_type

        rows = self.repos.placements.list(
            college_id, filters, order_by="created_at", desc=True
        )
        students = {
            s["id"]: s for s in self.repos.students.list(college_id, order_by=None)
        }
        batches = {
            b["id"]: b["name"]
            for b in self.repos.batches.list(college_id, order_by=None)
        }
        companies = {
            c["id"]: c["name"]
            for c in self.repos.companies.list(college_id, order_by=None)
        }
        q = search.strip().lower()
        upper_branch = branch.strip().upper() if branch else ""

        enriched: list[dict[str, Any]] = []
        for p in rows:
            st = students.get(p["student_id"])
            if not st:
                continue
            if batch_id and st.get("batch_id") != batch_id:
                continue
            if upper_branch and str(st.get("branch", "")).upper() != upper_branch:
                continue
            comp_name = companies.get(p["company_id"], "")
            if q and q not in (
                f"{st['usn']} {st['full_name']} {st['branch']} {comp_name} {p['job_role']}"
            ).lower():
                continue
            enriched.append(
                {
                    **p,
                    "usn": st["usn"],
                    "student_name": st["full_name"],
                    "student_email": st["email"],
                    "batch_id": st["batch_id"],
                    "batch_name": batches.get(st["batch_id"], ""),
                    "branch": st["branch"],
                    "company_name": comp_name,
                }
            )
        return enriched

    def record_selection(
        self,
        college_id: str,
        payload: dict[str, Any],
        admin_id: str | None = None,
    ) -> dict[str, Any]:
        student_id = str(payload.get("student_id") or "").strip()
        company_id = str(payload.get("company_id") or "").strip()
        job_role = str(payload.get("job_role") or "").strip()
        if not student_id or not company_id or not job_role:
            raise ServiceError("Student, company, and job role are mandatory.")

        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)
        company = self.repos.companies.get(college_id, company_id)
        if not company:
            raise ServiceError("Company not found.", 404)

        emp_type = str(payload.get("employment_type") or "Full-time").strip()
        if emp_type not in VALID_EMPLOYMENT_TYPES:
            raise ServiceError("Invalid employment type.")
        opp_cat = str(payload.get("opportunity_category") or "Permanent job").strip()
        if opp_cat not in VALID_OPPORTUNITY_CATEGORIES:
            raise ServiceError("Invalid opportunity category.")
        offer_status = str(payload.get("offer_status") or "selected").strip().lower()
        if offer_status not in VALID_OFFER_STATUSES:
            raise ServiceError("Invalid offer status.")

        ctc = (
            round(float(payload["ctc_lpa"]), 2)
            if payload.get("ctc_lpa") not in (None, "")
            else None
        )
        stipend = (
            round(float(payload["stipend_monthly"]), 2)
            if payload.get("stipend_monthly") not in (None, "")
            else None
        )

        placement = self.repos.placements.create(
            college_id,
            {
                "student_id": student_id,
                "drive_id": payload.get("drive_id") or None,
                "company_id": company_id,
                "jd_id": payload.get("jd_id") or None,
                "job_role": job_role,
                "employment_type": emp_type,
                "opportunity_category": opp_cat,
                "ctc_lpa": ctc,
                "stipend_monthly": stipend,
                "internship_duration": str(
                    payload.get("internship_duration") or ""
                ).strip(),
                "selection_date": payload.get("selection_date") or utc_now_iso()[:10],
                "offer_date": payload.get("offer_date") or None,
                "joining_date": payload.get("joining_date") or None,
                "offer_status": offer_status,
                "remarks": str(payload.get("remarks") or "").strip(),
                "published_to_student": bool(payload.get("published_to_student", True)),
                "created_by": admin_id,
            },
        )
        self.repos.offer_history.create(
            college_id,
            {
                "placement_id": placement["id"],
                "previous_status": "",
                "new_status": offer_status,
                "notes": placement["remarks"],
                "changed_by": admin_id,
                "changed_at": utc_now_iso(),
            },
        )

        # Sync application status if linked to a drive
        if placement.get("drive_id"):
            app = self.repos.applications.find_one(
                college_id,
                {"drive_id": placement["drive_id"], "student_id": student_id},
            )
            if app and offer_status in {
                "selected",
                "offer_received",
                "offer_accepted",
                "joined",
            }:
                self.repos.applications.update_by_id(
                    college_id, app["id"], {"status": offer_status}
                )

        if placement["published_to_student"] and self.notification_service:
            self.notification_service.notify_student(
                college_id,
                student,
                category="selection_offer",
                title=f"Official Selection: {company['name']} ({job_role})",
                message=(
                    f"Congratulations! Your status with {company['name']} for {job_role} is '{offer_status.replace('_', ' ')}'."
                ),
                dedup_key=f"offer:{placement['id']}:{offer_status}",
            )

        return self.list_placements(college_id, search=student["usn"])[0]

    def update_offer(
        self,
        college_id: str,
        placement_id: str,
        payload: dict[str, Any],
        admin_id: str | None = None,
    ) -> dict[str, Any]:
        existing = self.repos.placements.get(college_id, placement_id)
        if not existing:
            raise ServiceError("Placement record not found.", 404)

        updates: dict[str, Any] = {}
        if "offer_status" in payload:
            st = str(payload["offer_status"]).strip().lower()
            if st not in VALID_OFFER_STATUSES:
                raise ServiceError("Invalid offer status.")
            updates["offer_status"] = st
        for txt in ("job_role", "internship_duration", "remarks"):
            if txt in payload:
                updates[txt] = str(payload.get(txt) or "").strip()
        for dt in ("selection_date", "offer_date", "joining_date"):
            if dt in payload:
                updates[dt] = payload.get(dt) or None
        if "ctc_lpa" in payload:
            updates["ctc_lpa"] = (
                round(float(payload["ctc_lpa"]), 2)
                if payload["ctc_lpa"] not in (None, "")
                else None
            )
        if "stipend_monthly" in payload:
            updates["stipend_monthly"] = (
                round(float(payload["stipend_monthly"]), 2)
                if payload["stipend_monthly"] not in (None, "")
                else None
            )
        if "published_to_student" in payload:
            updates["published_to_student"] = bool(payload["published_to_student"])

        updated = (
            self.repos.placements.update_by_id(college_id, placement_id, updates)
            or existing
        )

        if (
            "offer_status" in updates
            and updates["offer_status"] != existing.get("offer_status")
        ):
            self.repos.offer_history.create(
                college_id,
                {
                    "placement_id": placement_id,
                    "previous_status": existing.get("offer_status", ""),
                    "new_status": updates["offer_status"],
                    "notes": updates.get("remarks", ""),
                    "changed_by": admin_id,
                    "changed_at": utc_now_iso(),
                },
            )
            if updated.get("drive_id"):
                app = self.repos.applications.find_one(
                    college_id,
                    {
                        "drive_id": updated["drive_id"],
                        "student_id": updated["student_id"],
                    },
                )
                if app and updates["offer_status"] in {
                    "selected",
                    "offer_received",
                    "offer_accepted",
                    "joined",
                }:
                    self.repos.applications.update_by_id(
                        college_id, app["id"], {"status": updates["offer_status"]}
                    )

            if updated.get("published_to_student") and self.notification_service:
                student = self.repos.students.get(college_id, updated["student_id"])
                company = self.repos.companies.get(college_id, updated["company_id"])
                if student and company:
                    self.notification_service.notify_student(
                        college_id,
                        student,
                        category="selection_offer",
                        title=f"Offer Update: {company['name']}",
                        message=f"Your offer status for {updated['job_role']} is now '{updates['offer_status'].replace('_', ' ')}'.",
                        dedup_key=f"offer:{placement_id}:{updates['offer_status']}",
                    )
        return updated
