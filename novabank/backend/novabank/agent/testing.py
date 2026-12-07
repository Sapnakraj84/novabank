"""Test doubles for the LLM so the whole agent can be exercised offline and deterministically."""

from __future__ import annotations

import re
import uuid

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult


def say(text: str) -> AIMessage:
    return AIMessage(content=text)


def tool_call(name: str, **args) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": "c" + uuid.uuid4().hex[:8], "type": "tool_call"}]
    )


class ScriptedModel(BaseChatModel):
    """Replays a fixed list of AIMessages (tool calls / text). Perfect for simulating a *misbehaving* model."""

    script: list = []
    i: int = 0

    def bind_tools(self, tools, **kw):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        msg = self.script[min(self.i, len(self.script) - 1)]
        self.i += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

    @property
    def _llm_type(self) -> str:
        return "scripted"


class KeywordModel(BaseChatModel):
    """Tiny rule-based 'LLM' so the CLI/demo works with no API key. Not an NLU system."""

    def bind_tools(self, tools, **kw):
        return self

    @property
    def _llm_type(self) -> str:
        return "keyword"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        last = messages[-1]
        if isinstance(last, ToolMessage):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content=str(last.content)))])
        text = str(last.content).lower() if isinstance(last, HumanMessage) else ""
        if m := re.search(r"(?:send|transfer|pay)\s+\$?(\d+(?:\.\d+)?)\s+(?:to\s+)?(?:account\s+)?(\d{3,6})", text):
            msg = tool_call("request_transfer", to_account=int(m.group(2)), amount=float(m.group(1)))
        elif re.search(r"fraud|suspicious|flagged|unusual", text):
            msg = tool_call("list_fraud_alerts")
        elif "balance" in text:
            msg = tool_call("get_account_balance")
        elif re.search(r"transaction|history|recent", text):
            msg = tool_call("list_recent_transactions", limit=5)
        elif "eligib" in text:
            msg = tool_call("check_loan_eligibility")
        elif "loan" in text:
            msg = tool_call("start_loan_application")
        else:
            msg = say(
                "I can check your balance, prepare a transfer, check loan eligibility, or help with a transaction issue."
            )
        return ChatResult(generations=[ChatGeneration(message=msg)])
