"""``LANGSTAGE_ASK_BEFORE_RUN``: the default agent waits before it runs or deletes a cell."""
import importlib

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.types import Command

from langstage_jupyter import config
from langstage_jupyter.config import LabConfig


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    empty = tmp_path / "global"
    empty.mkdir()
    monkeypatch.setenv("DEEPAGENTS_CONFIG_HOME", str(empty))
    return tmp_path


def _resolve(tmp_path, env=None, toml=None):
    if toml is not None:
        (tmp_path / "langstage.toml").write_text(f"[jupyter]\nask_before_run = {toml}\n")
    return LabConfig.resolve(env=env or {}, toml_start=tmp_path).ask_before_run


def test_off_by_default(isolated):
    assert _resolve(isolated) is False


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("false", False), ("0", False)])
def test_env(isolated, value, expected):
    assert _resolve(isolated, env={"LANGSTAGE_ASK_BEFORE_RUN": value}) is expected


@pytest.mark.parametrize("value, expected", [("true", True), ("false", False), ('"true"', True)])
def test_toml(isolated, value, expected):
    assert _resolve(isolated, toml=value) is expected


@pytest.mark.parametrize("source", ["env", "toml"])
def test_an_unreadable_value_asks(isolated, capsys, source):
    """``=enabled`` was meant to turn asking on; the default would run cells unasked."""
    if source == "env":
        assert _resolve(isolated, env={"LANGSTAGE_ASK_BEFORE_RUN": "enabled"}) is True
    else:
        assert _resolve(isolated, toml='"enabled"') is True
    assert "ask_before_run" in capsys.readouterr().err


CALLS = {
    "execute_cell": {"notebook_path": "a.ipynb", "cell_index": 0},
    "delete_cell": {"notebook_path": "a.ipynb", "cell_index": 0},
    # A subagent has the same tools, so it must ask as well.
    "task": {"description": "run it", "subagent_type": "general-purpose"},
}


class Scripted(BaseChatModel):
    """Calls one tool, then stops. Inside ``task`` the subagent calls ``execute_cell``."""

    tool: str

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if any(m.type == "tool" for m in messages):
            message = AIMessage("done")
        else:
            inside = any(m.type == "human" and m.content == "run it" for m in messages)
            name = "execute_cell" if inside else self.tool
            message = AIMessage("", tool_calls=[{"name": name, "args": CALLS[name], "id": f"c-{name}"}])
        return ChatResult(generations=[ChatGeneration(message=message)])


@pytest.fixture
def default_agent(monkeypatch, tmp_path):
    """Build the real default agent around a scripted model; ``ran`` lists what ran."""
    import langchain.chat_models as chat_models

    from langstage_jupyter import notebook_tools as nt

    ran = []

    def execute_cell(notebook_path: str, cell_index: int = -1) -> str:
        """Run a cell."""
        ran.append("execute_cell")
        return "ok"

    def delete_cell(notebook_path: str, cell_index: int) -> str:
        """Delete a cell."""
        ran.append("delete_cell")
        return "ok"

    def build(ask, tool):
        monkeypatch.setattr(config, "ASK_BEFORE_RUN", ask)
        monkeypatch.setattr(chat_models, "init_chat_model", lambda *a, **k: Scripted(tool=tool))
        monkeypatch.setattr(nt, "NOTEBOOK_TOOLS", [execute_cell, delete_cell])
        monkeypatch.setenv("LANGSTAGE_WORKSPACE_ROOT", str(tmp_path))
        import langstage_jupyter.agent as module

        return importlib.reload(module), ran

    return build


CFG = {"configurable": {"thread_id": "t"}}


@pytest.mark.parametrize("tool", list(CALLS))
def test_on_nothing_runs_until_approved(default_agent, tool):
    module, ran = default_agent(True, tool)
    out = module.agent.invoke({"messages": [("user", "go")]}, CFG)
    assert out["__interrupt__"] and ran == []
    module.agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), CFG)
    assert ran == ["execute_cell" if tool == "task" else tool]


@pytest.mark.parametrize("tool", list(CALLS))
def test_on_reject_runs_nothing(default_agent, tool):
    module, ran = default_agent(True, tool)
    module.agent.invoke({"messages": [("user", "go")]}, CFG)
    module.agent.invoke(Command(resume={"decisions": [{"type": "reject"}]}), CFG)
    assert ran == []


@pytest.mark.parametrize("tool", list(CALLS))
def test_on_a_typed_reply_cannot_pass_for_the_cells_output(default_agent, tool):
    """gh #252: Respond made the typed text the call's successful result."""
    module, ran = default_agent(True, tool)
    out = module.agent.invoke({"messages": [("user", "go")]}, CFG)
    [config_] = out["__interrupt__"][0].value["review_configs"]
    assert config_["allowed_decisions"] == ["approve", "edit", "reject"]


def test_on_the_agent_reads_why_a_call_was_rejected(default_agent):
    module, ran = default_agent(True, "execute_cell")
    module.agent.invoke({"messages": [("user", "go")]}, CFG)
    why = [{"type": "reject", "message": "use a bar chart instead"}]  # what the sidebar sends
    out = module.agent.invoke(Command(resume={"decisions": why}), CFG)
    [result] = [m for m in out["messages"] if m.type == "tool"]
    assert ran == [] and result.status == "error"
    assert "rejected" in result.content and "use a bar chart instead" in result.content


def test_off_runs_without_asking(default_agent):
    module, ran = default_agent(False, "execute_cell")
    out = module.agent.invoke({"messages": [("user", "go")]}, CFG)
    assert "__interrupt__" not in out and ran == ["execute_cell"]
    assert "# Approval" not in module.system_prompt


def test_on_tells_the_model_to_run_in_a_later_step(default_agent):
    module, _ = default_agent(True, "execute_cell")
    assert "run it in the next step" in module.system_prompt
