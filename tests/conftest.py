"""Pytest fixtures and deterministic LangChain/Gemini test gateway."""

from __future__ import annotations

import io
from typing import Any, Type

import pymupdf
import pytest
from openpyxl import Workbook

from app import create_app
from app.ai.llm.gemini_client import AIServiceError
from app.ai.schemas.models import (
    ATSAssessmentOutput,
    ATSCriterionScores,
    CareerRecommendationItem,
    CareerRecommendationOutput,
    InterviewPrepOutput,
    ParsedResumeSections,
    ResumeQualityReport,
)


class DeterministicTestLLMGateway:
    """Test-only LLMGateway returning schema-valid outputs grounded in inputs."""

    model_name = "gemini-2.5-flash-test"
    embedding_model_name = "gemini-embedding-001-test"

    def __init__(self, *, fail_on_substring: str = "") -> None:
        self.fail_on_substring = fail_on_substring

    def invoke_structured(
        self, prompt: Any, variables: dict[str, Any], schema: Type[Any]
    ) -> Any:
        text = str(variables.get("resume_text", ""))
        if self.fail_on_substring and self.fail_on_substring in text:
            raise AIServiceError("Simulated Gemini API transient failure")

        if schema is ParsedResumeSections:
            return ParsedResumeSections(
                contact_present="@" in text,
                email_detected="student@bmsit.ac.in" if "@" in text else "",
                education_summary=["B.E. Computer Science"],
                skills=["Python", "Flask", "SQL"] if "Python" in text else ["Java"],
                projects=["PlaceMind AI Project"] if "Project" in text else [],
                internships=["Software Intern"] if "Intern" in text else [],
            )

        if schema is ResumeQualityReport:
            return ResumeQualityReport(
                quality_score=84.5,
                parsing_assessment="Clean text extraction with well-structured sections.",
                section_checks={
                    "contact": True,
                    "education": True,
                    "skills": True,
                    "projects": "Project" in text,
                    "internships": "Intern" in text,
                    "certifications": False,
                },
                issues_found=["Add quantified impact metrics to project bullets."],
                missing_information=["Certifications section not listed."],
                grammar_recommendations=["Use active action verbs."],
                project_suggestions=["Mention latency or user scale."],
                actionable_feedback=["Keep formatting concise on 1 page."],
                formatting_risks=[],
            )

        if schema is ATSAssessmentOutput:
            has_python = "python" in text.lower()
            has_sql = "sql" in text.lower()
            return ATSAssessmentOutput(
                criterion_scores=ATSCriterionScores(
                    technical_skills=90.0 if has_python else 45.0,
                    project_relevance=85.0 if "project" in text.lower() else 40.0,
                    internship_relevance=80.0 if "intern" in text.lower() else 30.0,
                    jd_contextual_match=82.0 if has_python and has_sql else 50.0,
                    certifications=60.0,
                    relevant_experience=75.0,
                ),
                matching_skills=[s for s in ["Python", "SQL", "Flask"] if s.lower() in text.lower()],
                missing_skills=[s for s in ["Docker", "Kubernetes"] if s.lower() not in text.lower()],
                resume_evidence=["Built Python & Flask campus web system"] if has_python else [],
                strengths=["Strong backend Python fundamentals"],
                weaknesses=["Containerization experience not shown"],
                recommendations=["Add Docker project deployment experience"],
            )

        if schema is CareerRecommendationOutput:
            import json

            drives = json.loads(variables.get("drives_json", "[]"))
            items = [
                CareerRecommendationItem(
                    drive_id=d["drive_id"],
                    compatibility_score=88.0,
                    reason=f"Matches skills for {d.get('job_role', 'role')}",
                    matching_highlights=["Python", "SQL"],
                    skill_gaps=["Docker"],
                )
                for d in drives
            ]
            return CareerRecommendationOutput(recommendations=items)

        if schema is InterviewPrepOutput:
            return InterviewPrepOutput(
                strengths=["Python backend architecture"],
                focus_areas=["Distributed caching and SQL indexing"],
                technical_questions=["Explain REST API authentication and CSRF protection."],
                project_questions=["Walk through your PlaceMind database schema choices."],
                hr_questions=["Why are you interested in this role at our company?"],
                preparation_tips=["Review system design fundamentals."],
            )

        raise ValueError(f"Unsupported test schema: {schema}")

    def embed_text(self, text: str) -> list[float]:
        # Deterministic semantic vector reflecting technical skill clusters
        t = text.lower()
        dims = [
            1.0 if ("python" in t or "flask" in t or "django" in t) else 0.0,
            1.0 if ("langchain" in t or "langgraph" in t or "rag" in t or "llm" in t) else 0.0,
            1.0 if ("sql" in t or "postgres" in t or "database" in t) else 0.0,
            1.0 if ("autocad" in t or "civil" in t or "structural" in t or "concrete" in t) else 0.0,
            1.0 if ("react" in t or "frontend" in t or "css" in t) else 0.0,
            1.0 if ("docker" in t or "kubernetes" in t or "cloud" in t) else 0.0,
        ]
        if sum(dims) == 0:
            dims[0] = 0.1
        vec = (dims * 128)[:768]
        norm = sum(x * x for x in vec) ** 0.5
        return [x / norm for x in vec] if norm > 0 else vec


def make_pdf_bytes(text: str) -> bytes:
    """Create a real valid PDF in memory via PyMuPDF."""
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def make_students_xlsx(rows: list[list[Any]]) -> bytes:
    """Create an in-memory .xlsx workbook."""
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class CsrfClient:
    """Test client wrapper automatically attaching valid session CSRF headers."""

    def __init__(self, raw_client: Any) -> None:
        self.raw = raw_client
        self.csrf_token = ""

    def refresh_csrf(self) -> str:
        resp = self.raw.get("/api/auth/csrf")
        self.csrf_token = resp.get_json()["csrf_token"]
        return self.csrf_token

    def _headers(self, extra: dict | None = None) -> dict:
        if not self.csrf_token:
            self.refresh_csrf()
        h = {"X-CSRF-Token": self.csrf_token}
        if extra:
            h.update(extra)
        return h

    def get(self, url: str, **kwargs):
        return self.raw.get(url, **kwargs)

    def post(self, url: str, **kwargs):
        kwargs["headers"] = self._headers(kwargs.get("headers"))
        resp = self.raw.post(url, **kwargs)
        if resp.is_json and resp.get_json(silent=True) and "csrf_token" in resp.get_json():
            self.csrf_token = resp.get_json()["csrf_token"]
        return resp

    def put(self, url: str, **kwargs):
        kwargs["headers"] = self._headers(kwargs.get("headers"))
        return self.raw.put(url, **kwargs)

    def delete(self, url: str, **kwargs):
        kwargs["headers"] = self._headers(kwargs.get("headers"))
        return self.raw.delete(url, **kwargs)


@pytest.fixture()
def app_instance(tmp_path):
    db_file = str(tmp_path / "test_placemind.db")
    storage_dir = str(tmp_path / "buckets")
    faiss_dir = str(tmp_path / "faiss_index")
    app = create_app(
        config_overrides={
            "APP_ENV": "testing",
            "DB_BACKEND": "sqlite",
            "SQLITE_PATH": db_file,
            "LOCAL_STORAGE_DIR": storage_dir,
            "FAISS_INDEX_DIR": faiss_dir,
            "ADMIN_PASSWORD": "AdminStrongPassword!123",
            "FLASK_SECRET_KEY": "test-secret-key-for-placemind-testing",
        },
        llm_gateway=DeterministicTestLLMGateway(),
    )
    return app


@pytest.fixture()
def admin_client(app_instance):
    client = CsrfClient(app_instance.test_client())
    resp = client.post(
        "/api/auth/admin/login",
        json={"password": "AdminStrongPassword!123"},
    )
    assert resp.status_code == 200
    return client
