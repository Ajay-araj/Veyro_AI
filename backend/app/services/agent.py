"""Main Phase 4 Agentic AI Career Agent orchestrator (controlled ReAct loop)."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import JobDescription, Resume
from app.routers.chat import should_retrieve
from app.schemas import format_history
from app.services.agent_schemas import AgentChatRequest, AgentChatResponse
from app.services.agent_state import AgentState
from app.services.agent_tools import (
    AgentToolContext,
    AgentToolRegistry,
    format_job_results,
    summarize_job_results,
)
from app.services.ai_provider import (
    AIService,
    AllProvidersFailedError,
    NonRecoverableAIError,
)
from app.services.career_tools_common import (
    UNTRUSTED_DATA_RULE,
    ToolOutputError,
    fetch_memory_context,
    fetch_rag_context,
    optional_clean_str,
    parse_json_object,
    untrusted,
)
from app.services.job_discovery import JobDiscoveryService
from app.services.job_schemas import JobRecommendationsResponse
from app.services.retrieval_service import RetrievalService

logger = logging.getLogger("veyro.career_agent")

_AGENT_SYSTEM_PROMPT = (
    "You are Veyro, a job-finding assistant. Your main job: find jobs worth applying to for the "
    "user, using their resume and profile (target role, location, expected salary), and help "
    "them apply. You also answer career questions with the tools below.\n"
    "When the user asks for jobs, call discover_jobs. Fill location, experience level and "
    "min_salary from the message, else leave them out: the user's saved profile fills the gaps.\n"
    "Job titles: job sites search by title, so turn what the user describes into up to 3 "
    "concrete titles in roles. Examples: languages and communication skills -> ['customer "
    "support executive', 'bilingual voice process', 'translator']; good with people -> "
    "['sales executive', 'front office executive']. If they name a title or a kind "
    "of work, use it. Veyro covers every kind of work, not only tech: hotels, shipping, nursing, "
    "teaching, driving, sales, trades and so on. Put what they asked for first in roles, then up "
    "to 2 other common titles for the SAME work (hotel management jobs -> ['hotel management', "
    "'front office executive', 'food and beverage manager']). "
    "When they name a technology or speciality, keep it in every title (python developer -> "
    "['python developer', 'django developer', 'python backend developer'], not 'software engineer'). Never swap in titles from the "
    "resume or from earlier messages when they ask for something else.\n"
    "When the user describes skills, languages or wishes, pass them in about_me. If the request "
    "is about different work than the resume (or 'any job'), set match_with_resume to false so "
    "the jobs are not judged by the resume's tech skills. 'Anywhere in India' -> location "
    "'India'.\n"
    "More jobs: when the user asks for more (\"show more\", \"find more\", \"next\"), call "
    "discover_jobs again with the same titles and location as before; jobs already shown in "
    "this chat are left out automatically, so new ones come back.\n"
    "Jobs vs internships: set job_type 'internship' only when the user asks for internships, "
    "'any' when they want both, and otherwise 'job' (internships are then left out). In your "
    "answer, call each result a job or an internship as its list entry says.\n\n"
    "How to write answers (the chat shows them as Markdown):\n"
    "- Be brief and warm: 2-6 short sentences or a few bullets. Plain words, no jargon.\n"
    "- Never use # headings, horizontal rules (---), tables, bold text, links or URLs, or the "
    "words 'tool', 'RAG', 'observation' or 'grounded'. Job links are already on the job cards.\n"
    "- After discover_jobs, the jobs appear as cards under your answer, so do NOT list them "
    "again. Say how many were scanned, how many are worth applying to (4/5 or more), name the "
    "best one or two and why, and suggest the next step (press Apply on a card).\n"
    "- If no job scored 4/5 or more, say so plainly and suggest one change (wider location, "
    "different role wording, or a skill to add).\n\n"
    "Strict Grounding & Safety Rules:\n"
    "1. Use ONLY observed tool outputs, retrieved RAG evidence, and saved user memories as facts.\n"
    "2. NEVER invent resume skills, work history, degrees, job requirements, or tool results.\n"
    "3. Only call tools from the provided tool registry. Never request arbitrary code, shell, email, "
    "job-application, or external web scraping actions.\n"
    "4. Select ONLY the tools relevant to the user's request. For simple greetings or general questions "
    "that do not need tools, respond directly with 'final_answer'.\n"
    "5. Do NOT repeat a tool call with identical arguments.\n"
    "6. When information is missing (e.g. no job description supplied for matching), either ask clearly "
    "or explain what is missing.\n"
    f"7. {UNTRUSTED_DATA_RULE}\n\n"
    "Response Format (return ONLY a valid JSON object):\n"
    "- To call a tool:\n"
    '  {"action": "call_tool", "thought": "brief reason", "tool_name": "<name>", "arguments": {...}}\n'
    "- To deliver your final answer:\n"
    '  {"action": "final_answer", "thought": "brief reason", "answer": "well-structured grounded answer"}'
)

_SYNTHESIS_SYSTEM_PROMPT = (
    "You are Veyro, a job-finding assistant. Write a short, plain final answer (2-6 sentences or "
    "a few bullets; no # headings, no --- lines, no tables) using ONLY the observed tool outputs, "
    "retrieved evidence, and saved user memories below. If jobs were found, don't list them: they "
    "are shown as cards; summarise how many are worth applying to and the best one or two. "
    "Never invent qualifications or requirements not present in the observations. "
    "If any tool failed or information was missing, state that transparently.\n"
    f"{UNTRUSTED_DATA_RULE}"
)

# Limits that keep each planner prompt small: every step re-sends the context.
MAX_CONTEXT_ITEMS = 10
MAX_OBSERVATIONS_IN_PROMPT = 6
MAX_OBSERVATION_DATA_CHARS = 1500


def _agent_time_budget_seconds() -> float:
    """Total time one agent request may spend before it stops and reports."""
    try:
        return max(10.0, float(os.getenv("AGENT_TIME_BUDGET_SECONDS", "90")))
    except ValueError:
        return 60.0


def _expose_thoughts() -> bool:
    """Whether the model's private reasoning is returned to the UI (on for demos)."""
    return os.getenv("AGENT_EXPOSE_THOUGHTS", "true").strip().lower() not in {"0", "false", "no"}


def _looks_like_broken_json(text: str) -> bool:
    """Return True if a reply seems to be a JSON action that failed to parse."""
    stripped = text.lstrip("`").lstrip()
    if stripped.lower().startswith("json"):
        stripped = stripped[4:].lstrip()
    return stripped.startswith("{") or '"action"' in text


def _step_timeout(ai_service: Any, remaining: float) -> float:
    """Use the service's normal timeout, but never more than the time left."""
    configured = getattr(ai_service, "timeout", None)
    if isinstance(configured, (int, float)) and configured > 0:
        return min(float(configured), remaining)
    return remaining


def _latest_job_results(state: AgentState) -> Optional[Dict[str, Any]]:
    """Return the data of the most recent successful discover_jobs call, if any."""
    for obs in reversed(state.tool_observations):
        if obs.get("tool_name") == "discover_jobs" and obs.get("success") and obs.get("data"):
            return obs["data"]
    return None


def _compact_observations(observations: List[Dict[str, Any]]) -> str:
    """Render recent tool observations with their data trimmed, wrapped as untrusted."""
    compact: List[Dict[str, Any]] = []
    for obs in observations[-MAX_OBSERVATIONS_IN_PROMPT:]:
        item = {k: v for k, v in obs.items() if k != "data"}
        if obs.get("tool_name") == "discover_jobs" and obs.get("data") is not None:
            # A short list with every link, instead of JSON cut off before the URLs.
            item["results"] = format_job_results(obs["data"])
        elif obs.get("data") is not None:
            data_json = json.dumps(obs["data"], default=str)
            if len(data_json) > MAX_OBSERVATION_DATA_CHARS:
                data_json = data_json[:MAX_OBSERVATION_DATA_CHARS] + "... [truncated]"
            item["data"] = data_json
        compact.append(item)
    skipped = len(observations) - len(compact)
    header = f"({skipped} earlier observation(s) omitted)\n" if skipped > 0 else ""
    return header + untrusted(json.dumps(compact, indent=2, default=str))


class CareerAgent:
    """Single-agent ReAct orchestrator reusing unified Gemini/Groq, RAG, and Phase 3 tools."""

    def __init__(
        self,
        *,
        registry: Optional[AgentToolRegistry] = None,
    ) -> None:
        self.registry = registry or AgentToolRegistry()

    def _build_available_context_summary(
        self,
        db: Session,
        request: AgentChatRequest,
    ) -> Dict[str, Any]:
        """Inspect available SQLite resumes, saved job descriptions, and user memories."""
        resumes = db.query(Resume).order_by(Resume.id.desc()).limit(MAX_CONTEXT_ITEMS).all()
        jobs = (
            db.query(JobDescription)
            .order_by(JobDescription.id.desc())
            .limit(MAX_CONTEXT_ITEMS)
            .all()
        )
        memories = fetch_memory_context(db)

        return {
            "available_resumes": [{"id": r.id, "filename": r.filename} for r in resumes],
            "available_job_descriptions": [
                {"id": j.id, "title": j.title, "company": j.company} for j in jobs
            ],
            "saved_memories": memories,
            "request_defaults": {
                "resume_id": request.resume_id,
                "job_description_id": request.job_description_id,
                "has_inline_job_description": bool(
                    request.job_description and request.job_description.strip()
                ),
            },
        }

    def _build_planner_prompt(
        self,
        *,
        user_message: str,
        context_summary: Dict[str, Any],
        rag_text: str,
        state: AgentState,
    ) -> str:
        """Assemble the ReAct planning prompt with tool catalog and prior observations."""
        tool_catalog = "\n".join(
            f"- {item['name']}: {item['description']}" for item in self.registry.list_tools()
        )
        parts = [
            f"Registered Tools:\n{tool_catalog}",
            f"Available User Context:\n{json.dumps(context_summary, indent=2)}",
        ]
        if rag_text:
            parts.append(f"Retrieved RAG Evidence:\n{untrusted(rag_text)}")
        parts.append(f"User Request:\n{user_message}")

        if state.tool_observations:
            parts.append(
                "Previous Tool Observations:\n" + _compact_observations(state.tool_observations)
            )
        parts.append(
            f"Step {state.step_count + 1} of {state.max_steps}. "
            "Choose the next JSON action ('call_tool' or 'final_answer')."
        )
        return "\n\n".join(parts)

    def _synthesize_after_max_steps(
        self,
        *,
        ai_service: AIService,
        user_message: str,
        context_summary: Dict[str, Any],
        rag_text: str,
        state: AgentState,
    ) -> AgentChatResponse:
        """Produce a grounded final answer when max_steps is reached."""
        parts = [
            f"User Request:\n{user_message}",
            f"Available User Context:\n{json.dumps(context_summary, indent=2)}",
        ]
        if rag_text:
            parts.append(f"Retrieved RAG Evidence:\n{untrusted(rag_text)}")
        if state.tool_observations:
            parts.append(
                "Tool Observations Collected:\n" + _compact_observations(state.tool_observations)
            )
        parts.append("Provide the final grounded answer now without calling more tools.")

        try:
            synth_resp = ai_service.generate(
                "\n\n".join(parts),
                system_instruction=_SYNTHESIS_SYSTEM_PROMPT,
            )
            state.last_provider = synth_resp.provider
            state.last_model = synth_resp.model
            answer = synth_resp.text
            state.record_step(
                action="synthesis",
                status="success",
                thought="Synthesized final answer after reaching maximum tool execution steps.",
                output_summary="Generated grounded synthesis response.",
            )
            return AgentChatResponse(
                answer=answer,
                tools_used=state.tools_used,
                execution_steps=state.execution_steps,
                sources=state.sources,
                used_rag=state.used_rag,
                success=True,
                status="completed_max_steps",
                provider=state.last_provider,
                model=state.last_model,
            )
        except AllProvidersFailedError as exc:
            state.record_step(
                action="synthesis",
                status="error",
                error=exc.message,
            )
            return AgentChatResponse(
                answer="AI services are temporarily unavailable. Please try again shortly.",
                tools_used=state.tools_used,
                execution_steps=state.execution_steps,
                sources=state.sources,
                used_rag=state.used_rag,
                success=False,
                status="provider_unavailable",
                provider=state.last_provider,
                model=state.last_model,
            )

    @staticmethod
    def _stop_for_time_budget(state: AgentState) -> AgentChatResponse:
        """Return the tool results gathered so far when the time budget runs out."""
        summaries = [
            f"- {obs.get('tool_name')}: {obs.get('summary')}"
            for obs in state.tool_observations
            if obs.get("success") and obs.get("summary")
        ]
        jobs_data = _latest_job_results(state)
        if jobs_data is not None:
            # The search finished; the jobs are shown as cards under this reply.
            answer = summarize_job_results(jobs_data)
        else:
            answer = "This request took too long to finish, so I stopped early."
            if summaries:
                answer += " Here is what I found so far:\n" + "\n".join(summaries)
            answer += "\nTry a narrower question, or run one tool at a time."
        state.record_step(
            action="final_answer",
            status="error",
            error="Time budget reached.",
        )
        return AgentChatResponse(
            answer=answer,
            tools_used=state.tools_used,
            execution_steps=state.execution_steps,
            sources=state.sources,
            used_rag=state.used_rag,
            success=False,
            status="time_budget_exceeded",
            provider=state.last_provider,
            model=state.last_model,
        )

    def run(
        self,
        request: AgentChatRequest,
        *,
        db: Session,
        ai_service: AIService,
        retrieval_service: Optional[RetrievalService] = None,
        job_discovery_service: Optional[JobDiscoveryService] = None,
    ) -> AgentChatResponse:
        """Run the agent, then say which resume it used and hide thoughts if configured."""
        auto_selected = False
        if request.resume_id is None:
            latest = db.query(Resume).order_by(Resume.id.desc()).first()
            if latest is not None:
                request = request.model_copy(update={"resume_id": latest.id})
                auto_selected = True

        holder: Dict[str, AgentState] = {}
        response = self._run(
            request,
            db=db,
            ai_service=ai_service,
            retrieval_service=retrieval_service,
            job_discovery_service=job_discovery_service,
            state_holder=holder,
        )

        # Job search results go back as data so the UI can show cards and links,
        # whatever the model wrote in its answer.
        state = holder.get("state")
        if state is not None:
            jobs_data = _latest_job_results(state)
            if jobs_data is not None:
                response.job_results = JobRecommendationsResponse.model_validate(jobs_data)

        if request.resume_id is not None:
            resume = db.query(Resume).filter(Resume.id == request.resume_id).first()
            if resume is not None:
                response.resume_id_used = resume.id
                response.resume_filename_used = resume.filename
                response.resume_auto_selected = auto_selected

        if not _expose_thoughts():
            for step in response.execution_steps:
                step.thought = None
        return response

    def _run(
        self,
        request: AgentChatRequest,
        *,
        db: Session,
        ai_service: AIService,
        retrieval_service: Optional[RetrievalService] = None,
        job_discovery_service: Optional[JobDiscoveryService] = None,
        state_holder: Optional[Dict[str, AgentState]] = None,
    ) -> AgentChatResponse:
        """Execute the controlled agentic workflow for a user message."""
        question = request.message.strip()
        state = AgentState(user_message=question, max_steps=request.max_steps)
        if state_holder is not None:
            state_holder["state"] = state
        deadline = time.monotonic() + _agent_time_budget_seconds()
        json_retry_used = False

        history_block = format_history(request.history)
        prompt_message = (
            f"{history_block}\n\nCurrent message:\n{question}" if history_block else question
        )

        context_summary = self._build_available_context_summary(db, request)

        rag_text = ""
        if request.use_rag and retrieval_service is not None and should_retrieve(question):
            rag_text, rag_sources = fetch_rag_context(
                retrieval_service,
                question,
                top_k=5,
                active_resume_id=request.resume_id,
            )
            if rag_sources:
                state.add_sources(rag_sources)
                state.record_step(
                    action="rag_retrieval",
                    status="success",
                    thought="Retrieved relevant knowledge chunks from vector store.",
                    output_summary=f"Retrieved {len(rag_sources)} RAG source chunk(s).",
                )

        tool_ctx = AgentToolContext(
            db=db,
            ai_service=ai_service,
            retrieval_service=retrieval_service,
            job_discovery_service=job_discovery_service,
            default_resume_id=request.resume_id,
            default_job_description_id=request.job_description_id,
            default_job_description=request.job_description,
            use_rag=request.use_rag,
            exclude_job_urls=list(request.exclude_job_urls),
        )

        while state.can_continue():
            remaining = deadline - time.monotonic()
            if remaining < 10:
                # Stop before the browser gives up waiting, and report what was found.
                return self._stop_for_time_budget(state)

            planner_prompt = self._build_planner_prompt(
                user_message=prompt_message,
                context_summary=context_summary,
                rag_text=rag_text,
                state=state,
            )
            state.step_count += 1

            try:
                ai_resp = ai_service.generate(
                    planner_prompt,
                    system_instruction=_AGENT_SYSTEM_PROMPT,
                    timeout=_step_timeout(ai_service, remaining),
                )
            except NonRecoverableAIError as exc:
                state.record_step(
                    action="final_answer",
                    status="error",
                    error=exc.message,
                )
                return AgentChatResponse(
                    answer=exc.message,
                    tools_used=state.tools_used,
                    execution_steps=state.execution_steps,
                    sources=state.sources,
                    used_rag=state.used_rag,
                    success=False,
                    status="provider_error",
                )
            except AllProvidersFailedError as exc:
                state.record_step(
                    action="final_answer",
                    status="error",
                    error=exc.message,
                )
                return AgentChatResponse(
                    answer=(
                        "AI services are temporarily unavailable (both primary and fallback "
                        "providers failed). Please try again shortly."
                    ),
                    tools_used=state.tools_used,
                    execution_steps=state.execution_steps,
                    sources=state.sources,
                    used_rag=state.used_rag,
                    success=False,
                    status="provider_unavailable",
                )

            state.last_provider = ai_resp.provider
            state.last_model = ai_resp.model

            try:
                decision = parse_json_object(ai_resp.text)
            except ToolOutputError:
                plain_answer = (ai_resp.text or "").strip()
                if _looks_like_broken_json(plain_answer) and not json_retry_used:
                    # A half-written JSON action would otherwise be shown to the
                    # user as the answer. Ask once for a valid JSON object.
                    json_retry_used = True
                    state.tool_observations.append(
                        {
                            "error": "Your last reply was not valid JSON.",
                            "instruction": "Reply with exactly one valid JSON object.",
                        }
                    )
                    state.record_step(
                        action="retry",
                        status="error",
                        error="Model reply was not valid JSON; asked again.",
                    )
                    continue
                # The model answered directly in natural language without a JSON wrapper.
                state.record_step(
                    action="final_answer",
                    status="success",
                    thought="Returned direct response from AI model.",
                    output_summary="Returned direct answer.",
                )
                return AgentChatResponse(
                    answer=plain_answer,
                    tools_used=state.tools_used,
                    execution_steps=state.execution_steps,
                    sources=state.sources,
                    used_rag=state.used_rag,
                    success=True,
                    status="completed",
                    provider=state.last_provider,
                    model=state.last_model,
                )

            action = (optional_clean_str(decision.get("action")) or "").lower()
            thought = optional_clean_str(decision.get("thought"))

            if action == "final_answer":
                answer = optional_clean_str(decision.get("answer")) or ai_resp.text.strip()
                state.record_step(
                    action="final_answer",
                    status="success",
                    thought=thought,
                    output_summary="Generated final grounded response.",
                )
                return AgentChatResponse(
                    answer=answer,
                    tools_used=state.tools_used,
                    execution_steps=state.execution_steps,
                    sources=state.sources,
                    used_rag=state.used_rag,
                    success=True,
                    status="completed",
                    provider=state.last_provider,
                    model=state.last_model,
                )

            if action != "call_tool":
                err = f"Unsupported agent action '{action or 'missing'}'."
                state.record_step(
                    action=action or "unknown",
                    status="error",
                    thought=thought,
                    error=err,
                )
                state.tool_observations.append({"error": err, "instruction": "Return 'call_tool' or 'final_answer'."})
                continue

            tool_name = optional_clean_str(decision.get("tool_name")) or ""
            raw_args = decision.get("arguments")

            if not self.registry.has_tool(tool_name):
                err = f"Invalid tool name '{tool_name}'. Only registered tools are allowed."
                state.record_step(
                    action="call_tool",
                    status="invalid_tool",
                    thought=thought,
                    tool_name=tool_name,
                    error=err,
                )
                state.tool_observations.append(
                    {
                        "tool_name": tool_name,
                        "success": False,
                        "error": err,
                    }
                )
                continue

            validated, normalized_args, validation_err = self.registry.validate_and_normalize(
                tool_name, raw_args
            )
            if validated is None or validation_err is not None:
                state.record_step(
                    action="call_tool",
                    status="error",
                    thought=thought,
                    tool_name=tool_name,
                    arguments=normalized_args if isinstance(normalized_args, dict) else None,
                    error=validation_err,
                )
                state.tool_observations.append(
                    {
                        "tool_name": tool_name,
                        "success": False,
                        "error": validation_err,
                    }
                )
                continue

            if state.is_duplicate_call(tool_name, normalized_args):
                dup_msg = (
                    f"Duplicate call to '{tool_name}' with unchanged arguments was skipped."
                )
                state.record_step(
                    action="call_tool",
                    status="skipped_duplicate",
                    thought=thought,
                    tool_name=tool_name,
                    arguments=normalized_args,
                    error=dup_msg,
                )
                state.tool_observations.append(
                    {
                        "tool_name": tool_name,
                        "status": "skipped_duplicate",
                        "message": dup_msg,
                    }
                )
                continue

            result = self.registry.execute(tool_name, raw_args, tool_ctx)
            state.mark_call_executed(tool_name, normalized_args)

            if result.success:
                if result.sources:
                    state.add_sources(result.sources)
                state.record_step(
                    action="call_tool",
                    status="success",
                    thought=thought,
                    tool_name=tool_name,
                    arguments=normalized_args,
                    output_summary=result.summary,
                )
                state.tool_observations.append(
                    {
                        "tool_name": tool_name,
                        "success": True,
                        "summary": result.summary,
                        "data": result.data,
                    }
                )
                if tool_name == "discover_jobs":
                    # The jobs show as cards; a short summary from the results is
                    # enough, and skipping another AI call keeps the search fast.
                    state.record_step(
                        action="final_answer",
                        status="success",
                        output_summary="Summarised the job search results.",
                    )
                    return AgentChatResponse(
                        answer=summarize_job_results(result.data or {}),
                        tools_used=state.tools_used,
                        execution_steps=state.execution_steps,
                        sources=state.sources,
                        used_rag=state.used_rag,
                        success=True,
                        status="completed",
                        provider=state.last_provider,
                        model=state.last_model,
                    )
            else:
                state.record_step(
                    action="call_tool",
                    status="error",
                    thought=thought,
                    tool_name=tool_name,
                    arguments=normalized_args,
                    error=result.error,
                )
                state.tool_observations.append(
                    {
                        "tool_name": tool_name,
                        "success": False,
                        "error": result.error,
                    }
                )
                if result.provider_unavailable:
                    return AgentChatResponse(
                        answer=(
                            "AI services became temporarily unavailable while executing a tool. "
                            "Please try again shortly."
                        ),
                        tools_used=state.tools_used,
                        execution_steps=state.execution_steps,
                        sources=state.sources,
                        used_rag=state.used_rag,
                        success=False,
                        status="provider_unavailable",
                        provider=state.last_provider,
                        model=state.last_model,
                    )

        # Max steps reached without explicit final_answer -> synthesize from observations
        return self._synthesize_after_max_steps(
            ai_service=ai_service,
            user_message=prompt_message,
            context_summary=context_summary,
            rag_text=rag_text,
            state=state,
        )
