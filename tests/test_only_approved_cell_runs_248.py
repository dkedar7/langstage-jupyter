"""Approve runs the code on the card, or nothing (gh #248).

The middleware pauses before any call of a message runs, so an insert or edit listed before
``execute_cell`` changed the notebook after the Approve, and other code ran.
"""

import nbformat
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from langstage_jupyter import notebook_tools as nt
from langstage_jupyter.agent_wrapper import AgentWrapper

NB = "a.ipynb"


class _Model(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def book(tmp_path, monkeypatch):
    """A one-cell notebook on disk, and the sources that reached the kernel."""
    path = tmp_path / NB
    nbformat.write(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("'safe'")]), path)
    monkeypatch.setattr(nt, "_load_notebook", lambda p: nbformat.read(path, as_version=4))
    monkeypatch.setattr(nt, "_save_notebook", lambda nb, p: nbformat.write(nb, path))
    ran = []

    class Client:
        def execute(self, source, **kw):
            ran.append(source)
            raise nt.NotebookToolError("stopped here by the test")

    monkeypatch.setattr(nt, "_connect_kernel", lambda p: Client())
    monkeypatch.setattr(nt, "_kernel_identity", lambda c, t: None)
    return path, ran


def _call(name, i, **args):
    return {"name": name, "id": f"c{i}", "args": {"notebook_path": NB, **args}}


def _agent(*steps):
    messages = [AIMessage("", tool_calls=list(calls)) for calls in steps] + [AIMessage("done")]
    w = AgentWrapper.__new__(AgentWrapper)
    w.agent = create_agent(
        _Model(messages=iter(messages), disable_streaming=True), nt.NOTEBOOK_TOOLS,
        middleware=[HumanInTheLoopMiddleware(interrupt_on={"execute_cell": True, "delete_cell": True})],
        checkpointer=MemorySaver())
    w._agui_agent, w.load_error = None, None
    return w


def _shown(frames):
    return [p for f in frames if f.get("status") == "interrupt" for p in f["interrupt"]["cell_previews"]]


APPROVE = [{"type": "approve"}]


@pytest.mark.parametrize("change", [
    _call("insert_code_cell", 1, code="'new'", cell_index=-1),
    _call("modify_cell", 1, cell_index=0, new_code="'new'"),
])
def test_code_changed_in_the_same_message_is_not_run_unseen(book, change):
    _, ran = book
    w = _agent([change, _call("execute_cell", 2)], [_call("execute_cell", 3)])
    assert _shown(list(w.execute(message="go", thread_id="t")))[0]["source"] == "'safe'"

    frames = list(w.execute(decisions=APPROVE, thread_id="t"))
    assert ran == [], "code the person never saw reached the kernel"
    assert "nothing was run" in str(frames)
    # The agent asks again, and now the card has the code that runs.
    assert _shown(frames)[0]["source"] == "'new'"
    list(w.execute(decisions=APPROVE, thread_id="t"))
    assert ran == ["'new'"]


def test_a_cell_that_did_not_exist_yet_is_not_run_unseen(book):
    _, ran = book
    w = _agent([_call("insert_code_cell", 1, code="'new'", cell_index=-1), _call("execute_cell", 2, cell_index=1)])
    assert "error" in _shown(list(w.execute(message="go", thread_id="t")))[0]
    list(w.execute(decisions=APPROVE, thread_id="t"))
    assert ran == []


def test_delete_removes_only_the_cell_shown(book):
    path, _ = book
    w = _agent([_call("insert_code_cell", 1, code="'keep'", cell_index=0), _call("delete_cell", 2, cell_index=0)])
    list(w.execute(message="go", thread_id="t"))
    assert "nothing was deleted" in str(list(w.execute(decisions=APPROVE, thread_id="t")))
    assert [c.source for c in nbformat.read(path, as_version=4).cells] == ["'keep'", "'safe'"]


def test_an_edit_that_names_another_cell_does_not_run_it_unseen(book):
    """gh #230: Edit wasn't checked, so changing ``cell_index`` ran a cell no card showed."""
    path, ran = book
    nb = nbformat.read(path, as_version=4)
    nb.cells.append(nbformat.v4.new_code_cell("'other'"))
    nbformat.write(nb, path)
    w = _agent([_call("execute_cell", 1, cell_index=0)], [_call("execute_cell", 2, cell_index=1)])
    list(w.execute(message="go", thread_id="t"))
    action = {"name": "execute_cell", "args": {"notebook_path": NB, "cell_index": 1}}
    frames = list(w.execute(decisions=[{"type": "edit", "edited_action": action}], thread_id="t"))
    assert ran == [] and "nothing was run" in str(frames)
    # The agent calls again, and the new card has that cell's code.
    assert _shown(frames)[0]["source"] == "'other'"
    list(w.execute(decisions=APPROVE, thread_id="t"))
    assert ran == ["'other'"]


def test_an_edit_that_keeps_the_cell_runs_it(book):
    _, ran = book
    w = _agent([_call("execute_cell", 1)])
    list(w.execute(message="go", thread_id="t"))
    action = {"name": "execute_cell", "args": {"notebook_path": NB, "cell_index": 0}}
    list(w.execute(decisions=[{"type": "edit", "edited_action": action}], thread_id="t"))
    assert ran == ["'safe'"]


def test_an_unchanged_cell_runs_and_the_approval_is_used_once(book):
    _, ran = book
    w = _agent([_call("execute_cell", 1), _call("execute_cell", 2, cell_index=0)])
    list(w.execute(message="go", thread_id="t"))
    list(w.execute(decisions=APPROVE * 2, thread_id="t"))
    assert ran == ["'safe'"] * 2
    from langstage_jupyter.cell_approval import _APPROVED

    assert not _APPROVED.get("t")
