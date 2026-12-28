"""Approvals of parallel branches are answered together, each by its interrupt id."""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.types import interrupt
from tornado.web import HTTPError

from langstage_jupyter import handlers
from langstage_jupyter.agent_wrapper import AgentWrapper

from test_resume_decisions_core227 import _resume_handler


def _branch(name):
    def node(state):
        get_stream_writer()(f"checking {name}")
        answer = interrupt({
            "action_requests": [{"name": name, "args": {}}],
            "review_configs": [{"action_name": name, "allowed_decisions": ["approve", "reject"]}],
        })
        return {"messages": [AIMessage(f"{name}: {answer['decisions'][0]['type']}")]}

    return node


@pytest.fixture
def paused(monkeypatch):
    """A paused wrapper, and the interrupt id of each action."""
    g = StateGraph(MessagesState)
    for name in ("send_email", "delete_file"):
        g.add_node(name, _branch(name))
        g.add_edge(START, name)
    w = AgentWrapper.__new__(AgentWrapper)
    w.agent, w._agui_agent, w.load_error = g.compile(), None, None
    frames = list(w.execute(message="go", thread_id="t"))
    monkeypatch.setattr(handlers, "get_agent", lambda: w)
    assert {f["text"] for f in frames if "progress" in f} == {
        "checking send_email", "checking delete_file"}
    return {f["interrupt"]["action_requests"][0]["name"]: f["interrupt"]["interrupt_id"]
            for f in frames if f["status"] == "interrupt"}


def _post(decisions):
    written = []
    handler = _resume_handler({"thread_id": "t", "decisions": decisions}, written)
    asyncio.run(handler.post())
    return "".join(written)


def test_each_approval_gets_its_own_answer(paused):
    out = _post({paused["send_email"]: [{"type": "approve"}],
                 paused["delete_file"]: [{"type": "reject"}]})
    assert "send_email: approve" in out
    assert "delete_file: reject" in out


def test_an_answer_that_leaves_one_out_is_a_400_and_nothing_runs(paused):
    email, delete = paused["send_email"], paused["delete_file"]
    for decisions, why in [
        ([{"type": "approve"}], "2 approvals are pending"),
        ({email: [{"type": "approve"}]}, "still needs an answer"),
        ({email: [{"type": "approve"}], delete: [{"type": "edit"}]}, "allowed: approve, reject"),
        ({email: [{"type": "approve"}], delete: [{"type": "approve"}], "x": []}, "no approval 'x'"),
    ]:
        with pytest.raises(HTTPError) as exc:
            _post(decisions)
        assert exc.value.status_code == 400
        assert why in exc.value.log_message
    # Still pending, so a full answer goes through.
    out = _post({email: [{"type": "approve"}], delete: [{"type": "approve"}]})
    assert "send_email: approve" in out and "delete_file: approve" in out
