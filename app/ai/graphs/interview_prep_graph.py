"""Lightweight AI pipeline: Role-specific Interview Preparation Plan."""

from __future__ import annotations

from typing import Any, TypedDict

from app.ai.llm.gemini_client import LLMGateway
from app.ai.prompts.templates import INTERVIEW_PREP_PROMPT
from app.ai.schemas.models import InterviewPrepOutput
from app.repositories import RepositoryRegistry


class InterviewPrepState(TypedDict, total=False):
    college_id: str
    drive: dict[str, Any]
    jd: dict[str, Any]
    student_id: str
    resume_text: str
    prep_plan: dict[str, Any]
    execution_id: str


def build_interview_prep_graph(
    repos: RepositoryRegistry, gateway: LLMGateway
):
    """Build LangGraph workflow generating JD- and resume-grounded interview prep."""

    def generate_plan(state: InterviewPrepState) -> dict[str, Any]:
        jd = state["jd"]
        drive = state["drive"]
        jd_summary = (
            f"Title: {jd.get('title')}\n"
            f"Required Skills: {', '.join(jd.get('required_skills', []))}\n"
            f"Preferred Skills: {', '.join(jd.get('preferred_skills', []))}\n"
            f"Responsibilities: {jd.get('responsibilities', '')[:2500]}\n"
            f"Description: {jd.get('description_text', '')[:3000]}"
        )
        out = gateway.invoke_structured(
            INTERVIEW_PREP_PROMPT,
            {
                "company_name": drive.get("company_name", ""),
                "jd_title": jd.get("title", ""),
                "jd_summary": jd_summary,
                "resume_text": (state.get("resume_text") or "")[:9000],
            },
            InterviewPrepOutput,
        )
        return {"prep_plan": out.model_dump()}

    def save_plan(state: InterviewPrepState) -> dict[str, Any]:
        college_id = state["college_id"]
        drive_id = state["drive"]["id"]
        student_id = state["student_id"]
        existing = repos.ai_assessments.find_one(
            college_id, {"drive_id": drive_id, "student_id": student_id}
        )
        if existing:
            repos.ai_assessments.update_by_id(
                college_id, existing["id"], {"interview_prep": state["prep_plan"]}
            )
        else:
            repos.ai_assessments.create(
                college_id,
                {
                    "drive_id": drive_id,
                    "student_id": student_id,
                    "ats_score": 0,
                    "interview_prep": state["prep_plan"],
                    "workflow_execution_id": None,
                },
            )
        return {}

    class _Pipeline:
        def invoke(self, initial_state: InterviewPrepState) -> dict[str, Any]:
            st: dict[str, Any] = dict(initial_state)
            st.update(generate_plan(st))
            save_plan(st)
            return st

    return _Pipeline()
