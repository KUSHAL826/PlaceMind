"""Applications, dynamic document submissions, and human-in-the-loop shortlisting service."""

from __future__ import annotations

import hashlib
from typing import Any

from app.ai.document_extractor import ExtractionError, extract_resume_text
from app.ai.embeddings.semantic import SemanticMatcher
from app.repositories import (
    DuplicateRecordError,
    RepositoryRegistry,
    StorageStore,
    utc_now_iso,
)
from app.security import (
    FileValidationError,
    validate_typed_student_document,
    verify_ats_score,
)
from app.services.batch_service import ServiceError


class ApplicationService:
    """Manages student drive applications, dynamic JD document uploads, and shortlisting."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        drive_service: Any,
        notification_service: Any = None,
        storage: StorageStore | None = None,
        gateway: Any = None,
        ai_service: Any = None,
    ) -> None:
        self.repos = repos
        self.drive_service = drive_service
        self.notification_service = notification_service
        self.storage = storage
        self.gateway = gateway
        self.ai_service = ai_service

    def set_ai_service(self, ai_service: Any) -> None:
        self.ai_service = ai_service

    def apply_to_drive(
        self,
        college_id: str,
        student_id: str,
        drive_id: str,
        resume_id: str | None = None,
        uploaded_files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> dict[str, Any]:
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)
        drive = self.drive_service.get_drive(college_id, drive_id)

        existing = self.repos.applications.find_one(
            college_id, {"drive_id": drive_id, "student_id": student_id}
        )
        if existing:
            raise ServiceError("You have already applied to this placement drive.", 409)

        elig = self.drive_service.evaluate_student_eligibility(
            college_id, drive, student, check_deadline=True
        )
        if not elig["eligible"]:
            raise ServiceError(
                "You are not eligible to apply: " + "; ".join(elig["reasons"]),
                403,
            )

        req_docs = (
            drive.get("required_documents")
            or (drive.get("jd") or {}).get("required_documents")
            or []
        )
        files_map = uploaded_files or {}
        validated_uploads: list[tuple[dict[str, Any], Any, str]] = []
        handled_keys: set[str] = set()
        for req in req_docs:
            fname_key = req["field_name"]
            handled_keys.add(fname_key)
            provided = files_map.get(fname_key)
            if not provided:
                if req.get("required", True):
                    raise ServiceError(
                        f"Missing required document '{fname_key}' ({req['file_type']}).",
                        400,
                    )
                continue
            filename, content, declared_mime = provided
            try:
                validated = validate_typed_student_document(
                    filename, content, req["file_type"], declared_mime
                )
            except FileValidationError as exc:
                raise ServiceError(f"{fname_key}: {exc}", 400) from exc

            extracted_text = ""
            if req["file_type"] in {"pdf", "word"}:
                try:
                    ext = extract_resume_text(validated.content, validated.mime_type)
                    extracted_text = ext.text
                except ExtractionError as exc:
                    raise ServiceError(f"{fname_key}: {exc}", 400) from exc
            elif req["file_type"] == "csv":
                extracted_text = validated.content.decode("utf-8-sig", errors="ignore")[:10000]
            validated_uploads.append((req, validated, extracted_text))

        # Support direct job-specific resume upload even if the JD had no custom required_documents
        for extra_key in ("Resume", "job_resume", "resume_file"):
            if extra_key in handled_keys or extra_key not in files_map:
                continue
            filename, content, declared_mime = files_map[extra_key]
            ftype = "word" if filename.lower().endswith((".doc", ".docx")) else "pdf"
            try:
                validated = validate_typed_student_document(
                    filename, content, ftype, declared_mime
                )
                ext = extract_resume_text(validated.content, validated.mime_type)
            except (FileValidationError, ExtractionError) as exc:
                raise ServiceError(f"Resume: {exc}", 400) from exc
            validated_uploads.append(
                (
                    {
                        "field_name": "Resume",
                        "file_type": ftype,
                        "required": True,
                        "use_for_ats": True,
                    },
                    validated,
                    ext.text,
                )
            )
            break

        selected_resume_id = resume_id
        if selected_resume_id:
            res = self.repos.resumes.get(college_id, selected_resume_id)
            if not res or res["student_id"] != student_id:
                raise ServiceError("Selected resume does not belong to you.", 403)
        else:
            resumes = self.repos.resumes.list(
                college_id, {"student_id": student_id}, order_by="uploaded_at", desc=True
            )
            primary = next((r for r in resumes if r.get("is_primary")), None) or (
                resumes[0] if resumes else None
            )
            selected_resume_id = primary["id"] if primary else None

        if not validated_uploads and not selected_resume_id:
            raise ServiceError(
                "Please upload your resume (PDF or DOCX) for this job application.",
                400,
            )

        try:
            app_row = self.repos.applications.create(
                college_id,
                {
                    "drive_id": drive_id,
                    "student_id": student_id,
                    "resume_id": selected_resume_id,
                    "eligibility_snapshot": elig,
                    "is_eligible": True,
                    "status": "applied",
                    "ai_recommended": False,
                    "admin_override": False,
                    "override_reason": "",
                    "applied_at": utc_now_iso(),
                },
            )
        except DuplicateRecordError as exc:
            raise ServiceError("Duplicate application.", 409) from exc

        saved_docs: list[dict[str, Any]] = []
        for req, validated, extracted_text in validated_uploads:
            if not self.storage:
                raise ServiceError("Storage backend not configured.", 500)
            safe_field = "".join(c if c.isalnum() else "_" for c in req["field_name"])[:24]
            path = (
                f"{college_id[:8]}/{drive_id[:8]}/{student_id[:8]}/"
                f"{safe_field}_{validated.sha256[:8]}_{validated.filename}"
            )
            self.storage.upload(
                "application-documents", path, validated.content, validated.mime_type
            )
            doc_rec = self.repos.app_documents.create(
                college_id,
                {
                    "application_id": app_row["id"],
                    "drive_id": drive_id,
                    "student_id": student_id,
                    "field_name": req["field_name"],
                    "expected_type": req["file_type"],
                    "file_name": validated.filename,
                    "storage_bucket": "application-documents",
                    "storage_path": path,
                    "mime_type": validated.mime_type,
                    "file_size_bytes": validated.size_bytes,
                    "sha256_hash": validated.sha256,
                    "extracted_text": extracted_text,
                    "uploaded_at": utc_now_iso(),
                },
            )
            saved_docs.append(doc_rec)
            # Immediately embed text-extractable job documents on upload & reuse in admin search/shortlisting
            if self.gateway and extracted_text.strip():
                try:
                    SemanticMatcher(self.repos, self.gateway).get_or_create_embedding(
                        college_id,
                        entity_type="resume",
                        entity_id=doc_rec["id"],
                        text=extracted_text,
                    )
                except Exception:
                    pass

        # Immediately compute & cryptographically sign this student's ATS score for the applied job
        precomputed_assessment = None
        if self.ai_service:
            try:
                precomputed_assessment = self.ai_service.run_ats_for_candidate(
                    college_id,
                    drive_id=drive_id,
                    student_id=student_id,
                    application_id=app_row["id"],
                    resume_id=selected_resume_id,
                    computed_stage="student_application",
                )
                refreshed = self.repos.applications.get(college_id, app_row["id"])
                if refreshed:
                    app_row = refreshed
            except Exception:
                precomputed_assessment = None

        app_row["submitted_documents"] = saved_docs
        if precomputed_assessment:
            app_row["ats_score"] = precomputed_assessment.get("ats_score")
        return app_row

    def download_application_document(
        self,
        college_id: str,
        doc_id: str,
        *,
        requester_role: str,
        requester_id: str,
    ) -> tuple[dict[str, Any], bytes]:
        doc = self.repos.app_documents.get(college_id, doc_id)
        if not doc:
            raise ServiceError("Submitted document not found.", 404)
        if requester_role == "student" and doc["student_id"] != requester_id:
            raise ServiceError("Forbidden: you can only access your own submitted documents.", 403)
        if not self.storage:
            raise ServiceError("Storage backend not configured.", 500)
        data = self.storage.download(doc["storage_bucket"], doc["storage_path"])
        return doc, data

    def list_applications(
        self,
        college_id: str,
        *,
        drive_id: str | None = None,
        batch_id: str | None = None,
        branch: str | None = None,
        status: str | None = None,
        min_cgpa: float | None = None,
        search: str = "",
    ) -> list[dict[str, Any]]:
        filters: dict[str, Any] = {}
        if drive_id:
            filters["drive_id"] = drive_id
        if status:
            filters["status"] = status

        apps = self.repos.applications.list(
            college_id, filters, order_by="applied_at", desc=True
        )
        students = {
            s["id"]: s for s in self.repos.students.list(college_id, order_by=None)
        }
        batches = {
            b["id"]: b["name"]
            for b in self.repos.batches.list(college_id, order_by=None)
        }
        drives = {
            d["id"]: d for d in self.repos.drives.list(college_id, order_by=None)
        }
        companies = {
            c["id"]: c["name"]
            for c in self.repos.companies.list(college_id, order_by=None)
        }
        assessments = {
            (a["drive_id"], a["student_id"]): a
            for a in self.repos.ai_assessments.list(college_id, order_by=None)
        }
        analyses_by_resume = {
            ra["resume_id"]: ra
            for ra in self.repos.resume_analyses.list(
                college_id, order_by="created_at", desc=False
            )
        }

        q = search.strip().lower()
        upper_branch = branch.strip().upper() if branch else ""
        enriched: list[dict[str, Any]] = []
        for a in apps:
            st = students.get(a["student_id"])
            if not st:
                continue
            if batch_id and st.get("batch_id") != batch_id:
                continue
            if upper_branch and str(st.get("branch", "")).upper() != upper_branch:
                continue
            if min_cgpa is not None and float(st.get("cgpa", 0)) < float(min_cgpa):
                continue

            dr = drives.get(a["drive_id"], {})
            comp_name = companies.get(dr.get("company_id", ""), "")
            if q and q not in (
                f"{st['usn']} {st['full_name']} {st['email']} {st['branch']} {dr.get('drive_name', '')} {comp_name}"
            ).lower():
                continue

            ai = assessments.get((a["drive_id"], a["student_id"]))
            qa = analyses_by_resume.get(a.get("resume_id") or "")
            enriched.append(
                {
                    **a,
                    "student_usn": st["usn"],
                    "student_name": st["full_name"],
                    "student_email": st["email"],
                    "batch_id": st["batch_id"],
                    "batch_name": batches.get(st["batch_id"], ""),
                    "branch": st["branch"],
                    "cgpa": st["cgpa"],
                    "active_backlogs": st["active_backlogs"],
                    "skills": st.get("skills", []),
                    "drive_name": dr.get("drive_name", ""),
                    "company_name": comp_name,
                    "ats_score": ai["ats_score"] if ai else None,
                    "score_verified": verify_ats_score(ai, college_id=college_id) if ai else False,
                    "score_source": (ai.get("model_metadata") or {}).get("score_source", "") if ai else "",
                    "resume_quality_score": qa["quality_score"] if qa else None,
                    "matching_skills": ai.get("matching_skills", []) if ai else [],
                    "missing_skills": ai.get("missing_skills", []) if ai else [],
                }
            )
        return enriched

    def get_shortlist_workspace(
        self, college_id: str, drive_id: str, *, top_n: int | None = None
    ) -> dict[str, Any]:
        drive = self.drive_service.get_drive(college_id, drive_id)
        apps = self.list_applications(college_id, drive_id=drive_id)

        # Rank deterministically by ATS score desc, resume quality desc, CGPA desc
        apps.sort(
            key=lambda x: (
                float(x["ats_score"] if x["ats_score"] is not None else -1),
                float(
                    x["resume_quality_score"]
                    if x["resume_quality_score"] is not None
                    else -1
                ),
                float(x.get("cgpa") or 0),
            ),
            reverse=True,
        )
        for idx, item in enumerate(apps, start=1):
            item["rank"] = idx

        all_students = self.repos.students.list(
            college_id, {"status": "active"}, order_by=None
        )
        eligible_total = 0
        ineligible_total = 0
        for st in all_students:
            if self.drive_service.evaluate_student_eligibility(
                college_id, drive, st
            )["eligible"]:
                eligible_total += 1
            else:
                ineligible_total += 1

        if top_n is not None and top_n > 0:
            for item in apps:
                is_rec = item["rank"] <= top_n
                self.repos.applications.update_by_id(
                    college_id,
                    item["id"],
                    {
                        "ai_recommended": is_rec,
                        "status": (
                            "ai_shortlist_recommended"
                            if is_rec and item["status"] in {"applied", "under_screening"}
                            else item["status"]
                        ),
                    },
                )
                item["ai_recommended"] = is_rec

        return {
            "drive": drive,
            "summary": {
                "total_applicants": len(apps),
                "eligible_students_pool": eligible_total,
                "ineligible_students_pool": ineligible_total,
                "admin_shortlisted": sum(
                    1 for a in apps if a["status"] == "admin_shortlisted"
                ),
                "ai_recommended": sum(1 for a in apps if a.get("ai_recommended")),
            },
            "candidates": apps,
        }

    def update_candidate_shortlist(
        self,
        college_id: str,
        application_id: str,
        *,
        decision: str,
        override_reason: str = "",
        admin_id: str | None = None,
    ) -> dict[str, Any]:
        app = self.repos.applications.get(college_id, application_id)
        if not app:
            raise ServiceError("Application not found.", 404)
        if decision not in {"admin_shortlisted", "not_shortlisted"}:
            raise ServiceError(
                "Shortlist decision must be 'admin_shortlisted' or 'not_shortlisted'."
            )
        is_override = (
            decision == "admin_shortlisted" and not app.get("ai_recommended")
        ) or (decision == "not_shortlisted" and bool(app.get("ai_recommended")))
        if is_override and not override_reason.strip():
            raise ServiceError(
                "An override reason is required when manually overriding AI recommendation."
            )
        updated = self.repos.applications.update_by_id(
            college_id,
            application_id,
            {
                "status": decision,
                "admin_override": is_override,
                "override_reason": override_reason.strip(),
                "shortlisted_at": utc_now_iso(),
                "shortlisted_by": admin_id,
            },
        )
        return updated or app

    def publish_shortlist(
        self,
        college_id: str,
        drive_id: str,
        *,
        shortlisted_application_ids: list[str],
        override_reasons: dict[str, str] | None = None,
        admin_id: str | None = None,
    ) -> dict[str, Any]:
        """Finalize and publish shortlist (AI never publishes official decisions independently)."""
        drive = self.drive_service.get_drive(college_id, drive_id)
        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_id}, order_by=None
        )
        selected_set = set(shortlisted_application_ids)
        reasons_map = override_reasons or {}

        shortlisted_count = 0
        not_shortlisted_count = 0
        for app in apps:
            if app["status"] == "withdrawn":
                continue
            target_status = (
                "admin_shortlisted"
                if app["id"] in selected_set
                else "not_shortlisted"
            )
            is_override = (
                target_status == "admin_shortlisted" and not app.get("ai_recommended")
            ) or (
                target_status == "not_shortlisted" and bool(app.get("ai_recommended"))
            )
            self.repos.applications.update_by_id(
                college_id,
                app["id"],
                {
                    "status": target_status,
                    "admin_override": is_override,
                    "override_reason": str(
                        reasons_map.get(app["id"], app.get("override_reason", ""))
                    ).strip(),
                    "shortlisted_at": utc_now_iso(),
                    "shortlisted_by": admin_id,
                },
            )
            if target_status == "admin_shortlisted":
                shortlisted_count += 1
            else:
                not_shortlisted_count += 1

            if self.notification_service:
                st = self.repos.students.get(college_id, app["student_id"])
                if st:
                    title = (
                        f"Shortlisted: {drive['company_name']} — {drive['drive_name']}"
                        if target_status == "admin_shortlisted"
                        else f"Application Update: {drive['company_name']} — {drive['drive_name']}"
                    )
                    msg = (
                        "Congratulations! You have been shortlisted for the upcoming rounds. Check your Interview Prep & Schedule."
                        if target_status == "admin_shortlisted"
                        else "You were not shortlisted for this drive. View your private ATS compatibility & skill-gap feedback in your portal."
                    )
                    self.notification_service.notify_student(
                        college_id,
                        st,
                        category="shortlist",
                        title=title,
                        message=msg,
                        dedup_key=f"shortlist:{drive_id}:{target_status}",
                    )

        return {
            "drive_id": drive_id,
            "shortlisted_count": shortlisted_count,
            "not_shortlisted_count": not_shortlisted_count,
        }
