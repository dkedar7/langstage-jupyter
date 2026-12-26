"""gh #236: a kernel that dies mid-cell (out of memory, say) hung execute_cell for the
whole EXECUTE_TIMEOUT and was then reported as a timeout, or as a busy kernel."""

import queue
import time

import nbformat
import pytest

from langstage_jupyter import notebook_tools as nt

from test_notebook_tools import _cells, _msg  # noqa: E402
from test_notebook_tools import exec_nb, offline, ws  # noqa: F401  (fixtures)


class _DyingClient:
    """Sends ``before``, then goes silent with a heartbeat that stops at ``die_at``."""

    def __init__(self, before, die_after=0.0):
        self.before = list(before)
        self.t0 = time.monotonic()
        self.die_after = die_after
        self.stopped = False

    def execute(self, source, **kw):
        return "MID"

    def get_iopub_msg(self, timeout=None):
        if self.before:
            return self.before.pop(0)
        time.sleep(0.05)
        raise queue.Empty

    def is_alive(self):
        return time.monotonic() - self.t0 < self.die_after

    def stop_channels(self):
        self.stopped = True


@pytest.fixture
def fast(exec_nb, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nt, "EXECUTE_TIMEOUT", 30.0)
    monkeypatch.setattr(nt, "_DEAD_AFTER", 0.5)
    return exec_nb


def _use(monkeypatch, client):
    monkeypatch.setattr(nt, "_connect_kernel", lambda p: client)
    nt.kernel_clients[nt._session_key("nb.ipynb")] = client


def test_a_kernel_that_dies_mid_cell_is_reported_at_once(fast, monkeypatch):
    client = _DyingClient([_msg("execute_input", {"execution_count": 8}),
                           _msg("stream", {"name": "stdout", "text": "loading\n"})])
    _use(monkeypatch, client)
    t = time.monotonic()
    out = nt.execute_cell("nb.ipynb", 0)
    assert time.monotonic() - t < 5, "waited for the timeout instead of noticing the death"
    assert out.startswith("Error: the kernel died while running cell [0]")
    assert "variable" in out and "loading" in out
    assert "EXECUTE_TIMEOUT" not in out and not fast["posts"], "no interrupt of a dead kernel"
    assert client.stopped and nt._session_key("nb.ipynb") not in nt.kernel_clients
    cell = _cells("nb.ipynb")[0]
    assert cell.execution_count == 8 and "loading\n" in [o.get("text") for o in cell.outputs]


def test_a_kernel_that_dies_before_its_first_message_is_not_called_busy(fast, monkeypatch):
    _use(monkeypatch, _DyingClient([]))
    out = nt.execute_cell("nb.ipynb", 0)
    assert out.startswith("Error: the kernel died") and "busy" not in out
    cell = _cells("nb.ipynb")[0]
    assert cell.execution_count == 7, "the earlier outputs are kept"


def test_a_short_heartbeat_gap_is_not_a_death(fast, monkeypatch):
    """A blip shorter than _DEAD_AFTER, then the cell finishes normally."""
    class Blip(_DyingClient):
        def get_iopub_msg(self, timeout=None):
            if time.monotonic() - self.t0 > 0.4:
                self.before = [_msg("execute_input", {"execution_count": 9}),
                               _msg("status", {"execution_state": "idle"})] if not getattr(
                    self, "sent", False) else self.before
                self.sent = True
            return super().get_iopub_msg(timeout)

    _use(monkeypatch, Blip([], die_after=0.0))
    out = nt.execute_cell("nb.ipynb", 0)
    assert out.startswith("Executed cell [0] (In[9])"), out


class _Session:
    def __init__(self):
        self.n = 0

    def msg(self, msg_type):
        self.n += 1
        return {"header": {"msg_id": f"probe-{self.n}", "msg_type": msg_type}}


class _RestartedClient(_DyingClient):
    """The heartbeat keeps beating (a restarted kernel on the same ports answers it),
    but the kernel answering the control channel is a different process after
    ``restart_after`` seconds."""

    def __init__(self, before, restart_after=0.3):
        super().__init__(before, die_after=10**9)
        self.restart_after = restart_after
        self.session = _Session()
        self.sent = []
        self.control_channel = self

    def send(self, msg):
        self.sent.append(msg)

    def get_control_msg(self, timeout=None):
        if not self.sent:
            raise queue.Empty
        msg = self.sent.pop(0)
        who = "NEW" if time.monotonic() - self.t0 > self.restart_after else "OLD"
        return {"parent_header": {"msg_id": msg["header"]["msg_id"]},
                "header": {"session": who}}


def test_a_kernel_restarted_on_the_same_ports_is_reported_as_died(fast, monkeypatch):
    monkeypatch.setattr(nt, "_PROBE_EVERY", 0.2)
    client = _RestartedClient([_msg("execute_input", {"execution_count": 8}),
                               _msg("stream", {"name": "stdout", "text": "loading\n"})])
    _use(monkeypatch, client)
    t = time.monotonic()
    out = nt.execute_cell("nb.ipynb", 0)
    assert time.monotonic() - t < 5
    assert out.startswith("Error: the kernel died"), out


def test_a_busy_kernel_that_answers_as_itself_is_left_to_run(fast, monkeypatch):
    monkeypatch.setattr(nt, "_PROBE_EVERY", 0.1)
    monkeypatch.setattr(nt, "EXECUTE_TIMEOUT", 1.0)
    client = _RestartedClient([_msg("execute_input", {"execution_count": 8})],
                              restart_after=10**9)
    _use(monkeypatch, client)
    out = nt.execute_cell("nb.ipynb", 0)
    assert "EXECUTE_TIMEOUT" in out and "died" not in out
    assert len(client.sent) == 0 and client.session.n > 3, "it was probed, and answered"
