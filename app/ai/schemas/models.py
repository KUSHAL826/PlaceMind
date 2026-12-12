"""Pydantic v2 schemas validating all LangChain & LangGraph structured AI outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ParsedResumeSections(BaseModel):
    contact_present: bool = False
    email_detected: str = ""
    phone_detected: str = ""
    education_summary: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    internships: list[str] = Field(default_factory=list)
    work_experience: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)


class ResumeQualityReport(BaseModel):
    quality_score: float = Field(ge=0, le=100)
    parsing_assessment: str
    section_checks: dict[str, bool] = Field(default_factory=dict)
    issues_found: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    grammar_recommendations: list[str] = Field(default_factory=list)
    project_suggestions: list[str] = Field(default_factory=list)
    actionable_feedback: list[str] = Field(default_factory=list)
    formatting_risks: list[str] = Field(default_factory=list)


class ATSCriterionScores(BaseModel):
    technical_skills: float = Field(ge=0, le=100)
    project_relevance: float = Field(ge=0, le=100)
    internship_relevance: float = Field(ge=0, le=100)
    jd_contextual_match: float = Field(ge=0, le=100)
    certifications: float = Field(ge=0, le=100)
    relevant_experience: float = Field(ge=0, le=100)


class ATSAssessmentOutput(BaseModel):
    criterion_scores: ATSCriterionScores
    matching_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    resume_evidence: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class CareerRecommendationItem(BaseModel):
    drive_id: str
    compatibility_score: float = Field(ge=0, le=100)
    reason: str
    matching_highlights: list[str] = Field(default_factory=list)
    skill_gaps: list[str] = Field(default_factory=list)


class CareerRecommendationOutput(BaseModel):
    recommendations: list[CareerRecommendationItem] = Field(default_factory=list)


class InterviewPrepOutput(BaseModel):
    strengths: list[str] = Field(default_factory=list)
    focus_areas: list[str] = Field(default_factory=list)
    technical_questions: list[str] = Field(default_factory=list)
    project_questions: list[str] = Field(default_factory=list)
    hr_questions: list[str] = Field(default_factory=list)
    preparation_tips: list[str] = Field(default_factory=list)
