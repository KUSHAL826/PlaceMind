"""Placement drive management and deterministic eligibility engine."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.repositories import RepositoryRegistry, utc_now_iso
from app.services.batch_service import ServiceError

DEFAULT_ATS_WEIGHTS = {
    "technical_skills": 30,
    "project_relevance": 25,
    "internship_relevance": 15,
    "jd_contextual_match": 15,
    "certifications": 5,
    "relevant_experience": 10,
}

VALID_DRIVE_STATUSES = {
    "draft",
    "published",
    "unpublished",
    "applications_closed",
    "completed",
    "cancelled",
    "archived",
}


def _parse_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        return [x.strip() for x in val.split(",") if x.strip()]
    return []


def validate_ats_weights(raw: Any) -> dict[str, int]:
    """Validate configurable ATS scoring weights totaling 100."""
    if not raw:
        return dict(DEFAULT_ATS_WEIGHTS)
    if not isinstance(raw, dict):
        raise ServiceError("ATS weights must be an object.")
    weights: dict[str, int] = {}
    for key in DEFAULT_ATS_WEIGHTS:
        try:
            weights[key] = int(raw.get(key, DEFAULT_ATS_WEIGHTS[key]))
        except (TypeError, ValueError) as exc:
            raise ServiceError(f"Weight '{key}' must be an integer.") from exc
        if weights[key] < 0 or weights[key] > 100:
            raise ServiceError(f"Weight '{key}' must be between 0 and 100.")
    if sum(weights.values()) != 100:
        raise ServiceError(
            f"ATS criterion weights must sum to 100 (got {sum(weights.values())})."
        )
    return weights


class DriveService:
    """Manages placement drives, mandatory batch/branch targeting, and backend eligibility."""

    def __init__(
        self, repos: RepositoryRegistry, notification_service: Any = None
    ) -> None:
        self.repos = repos
        self.notification_service = notification_service

    def _enrich_drives(
        self, college_id: str, drives: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        prefetch = getattr(self.repos.db, "prefetch", None)
        if callable(prefetch):
            prefetch(
                [
                    ("companies", {"college_id": college_id}),
                    ("job_descriptions", {"college_id": college_id}),
                    ("batches", {"college_id": college_id}),
                    ("drive_batches", {"college_id": college_id}),
                    ("drive_branches", {"college_id": college_id}),
                    ("applications", {"college_id": college_id}),
                ]
            )
        companies = {
            c["id"]: c for c in self.repos.companies.list(college_id, order_by=None)
        }
        jds = {j["id"]: j for j in self.repos.jds.list(college_id, order_by=None)}
        batches = {
            b["id"]: b for b in self.repos.batches.list(college_id, order_by=None)
        }
        drive_batches = self.repos.drive_batches.list(college_id, order_by=None)
        drive_branches = self.repos.drive_branches.list(college_id, order_by=None)
        apps = self.repos.applications.list(college_id, order_by=None)

        batch_map: dict[str, list[str]] = {}
        for db_row in drive_batches:
            batch_map.setdefault(db_row["drive_id"], []).append(db_row["batch_id"])

        branch_map: dict[str, list[str]] = {}
        for br_row in drive_branches:
            branch_map.setdefault(br_row["drive_id"], []).append(br_row["branch_name"])

        app_counts: dict[str, int] = {}
        for a in apps:
            app_counts[a["drive_id"]] = app_counts.get(a["drive_id"], 0) + 1

        out: list[dict[str, Any]] = []
        for d in drives:
            item = dict(d)
            comp = companies.get(d["company_id"], {})
            jd = jds.get(d["jd_id"], {})
            b_ids = batch_map.get(d["id"], [])
            item["company_name"] = comp.get("name", "")
            item["jd_title"] = jd.get("title", "")
            item["job_role"] = jd.get("role_name", "")
            item["employment_type"] = jd.get("employment_type", "")
            item["package_ctc"] = jd.get("package_ctc", "")
            item["internship_stipend"] = jd.get("internship_stipend", "")
            item["batch_ids"] = b_ids
            item["batch_names"] = [
                batches[bid]["name"] for bid in b_ids if bid in batches
            ]
            item["branches"] = sorted(branch_map.get(d["id"], []))
            item["applicant_count"] = app_counts.get(d["id"], 0)
            out.append(item)
        return out

    def list_drives(
        self,
        college_id: str,
        *,
        batch_id: str | None = None,
        branch: str | None = None,
        company_id: str | None = None,
        jd_id: str | None = None,
        status: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if company_id:
            filters["company_id"] = company_id
        if jd_id:
            filters["jd_id"] = jd_id
        if status and status in VALID_DRIVE_STATUSES:
            filters["status"] = status

        drives = self.repos.drives.list(
            college_id, filters, order_by="created_at", desc=True
        )
        enriched = self._enrich_drives(college_id, drives)
        q = search.strip().lower()
        upper_branch = branch.strip().upper() if branch else ""

        filtered: list[dict[str, Any]] = []
        for item in enriched:
            if batch_id and batch_id not in item["batch_ids"]:
                continue
            if upper_branch and upper_branch not in [
                b.upper() for b in item["branches"]
            ]:
                continue
            if q and q not in (
                f"{item['drive_name']} {item['company_name']} {item['jd_title']} {item.get('reference_code', '')}"
            ).lower():
                continue
            filtered.append(item)
        return filtered

    def get_drive(self, college_id: str, drive_id: str) -> dict[str, Any]:
        drive = self.repos.drives.get(college_id, drive_id)
        if not drive:
            raise ServiceError("Placement drive not found.", 404)
        item = self._enrich_drives(college_id, [drive])[0]
        item["jd"] = self.repos.jds.get(college_id, drive["jd_id"])
        item["company"] = self.repos.companies.get(college_id, drive["company_id"])
        item["rounds"] = self.repos.rounds.list(
            college_id, {"drive_id": drive_id}, order_by="display_order", desc=False
        )
        item["documents"] = self.repos.documents.list(
            college_id, {"drive_id": drive_id}, order_by="created_at", desc=True
        )
        return item

    def _sync_drive_targets(
        self,
        college_id: str,
        drive_id: str,
        batch_ids: list[str] | None,
        branches: list[str] | None,
        eligibility_data: dict[str, Any],
    ) -> None:
        if batch_ids is not None:
            if not batch_ids:
                raise ServiceError(
                    "At least one eligible batch must be selected for a placement drive."
                )
            for bid in batch_ids:
                if not self.repos.batches.get(college_id, bid):
                    raise ServiceError(f"Selected batch '{bid}' does not exist.", 404)
            self.repos.db.delete(
                "drive_batches", {"college_id": college_id, "drive_id": drive_id}
            )
            for bid in dict.fromkeys(batch_ids):
                self.repos.drive_batches.create(
                    college_id, {"drive_id": drive_id, "batch_id": bid}
                )

        if branches is not None:
            self.repos.db.delete(
                "drive_branches", {"college_id": college_id, "drive_id": drive_id}
            )
            for br in dict.fromkeys(b.strip().upper() for b in branches if b.strip()):
                self.repos.drive_branches.create(
                    college_id, {"drive_id": drive_id, "branch_name": br}
                )

        existing_elig = self.repos.drive_eligibility.find_one(
            college_id, {"drive_id": drive_id}
        )
        elig_payload = {
            "drive_id": drive_id,
            "min_cgpa": eligibility_data["min_cgpa"],
            "max_active_backlogs": eligibility_data["max_active_backlogs"],
            "max_total_backlogs": eligibility_data.get("max_total_backlogs"),
            "require_no_active_backlogs": eligibility_data["max_active_backlogs"] == 0,
            "custom_rules": {"other_eligibility": eligibility_data.get("other_eligibility", "")},
        }
        if existing_elig:
            self.repos.drive_eligibility.update_by_id(
                college_id, existing_elig["id"], elig_payload
            )
        else:
            self.repos.drive_eligibility.create(college_id, elig_payload)

    def create_drive(
        self, college_id: str, payload: dict[str, Any], created_by: str | None = None
    ) -> dict[str, Any]:
        jd_id = str(payload.get("jd_id") or "").strip()
        if not jd_id:
            raise ServiceError("An existing Job Description must be selected.")
        jd = self.repos.jds.get(college_id, jd_id)
        if not jd:
            raise ServiceError("Selected Job Description does not exist.", 404)

        company_id = str(payload.get("company_id") or jd["company_id"]).strip()
        if company_id != jd["company_id"]:
            raise ServiceError("Selected JD does not belong to the selected company.")

        drive_name = str(payload.get("drive_name") or "").strip()
        if not drive_name:
            raise ServiceError("Drive name / reference is mandatory.")

        batch_ids = _parse_list(payload.get("batch_ids"))
        if not batch_ids:
            raise ServiceError("At least one eligible batch must be selected.")

        branches = _parse_list(payload.get("branches"))
        if not branches and jd.get("eligible_branches"):
            branches = list(jd["eligible_branches"])

        min_cgpa = float(
            payload.get("min_cgpa")
            if payload.get("min_cgpa") not in (None, "")
            else jd.get("min_cgpa", 0.0)
        )
        max_active_backlogs = int(
            payload.get("max_active_backlogs")
            if payload.get("max_active_backlogs") not in (None, "")
            else jd.get("max_active_backlogs", 0)
        )
        raw_tb = payload.get("max_total_backlogs", jd.get("max_total_backlogs"))
        max_total_backlogs = int(raw_tb) if raw_tb not in (None, "") else None

        status = str(payload.get("status") or "draft").strip().lower()
        if status not in VALID_DRIVE_STATUSES:
            raise ServiceError("Invalid drive status.")

        ats_weights = validate_ats_weights(payload.get("ats_weights"))
        raw_openings = (
            payload.get("openings_count")
            if payload.get("openings_count") not in (None, "")
            else jd.get("target_candidates_count")
        )
        openings = int(raw_openings) if raw_openings not in (None, "") else None
        deadline = payload.get("application_deadline") or jd.get("submission_deadline") or None
        req_docs = (
            payload.get("required_documents")
            if "required_documents" in payload
            else (jd.get("required_documents") or [])
        )
        rel_score = float(
            payload.get("min_ats_relevance_score")
            if payload.get("min_ats_relevance_score") not in (None, "")
            else jd.get("min_ats_relevance_score", 50.0)
        )

        drive = self.repos.drives.create(
            college_id,
            {
                "company_id": company_id,
                "jd_id": jd_id,
                "drive_name": drive_name,
                "reference_code": str(payload.get("reference_code") or "").strip(),
                "min_cgpa": round(min_cgpa, 2),
                "max_active_backlogs": max_active_backlogs,
                "max_total_backlogs": max_total_backlogs,
                "other_eligibility": str(payload.get("other_eligibility") or "").strip(),
                "openings_count": openings,
                "application_open_at": payload.get("application_open_at") or None,
                "application_deadline": deadline,
                "drive_date": payload.get("drive_date") or None,
                "reporting_time": str(payload.get("reporting_time") or "").strip(),
                "venue_or_link": str(payload.get("venue_or_link") or "").strip(),
                "instructions": str(payload.get("instructions") or "").strip(),
                "status": status,
                "ats_weights": ats_weights,
                "required_documents": req_docs,
                "min_ats_relevance_score": round(rel_score, 2),
                "auto_select_on_deadline": bool(
                    payload.get("auto_select_on_deadline", True)
                ),
                "created_by": created_by,
            },
        )
        self._sync_drive_targets(
            college_id,
            drive["id"],
            batch_ids,
            branches,
            {
                "min_cgpa": round(min_cgpa, 2),
                "max_active_backlogs": max_active_backlogs,
                "max_total_backlogs": max_total_backlogs,
                "other_eligibility": str(payload.get("other_eligibility") or "").strip(),
            },
        )
        if status == "published":
            self._notify_eligible_students_of_drive(college_id, drive["id"])
        return self.get_drive(college_id, drive["id"])

    def update_drive(
        self, college_id: str, drive_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        existing = self.repos.drives.get(college_id, drive_id)
        if not existing:
            raise ServiceError("Placement drive not found.", 404)

        updates: dict[str, Any] = {}
        for txt in (
            "drive_name",
            "reference_code",
            "other_eligibility",
            "reporting_time",
            "venue_or_link",
            "instructions",
        ):
            if txt in payload:
                val = str(payload.get(txt) or "").strip()
                if txt == "drive_name" and not val:
                    raise ServiceError("Drive name cannot be empty.")
                updates[txt] = val

        for dt_key in (
            "application_open_at",
            "application_deadline",
            "drive_date",
        ):
            if dt_key in payload:
                updates[dt_key] = payload.get(dt_key) or None

        if "openings_count" in payload:
            raw_op = payload.get("openings_count")
            updates["openings_count"] = int(raw_op) if raw_op not in (None, "") else None

        if "min_cgpa" in payload:
            updates["min_cgpa"] = round(float(payload["min_cgpa"] or 0.0), 2)
        if "max_active_backlogs" in payload:
            updates["max_active_backlogs"] = int(payload["max_active_backlogs"] or 0)
        if "max_total_backlogs" in payload:
            raw_tb = payload.get("max_total_backlogs")
            updates["max_total_backlogs"] = (
                int(raw_tb) if raw_tb not in (None, "") else None
            )
        if "ats_weights" in payload:
            updates["ats_weights"] = validate_ats_weights(payload["ats_weights"])
        if "required_documents" in payload:
            updates["required_documents"] = payload["required_documents"] or []
        if "min_ats_relevance_score" in payload and payload.get("min_ats_relevance_score") not in (None, ""):
            updates["min_ats_relevance_score"] = round(
                float(payload["min_ats_relevance_score"]), 2
            )
        if "auto_select_on_deadline" in payload:
            updates["auto_select_on_deadline"] = bool(payload["auto_select_on_deadline"])
        if "status" in payload:
            st = str(payload["status"]).strip().lower()
            if st not in VALID_DRIVE_STATUSES:
                raise ServiceError("Invalid drive status.")
            updates["status"] = st

        updated = self.repos.drives.update_by_id(college_id, drive_id, updates) or existing

        batch_ids = (
            _parse_list(payload["batch_ids"]) if "batch_ids" in payload else None
        )
        branches = (
            _parse_list(payload["branches"]) if "branches" in payload else None
        )
        self._sync_drive_targets(
            college_id,
            drive_id,
            batch_ids,
            branches,
            {
                "min_cgpa": updated["min_cgpa"],
                "max_active_backlogs": updated["max_active_backlogs"],
                "max_total_backlogs": updated.get("max_total_backlogs"),
                "other_eligibility": updated.get("other_eligibility", ""),
            },
        )
        if (
            existing.get("status") != "published"
            and updated.get("status") == "published"
        ):
            self._notify_eligible_students_of_drive(college_id, drive_id)
        elif branches is not None and updated.get("status") == "published":
            self._notify_eligible_students_of_drive(college_id, drive_id)

        schedule_changed = any(
            k in updates and updates.get(k) != existing.get(k)
            for k in ("drive_date", "reporting_time", "venue_or_link")
        )
        if schedule_changed and (
            updated.get("drive_date") or updated.get("reporting_time")
        ):
            self._notify_selected_candidates_of_schedule(college_id, drive_id)
        return self.get_drive(college_id, drive_id)

    def duplicate_drive(
        self, college_id: str, drive_id: str, created_by: str | None = None
    ) -> dict[str, Any]:
        src = self.get_drive(college_id, drive_id)
        return self.create_drive(
            college_id,
            {
                "company_id": src["company_id"],
                "jd_id": src["jd_id"],
                "drive_name": f"{src['drive_name']} (Copy)",
                "reference_code": "",
                "batch_ids": src["batch_ids"],
                "branches": src["branches"],
                "min_cgpa": src["min_cgpa"],
                "max_active_backlogs": src["max_active_backlogs"],
                "max_total_backlogs": src.get("max_total_backlogs"),
                "other_eligibility": src.get("other_eligibility", ""),
                "openings_count": src.get("openings_count"),
                "venue_or_link": src.get("venue_or_link", ""),
                "instructions": src.get("instructions", ""),
                "ats_weights": src.get("ats_weights"),
                "status": "draft",
            },
            created_by=created_by,
        )

    def evaluate_student_eligibility(
        self,
        college_id: str,
        drive: dict[str, Any],
        student: dict[str, Any],
        *,
        check_deadline: bool = False,
    ) -> dict[str, Any]:
        """Deterministic backend eligibility check for one student and one drive."""
        reasons: list[str] = []
        if student.get("status") != "active":
            reasons.append("Student record is archived.")

        allowed_batches = drive.get("batch_ids")
        if allowed_batches is None:
            allowed_batches = [
                r["batch_id"]
                for r in self.repos.drive_batches.list(
                    college_id, {"drive_id": drive["id"]}, order_by=None
                )
            ]
        if student.get("batch_id") not in set(allowed_batches):
            reasons.append("Student batch is not targeted by this drive.")

        allowed_branches = drive.get("branches")
        if allowed_branches is None:
            allowed_branches = [
                r["branch_name"]
                for r in self.repos.drive_branches.list(
                    college_id, {"drive_id": drive["id"]}, order_by=None
                )
            ]
        if allowed_branches:
            upper_allowed = {str(b).strip().upper() for b in allowed_branches}
            if str(student.get("branch", "")).strip().upper() not in upper_allowed:
                reasons.append(
                    f"Branch {student.get('branch')} is not in eligible branches ({', '.join(sorted(upper_allowed))})."
                )

        min_cgpa = float(drive.get("min_cgpa", 0.0))
        if float(student.get("cgpa", 0.0)) < min_cgpa:
            reasons.append(
                f"CGPA {student.get('cgpa')} is below minimum required {min_cgpa}."
            )

        max_ab = int(drive.get("max_active_backlogs", 0))
        if int(student.get("active_backlogs", 0)) > max_ab:
            reasons.append(
                f"Active backlogs ({student.get('active_backlogs')}) exceed limit ({max_ab})."
            )

        max_tb = drive.get("max_total_backlogs")
        if max_tb is not None and int(student.get("total_backlogs", 0)) > int(max_tb):
            reasons.append(
                f"Total backlogs ({student.get('total_backlogs')}) exceed limit ({max_tb})."
            )

        if check_deadline:
            if drive.get("status") != "published":
                reasons.append("Drive is not currently open for applications.")
            deadline = drive.get("application_deadline")
            if deadline:
                try:
                    dl_dt = datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
                    if dl_dt.tzinfo is None:
                        dl_dt = dl_dt.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) > dl_dt:
                        reasons.append("Application deadline has passed.")
                except ValueError:
                    pass

        return {
            "eligible": len(reasons) == 0,
            "reasons": reasons,
            "checked_at": utc_now_iso(),
        }

    def list_eligible_drives_for_student(
        self, college_id: str, student: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Return only published/open/active drives for which the student meets eligibility."""
        drives = self.list_drives(college_id)
        apps = {
            a["drive_id"]: a
            for a in self.repos.applications.list(
                college_id, {"student_id": student["id"]}, order_by=None
            )
        }
        assessments = {
            a["drive_id"]: a
            for a in self.repos.ai_assessments.list(
                college_id, {"student_id": student["id"]}, order_by=None
            )
        }
        visible: list[dict[str, Any]] = []
        for d in drives:
            if d["status"] not in {"published", "applications_closed", "completed"}:
                continue
            elig = self.evaluate_student_eligibility(college_id, d, student)
            app = apps.get(d["id"])
            if not elig["eligible"] and not app:
                continue
            item = dict(d)
            item["eligibility"] = elig
            item["application"] = app
            item["ai_assessment"] = assessments.get(d["id"])
            if not item.get("required_documents"):
                jd_obj = self.repos.jds.get(college_id, d["jd_id"])
                if jd_obj:
                    item["required_documents"] = jd_obj.get("required_documents") or []
            if app:
                item["submitted_documents"] = self.repos.app_documents.list(
                    college_id, {"application_id": app["id"]}, order_by="uploaded_at", desc=False
                )
            else:
                item["submitted_documents"] = []
            visible.append(item)
        return visible

    def ensure_synced_drive_for_jd(
        self,
        college_id: str,
        jd: dict[str, Any],
        *,
        created_by: str | None = None,
    ) -> dict[str, Any] | None:
        """Ensure a synchronized placement drive exists for the JD, defaulting to all active batches when branch-targeted."""
        existing = self.repos.drives.list(
            college_id, {"jd_id": jd["id"]}, order_by="created_at", desc=True
        )
        if existing:
            synced = self.sync_drives_from_jd(
                college_id, jd, create_if_missing=False, created_by=created_by
            )
            return synced[0] if synced else existing[0]
        batch_ids = jd.get("eligible_batch_ids") or [
            b["id"]
            for b in self.repos.batches.list(
                college_id, {"status": "active"}, order_by=None
            )
        ]
        if not batch_ids:
            return None
        target_status = "published" if jd.get("status") == "published" else "draft"
        return self.create_drive(
            college_id,
            {
                "company_id": jd["company_id"],
                "jd_id": jd["id"],
                "drive_name": f"{jd['title']} Campus Drive",
                "batch_ids": batch_ids,
                "branches": jd.get("eligible_branches") or [],
                "min_cgpa": jd.get("min_cgpa", 0.0),
                "max_active_backlogs": jd.get("max_active_backlogs", 0),
                "max_total_backlogs": jd.get("max_total_backlogs"),
                "openings_count": jd.get("target_candidates_count"),
                "application_deadline": jd.get("submission_deadline"),
                "required_documents": jd.get("required_documents") or [],
                "min_ats_relevance_score": jd.get("min_ats_relevance_score", 50.0),
                "status": target_status,
            },
            created_by=created_by,
        )

    def sync_drives_from_jd(
        self,
        college_id: str,
        jd: dict[str, Any],
        *,
        create_if_missing: bool = False,
        created_by: str | None = None,
    ) -> list[dict[str, Any]]:
        """Synchronize linked placement drives whenever a JD is updated."""
        linked = self.repos.drives.list(
            college_id, {"jd_id": jd["id"]}, order_by="created_at", desc=True
        )
        if not linked:
            if create_if_missing:
                dr = self.ensure_synced_drive_for_jd(
                    college_id, jd, created_by=created_by
                )
                return [dr] if dr else []
            return []

        synced: list[dict[str, Any]] = []
        for dr in linked:
            if dr.get("status") in {"completed", "cancelled", "archived"}:
                continue
            payload: dict[str, Any] = {
                "required_documents": jd.get("required_documents") or [],
                "min_cgpa": jd.get("min_cgpa", dr.get("min_cgpa", 0.0)),
                "max_active_backlogs": jd.get(
                    "max_active_backlogs", dr.get("max_active_backlogs", 0)
                ),
                "max_total_backlogs": jd.get("max_total_backlogs"),
                "min_ats_relevance_score": jd.get(
                    "min_ats_relevance_score", dr.get("min_ats_relevance_score", 50.0)
                ),
            }
            if jd.get("submission_deadline") is not None:
                payload["application_deadline"] = jd.get("submission_deadline")
            if jd.get("target_candidates_count") is not None:
                payload["openings_count"] = jd.get("target_candidates_count")
            if jd.get("eligible_batch_ids"):
                payload["batch_ids"] = jd["eligible_batch_ids"]
            if jd.get("eligible_branches") is not None:
                payload["branches"] = jd["eligible_branches"]
            if jd.get("status") == "published" and dr.get("status") == "draft":
                payload["status"] = "published"
            elif jd.get("status") in {"unpublished", "archived"} and dr.get("status") == "published":
                payload["status"] = "unpublished"
            synced.append(self.update_drive(college_id, dr["id"], payload))
        return synced

    def _notify_selected_candidates_of_schedule(
        self, college_id: str, drive_id: str
    ) -> int:
        """Notify ONLY selected/shortlisted candidates when drive date, reporting time, or venue is set."""
        drive = self.get_drive(college_id, drive_id)
        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_id}, order_by=None
        )
        selected_ids = {
            a["student_id"]
            for a in apps
            if a.get("status")
            in {
                "selected",
                "admin_shortlisted",
                "offer_received",
                "offer_accepted",
                "joined",
            }
        }
        placements = self.repos.placements.list(
            college_id, {"drive_id": drive_id}, order_by=None
        )
        for p in placements:
            if p.get("offer_status") not in {"withdrawn", "offer_declined"}:
                selected_ids.add(p["student_id"])

        if not selected_ids or not self.notification_service:
            return 0

        students = {
            s["id"]: s
            for s in self.repos.students.list(college_id, order_by=None)
        }
        d_date = drive.get("drive_date") or "TBA"
        d_time = drive.get("reporting_time") or "TBA"
        d_venue = drive.get("venue_or_link") or "TBA"
        dedup = f"drive_schedule:{drive_id}:{d_date}:{d_time}:{d_venue}"
        notified = 0
        for sid in selected_ids:
            st = students.get(sid)
            if not st:
                continue
            self.notification_service.notify_student(
                college_id,
                st,
                category="drive_schedule",
                title=f"Drive Schedule Confirmed: {drive['company_name']} — {drive['drive_name']}",
                message=(
                    f"Congratulations! Your drive schedule for {drive['drive_name']} is confirmed: "
                    f"Date: {d_date}, Time: {d_time}, Venue/Link: {d_venue}."
                ),
                dedup_key=dedup,
            )
            notified += 1
        return notified

    def _notify_eligible_students_of_drive(
        self, college_id: str, drive_id: str
    ) -> None:
        if not self.notification_service:
            return
        drive = self.get_drive(college_id, drive_id)
        req_docs = drive.get("required_documents") or (drive.get("jd") or {}).get("required_documents") or []
        docs_summary = ""
        if req_docs:
            docs_summary = " Required documents: " + ", ".join(
                f"{d['field_name']} ({d['file_type']})" for d in req_docs
            ) + "."
        students = self.repos.students.list(
            college_id, {"status": "active"}, order_by=None
        )
        for st in students:
            elig = self.evaluate_student_eligibility(college_id, drive, st)
            if elig["eligible"]:
                self.notification_service.notify_student(
                    college_id,
                    st,
                    category="new_drive",
                    title=f"New Eligible Drive: {drive['company_name']} — {drive['drive_name']}",
                    message=(
                        f"You are eligible for {drive['drive_name']} ({drive['jd_title']}). "
                        f"Submit before {drive.get('application_deadline') or 'the deadline'}.{docs_summary}"
                    ),
                    dedup_key=f"drive_published:{drive_id}",
                )
