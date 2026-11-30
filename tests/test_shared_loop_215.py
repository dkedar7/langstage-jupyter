"""Every turn runs on one long-lived event loop (gh #215).

Before: each turn (and each resume after Approve) ran on a fresh event loop that was
closed afterwards. A model client that caches an async HTTP pool, as the OpenAI SDK
does for ``ChatOpenAI``, keeps that pool bound to the loop that first used it, so
every turn after the first failed with "RuntimeError: Event loop is closed".

``LoopBoundModel`` stands in for such a client: it remembers the loop of its first
call and fails the same way when a later call runs on a different loop.
"""
import asyncio
import threading
import time

import pytest

pytest.importorskip("ag_ui_langgraph")

from langchain.agents import create_agent  # noqa: E402
from langchain.agents.middleware import HumanInTheLoopMiddleware  # noqa: E402
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.graph import START, MessagesState, StateGraph  # noqa: E402

from langstage_jupyter.agui_stream import CANCELLED_FRAME, build_session_agent, stream_updates_sync  # noqa: E402

_FIRST_LOOP: dict = {}


class LoopBoundModel(FakeMessagesListChatModel):
    """A fake model whose 'HTTP pool' is bound to the loop of its first call."""

    def bind_tools(self, tools, **kwargs):
        return self

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        loop = asyncio.get_running_loop()
        first = _FIRST_LOOP.setdefault(id(self), loop)
        if first is not loop:
            raise RuntimeError("Event loop is closed")
        return self._generate(messages, stop=stop, **kwargs)


@tool
def delete_file(path: str) -> str:
    """Delete a file."""
    return f"deleted {path}"


def _errors(frames):
    return [f for f in frames if f.get("status") == "error" or "error" in f]


def test_consecutive_turns_and_a_resume_share_one_loop():
    model = LoopBoundModel(responses=[
        AIMessage(content="one"),
        AIMessage(content="two"),
        AIMessage(content="", tool_calls=[{"name": "delete_file", "args": {"path": "a.txt"}, "id": "c1"}]),
        AIMessage(content="Deleted a.txt."),
    ])
    graph = create_agent(
        model, tools=[delete_file], checkpointer=InMemorySaver(),
        middleware=[HumanInTheLoopMiddleware(interrupt_on={"delete_file": True})],
    )
    agent = build_session_agent(graph)

    for text in ("first", "second"):
        frames = list(stream_updates_sync(agent, text, "t215"))
        assert not _errors(frames), frames
        assert frames[-1]["status"] == "complete"

    paused = list(stream_updates_sync(agent, "delete a.txt", "t215"))
    assert not _errors(paused), paused
    assert any(f.get("status") == "interrupt" or "interrupt" in f for f in paused), paused

    resumed = list(stream_updates_sync(agent, "", "t215", resume={"decisions": [{"type": "approve"}]}))
    assert not _errors(resumed), resumed
    assert resumed[-1]["status"] == "complete"


def test_turns_from_different_worker_threads_share_the_loop():
    """The server runs each turn in whichever worker thread is free."""
    model = LoopBoundModel(responses=[AIMessage(content=f"reply {i}") for i in range(3)])
    agent = build_session_agent(create_agent(model, tools=[], checkpointer=InMemorySaver()))
    results: list = []

    for i in range(3):
        t = threading.Thread(target=lambda i=i: results.append(list(stream_updates_sync(agent, f"m{i}", "t215b"))))
        t.start()
        t.join()

    assert len(results) == 3
    for frames in results:
        assert not _errors(frames), frames
        assert frames[-1]["status"] == "complete"


def _slow_graph(marks: list, name: str, delay: float):
    async def a(state):
        await asyncio.sleep(delay)
        marks.append(f"{name} a")
        return {"messages": [AIMessage(content="A")]}

    def b(state):
        marks.append(f"{name} b")
        return {"messages": [AIMessage(content="B")]}

    g = StateGraph(MessagesState)
    g.add_node("a", a)
    g.add_node("b", b)
    g.add_edge(START, "a")
    g.add_edge("a", "b")
    return g.compile(checkpointer=InMemorySaver())


def test_stopping_one_turn_leaves_a_concurrent_turn_running():
    """Two sidebars on the same loop: Stop in one must not cancel the other."""
    marks: list = []
    stopped = build_session_agent(_slow_graph(marks, "stopped", 1.0))
    running = build_session_agent(_slow_graph(marks, "running", 0.6))
    cancel = threading.Event()
    out: dict = {}

    def turn(key, agent, should_cancel):
        out[key] = list(stream_updates_sync(agent, "go", key, should_cancel=should_cancel))

    threads = [
        threading.Thread(target=turn, args=("stopped", stopped, cancel.is_set)),
        threading.Thread(target=turn, args=("running", running, lambda: False)),
    ]
    for t in threads:
        t.start()
    time.sleep(0.2)
    cancel.set()
    for t in threads:
        t.join(timeout=10)

    assert out["stopped"][-1] == CANCELLED_FRAME
    assert out["running"][-1]["status"] == "complete", out["running"]
    assert marks == ["running a", "running b"]
