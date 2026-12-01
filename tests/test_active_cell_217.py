"""The agent is told which notebook cell is active, selection or not (gh #217).

The sidebar used to send a cell's index only as a side effect of a text
selection, so "why did this cell fail?" with the cursor merely in the cell left
the agent guessing. It now sends ``active_cell`` with every message while a
notebook is focused, and the context block gains one line naming it.
"""

import asyncio
import types
from unittest.mock import MagicMock, patch

import pytest
from tornado.web import Application

from langstage_jupyter import handlers
from langstage_jupyter.agent_wrapper import AgentWrapper, describe_active_cell


@pytest.mark.parametrize(
    "cell, line",
    [
        (
            {"index": 1, "cell_type": "code", "execution_count": 2, "has_error": True},
            "Active cell: index 1 (code, execution_count 2, last run raised an error)",
        ),
        (
            {"index": 0, "cell_type": "code", "execution_count": 5, "has_error": False},
            "Active cell: index 0 (code, execution_count 5)",
        ),
        (
            {"index": 3, "cell_type": "code", "execution_count": None, "has_error": False},
            "Active cell: index 3 (code, not run yet)",
        ),
        ({"index": 2, "cell_type": "markdown"}, "Active cell: index 2 (markdown)"),
        ({"index": 4, "cell_type": "raw", "has_error": True}, "Active cell: index 4 (raw)"),
        # An unknown type is read as code rather than dropping the index.
        ({"index": 0, "cell_type": "weird"}, "Active cell: index 0 (code, not run yet)"),
    ],
)
def test_describes_the_cell(cell, line):
    assert describe_active_cell(cell) == line


@pytest.mark.parametrize(
    "cell",
    [
        None,
        "cell_1",
        [],
        {},
        {"index": -1, "cell_type": "code"},
        {"index": "1", "cell_type": "code"},
        {"index": True, "cell_type": "code"},
        {"index": 1.5, "cell_type": "code"},
    ],
)
def test_malformed_input_adds_nothing(cell):
    assert describe_active_cell(cell) == ""


def test_execution_count_must_be_a_real_int():
    line = describe_active_cell({"index": 0, "cell_type": "code", "execution_count": True})
    assert line == "Active cell: index 0 (code, not run yet)"


@patch("langstage_jupyter.agent_wrapper.AgentWrapper._load_agent")
def test_sent_without_a_selection(mock_load):
    """The issue's repro: cursor in cell 1, nothing selected."""
    out = AgentWrapper()._append_context_to_message(
        "why did this cell fail?",
        {
            "focused_widget": "analysis.ipynb",
            "selected_text": "",
            "selection_metadata": "",
            "active_cell": {"index": 1, "cell_type": "code", "execution_count": 2, "has_error": True},
        },
    )
    assert out == (
        "why did this cell fail?\n\n"
        "Currently focused file: analysis.ipynb\n"
        "Active cell: index 1 (code, execution_count 2, last run raised an error)"
    )


@patch("langstage_jupyter.agent_wrapper.AgentWrapper._load_agent")
def test_sent_alongside_a_selection(mock_load):
    out = AgentWrapper()._append_context_to_message(
        "explain",
        {
            "selected_text": "1/0",
            "selection_metadata": "cell_1",
            "active_cell": {"index": 1, "cell_type": "code", "execution_count": 2, "has_error": True},
        },
    )
    assert "from cell index 1:\n```\n1/0\n```" in out
    assert out.endswith("Active cell: index 1 (code, execution_count 2, last run raised an error)")


@patch("langstage_jupyter.agent_wrapper.AgentWrapper._load_agent")
def test_old_frontends_are_unchanged(mock_load):
    """A sidebar that doesn't send active_cell gets the same text as before."""
    out = AgentWrapper()._append_context_to_message("hi", {"focused_widget": "a.ipynb"})
    assert out == "hi\n\nCurrently focused file: a.ipynb"


def test_the_handler_passes_it_to_the_agent(monkeypatch):
    seen = {}

    class _Agent:
        def set_root_dir(self, root):
            pass

        def stream(self, message, thread_id=None, context=None, should_cancel=None):
            seen["context"] = context
            return iter(())

    monkeypatch.setattr(handlers, "get_agent", lambda: _Agent())
    h = handlers.ChatHandler(Application(), MagicMock())
    h._jupyter_current_user = "test"
    h._current_user = "test"
    cell = {"index": 1, "cell_type": "code", "execution_count": 2, "has_error": True}
    h.get_json_body = lambda: {"message": "why?", "focused_widget": "a.ipynb", "active_cell": cell}
    h.write = h.flush = h.finish = lambda *a, **k: None
    asyncio.run(h.post())
    assert seen["context"]["active_cell"] == cell


def test_bundled_prompt_explains_this_cell():
    from pathlib import Path

    src = (Path(handlers.__file__).parent / "agent.py").read_text(encoding="utf-8")
    assert '"This cell" means the active cell' in src
