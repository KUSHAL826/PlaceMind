"""LangGraph workflow: Resume Quality Analysis (independent of JD)."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.ai.llm.gemini_client import LLMGateway
from app.ai.prompts.templates import RESUME_PARSE_PROMPT, RESUME_QUALITY_PROMPT
from app.ai.schemas.models import ParsedResumeSections, ResumeQualityReport
from app.repositories import RepositoryRegistry, utc_now_iso


class ResumeQualityState(TypedDict, total=False):
    college_id: str
    student_id: str
    resume_id: str
    resume_sha256: str
    resume_text: str
    ocr_required: bool
    layout_notes: list[str]
    execution_id: str
    skip_cached: bool
    parsed_sections: dict[str, Any]
    quality_report: dict[str, Any]
    saved_analysis: dict[str, Any]
    error: str


def build_resume_quality_graph(
    repos: RepositoryRegistry, gateway: LLMGateway
):
    """Build modular LangGraph StateGraph for resume quality evaluation."""

    def check_cache_and_ocr(state: ResumeQualityState) -> dict[str, Any]:
        college_id = state["college_id"]
        resume_id = state["resume_id"]
        sha = state["resume_sha256"]

        existing = repos.resume_analyses.find_one(
            college_id, {"resume_id": resume_id, "resume_sha256": sha}
        )
        if existing:
            repos.ai_executions.update_by_id(
                college_id,
                state["execution_id"],
                {
                    "status": "skipped_cached",
                    "completed_at": utc_now_iso(),
                    "metadata": {"cached_analysis_id": existing["id"]},
                },
            )
            return {"skip_cached": True, "saved_analysis": existing}

        if state.get("ocr_required") or not (state.get("resume_text") or "").strip():
            report = ResumeQualityReport(
                quality_score=0.0,
                parsing_assessment="OCR required: uploaded PDF appears scanned or contains no selectable text.",
                section_checks={
                    "contact": False,
                    "education": False,
                    "skills": False,
                    "projects": False,
                    "internships": False,
                    "certifications": False,
                },
                issues_found=[
                    "No selectable text was found in the uploaded PDF (scanned/image PDF detected)."
                ],
                missing_information=["Selectable text layer required for automated parsing."],
                grammar_recommendations=[],
                project_suggestions=[],
                actionable_feedback=[
                    "Export your resume directly as a text-based PDF from Word, Google Docs, or LaTeX instead of scanning an image."
                ],
                formatting_risks=state.get("layout_notes", []),
            )
            return {
                "skip_cached": False,
                "quality_report": report.model_dump(),
                "error": "ocr_required",
            }
        return {"skip_cached": False}

    def route_after_check(state: ResumeQualityState) -> str:
        if state.get("skip_cached"):
            return "done"
        if state.get("error") == "ocr_required":
            return "save"
        return "parse"

    def parse_sections(state: ResumeQualityState) -> dict[str, Any]:
        parsed = gateway.invoke_structured(
            RESUME_PARSE_PROMPT,
            {"resume_text": state["resume_text"][:12000]},
            ParsedResumeSections,
        )
        return {"parsed_sections": parsed.model_dump()}

    def analyze_quality(state: ResumeQualityState) -> dict[str, Any]:
        report = gateway.invoke_structured(
            RESUME_QUALITY_PROMPT,
            {
                "parsed_sections": state.get("parsed_sections", {}),
                "layout_notes": "\n".join(state.get("layout_notes", [])) or "None",
                "resume_text": state["resume_text"][:12000],
            },
            ResumeQualityReport,
        )
        return {"quality_report": report.model_dump()}

    def save_results(state: ResumeQualityState) -> dict[str, Any]:
        college_id = state["college_id"]
        report = state["quality_report"]
        saved = repos.resume_analyses.create(
            college_id,
            {
                "student_id": state["student_id"],
                "resume_id": state["resume_id"],
                "resume_sha256": state["resume_sha256"],
                "quality_score": report["quality_score"],
                "parsing_assessment": report["parsing_assessment"],
                "section_checks": report.get("section_checks", {}),
                "issues_found": report.get("issues_found", []),
                "missing_information": report.get("missing_information", []),
                "grammar_recommendations": report.get("grammar_recommendations", []),
                "project_suggestions": report.get("project_suggestions", []),
                "actionable_feedback": report.get("actionable_feedback", []),
                "formatting_risks": report.get("formatting_risks", []),
                "model_metadata": {
                    "model": gateway.model_name,
                    "ocr_required": bool(state.get("ocr_required")),
                },
                "workflow_execution_id": state["execution_id"],
            },
        )
        status = "partial_failure" if state.get("error") == "ocr_required" else "completed"
        repos.ai_executions.update_by_id(
            college_id,
            state["execution_id"],
            {
                "status": status,
                "completed_at": utc_now_iso(),
                "error_message": state.get("error", ""),
            },
        )
        return {"saved_analysis": saved}

    graph = StateGraph(ResumeQualityState)
    graph.add_node("check_cache_and_ocr", check_cache_and_ocr)
    graph.add_node("parse_sections", parse_sections)
    graph.add_node("analyze_quality", analyze_quality)
    graph.add_node("save_results", save_results)

    graph.set_entry_point("check_cache_and_ocr")
    graph.add_conditional_edges(
        "check_cache_and_ocr",
        route_after_check,
        {"done": END, "save": "save_results", "parse": "parse_sections"},
    )
    graph.add_edge("parse_sections", "analyze_quality")
    graph.add_edge("analyze_quality", "save_results")
    graph.add_edge("save_results", END)
    return graph.compile()
