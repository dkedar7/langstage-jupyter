"""gh #240: a model often puts several notebook calls in one message, and the tool node
runs them in parallel. Each loaded, changed and saved the whole notebook, so cells were
lost and the file could end up as invalid JSON, all reported as success.

These tests run the real ``ToolNode`` against notebooks on disk (no server)."""

import threading
import time
import uuid

import nbformat
import pytest
import requests
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from langstage_jupyter import notebook_tools as nt

if nt.ToolRuntime is nt.Any:  # pragma: no cover
    pytest.skip("this langgraph has no ToolRuntime", allow_module_level=True)


@pytest.fixture(autouse=True)
def ws(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("no server")

    for verb in ("get", "put", "post"):
        monkeypatch.setattr(nt.requests, verb, boom)
    monkeypatch.chdir(tmp_path)

    # Widen the window between a tool's load and its save.
    load = nt._load_notebook

    def slow_load(path):
        nb = load(path)
        time.sleep(0.02)
        return nb

    monkeypatch.setattr(nt, "_load_notebook", slow_load)
    write("p.ipynb", "a = 1", "b = 2", "c = 3")


def write(name, *sources):
    nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(s) for s in sources])
    nbformat.write(nb, name)


def cells(name="p.ipynb"):
    return [c.source for c in nbformat.read(name, as_version=4).cells]


def message(*calls):
    return AIMessage("", id=uuid.uuid4().hex, tool_calls=[
        {"name": name, "id": str(i), "args": {"notebook_path": "p.ipynb", **args}}
        for i, (name, args) in enumerate(calls)])


def run(*messages):
    g = StateGraph(MessagesState)
    g.add_node("tools", ToolNode(nt.NOTEBOOK_TOOLS))
    g.add_edge(START, "tools")
    out = g.compile().invoke({"messages": list(messages)})["messages"]
    return [m.content for m in out[len(messages):]]


def insert(code, **args):
    return ("insert_code_cell", {"code": code, **args})


def test_every_insert_is_kept_in_the_requested_order():
    for _ in range(5):
        write("p.ipynb", "a = 1")
        wanted = [f"x{i} = {i}" for i in range(8)]
        said = run(message(*map(insert, wanted)))
        assert cells() == ["a = 1", *wanted]
        assert said == [f"Inserted code cell at index {i + 1} in p.ipynb" for i in range(8)]


def test_mixed_edits_apply_one_after_another():
    run(message(
        ("modify_cell", {"cell_index": 0, "new_code": "a = 10"}),
        ("delete_cell", {"cell_index": 1}),
        insert("first", cell_index=0),
        ("insert_markdown_cell", {"text": "# End"}),
    ))
    assert cells() == ["first", "a = 10", "c = 3", "# End"]


def test_a_read_sees_the_edit_listed_before_it():
    *_, state = run(message(insert("new = 1"), ("get_notebook_state", {})))
    assert "Total cells: 4" in state


def test_insert_then_execute_runs_the_new_cell(monkeypatch):
    ran, active = [], []

    def fake(path, index):
        assert not active, "two runs at once"
        active.append(1)
        time.sleep(0.05)
        active.pop()
        ran.append(cells()[index])
        return "Executed"

    monkeypatch.setattr(nt, "_execute_cell", fake)
    run(message(
        insert("one"), ("execute_cell", {}), insert("two"), ("execute_cell", {"cell_index": -1})))
    assert ran == ["one", "two"]


def test_first_runs_sent_together_share_one_kernel(monkeypatch):
    started = []

    class Client:
        def is_alive(self):
            return True

        def execute(self, source, **kwargs):
            return "m"

    def connect(path):
        key = nt._session_key(path)
        if key not in nt.kernel_clients:
            time.sleep(0.05)
            started.append(key)
            nt.kernel_clients[key] = Client()
        return nt.kernel_clients[key]

    def collect(client, msg_id, run, *a):
        run.started = True
        return True

    monkeypatch.setattr(nt, "kernel_clients", {})
    monkeypatch.setattr(nt, "_connect_kernel", connect)
    monkeypatch.setattr(nt, "_collect", collect)
    said = run(message(*[("execute_cell", {"cell_index": i}) for i in range(3)]))
    assert all(s.startswith("Executed cell") for s in said) and started == ["p.ipynb"]


def test_calls_from_unrelated_threads_lose_nothing():
    """Two sub-agents, or two chats: no shared message, so only the lock protects them."""
    workers = [threading.Thread(target=nt.insert_code_cell, args=(f"t{i}", "./p.ipynb"))
               for i in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(20)
    assert sorted(cells()[3:]) == [f"t{i}" for i in range(8)]


def test_a_long_run_does_not_block_edits(monkeypatch):
    running, finish = threading.Event(), threading.Event()

    def connect(path):
        running.set()
        assert finish.wait(20)
        raise ValueError("stop here")

    monkeypatch.setattr(nt, "_connect_kernel", connect)
    worker = threading.Thread(target=nt.execute_cell, args=("p.ipynb", 0))
    worker.start()
    try:
        assert running.wait(10)
        start = time.monotonic()
        nt.insert_code_cell("meanwhile", "p.ipynb")
        assert time.monotonic() - start < 5
    finally:
        finish.set()
        worker.join(10)
    assert cells()[-1] == "meanwhile"


def test_a_call_that_never_runs_does_not_hold_up_the_rest(monkeypatch):
    monkeypatch.setattr(nt, "_START_GRACE", 0.3)
    # Invalid arguments: the tool node answers the first call without running the tool.
    said = run(message(("insert_code_cell", {}), insert("kept")))
    assert "Inserted" in said[1] and cells()[-1] == "kept"


def test_an_answered_call_is_not_waited_for(monkeypatch):
    monkeypatch.setattr(nt, "_START_GRACE", 60)
    batch = message(insert("rejected"), insert("kept"))

    class Runtime:
        tool_call_id = "1"
        state = {"messages": [batch, ToolMessage("User rejected the tool call", tool_call_id="0")]}
        config = {}

    start = time.monotonic()
    nt.insert_code_cell("kept", "p.ipynb", runtime=Runtime())
    assert time.monotonic() - start < 10 and cells()[-1] == "kept"


def test_the_model_does_not_see_the_runtime_argument():
    from langchain_core.tools import tool

    for fn in nt.NOTEBOOK_TOOLS:
        assert "runtime" not in tool(fn).tool_call_schema.model_json_schema()["properties"]
