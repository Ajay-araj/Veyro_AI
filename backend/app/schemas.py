"""Pydantic schemas for VEYRO AI API requests and responses."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class SourceReference(BaseModel):
    """Structured source citation returned with RAG answers and searches."""

    source_type: str
    source_id: int
    filename: str
    title: Optional[str] = None
    page_number: Optional[int] = None
    chunk_index: Optional[int] = None
    relevance_score: float


MAX_HISTORY_TURNS = 6


class ChatTurn(BaseModel):
    """One earlier message in the conversation, sent so follow-ups make sense."""

    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


def format_history(history: Optional[List["ChatTurn"]]) -> str:
    """Render the last few turns as a prompt block, or "" when there are none."""
    if not history:
        return ""
    lines = [
        f"{'User' if turn.role == 'user' else 'Assistant'}: {turn.content.strip()}"
        for turn in history[-MAX_HISTORY_TURNS:]
        if turn.content.strip()
    ]
    if not lines:
        return ""
    return "Recent Conversation (for context only):\n" + "\n".join(lines)


class ChatRequest(BaseModel):
    """Request payload for POST /chat."""

    message: str = Field(..., min_length=1, max_length=10000)
    # Resume to answer from. Defaults to the most recently uploaded one.
    resume_id: Optional[int] = None
    # Earlier turns, oldest first. Only the last MAX_HISTORY_TURNS are used.
    history: List[ChatTurn] = Field(default_factory=list, max_length=50)


class ChatResponse(BaseModel):
    """Response payload for POST /chat (supports both Phase 1 reply and Phase 2 RAG)."""

    reply: str
    answer: Optional[str] = None
    sources: List[SourceReference] = Field(default_factory=list)
    used_rag: bool = False
    provider: Optional[str] = None
    model: Optional[str] = None


class MemoryCreate(BaseModel):
    """Request payload for POST /memory."""

    category: str = Field(..., min_length=1, max_length=100)
    memory: str = Field(..., min_length=1, max_length=5000)


class MemoryResponse(BaseModel):
    """Response representation of a user memory record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    memory: str


class MemoryDeleteResponse(BaseModel):
    """Response payload for DELETE /memory/{memory_id}."""

    message: str
    deleted_id: int


class ResumeUploadResponse(BaseModel):
    """Response payload for POST /upload-resume."""

    id: int
    filename: str
    extracted_text: str
    text_length: int
    indexed: bool = False


class ResumeSummary(BaseModel):
    """Summary representation of an uploaded resume for GET /resumes."""

    id: int
    filename: str
    text_length: int


class ResumeDeleteResponse(BaseModel):
    """Response payload for DELETE /resumes/{resume_id}."""

    deleted_id: int
    deleted_chunks: int
    file_deleted: bool


class ResumeAnalysisResponse(BaseModel):
    """Response payload for POST /analyze-resume/{resume_id}."""

    id: int
    filename: str
    analysis: str
    provider: Optional[str] = None
    model: Optional[str] = None


class JobDescriptionCreate(BaseModel):
    """Request payload for POST /rag/jobs."""

    title: str = Field(..., min_length=1, max_length=255)
    company: Optional[str] = Field(default=None, max_length=255)
    description: str = Field(..., min_length=1, max_length=50000)


class JobDescriptionResponse(BaseModel):
    """Response representation of a saved and indexed job description."""

    id: int
    title: str
    company: Optional[str] = None
    description: str
    created_at: str
    index_status: Optional[str] = None
    chunks_indexed: int = 0


class LearningResourceCreate(BaseModel):
    """Request payload for POST /rag/resources."""

    title: str = Field(..., min_length=1, max_length=255)
    filename: str = Field(..., min_length=1, max_length=255)
    source_info: Optional[str] = Field(default=None, max_length=500)
    content: str = Field(..., min_length=1, max_length=50000)


class LearningResourceResponse(BaseModel):
    """Response representation of a manually supplied learning resource."""

    id: int
    title: str
    filename: str
    source_info: Optional[str] = None
    created_at: str
    index_status: Optional[str] = None
    chunks_indexed: int = 0


class RAGBatchIndexResponse(BaseModel):
    """Response summary for batch RAG indexing endpoints."""

    source_type: str
    total_records: int
    indexed: int
    updated: int
    skipped_duplicate: int
    skipped_empty: int
    total_chunks: int
    items: List[Dict[str, Any]]


class RAGSearchRequest(BaseModel):
    """Request payload for POST /rag/search."""

    query: str = Field(..., min_length=1, max_length=5000)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)
    min_relevance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    source_types: Optional[List[str]] = None
    source_id: Optional[int] = None


class RAGSearchHit(BaseModel):
    """Single retrieved text chunk with source attribution."""

    text: str
    source_type: str
    source_id: int
    filename: str
    title: Optional[str] = None
    page_number: Optional[int] = None
    chunk_index: int
    relevance_score: float


class RAGSearchResponse(BaseModel):
    """Response payload for POST /rag/search."""

    query: str
    total_hits: int
    results: List[RAGSearchHit]


class RAGDeleteResponse(BaseModel):
    """Response payload for DELETE /rag/index/{source_type}/{source_id}."""

    source_type: str
    source_id: int
    deleted_chunks: int
    message: str


# =============================================================================
# Phase 3: Modular Career AI Tool Schemas
# =============================================================================


class StructuredResumeAnalysisRequest(BaseModel):
    """Request payload for Tool 1: Structured Resume Analysis."""

    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)


class StructuredResumeAnalysisResponse(BaseModel):
    """Structured resume analysis grounded in uploaded resume text."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    candidate_summary: str
    skills: List[str] = Field(default_factory=list)
    education: List[str] = Field(default_factory=list)
    experience: List[str] = Field(default_factory=list)
    projects: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    areas_for_improvement: List[str] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None


class JobAnalysisRequest(BaseModel):
    """Request payload for Tool 2: Job Description Analysis."""

    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)


class JobAnalysisResponse(BaseModel):
    """Structured extraction from a supplied job description."""

    job_description_id: Optional[int] = None
    job_title: Optional[str] = None
    company: Optional[str] = None
    required_skills: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    educational_qualifications: List[str] = Field(default_factory=list)
    required_experience: Optional[str] = None
    responsibilities: List[str] = Field(default_factory=list)
    location: Optional[str] = None
    work_mode: Optional[str] = None
    keywords_and_technologies: List[str] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None


class JobMatchRequest(BaseModel):
    """Request payload for Tool 3: Resume-to-Job Matching."""

    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)
    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)
    use_rag: bool = True


class PartialSkillMatch(BaseModel):
    """Represents a partially matching or transferable skill."""

    skill: str
    resume_evidence: str
    reason: str


class MatchScoreBreakdown(BaseModel):
    """Transparent deterministic breakdown of the overall job match score."""

    required_skills_score: float
    preferred_skills_score: float
    experience_evidence_score: float
    weights: Dict[str, float]
    formula: str


class JobMatchResponse(BaseModel):
    """Structured comparison between candidate resume and job description."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    job_description_id: Optional[int] = None
    job_title: Optional[str] = None
    overall_match_score: float
    score_breakdown: MatchScoreBreakdown
    # Computed in Python, not by the LLM: every required skill is matched or
    # partially matched except at most NEAR_MATCH_MAX_MISSING of them.
    near_match: bool = False
    missing_required_count: int = 0
    # Skills the AI called matches that were not found in the resume text.
    unverified_skills: List[str] = Field(default_factory=list)
    matching_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    partially_matching_skills: List[PartialSkillMatch] = Field(default_factory=list)
    relevant_experience_evidence: List[str] = Field(default_factory=list)
    relevant_project_evidence: List[str] = Field(default_factory=list)
    explanation: str
    rag_sources: List[SourceReference] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None


class SkillGapRequest(BaseModel):
    """Request payload for Tool 4: Skill Gap Analysis."""

    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)
    target_role: str = Field(..., min_length=1, max_length=255)
    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)
    use_rag: bool = True


class SkillGapItem(BaseModel):
    """A single identified skill gap with priority and learning direction."""

    skill: str
    source: str
    priority: str
    gap_explanation: str
    suggested_learning_direction: str


class SkillGapResponse(BaseModel):
    """Structured skill gap analysis distinguishing resume facts from AI suggestions."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    target_role: str
    existing_skills_from_resume: List[str] = Field(default_factory=list)
    existing_skills_from_memories: List[str] = Field(default_factory=list)
    required_skills_from_job: List[str] = Field(default_factory=list)
    ai_inferred_role_skills: List[str] = Field(default_factory=list)
    missing_skills: List[SkillGapItem] = Field(default_factory=list)
    summary: str
    rag_sources: List[SourceReference] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None


class CareerRoadmapRequest(BaseModel):
    """Request payload for Tool 5: Personalized Career Roadmap."""

    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)
    target_role: str = Field(..., min_length=1, max_length=255)
    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)
    skill_gaps: Optional[List[str]] = None
    timeline_weeks: int = Field(default=8, ge=2, le=24)
    use_rag: bool = True


class RoadmapPhase(BaseModel):
    """A structured learning phase or week block inside a career roadmap."""

    phase_number: int
    title: str
    duration_weeks: int
    learning_goals: List[str] = Field(default_factory=list)
    topics_to_study: List[str] = Field(default_factory=list)
    practical_tasks: List[str] = Field(default_factory=list)
    mini_projects: List[str] = Field(default_factory=list)
    expected_outcomes: List[str] = Field(default_factory=list)


class CareerRoadmapResponse(BaseModel):
    """Personalized learning roadmap grounded in resume, gaps, and RAG knowledge."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    target_role: str
    total_weeks: int
    current_skills_from_resume: List[str] = Field(default_factory=list)
    identified_skill_gaps: List[str] = Field(default_factory=list)
    phases: List[RoadmapPhase] = Field(default_factory=list)
    rag_sources: List[SourceReference] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None


class InterviewPrepRequest(BaseModel):
    """Request payload for Tool 6: Interview Preparation."""

    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)
    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)
    use_rag: bool = True


class InterviewQuestionItem(BaseModel):
    """An interview question with grounded sample answer guidance."""

    question: str
    focus_area: str
    sample_answer_guidance: str
    missing_info_note: Optional[str] = None


class InterviewPrepResponse(BaseModel):
    """Structured interview preparation plan grounded in resume and job description."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    job_description_id: Optional[int] = None
    job_title: Optional[str] = None
    technical_questions: List[InterviewQuestionItem] = Field(default_factory=list)
    hr_questions: List[InterviewQuestionItem] = Field(default_factory=list)
    project_and_experience_questions: List[InterviewQuestionItem] = Field(default_factory=list)
    concept_questions: List[InterviewQuestionItem] = Field(default_factory=list)
    areas_to_prepare: List[str] = Field(default_factory=list)
    rag_sources: List[SourceReference] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None
