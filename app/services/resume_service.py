"""Resume upload, validation, private storage, extraction, and versioning service."""

from __future__ import annotations

from typing import Any

from app.ai.document_extractor import ExtractionError, extract_resume_text
from app.ai.embeddings.semantic import SemanticMatcher
from app.repositories import RepositoryRegistry, StorageStore, utc_now_iso
from app.security import FileValidationError, validate_resume_file
from app.services.batch_service import ServiceError


class ResumeService:
    """Manages student resume uploads, versions, extraction, and private access."""

    def __init__(
        self,
        repos: RepositoryRegistry,
        storage: StorageStore,
        faiss_manager: Any = None,
        gateway: Any = None,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.faiss_manager = faiss_manager
        self.gateway = gateway

    def upload_resume(
        self,
        college_id: str,
        student_id: str,
        *,
        filename: str,
        content: bytes,
        declared_mime: str = "",
    ) -> dict[str, Any]:
        student = self.repos.students.get(college_id, student_id)
        if not student:
            raise ServiceError("Student not found.", 404)

        try:
            validated = validate_resume_file(filename, content, declared_mime)
        except FileValidationError as exc:
            raise ServiceError(str(exc), 400) from exc

        try:
            extracted = extract_resume_text(validated.content, validated.mime_type)
        except ExtractionError as exc:
            raise ServiceError(str(exc), 400) from exc

        existing = self.repos.resumes.list(
            college_id, {"student_id": student_id}, order_by="version_number", desc=True
        )
        next_version = (existing[0]["version_number"] + 1) if existing else 1
        for prev in existing:
            if prev.get("is_primary"):
                self.repos.resumes.update_by_id(
                    college_id, prev["id"], {"is_primary": False}
                )

        storage_path = (
            f"{college_id}/{student_id}/v{next_version}_{validated.sha256[:10]}_{validated.filename}"
        )
        self.storage.upload(
            "resumes", storage_path, validated.content, validated.mime_type
        )

        extraction_status = "ocr_required" if extracted.ocr_required else "completed"
        resume = self.repos.resumes.create(
            college_id,
            {
                "student_id": student_id,
                "version_number": next_version,
                "file_name": validated.filename,
                "storage_bucket": "resumes",
                "storage_path": storage_path,
                "mime_type": validated.mime_type,
                "file_size_bytes": validated.size_bytes,
                "sha256_hash": validated.sha256,
                "extracted_text": extracted.text,
                "ocr_required": extracted.ocr_required,
                "extraction_status": extraction_status,
                "is_primary": True,
                "uploaded_at": utc_now_iso(),
            },
        )
        resume["layout_notes"] = extracted.layout_notes
        if self.gateway and not extracted.ocr_required and extracted.text:
            try:
                SemanticMatcher(self.repos, self.gateway).get_or_create_embedding(
                    college_id,
                    entity_type="resume",
                    entity_id=resume["id"],
                    text=extracted.text,
                )
            except Exception:
                pass
        if self.faiss_manager and not extracted.ocr_required and extracted.text:
            try:
                self.faiss_manager.index_document(
                    college_id=college_id,
                    entity_type="resume",
                    entity_id=resume["id"],
                    text=extracted.text,
                    metadata={
                        "student_id": student_id,
                        "batch_id": student.get("batch_id", ""),
                        "branch": student.get("branch", ""),
                        "usn": student.get("usn", ""),
                        "full_name": student.get("full_name", ""),
                    },
                )
            except Exception:
                pass
        return resume

    def list_student_resumes(
        self, college_id: str, student_id: str
    ) -> list[dict[str, Any]]:
        resumes = self.repos.resumes.list(
            college_id, {"student_id": student_id}, order_by="version_number", desc=True
        )
        analyses = self.repos.resume_analyses.list(
            college_id, {"student_id": student_id}, order_by="created_at", desc=True
        )
        latest_by_resume: dict[str, dict[str, Any]] = {}
        for a in analyses:
            if a["resume_id"] not in latest_by_resume:
                latest_by_resume[a["resume_id"]] = a
        out: list[dict[str, Any]] = []
        for r in resumes:
            item = dict(r)
            item["quality_analysis"] = latest_by_resume.get(r["id"])
            out.append(item)
        return out

    def download_resume(
        self,
        college_id: str,
        resume_id: str,
        *,
        requester_role: str,
        requester_id: str,
    ) -> tuple[dict[str, Any], bytes]:
        resume = self.repos.resumes.get(college_id, resume_id)
        if not resume:
            raise ServiceError("Resume not found.", 404)
        if requester_role == "student" and resume["student_id"] != requester_id:
            raise ServiceError("Forbidden: you can only access your own resumes.", 403)
        data = self.storage.download(resume["storage_bucket"], resume["storage_path"])
        return resume, data
