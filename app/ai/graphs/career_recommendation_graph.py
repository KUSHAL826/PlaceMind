"""LangGraph workflow: Career Recommendations across eligible open placement drives."""

from __future__ import annotations

import json
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.ai.llm.gemini_client import LLMGateway
from app.ai.prompts.templates import CAREER_RECOMMENDATION_PROMPT
from app.ai.schemas.models import CareerRecommendationOutput
from app.repositories import RepositoryRegistry, utc_now_iso


class CareerRecommendationState(TypedDict, total=False):
    college_id: str
    student: dict[str, Any]
    resume_text: str
    eligible_open_drives: list[dict[str, Any]]
    recommendations: list[dict[str, Any]]
    execution_id: str


def build_career_recommendation_graph(
    repos: RepositoryRegistry,
    gateway: LLMGateway,
    drive_service: Any,
):
    """Build LangGraph workflow recommending only eligible, open placement drives."""

    def load_and_filter_drives(state: CareerRecommendationState) -> dict[str, Any]:
        college_id = state["college_id"]
        student = state["student"]
        all_drives = drive_service.list_drives(college_id, status="published")
        eligible: list[dict[str, Any]] = []
        for dr in all_drives:
            elig = drive_service.evaluate_student_eligibility(
                college_id, dr, student, check_deadline=True
            )
            if elig["eligible"]:
                jd = repos.jds.get(college_id, dr["jd_id"]) or {}
                eligible.append(
                    {
                        "drive_id": dr["id"],
                        "drive_name": dr["drive_name"],
                        "company_name": dr["company_name"],
                        "job_role": jd.get("role_name", dr.get("job_role", "")),
                        "required_skills": jd.get("required_skills", []),
                        "preferred_skills": jd.get("preferred_skills", []),
                        "description": jd.get("description_text", "")[:1200],
                    }
                )
        return {"eligible_open_drives": eligible}

    def route_if_drives(state: CareerRecommendationState) -> str:
        if not state.get("eligible_open_drives"):
            return "empty"
        return "recommend"

    def rank_and_explain(state: CareerRecommendationState) -> dict[str, Any]:
        student = state["student"]
        allowed_ids = {d["drive_id"] for d in state["eligible_open_drives"]}
        student_summary = (
            f"Branch: {student.get('branch')}, CGPA: {student.get('cgpa')}, "
            f"Skills: {', '.join(student.get('skills', []))}"
        )
        out = gateway.invoke_structured(
            CAREER_RECOMMENDATION_PROMPT,
            {
                "student_summary": student_summary,
                "resume_text": (state.get("resume_text") or "")[:6000],
                "drives_json": json.dumps(state["eligible_open_drives"]),
            },
            CareerRecommendationOutput,
        )
        # Filter strictly to verified eligible open drive IDs
        drive_lookup = {d["drive_id"]: d for d in state["eligible_open_drives"]}
        recs = []
        for item in out.recommendations:
            if item.drive_id not in allowed_ids:
                continue
            d_info = drive_lookup[item.drive_id]
            recs.append(
                {
                    **item.model_dump(),
                    "drive_name": d_info["drive_name"],
                    "company_name": d_info["company_name"],
                    "job_role": d_info["job_role"],
                }
            )
        recs.sort(key=lambda x: x["compatibility_score"], reverse=True)
        return {"recommendations": recs}

    def complete_empty(state: CareerRecommendationState) -> dict[str, Any]:
        return {"recommendations": []}

    def finalize_execution(state: CareerRecommendationState) -> dict[str, Any]:
        repos.ai_executions.update_by_id(
            state["college_id"],
            state["execution_id"],
            {
                "status": "completed",
                "completed_at": utc_now_iso(),
                "metadata": {"recommendation_count": len(state.get("recommendations", []))},
            },
        )
        return {}

    graph = StateGraph(CareerRecommendationState)
    graph.add_node("load_and_filter_drives", load_and_filter_drives)
    graph.add_node("rank_and_explain", rank_and_explain)
    graph.add_node("complete_empty", complete_empty)
    graph.add_node("finalize_execution", finalize_execution)

    graph.set_entry_point("load_and_filter_drives")
    graph.add_conditional_edges(
        "load_and_filter_drives",
        route_if_drives,
        {"empty": "complete_empty", "recommend": "rank_and_explain"},
    )
    graph.add_edge("rank_and_explain", "finalize_execution")
    graph.add_edge("complete_empty", "finalize_execution")
    graph.add_edge("finalize_execution", END)
    return graph.compile()
