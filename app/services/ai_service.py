"""AI orchestration service executing modular LangGraph workflows with isolation and tracking."""

from __future__ import annotations

from typing import Any

from app.ai.document_extractor import extract_resume_text
from app.ai.graphs import (
    build_ats_matching_graph,
    build_career_recommendation_graph,
    build_interview_prep_graph,
    build_resume_quality_graph,
)
from app.ai.llm.gemini_client import AIServiceError, LLMGateway
from app.repositories import RepositoryRegistry, StorageStore, utc_now_iso
from app.services.batch_service import ServiceError


class AIService:
    """Executes LangGraph AI pipelines and exposes private student feedback."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        storage: StorageStore,
        gateway: LLMGateway,
        drive_service: Any,
        job_service: Any,
        faiss_manager: Any = None,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.gateway = gateway
        self.drive_service = drive_service
        self.job_service = job_service
        self.faiss_manager = faiss_manager

    def _start_execution(
        self,
        college_id: str,
        *,
        workflow_name: str,
        entity_type: str,
        entity_id: str,
        input_hash: str = "",
    ) -> dict[str, Any]:
        return self.repos.ai_executions.create(
            college_id,
            {
                "workflow_name": workflow_name,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "input_hash": input_hash,
                "status": "running",
                "attempts": 1,
                "model_name": self.gateway.model_name,
                "started_at": utc_now_iso(),
            },
        )

    def run_resume_quality(
        self, college_id: str, student_id: str, resume_id: str
    ) -> dict[str, Any]:
        resume = self.repos.resumes.get(college_id, resume_id)
        if not resume or resume["student_id"] != student_id:
            raise ServiceError("Resume not found for student.", 404)

        layout_notes: list[str] = []
        if not resume.get("ocr_required"):
            try:
                raw = self.storage.download(
                    resume["storage_bucket"], resume["storage_path"]
                )
                layout_notes = extract_resume_text(raw, resume["mime_type"]).layout_notes
            except Exception:
                layout_notes = []

        exec_row = self._start_execution(
            college_id,
            workflow_name="resume_quality_graph",
            entity_type="resume",
            entity_id=resume_id,
            input_hash=resume.get("sha256_hash", ""),
        )
        graph = build_resume_quality_graph(self.repos, self.gateway)
        try:
            result = graph.invoke(
                {
                    "college_id": college_id,
                    "student_id": student_id,
                    "resume_id": resume_id,
                    "resume_sha256": resume.get("sha256_hash", ""),
                    "resume_text": resume.get("extracted_text", ""),
                    "ocr_required": bool(resume.get("ocr_required")),
                    "layout_notes": layout_notes,
                    "execution_id": exec_row["id"],
                }
            )
            return result.get("saved_analysis", {})
        except Exception as exc:
            self.repos.ai_executions.update_by_id(
                college_id,
                exec_row["id"],
                {
                    "status": "failed",
                    "error_message": str(exc),
                    "completed_at": utc_now_iso(),
                },
            )
            raise ServiceError(f"AI resume quality analysis failed: {exc}", 502) from exc

    def run_ats_for_candidate(
        self,
        college_id: str,
        *,
        drive_id: str,
        student_id: str,
        application_id: str | None = None,
        resume_id: str | None = None,
    ) -> dict[str, Any]:
        drive = self.drive_service.get_drive(college_id, drive_id)
        jd = drive.get("jd") or self.repos.jds.get(college_id, drive["jd_id"])
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)

        resume = None
        if resume_id:
            resume = self.repos.resumes.get(college_id, resume_id)
        if not resume:
            resumes = self.repos.resumes.list(
                college_id, {"student_id": student_id}, order_by="uploaded_at", desc=True
            )
            resume = next((r for r in resumes if r.get("is_primary")), None) or (
                resumes[0] if resumes else None
            )

        # Evaluate dynamic application documents, honoring admin's `use_for_ats` flags
        app_docs = self.repos.app_documents.list(
            college_id,
            {"drive_id": drive_id, "student_id": student_id},
            order_by="uploaded_at",
            desc=False,
        )
        req_docs = drive.get("required_documents") or (jd.get("required_documents") if jd else []) or []
        ats_fields = {
            str(d.get("field_name") or "").strip().lower()
            for d in req_docs
            if d.get("use_for_ats")
        }
        if ats_fields:
            target_app_docs = [
                d
                for d in app_docs
                if str(d.get("field_name") or "").strip().lower() in ats_fields
            ]
        else:
            target_app_docs = app_docs

        app_doc_texts = [
            f"[{d['field_name']}]\n{d['extracted_text']}"
            for d in target_app_docs
            if (d.get("extracted_text") or "").strip()
        ]
        resume_text = ""
        resume_sha = ""
        effective_resume_id = None
        ocr_required = False
        if app_doc_texts:
            # Prefer documents/resume uploaded specifically for this job application
            resume_text = "\n\n".join(app_doc_texts)
            resume_sha = ":".join(d.get("sha256_hash", "") for d in target_app_docs)
            ocr_required = False
            if resume and any(
                "resume" in str(d.get("field_name") or "").lower()
                for d in target_app_docs
            ):
                effective_resume_id = None
        else:
            if resume:
                effective_resume_id = resume["id"]
                resume_text = resume.get("extracted_text", "")
                resume_sha = resume.get("sha256_hash", "")
                ocr_required = bool(resume.get("ocr_required"))
        if not resume and not app_doc_texts:
            raise ServiceError("Student has not uploaded a resume or required documents yet.", 400)

        exec_row = self._start_execution(
            college_id,
            workflow_name="ats_matching_graph",
            entity_type="application",
            entity_id=application_id or student_id,
            input_hash=f"{resume_sha}:{jd.get('current_version', 1)}",
        )
        graph = build_ats_matching_graph(self.repos, self.gateway, self.drive_service)
        try:
            result = graph.invoke(
                {
                    "college_id": college_id,
                    "drive_id": drive_id,
                    "student_id": student_id,
                    "application_id": application_id,
                    "resume_id": effective_resume_id,
                    "embedding_entity_id": effective_resume_id or (target_app_docs[0]["id"] if target_app_docs else student_id),
                    "resume_sha256": resume_sha,
                    "resume_text": resume_text,
                    "ocr_required": ocr_required,
                    "jd": jd,
                    "drive": drive,
                    "student": student,
                    "execution_id": exec_row["id"],
                }
            )
            return result.get("saved_assessment", {})
        except AIServiceError as exc:
            self.repos.ai_executions.update_by_id(
                college_id,
                exec_row["id"],
                {
                    "status": "failed",
                    "error_message": str(exc),
                    "completed_at": utc_now_iso(),
                },
            )
            raise ServiceError(str(exc), 502) from exc
        except Exception as exc:
            self.repos.ai_executions.update_by_id(
                college_id,
                exec_row["id"],
                {
                    "status": "failed",
                    "error_message": str(exc),
                    "completed_at": utc_now_iso(),
                },
            )
            raise ServiceError(f"ATS screening failed: {exc}", 502) from exc

    def run_bulk_ats_screening(
        self,
        college_id: str,
        *,
        drive_id: str,
        admin_id: str | None = None,
        run_sync: bool = False,
    ) -> dict[str, Any]:
        """Run ATS screening for all applicants of a drive with per-candidate failure isolation."""
        self.drive_service.get_drive(college_id, drive_id)
        apps = self.repos.applications.list(
            college_id, {"drive_id": drive_id}, order_by=None
        )
        if not apps:
            raise ServiceError("No applicants found for this drive yet.", 400)

        def _process_all() -> dict[str, Any]:
            prefetch = getattr(self.repos.db, "prefetch", None)
            if callable(prefetch):
                prefetch(
                    [
                        ("students", {"college_id": college_id}),
                        ("resumes", {"college_id": college_id}),
                        ("application_documents", {"college_id": college_id, "drive_id": drive_id}),
                        ("ai_assessments", {"college_id": college_id, "drive_id": drive_id}),
                    ]
                )
            succeeded = 0
            failed: list[dict[str, str]] = []
            for app in apps:
                if app.get("status") == "withdrawn":
                    continue
                try:
                    self.run_ats_for_candidate(
                        college_id,
                        drive_id=drive_id,
                        student_id=app["student_id"],
                        application_id=app["id"],
                        resume_id=app.get("resume_id"),
                    )
                    succeeded += 1
                except Exception as exc:
                    # Partial failure isolation: continue processing other applicants
                    failed.append({"student_id": app["student_id"], "error": str(exc)})
            return {
                "drive_id": drive_id,
                "total_applicants": len(apps),
                "succeeded": succeeded,
                "failed_count": len(failed),
                "failures": failed,
            }

        return self.job_service.submit(
            college_id,
            job_type="bulk_ats_screening",
            payload={"drive_id": drive_id, "applicant_count": len(apps)},
            handler=_process_all,
            created_by=admin_id,
            run_sync=run_sync,
        )

    def run_career_recommendations(
        self, college_id: str, student_id: str
    ) -> list[dict[str, Any]]:
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)
        resumes = self.repos.resumes.list(
            college_id, {"student_id": student_id}, order_by="uploaded_at", desc=True
        )
        primary = next((r for r in resumes if r.get("is_primary")), None) or (
            resumes[0] if resumes else None
        )
        resume_text = primary.get("extracted_text", "") if primary else ""

        exec_row = self._start_execution(
            college_id,
            workflow_name="career_recommendation_graph",
            entity_type="student",
            entity_id=student_id,
        )
        graph = build_career_recommendation_graph(
            self.repos, self.gateway, self.drive_service
        )
        try:
            res = graph.invoke(
                {
                    "college_id": college_id,
                    "student": student,
                    "resume_text": resume_text,
                    "execution_id": exec_row["id"],
                }
            )
            return res.get("recommendations", [])
        except Exception as exc:
            self.repos.ai_executions.update_by_id(
                college_id,
                exec_row["id"],
                {
                    "status": "failed",
                    "error_message": str(exc),
                    "completed_at": utc_now_iso(),
                },
            )
            raise ServiceError(f"Career recommendation workflow failed: {exc}", 502) from exc

    def run_interview_prep(
        self, college_id: str, student_id: str, drive_id: str
    ) -> dict[str, Any]:
        drive = self.drive_service.get_drive(college_id, drive_id)
        jd = drive.get("jd") or self.repos.jds.get(college_id, drive["jd_id"])
        resumes = self.repos.resumes.list(
            college_id, {"student_id": student_id}, order_by="uploaded_at", desc=True
        )
        primary = next((r for r in resumes if r.get("is_primary")), None) or (
            resumes[0] if resumes else None
        )
        resume_text = primary.get("extracted_text", "") if primary else ""

        exec_row = self._start_execution(
            college_id,
            workflow_name="interview_prep_graph",
            entity_type="drive_student",
            entity_id=drive_id,
        )
        graph = build_interview_prep_graph(self.repos, self.gateway)
        try:
            res = graph.invoke(
                {
                    "college_id": college_id,
                    "drive": drive,
                    "jd": jd,
                    "student_id": student_id,
                    "resume_text": resume_text,
                    "execution_id": exec_row["id"],
                }
            )
            return res.get("prep_plan", {})
        except Exception as exc:
            self.repos.ai_executions.update_by_id(
                college_id,
                exec_row["id"],
                {
                    "status": "failed",
                    "error_message": str(exc),
                    "completed_at": utc_now_iso(),
                },
            )
            raise ServiceError(f"Interview preparation workflow failed: {exc}", 502) from exc

    def get_student_drive_feedback(
        self, college_id: str, student_id: str, drive_id: str
    ) -> dict[str, Any]:
        """Private student feedback tailored to shortlist status."""
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)
        drive = self.drive_service.get_drive(college_id, drive_id)
        elig = self.drive_service.evaluate_student_eligibility(
            college_id, drive, student
        )
        app = self.repos.applications.find_one(
            college_id, {"drive_id": drive_id, "student_id": student_id}
        )
        assessment = self.repos.ai_assessments.find_one(
            college_id, {"drive_id": drive_id, "student_id": student_id}
        )
        status = app["status"] if app else ("eligible" if elig["eligible"] else "not_eligible")
        return {
            "drive_id": drive_id,
            "drive_name": drive["drive_name"],
            "company_name": drive["company_name"],
            "application_status": status,
            "eligibility": elig,
            "assessment": assessment,
            "shortlisted": status
            in {
                "admin_shortlisted",
                "selected",
                "offer_received",
                "offer_accepted",
                "joined",
            },
        }

    def semantic_search_resumes(
        self,
        college_id: str,
        *,
        query_text: str = "",
        jd_id: str | None = None,
        batch_id: str | None = None,
        branch: str | None = None,
        top_k: int = 10,
    ) -> list[dict[str, Any]]:
        """Semantic search over chunked student resumes using LangChain + FAISS."""
        if not self.faiss_manager:
            raise ServiceError("FAISS vector store is not configured.", 500)
        effective_query = query_text.strip()
        if jd_id:
            jd = self.repos.jds.get(college_id, jd_id)
            if not jd:
                raise ServiceError("Job description not found.", 404)
            effective_query = (
                f"{jd.get('title', '')} {jd.get('role_name', '')}\n"
                f"Skills: {', '.join(jd.get('required_skills', []))}\n"
                f"{jd.get('description_text', '')}"
            )
        if not effective_query:
            raise ServiceError("Provide a search query or select a JD.")

        meta_filter: dict[str, Any] = {}
        if batch_id:
            meta_filter["batch_id"] = batch_id
        if branch:
            meta_filter["branch"] = branch.strip().upper()

        return self.faiss_manager.semantic_search(
            college_id=college_id,
            entity_type="resume",
            query=effective_query,
            k=top_k,
            metadata_filter=meta_filter,
        )
