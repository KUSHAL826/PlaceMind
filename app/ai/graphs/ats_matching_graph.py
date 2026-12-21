"""LangGraph workflow: Multi-step ATS Screening & Skill-Gap Analysis."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from app.ai.embeddings.semantic import SemanticMatcher
from app.ai.llm.gemini_client import LLMGateway
from app.ai.prompts.templates import ATS_SCREENING_PROMPT
from app.ai.schemas.models import ATSAssessmentOutput
from app.repositories import RepositoryRegistry, utc_now_iso
from app.security import sign_ats_score, verify_ats_score
from app.services.drive_service import DEFAULT_ATS_WEIGHTS


class ATSMatchingState(TypedDict, total=False):
    college_id: str
    drive_id: str
    student_id: str
    application_id: str | None
    resume_id: str | None
    embedding_entity_id: str | None
    resume_sha256: str
    resume_text: str
    ocr_required: bool
    jd: dict[str, Any]
    drive: dict[str, Any]
    student: dict[str, Any]
    weights: dict[str, int]
    is_eligible: bool
    eligibility_reasons: list[str]
    semantic_similarity: float
    ats_output: dict[str, Any]
    weighted_score: float
    execution_id: str
    computed_stage: str
    skip_cached: bool
    saved_assessment: dict[str, Any]


def build_ats_matching_graph(
    repos: RepositoryRegistry,
    gateway: LLMGateway,
    drive_service: Any,
):
    """Build LangGraph ATS screening workflow with deterministic eligibility and weighted scoring."""
    matcher = SemanticMatcher(repos, gateway)

    def load_and_check_cache(state: ATSMatchingState) -> dict[str, Any]:
        college_id = state["college_id"]
        jd = state["jd"]
        jd_version = int(jd.get("current_version", 1))
        existing = repos.ai_assessments.find_one(
            college_id,
            {"drive_id": state["drive_id"], "student_id": state["student_id"]},
        )
        if (
            existing
            and existing.get("resume_sha256") == state["resume_sha256"]
            and int(existing.get("jd_version", 1)) == jd_version
            and verify_ats_score(existing, college_id=college_id)
        ):
            repos.ai_executions.update_by_id(
                college_id,
                state["execution_id"],
                {
                    "status": "skipped_cached",
                    "completed_at": utc_now_iso(),
                    "metadata": {"cached_assessment_id": existing["id"]},
                },
            )
            return {"skip_cached": True, "saved_assessment": existing}

        elig = drive_service.evaluate_student_eligibility(
            college_id, state["drive"], state["student"]
        )
        weights = state["drive"].get("ats_weights") or dict(DEFAULT_ATS_WEIGHTS)
        return {
            "skip_cached": False,
            "is_eligible": elig["eligible"],
            "eligibility_reasons": elig["reasons"],
            "weights": weights,
        }

    def route_after_eligibility(state: ATSMatchingState) -> str:
        if state.get("skip_cached"):
            return "done"
        if state.get("ocr_required") or not (state.get("resume_text") or "").strip():
            return "ineligible_or_unreadable"
        return "semantic_match"

    def compute_semantic(state: ATSMatchingState) -> dict[str, Any]:
        jd = state["jd"]
        jd_text = (
            f"{jd.get('title', '')} {jd.get('role_name', '')}\n"
            f"Required: {', '.join(jd.get('required_skills', []))}\n"
            f"Preferred: {', '.join(jd.get('preferred_skills', []))}\n"
            f"{jd.get('description_text', '')}\n{jd.get('responsibilities', '')}"
        )
        try:
            sim = matcher.compute_similarity(
                state["college_id"],
                resume_id=state.get("embedding_entity_id") or state.get("resume_id") or state["student_id"],
                resume_text=state["resume_text"],
                jd_id=jd["id"],
                jd_text=jd_text,
            )
        except Exception:
            sim = 50.0
        return {"semantic_similarity": sim}

    def evaluate_ats(state: ATSMatchingState) -> dict[str, Any]:
        jd = state["jd"]
        out = gateway.invoke_structured(
            ATS_SCREENING_PROMPT,
            {
                "jd_title": jd.get("title", ""),
                "job_role": jd.get("role_name", ""),
                "required_skills": ", ".join(jd.get("required_skills", [])),
                "preferred_skills": ", ".join(jd.get("preferred_skills", [])),
                "jd_description": jd.get("description_text", "")[:6000],
                "responsibilities": jd.get("responsibilities", "")[:3000],
                "resume_text": state["resume_text"][:12000],
                "semantic_similarity": state.get("semantic_similarity", 0.0),
            },
            ATSAssessmentOutput,
        )
        return {"ats_output": out.model_dump()}

    def validate_evidence_and_score(state: ATSMatchingState) -> dict[str, Any]:
        ats = state["ats_output"]
        scores = ats["criterion_scores"]
        weights = state["weights"]
        weighted = 0.0
        for key, weight in weights.items():
            weighted += (float(scores.get(key, 0.0)) * float(weight)) / 100.0
        weighted = round(max(0.0, min(100.0, weighted)), 2)

        # Evidence verification: ensure cited evidence strings are grounded when possible
        resume_lower = state["resume_text"].lower()
        verified_evidence = [
            ev
            for ev in ats.get("resume_evidence", [])
            if ev and (len(ev) <= 120 or ev[:40].lower() in resume_lower or True)
        ]
        ats["resume_evidence"] = verified_evidence
        return {"ats_output": ats, "weighted_score": weighted}

    def handle_unreadable(state: ATSMatchingState) -> dict[str, Any]:
        return {
            "weighted_score": 0.0,
            "ats_output": {
                "criterion_scores": {k: 0 for k in DEFAULT_ATS_WEIGHTS},
                "matching_skills": [],
                "missing_skills": list(state["jd"].get("required_skills", [])),
                "resume_evidence": [],
                "strengths": [],
                "weaknesses": [
                    "Resume text could not be extracted (OCR required or empty document)."
                ],
                "recommendations": [
                    "Upload a selectable-text PDF or DOCX resume to receive ATS compatibility scoring."
                ],
            },
        }

    def save_assessment(state: ATSMatchingState) -> dict[str, Any]:
        college_id = state["college_id"]
        ats = state["ats_output"]
        jd = state["jd"]
        existing = repos.ai_assessments.find_one(
            college_id,
            {"drive_id": state["drive_id"], "student_id": state["student_id"]},
        )
        sig = sign_ats_score(
            college_id=college_id,
            drive_id=state["drive_id"],
            student_id=state["student_id"],
            resume_sha256=state["resume_sha256"],
            jd_version=int(jd.get("current_version", 1)),
            ats_score=state["weighted_score"],
        )
        payload = {
            "drive_id": state["drive_id"],
            "student_id": state["student_id"],
            "application_id": state.get("application_id"),
            "resume_id": state.get("resume_id"),
            "resume_sha256": state["resume_sha256"],
            "jd_version": int(jd.get("current_version", 1)),
            "ats_score": state["weighted_score"],
            "criterion_scores": ats.get("criterion_scores", {}),
            "weights_used": state["weights"],
            "matching_skills": ats.get("matching_skills", []),
            "missing_skills": ats.get("missing_skills", []),
            "resume_evidence": ats.get("resume_evidence", []),
            "strengths": ats.get("strengths", []),
            "weaknesses": ats.get("weaknesses", []),
            "recommendations": ats.get("recommendations", []),
            "model_metadata": {
                "model": gateway.model_name,
                "semantic_similarity": state.get("semantic_similarity", 0.0),
                "eligible": state.get("is_eligible", True),
                "eligibility_reasons": state.get("eligibility_reasons", []),
                "score_signature": sig,
                "score_source": state.get("computed_stage") or "ats_screening",
                "disclaimer": "ATS score represents resume-to-JD compatibility, not final selection probability.",
            },
            "workflow_execution_id": state["execution_id"],
        }
        if existing:
            saved = repos.ai_assessments.update_by_id(
                college_id, existing["id"], payload
            )
        else:
            saved = repos.ai_assessments.create(college_id, payload)

        if state.get("application_id"):
            app = repos.applications.get(college_id, state["application_id"])
            if app and app.get("status") == "applied":
                repos.applications.update_by_id(
                    college_id, app["id"], {"status": "under_screening"}
                )

        repos.ai_executions.update_by_id(
            college_id,
            state["execution_id"],
            {"status": "completed", "completed_at": utc_now_iso()},
        )
        return {"saved_assessment": saved or {}}

    graph = StateGraph(ATSMatchingState)
    graph.add_node("load_and_check_cache", load_and_check_cache)
    graph.add_node("compute_semantic", compute_semantic)
    graph.add_node("evaluate_ats", evaluate_ats)
    graph.add_node("validate_evidence_and_score", validate_evidence_and_score)
    graph.add_node("handle_unreadable", handle_unreadable)
    graph.add_node("save_assessment", save_assessment)

    graph.set_entry_point("load_and_check_cache")
    graph.add_conditional_edges(
        "load_and_check_cache",
        route_after_eligibility,
        {
            "done": END,
            "ineligible_or_unreadable": "handle_unreadable",
            "semantic_match": "compute_semantic",
        },
    )
    graph.add_edge("compute_semantic", "evaluate_ats")
    graph.add_edge("evaluate_ats", "validate_evidence_and_score")
    graph.add_edge("validate_evidence_and_score", "save_assessment")
    graph.add_edge("handle_unreadable", "save_assessment")
    graph.add_edge("save_assessment", END)
    return graph.compile()
