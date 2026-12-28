"""gh #241: execute_cell started ``python3`` for a notebook that wasn't running, whatever
kernel the notebook names, so its cells ran in the wrong environment."""

import nbformat
import pytest

from langstage_jupyter import notebook_tools as nt


class _Resp:
    def __init__(self, status, body, text=""):
        self.status_code, self._body, self.text = status, body, text

    def json(self):
        return self._body


@pytest.fixture
def server(monkeypatch):
    """A fake Jupyter server: one notebook, its sessions, and the kernels it offers."""
    class Server:
        kernelspec = None
        sessions: list = []
        installed = ("python3", "projenv")
        asked: list = []

    s = Server()
    s.asked = []

    def get(url, **kwargs):
        if url.endswith("/api/sessions"):
            return _Resp(200, s.sessions)
        if url.endswith("/api/kernelspecs"):
            return _Resp(200, {"default": "python3", "kernelspecs": {k: {} for k in s.installed}})
        nb = nbformat.v4.new_notebook()
        if s.kernelspec is not None:
            nb.metadata["kernelspec"] = s.kernelspec
        return _Resp(200, {"content": nb})

    def post(url, json=None, **kwargs):
        name = json["kernel"]["name"]
        s.asked.append(name)
        if name not in s.installed:
            return _Resp(501, {}, "No such kernel")
        return _Resp(201, {"kernel": {"id": f"id-{name}"}})

    monkeypatch.setattr(nt.requests, "get", get)
    monkeypatch.setattr(nt.requests, "post", post)
    return s


def test_the_notebooks_own_kernel_is_started(server):
    server.kernelspec = {"name": "projenv", "display_name": "Project env"}
    assert nt.start_notebook_kernel("nb.ipynb") == "id-projenv"


@pytest.mark.parametrize("spec", [None, {}, {"display_name": "Python"}, {"name": ""}])
def test_a_notebook_that_names_none_gets_python3(server, spec):
    server.kernelspec = spec
    assert nt.start_notebook_kernel("nb.ipynb") == "id-python3"


def test_a_running_session_is_reused_whatever_its_kernel(server):
    server.kernelspec = {"name": "projenv"}
    server.sessions = [{"notebook": {"path": "nb.ipynb"}, "kernel": {"id": "running"}}]
    assert nt.start_notebook_kernel("nb.ipynb") == "running" and server.asked == []


def test_a_kernel_that_is_not_installed_is_named(server):
    server.kernelspec = {"name": "gone"}
    with pytest.raises(ValueError, match="'gone', which is not installed.*installed: projenv, python3"):
        nt.start_notebook_kernel("nb.ipynb")
    assert server.asked == ["gone"]  # nothing else was started in its place
