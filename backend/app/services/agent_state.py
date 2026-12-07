"""Execution state management for the Phase 4 Career Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional, Set, Tuple

from app.schemas import SourceReference
from app.services.agent_schemas import AgentExecutionStep


@dataclass
class AgentState:
    """Tracks tool calls, duplicate prevention, RAG sources, and step limits."""

    user_message: str
    max_steps: int = 5
    step_count: int = 0
    tools_used: List[str] = field(default_factory=list)
    execution_steps: List[AgentExecutionStep] = field(default_factory=list)
    tool_observations: List[Dict[str, Any]] = field(default_factory=list)
    sources: List[SourceReference] = field(default_factory=list)
    used_rag: bool = False
    last_provider: Optional[str] = None
    last_model: Optional[str] = None
    _seen_calls: Set[Tuple[str, str]] = field(default_factory=set)
    _seen_source_keys: Set[Tuple[str, int, Optional[int]]] = field(default_factory=set)

    def can_continue(self) -> bool:
        """Return True if another agent planning/tool step is allowed."""
        return self.step_count < self.max_steps

    @staticmethod
    def _fingerprint(tool_name: str, arguments: Dict[str, Any]) -> Tuple[str, str]:
        """Build a canonical fingerprint for duplicate tool-call detection."""
        normalized = json.dumps(arguments or {}, sort_keys=True, default=str)
        return (tool_name, normalized)

    def is_duplicate_call(self, tool_name: str, arguments: Dict[str, Any]) -> bool:
        """Return True if the exact (tool_name, arguments) was already executed."""
        return self._fingerprint(tool_name, arguments) in self._seen_calls

    def mark_call_executed(self, tool_name: str, arguments: Dict[str, Any]) -> None:
        """Record an executed tool call fingerprint and tool name."""
        self._seen_calls.add(self._fingerprint(tool_name, arguments))
        if tool_name not in self.tools_used:
            self.tools_used.append(tool_name)

    def add_sources(self, new_sources: List[SourceReference]) -> None:
        """Merge source references without duplicates."""
        for src in new_sources:
            key = (src.source_type, src.source_id, src.chunk_index)
            if key not in self._seen_source_keys:
                self._seen_source_keys.add(key)
                self.sources.append(src)
        if self.sources:
            self.used_rag = True

    def record_step(
        self,
        *,
        action: str,
        status: str,
        thought: Optional[str] = None,
        tool_name: Optional[str] = None,
        arguments: Optional[Dict[str, Any]] = None,
        output_summary: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        """Append an execution step record."""
        self.execution_steps.append(
            AgentExecutionStep(
                step_number=len(self.execution_steps) + 1,
                action=action,
                thought=thought,
                tool_name=tool_name,
                arguments=arguments,
                status=status,
                output_summary=output_summary,
                error=error,
            )
        )
