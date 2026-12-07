"""BankingAgent: the single entry point. Wraps the LangChain graph with the deterministic guardrails."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

from ..config import AgentSettings
from ..errors import ServiceUnavailable
from .guardrails import BLOCKED_REPLY, InputGuard, OutputGuard, ToolCallRecord, TurnRegistry
from .ports import AgentGateway, AuditSink, NullAudit
from .prompts import CANARY, SYSTEM_PROMPT
from .tools import build_tools

log = logging.getLogger("novabank.agent")


@dataclass
class AgentResult:
    reply: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    blocked: bool = False


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


class BankingAgent:
    def __init__(
        self,
        model,
        gateway: AgentGateway,
        settings: AgentSettings | None = None,
        audit: AuditSink | None = None,
        checkpointer=None,
    ):
        self.settings = settings or AgentSettings()
        self.audit = audit or NullAudit()
        self._turns = TurnRegistry()
        self._input = InputGuard(self.settings.max_message_chars)
        self._output = OutputGuard(CANARY)
        self.tools = build_tools(gateway, self._turns, self.audit, self.settings.max_tool_calls_per_turn)
        self._graph = create_agent(
            model, self.tools, system_prompt=SYSTEM_PROMPT, checkpointer=checkpointer or InMemorySaver()
        )

    @classmethod
    def with_anthropic(
        cls,
        gateway: AgentGateway,
        settings: AgentSettings | None = None,
        audit: AuditSink | None = None,
        checkpointer=None,
    ) -> BankingAgent:
        from langchain_anthropic import ChatAnthropic

        s = settings or AgentSettings()
        # No temperature: recent Claude models reject it and use their own default.
        return cls(ChatAnthropic(model=s.model, max_tokens=s.max_tokens), gateway, s, audit, checkpointer)

    def run(self, customer_id: int, thread_id: str, message: str) -> AgentResult:
        guard = self._input.check(message)
        if not guard.allowed:
            self.audit.record("agent_input_blocked", customer_id, {"reason": guard.reason})
            reply = (
                BLOCKED_REPLY
                if guard.reason == "override_attempt"
                else (
                    "Please send a shorter, non-empty message."
                    if guard.reason in ("too_long", "empty")
                    else BLOCKED_REPLY
                )
            )
            return AgentResult(reply, [], [f"input_blocked:{guard.reason}"], blocked=True)

        turn = self._turns.open(customer_id)
        try:
            result = self._graph.invoke(
                {"messages": [{"role": "user", "content": guard.message}]},
                config={
                    "configurable": {"thread_id": f"{customer_id}:{thread_id}", "turn_id": turn.turn_id},
                    "recursion_limit": self.settings.recursion_limit,
                },
            )
            reply = _text(result["messages"][-1].content) or "Sorry, I couldn't produce a reply."
        except Exception as e:  # provider/network/graph failures must not leak internals
            if type(e).__name__ == "GraphRecursionError":
                turn.events.append("recursion_limit")
                reply = "I couldn't finish that in one go. Could you rephrase or break it into smaller steps?"
            else:
                log.exception("agent invocation failed")
                self._turns.close(turn.turn_id)
                raise ServiceUnavailable("The assistant is temporarily unavailable. Please try again.") from e
        reply = self._output.check(reply, turn)
        for ev in turn.events:
            self.audit.record("agent_guard_event", customer_id, {"event": ev})
        self._turns.close(turn.turn_id)
        return AgentResult(reply, turn.tool_calls, turn.events)
