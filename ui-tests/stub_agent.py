"""Deterministic, model-free agent used only by the Galata UI tests.

Point the extension at it with::

    DEEPAGENT_AGENT_SPEC=<abs path>/stub_agent.py:graph

It's a real compiled LangGraph graph (so it streams through the exact same
``langstage_core`` path the production agent uses, including
token-by-token ``messages``-mode streaming) but the "model" is a local echo that
replays the user's last message — no API key, fully deterministic.

Two messages do something else: "two approvals" runs two parallel branches that each
wait for their own approval, and "report progress" reports progress for a few seconds.
"""
from __future__ import annotations

import time
from typing import Any, Iterator, List, Optional

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import START, END, MessagesState, StateGraph
from langgraph.types import interrupt


def _last_human(messages: List[BaseMessage]) -> str:
    for message in reversed(messages):
        if getattr(message, "type", None) == "human":
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


class EchoChatModel(BaseChatModel):
    """A no-API chat model that echoes the user's last message, with streaming."""

    @property
    def _llm_type(self) -> str:
        return "echo-stub"

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        text = f"stub reply: {_last_human(messages)}"
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    def _stream(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        text = f"stub reply: {_last_human(messages)}"
        tokens = text.split(" ")
        for i, token in enumerate(tokens):
            piece = token if i == len(tokens) - 1 else token + " "
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager is not None:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk


_model = EchoChatModel()


def _respond(state: MessagesState) -> dict:
    return {"messages": [_model.invoke(state["messages"])]}


def _branch(name: str):
    def node(state: MessagesState) -> dict:
        answer = interrupt(
            {
                "action_requests": [{"name": name, "args": {}}],
                "review_configs": [
                    {"action_name": name, "allowed_decisions": ["approve", "reject"]}
                ],
            }
        )["decisions"][0]
        return {"messages": [AIMessage(f"{name}: {answer['type']}")]}

    return node


def _progress(state: MessagesState) -> dict:
    write = get_stream_writer()
    for i in range(1, 9):
        write({"progress": f"checked {i}/8 packages"})
        time.sleep(0.5)
    return {"messages": [AIMessage("All packages checked.")]}


def _route(state: MessagesState):
    text = _last_human(state["messages"]).lower()
    if "two approvals" in text:
        return ["send_email", "post_note"]
    return "progress" if "report progress" in text else "respond"


_builder = StateGraph(MessagesState)
_builder.add_node("respond", _respond)
_builder.add_node("send_email", _branch("send_email"))
_builder.add_node("post_note", _branch("post_note"))
_builder.add_node("progress", _progress)
_builder.add_conditional_edges(START, _route, ["respond", "send_email", "post_note", "progress"])
for _name in ("respond", "send_email", "post_note", "progress"):
    _builder.add_edge(_name, END)

graph = _builder.compile(checkpointer=MemorySaver())
graph.name = "Stub Agent"
