"""The approval card shows the code of the cell it would run (gh #246)."""

import nbformat
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver

from langstage_jupyter import notebook_tools as nt
from langstage_jupyter.agent_wrapper import AgentWrapper
from langstage_jupyter.cell_approval import cell_preview


class _Model(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def notebook(tmp_path, monkeypatch):
    """A notebook of three cells, read from disk; returns a function that rewrites it."""
    monkeypatch.setattr(nt, "_load_notebook", lambda p: _read(tmp_path / p))

    def _read(path):
        if not path.exists():
            raise nt.NotebookNotFound(str(path))
        return nbformat.read(path, as_version=4)

    def write(*sources):
        nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(s) for s in sources])
        nbformat.write(nb, tmp_path / "a.ipynb")

    write("x = 1", "print(x)", "x + 1")
    return write


def _wrapper(*calls):
    """An agent that makes ``calls`` in one step, each waiting for approval."""
    ran = []

    def execute_cell(notebook_path: str, cell_index: int = -1) -> str:
        """Run a cell."""
        ran.append((notebook_path, cell_index))
        return "ran"

    turn = AIMessage("", tool_calls=[
        {"name": "execute_cell", "args": a, "id": f"c{i}"} for i, a in enumerate(calls)])
    agent = create_agent(
        _Model(messages=iter([turn, AIMessage("done")]), disable_streaming=True), [execute_cell],
        middleware=[HumanInTheLoopMiddleware(interrupt_on={"execute_cell": True})],
        checkpointer=MemorySaver())
    w = AgentWrapper.__new__(AgentWrapper)
    w.agent, w._agui_agent, w.load_error = agent, None, None
    return w, ran


def _interrupt(frames):
    frames = list(frames)
    assert any(f.get("status") == "interrupt" for f in frames), frames
    [frame] = [f["interrupt"] for f in frames if f.get("status") == "interrupt"]
    return frame


def test_the_card_carries_the_code_and_approve_runs_it(notebook):
    w, ran = _wrapper({"notebook_path": "a.ipynb", "cell_index": 1}, {"notebook_path": "a.ipynb"})
    asked = _interrupt(w.execute(message="go", thread_id="t"))
    assert asked["cell_previews"] == [
        {"cell": "a.ipynb, cell 1", "source": "print(x)"},
        {"cell": "a.ipynb, cell 2", "source": "x + 1"},  # -1 is the last cell
    ]
    list(w.execute(decisions=[{"type": "approve"}] * 2, thread_id="t"))
    assert len(ran) == 2


def test_a_cell_that_changed_is_shown_again_and_nothing_runs(notebook):
    w, ran = _wrapper({"notebook_path": "a.ipynb", "cell_index": 0})
    list(w.execute(message="go", thread_id="t"))
    notebook("import shutil", "print(x)")

    frames = list(w.execute(decisions=[{"type": "approve"}], thread_id="t"))
    again = _interrupt(frames)
    assert ran == [] and frames[-1] == {"status": "complete", "outcome": "interrupted"}
    assert again["cell_changed"] is True
    assert again["cell_previews"][0]["source"] == "import shutil"

    # Approving what is shown now goes through.
    list(w.execute(decisions=[{"type": "approve"}], thread_id="t"))
    assert ran == [("a.ipynb", 0)]


def test_reject_is_never_held_up(notebook):
    w, ran = _wrapper({"notebook_path": "a.ipynb", "cell_index": 0})
    list(w.execute(message="go", thread_id="t"))
    notebook("changed")
    frames = list(w.execute(decisions=[{"type": "reject"}], thread_id="t"))
    assert ran == [] and frames[-1]["outcome"] == "complete"


def test_a_cell_that_cannot_be_read_says_why():
    def preview(path, index=0, name="execute_cell"):
        return cell_preview({"name": name, "args": {"notebook_path": path, "cell_index": index}})

    assert ".." in preview("../a.ipynb")["error"] or "outside" in preview("../a.ipynb")["error"]
    assert preview("a.ipynb", name="read_cell") is None
    assert cell_preview("Send it?") is None
    assert cell_preview({"name": "execute_cell", "args": None}) is None


def test_missing_notebook_and_index(notebook):
    def preview(path, index):
        return cell_preview({"name": "delete_cell", "args": {"notebook_path": path, "cell_index": index}})

    assert preview("b.ipynb", 0)["error"] == "The notebook doesn't exist."
    assert "out of range" in preview("a.ipynb", 9)["error"]
    assert preview("a.ipynb", 0)["source"] == "x = 1"
