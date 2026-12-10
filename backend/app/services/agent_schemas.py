"""Pydantic schemas for the Phase 4 Agentic AI Career Agent."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.schemas import ChatTurn, SourceReference
from app.services.job_schemas import JobRecommendationsResponse


class AgentChatRequest(BaseModel):
    """Request payload for POST /agent/chat."""

    message: str = Field(..., min_length=1, max_length=10000)
    # File name of a resume attached with this message, shown with it in the chat.
    attachment_name: Optional[str] = Field(default=None, max_length=255)
    # Set by the server, not the browser: jobs already shown in this chat, so
    # "find more" brings new ones.
    exclude_job_urls: List[str] = Field(default_factory=list, exclude=True)
    resume_id: Optional[int] = None
    job_description_id: Optional[int] = None
    job_description: Optional[str] = Field(default=None, max_length=50000)
    max_steps: int = Field(default=5, ge=1, le=8)
    use_rag: bool = True
    # Earlier turns, oldest first. Only the last few are sent to the model.
    history: List[ChatTurn] = Field(default_factory=list, max_length=50)
    # Reply language, e.g. "hi-IN". The message is translated to English for the
    # agent and the answer translated back, using Sarvam AI.
    language: Optional[str] = Field(default=None, max_length=10)
    # Chat to continue; a new one is created when missing or unknown.
    conversation_id: Optional[int] = None


class AgentExecutionStep(BaseModel):
    """Represents one planning or tool-execution step taken by the Career Agent."""

    step_number: int
    action: str  # "call_tool" | "final_answer" | "rag_retrieval" | "synthesis"
    thought: Optional[str] = None
    tool_name: Optional[str] = None
    arguments: Optional[Dict[str, Any]] = None
    status: str  # "success" | "skipped_duplicate" | "invalid_tool" | "error"
    output_summary: Optional[str] = None
    error: Optional[str] = None


class AgentChatResponse(BaseModel):
    """Structured response payload for POST /agent/chat."""

    answer: str
    tools_used: List[str] = Field(default_factory=list)
    execution_steps: List[AgentExecutionStep] = Field(default_factory=list)
    sources: List[SourceReference] = Field(default_factory=list)
    used_rag: bool = False
    success: bool = True
    status: str = "completed"
    provider: Optional[str] = None
    model: Optional[str] = None
    # Which resume the tools read, and whether it was picked automatically
    # (the newest upload) because none was selected.
    resume_id_used: Optional[int] = None
    resume_filename_used: Optional[str] = None
    resume_auto_selected: bool = False
    # Structured results of the last discover_jobs call, for job cards in the UI.
    job_results: Optional[JobRecommendationsResponse] = None
    # Set when the request asked for another language: the reply language, and
    # the English message and answer, which the UI sends back as history.
    language: Optional[str] = None
    message_english: Optional[str] = None
    answer_english: Optional[str] = None
    translation_error: Optional[str] = None
    conversation_id: Optional[int] = None
