"""Complete Job Description CRUD, version history, and drive separation."""

from __future__ import annotations

from typing import Any

from app.repositories import RepositoryRegistry, StorageStore
from app.security import html_to_plain_text, sanitize_html, validate_drive_document
from app.services.batch_service import ServiceError


VALID_DOC_TYPES = {"pdf", "word", "csv", "image"}


def _parse_str_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str):
        return [x.strip() for x in val.split(",") if x.strip()]
    return []


def _validate_required_documents(raw: Any) -> list[dict[str, Any]]:
    if raw is None or raw == "":
        return []
    if not isinstance(raw, list):
        raise ServiceError("Required documents must be a list of document fields.")
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ServiceError("Each required document entry must be an object.")
        name = str(item.get("field_name") or "").strip()
        if not name:
            raise ServiceError("Document field name is required.")
        key = name.lower()
        if key in seen:
            raise ServiceError(f"Duplicate required document field '{name}'.")
        seen.add(key)
        ftype = str(item.get("file_type") or "pdf").strip().lower()
        if ftype not in VALID_DOC_TYPES:
            raise ServiceError(
                f"Invalid file type '{ftype}' for '{name}'. Allowed: pdf, word, csv, image."
            )
        default_ats = ftype in {"pdf", "word", "csv"}
        cleaned.append(
            {
                "field_name": name,
                "file_type": ftype,
                "required": bool(item.get("required", True)),
                "use_for_ats": bool(
                    item["use_for_ats"] if "use_for_ats" in item else default_ats
                ),
            }
        )
    return cleaned


class JDService:
    """Admin-managed JD lifecycle: create, edit/update in place, version history, publish, archive, duplicate, delete."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        storage: StorageStore | None = None,
        notification_service: Any = None,
        faiss_manager: Any = None,
        drive_service: Any = None,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.notification_service = notification_service
        self.faiss_manager = faiss_manager
        self.drive_service = drive_service

    def set_drive_service(self, drive_service: Any) -> None:
        self.drive_service = drive_service

    def _validate_jd(
        self, college_id: str, payload: dict[str, Any], *, partial: bool = False
    ) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}

        if not partial or "company_id" in payload:
            cid = str(payload.get("company_id") or "").strip()
            if not cid:
                raise ServiceError("Company selection is mandatory.")
            if not self.repos.companies.get(college_id, cid):
                raise ServiceError("Selected company does not exist.", 404)
            cleaned["company_id"] = cid

        if not partial or "title" in payload:
            title = str(payload.get("title") or "").strip()
            if not title:
                raise ServiceError("Job title is mandatory.")
            cleaned["title"] = title

        if not partial or "role_name" in payload:
            role = str(
                payload.get("role_name") or payload.get("title") or ""
            ).strip()
            if not role:
                raise ServiceError("Job role is mandatory.")
            cleaned["role_name"] = role

        if (
            not partial
            or "description_html" in payload
            or "description_text" in payload
        ):
            raw_html = str(payload.get("description_html") or "").strip()
            raw_text = str(payload.get("description_text") or "").strip()
            if raw_html:
                safe_html = sanitize_html(raw_html)
                plain = raw_text or html_to_plain_text(safe_html)
            else:
                plain = raw_text
                safe_html = sanitize_html(
                    "".join(f"<p>{line}</p>" for line in plain.splitlines() if line.strip())
                )
            if not partial and not plain:
                raise ServiceError("JD description is mandatory.")
            cleaned["description_html"] = safe_html
            cleaned["description_text"] = plain

        for txt_field in (
            "responsibilities",
            "educational_qualifications",
            "package_ctc",
            "internship_stipend",
            "internship_duration",
            "additional_requirements",
        ):
            if txt_field in payload:
                cleaned[txt_field] = str(payload.get(txt_field) or "").strip()

        for list_field in ("required_skills", "preferred_skills"):
            if list_field in payload:
                cleaned[list_field] = _parse_str_list(payload[list_field])

        if "eligible_branches" in payload:
            cleaned["eligible_branches"] = list(
                dict.fromkeys(
                    b.strip().upper()
                    for b in _parse_str_list(payload["eligible_branches"])
                    if b.strip()
                )
            )

        if "eligible_batch_ids" in payload:
            batch_ids = _parse_str_list(payload["eligible_batch_ids"])
            for bid in batch_ids:
                if not self.repos.batches.get(college_id, bid):
                    raise ServiceError(f"Referenced batch '{bid}' not found.", 404)
            cleaned["eligible_batch_ids"] = batch_ids

        if "min_cgpa" in payload:
            try:
                cgpa = round(float(payload.get("min_cgpa") or 0.0), 2)
            except (TypeError, ValueError) as exc:
                raise ServiceError("Minimum CGPA must be a number.") from exc
            if cgpa < 0 or cgpa > 10:
                raise ServiceError("Minimum CGPA must be between 0 and 10.")
            cleaned["min_cgpa"] = cgpa

        if "max_active_backlogs" in payload:
            try:
                ab = int(payload.get("max_active_backlogs") or 0)
            except (TypeError, ValueError) as exc:
                raise ServiceError("Maximum active backlogs must be an integer.") from exc
            if ab < 0:
                raise ServiceError("Maximum active backlogs cannot be negative.")
            cleaned["max_active_backlogs"] = ab

        if "max_total_backlogs" in payload:
            raw_tb = payload.get("max_total_backlogs")
            if raw_tb in (None, ""):
                cleaned["max_total_backlogs"] = None
            else:
                try:
                    tb = int(raw_tb)
                except (TypeError, ValueError) as exc:
                    raise ServiceError("Total backlog criteria must be an integer.") from exc
                if tb < 0:
                    raise ServiceError("Total backlog criteria cannot be negative.")
                cleaned["max_total_backlogs"] = tb

        if "graduation_year" in payload:
            raw_gy = payload.get("graduation_year")
            if raw_gy in (None, ""):
                cleaned["graduation_year"] = None
            else:
                try:
                    cleaned["graduation_year"] = int(raw_gy)
                except (TypeError, ValueError) as exc:
                    raise ServiceError("Graduation year must be an integer.") from exc

        if "employment_type" in payload:
            et = str(payload.get("employment_type") or "Full-time").strip()
            cleaned["employment_type"] = et

        if "opportunity_category" in payload:
            oc = str(payload.get("opportunity_category") or "Permanent job").strip()
            cleaned["opportunity_category"] = oc

        if "required_documents" in payload:
            cleaned["required_documents"] = _validate_required_documents(
                payload.get("required_documents")
            )
        elif not partial:
            cleaned["required_documents"] = []

        if "submission_deadline" in payload:
            dl = str(payload.get("submission_deadline") or "").strip()
            cleaned["submission_deadline"] = dl or None

        if "target_candidates_count" in payload:
            raw_tc = payload.get("target_candidates_count")
            if raw_tc in (None, ""):
                cleaned["target_candidates_count"] = None
            else:
                try:
                    tc = int(raw_tc)
                except (TypeError, ValueError) as exc:
                    raise ServiceError("Target candidates count must be an integer.") from exc
                if tc < 1:
                    raise ServiceError("Target candidates count must be at least 1.")
                cleaned["target_candidates_count"] = tc

        if "min_ats_relevance_score" in payload:
            try:
                rel = float(payload.get("min_ats_relevance_score") or 50.0)
            except (TypeError, ValueError) as exc:
                raise ServiceError("Minimum ATS relevance score must be numeric.") from exc
            if rel < 0 or rel > 100:
                raise ServiceError("Minimum ATS relevance score must be between 0 and 100.")
            cleaned["min_ats_relevance_score"] = round(rel, 2)
        elif not partial:
            cleaned["min_ats_relevance_score"] = 50.0

        if "status" in payload:
            st = str(payload["status"]).strip().lower()
            if st not in {"draft", "published", "unpublished", "archived"}:
                raise ServiceError("Invalid JD status.")
            cleaned["status"] = st
        elif not partial:
            cleaned["status"] = "draft"

        return cleaned

    def _record_version(
        self,
        college_id: str,
        jd: dict[str, Any],
        version_number: int,
        summary: str,
        changed_by: str | None,
    ) -> None:
        self.repos.jd_versions.create(
            college_id,
            {
                "jd_id": jd["id"],
                "version_number": version_number,
                "snapshot": jd,
                "change_summary": summary,
                "changed_by": changed_by,
            },
        )

    def _enrich_jds(
        self, college_id: str, jds: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        companies = {
            c["id"]: c["name"]
            for c in self.repos.companies.list(college_id, order_by=None)
        }
        batches = {
            b["id"]: b["name"]
            for b in self.repos.batches.list(college_id, order_by=None)
        }
        drives = self.repos.drives.list(college_id, order_by=None)
        drive_counts: dict[str, int] = {}
        for d in drives:
            drive_counts[d["jd_id"]] = drive_counts.get(d["jd_id"], 0) + 1

        enriched: list[dict[str, Any]] = []
        for jd in jds:
            item = dict(jd)
            item["company_name"] = companies.get(jd["company_id"], "")
            item["eligible_batch_names"] = [
                batches[bid]
                for bid in (jd.get("eligible_batch_ids") or [])
                if bid in batches
            ]
            item["drive_count"] = drive_counts.get(jd["id"], 0)
            enriched.append(item)
        return enriched

    def list_jds(
        self,
        college_id: str,
        *,
        company_id: str | None = None,
        status: str | None = None,
        batch_id: str | None = None,
        branch: str | None = None,
        employment_type: str | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if company_id:
            filters["company_id"] = company_id
        if status in {"draft", "published", "unpublished", "archived"}:
            filters["status"] = status
        if employment_type:
            filters["employment_type"] = employment_type

        rows = self.repos.jds.list(
            college_id, filters, order_by="updated_at", desc=True
        )
        enriched = self._enrich_jds(college_id, rows)
        q = search.strip().lower()
        upper_branch = branch.strip().upper() if branch else ""

        filtered: list[dict[str, Any]] = []
        for item in enriched:
            if batch_id and batch_id not in (item.get("eligible_batch_ids") or []):
                continue
            if upper_branch and upper_branch not in [
                str(b).upper() for b in (item.get("eligible_branches") or [])
            ]:
                continue
            if q and q not in (
                f"{item['title']} {item['role_name']} {item.get('company_name', '')} {item.get('description_text', '')}"
            ).lower():
                continue
            filtered.append(item)
        return filtered

    def get_jd(self, college_id: str, jd_id: str) -> dict[str, Any]:
        jd = self.repos.jds.get(college_id, jd_id)
        if not jd:
            raise ServiceError("Job description not found.", 404)
        enriched = self._enrich_jds(college_id, [jd])[0]
        enriched["versions"] = self.repos.jd_versions.list(
            college_id, {"jd_id": jd_id}, order_by="version_number", desc=True
        )
        return enriched

    def create_jd(
        self, college_id: str, payload: dict[str, Any], created_by: str | None = None
    ) -> dict[str, Any]:
        cleaned = self._validate_jd(college_id, payload, partial=False)
        cleaned["current_version"] = 1
        cleaned["created_by"] = created_by
        created = self.repos.jds.create(college_id, cleaned)
        self._record_version(
            college_id, created, 1, "Initial JD creation", created_by
        )
        self._index_jd_vectors(college_id, created)
        if payload.get("sync_drive") and self.drive_service:
            self.drive_service.ensure_synced_drive_for_jd(
                college_id, created, created_by=created_by
            )
        return self.get_jd(college_id, created["id"])

    def update_jd(
        self,
        college_id: str,
        jd_id: str,
        payload: dict[str, Any],
        *,
        changed_by: str | None = None,
        change_summary: str = "Updated JD details",
    ) -> dict[str, Any]:
        existing = self.repos.jds.get(college_id, jd_id)
        if not existing:
            raise ServiceError("Job description not found.", 404)
        cleaned = self._validate_jd(college_id, payload, partial=True)
        new_version = int(existing.get("current_version", 1)) + 1
        cleaned["current_version"] = new_version

        updated = self.repos.jds.update_by_id(college_id, jd_id, cleaned)
        if not updated:
            raise ServiceError("Job description not found.", 404)
        self._record_version(
            college_id, updated, new_version, change_summary, changed_by
        )
        self._index_jd_vectors(college_id, updated)

        if self.drive_service:
            self.drive_service.sync_drives_from_jd(
                college_id,
                updated,
                create_if_missing=bool(payload.get("sync_drive")),
                created_by=changed_by,
            )

        # Notify applicants if a published JD changed materially
        material_keys = {
            "title",
            "role_name",
            "description_html",
            "description_text",
            "min_cgpa",
            "max_active_backlogs",
            "eligible_branches",
            "package_ctc",
            "internship_stipend",
        }
        if existing.get("status") == "published" and material_keys.intersection(cleaned.keys()):
            self._notify_affected_students(college_id, updated)

        return self.get_jd(college_id, jd_id)

    def _index_jd_vectors(self, college_id: str, jd: dict[str, Any]) -> None:
        if not self.faiss_manager:
            return
        text = (
            f"{jd.get('title', '')} {jd.get('role_name', '')}\n"
            f"Required Skills: {', '.join(jd.get('required_skills', []))}\n"
            f"Preferred Skills: {', '.join(jd.get('preferred_skills', []))}\n"
            f"{jd.get('description_text', '')}\n{jd.get('responsibilities', '')}"
        )
        try:
            self.faiss_manager.index_document(
                college_id=college_id,
                entity_type="job_description",
                entity_id=jd["id"],
                text=text,
                metadata={"company_id": jd.get("company_id", ""), "title": jd.get("title", "")},
            )
        except Exception:
            pass

    def _notify_affected_students(
        self, college_id: str, jd: dict[str, Any]
    ) -> None:
        if not self.notification_service:
            return
        drives = self.repos.drives.list(college_id, {"jd_id": jd["id"]}, order_by=None)
        if not drives:
            return
        drive_ids = [d["id"] for d in drives]
        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_ids}, order_by=None
        )
        student_ids = {a["student_id"] for a in apps}
        for sid in student_ids:
            st = self.repos.students.get(college_id, sid)
            if st:
                self.notification_service.notify_student(
                    college_id,
                    st,
                    category="jd_update",
                    title=f"JD Updated: {jd['title']}",
                    message=(
                        f"The job description for {jd['title']} (v{jd['current_version']}) has been updated by the placement cell."
                    ),
                    dedup_key=f"jd_update:{jd['id']}:v{jd['current_version']}",
                )

    def set_status(
        self,
        college_id: str,
        jd_id: str,
        status: str,
        changed_by: str | None = None,
    ) -> dict[str, Any]:
        if status not in {"draft", "published", "unpublished", "archived"}:
            raise ServiceError("Invalid JD status.")
        return self.update_jd(
            college_id,
            jd_id,
            {"status": status},
            changed_by=changed_by,
            change_summary=f"Changed status to {status}",
        )

    def duplicate_jd(
        self, college_id: str, jd_id: str, created_by: str | None = None
    ) -> dict[str, Any]:
        existing = self.repos.jds.get(college_id, jd_id)
        if not existing:
            raise ServiceError("Job description not found.", 404)
        copy_payload = dict(existing)
        for drop_key in ("id", "created_at", "updated_at", "current_version"):
            copy_payload.pop(drop_key, None)
        copy_payload["title"] = f"{existing['title']} (Copy)"
        copy_payload["status"] = "draft"
        return self.create_jd(college_id, copy_payload, created_by=created_by)

    def upload_jd_pdf(
        self, college_id: str, jd_id: str, filename: str, content: bytes
    ) -> dict[str, Any]:
        if not self.repos.jds.get(college_id, jd_id):
            raise ServiceError("Job description not found.", 404)
        if not self.storage:
            raise ServiceError("Storage backend not configured.", 500)
        validated = validate_drive_document(filename, content)
        path = f"{college_id}/jds/{jd_id}/{validated.filename}"
        self.storage.upload(
            "drive-documents", path, validated.content, validated.mime_type
        )
        self.repos.jds.update_by_id(college_id, jd_id, {"jd_pdf_path": path})
        return self.get_jd(college_id, jd_id)

    def delete_jd(
        self, college_id: str, jd_id: str, *, changed_by: str | None = None
    ) -> dict[str, Any]:
        existing = self.repos.jds.get(college_id, jd_id)
        if not existing:
            raise ServiceError("Job description not found.", 404)
        drive_refs = self.repos.drives.count(college_id, {"jd_id": jd_id})
        if drive_refs > 0:
            # Preserve historical integrity when referenced by drives
            archived = self.set_status(
                college_id, jd_id, "archived", changed_by=changed_by
            )
            return {
                "action": "archived",
                "message": "JD is referenced by placement drive(s) and was archived to preserve historical records.",
                "jd": archived,
            }
        self.repos.jds.delete_by_id(college_id, jd_id)
        return {"action": "deleted", "message": "Job description deleted."}
