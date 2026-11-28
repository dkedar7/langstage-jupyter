"""gh #213: with no Jupyter server, the notebook tools' disk fallback uses the workspace.

Headless ``--ask`` / ``--verify`` never start a server, so the notebook tools fall back
to the local disk. That fallback resolved paths against the process cwd, ignoring a
pinned ``LANGSTAGE_WORKSPACE_ROOT``, while the same agent's file tools used the pinned
workspace: ``create_notebook`` wrote into whatever directory the turn ran from and
reported success. Now the fallback resolves against ``langstage_core.workspace_root()``,
the root the file tools use: the pinned workspace, or the cwd when nothing is pinned.
"""
from __future__ import annotations

import json
import os

import nbformat
import pytest
import requests

from langstage_jupyter import notebook_tools as nt


@pytest.fixture
def offline(monkeypatch):
    """No server listening: every contents-API call is a connection error."""

    def refused(*a, **k):
        raise requests.ConnectionError("no server")

    for verb in ("get", "put", "post"):
        monkeypatch.setattr(nt.requests, verb, refused)


@pytest.fixture
def pinned(tmp_path, monkeypatch, offline):
    """A pinned workspace, with the process running from a different directory."""
    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    project.mkdir()
    elsewhere.mkdir()
    monkeypatch.setenv("LANGSTAGE_WORKSPACE_ROOT", str(project))
    monkeypatch.chdir(elsewhere)
    return project, elsewhere


def test_create_and_edit_land_in_the_pinned_workspace(pinned):
    project, elsewhere = pinned
    assert nt.create_notebook("analysis.ipynb").startswith("Created")
    assert nt.insert_code_cell("print(1)", "analysis.ipynb").startswith("Inserted")

    assert (project / "analysis.ipynb").exists()
    assert not (elsewhere / "analysis.ipynb").exists()
    nb = nbformat.read(str(project / "analysis.ipynb"), as_version=4)
    assert [c.source for c in nb.cells] == ["print(1)"]


def test_reads_and_existence_checks_use_the_pinned_workspace(pinned):
    project, elsewhere = pinned
    nbformat.write(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("x = 1")]),
                   str(project / "existing.ipynb"))
    # A same-named decoy in the cwd must not be the one read.
    nbformat.write(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("decoy")]),
                   str(elsewhere / "existing.ipynb"))

    assert nt._notebook_exists("existing.ipynb") is True
    assert nt._load_notebook("existing.ipynb").cells[0].source == "x = 1"
    # create_notebook refuses to clobber the workspace's notebook, not the cwd's.
    assert "already exists" in nt.create_notebook("existing.ipynb")


def test_a_new_subdirectory_is_created_in_the_pinned_workspace(pinned):
    project, elsewhere = pinned
    assert nt.create_notebook("reports/q3/summary.ipynb").startswith("Created")
    assert (project / "reports" / "q3" / "summary.ipynb").exists()
    assert not (elsewhere / "reports").exists()


def test_path_spellings_resolve_to_the_same_workspace_file(pinned):
    project, _ = pinned
    nt.create_notebook("./a.ipynb")
    assert nt.insert_code_cell("y = 2", "/a.ipynb").startswith("Inserted")
    nb = nbformat.read(str(project / "a.ipynb"), as_version=4)
    assert [c.source for c in nb.cells] == ["y = 2"]


def test_escaping_the_workspace_is_still_refused(pinned):
    project, elsewhere = pinned
    out = nt.create_notebook("../elsewhere/escape.ipynb")
    assert out.startswith("Error")
    assert not (elsewhere / "escape.ipynb").exists()
    assert not list(project.parent.glob("**/escape.ipynb"))


def test_unpinned_falls_back_to_the_cwd_as_before(tmp_path, monkeypatch, offline):
    monkeypatch.delenv("LANGSTAGE_WORKSPACE_ROOT", raising=False)
    monkeypatch.delenv("DEEPAGENT_WORKSPACE_ROOT", raising=False)
    from langstage_core.host import workspace as ws

    monkeypatch.setattr(ws, "_ACTIVE", None)
    monkeypatch.chdir(tmp_path)
    assert nt.create_notebook("here.ipynb").startswith("Created")
    assert (tmp_path / "here.ipynb").exists()


def test_the_offline_serving_root_is_the_workspace(pinned, monkeypatch):
    """An absolute path inside the pinned workspace is placed against it offline.

    Direct mode: in virtual mode a leading ``/`` is root-relative on POSIX (gh #203),
    like the virtual file tools. A Windows drive path is a host path in either mode."""
    import langstage_jupyter.config as cfg

    project, _ = pinned
    monkeypatch.setattr(cfg, "VIRTUAL_MODE", False)  # conftest restores it too
    monkeypatch.setattr(nt, "_SERVING_ROOT", None)
    nt._REPORTED_ROOTS.clear()
    assert os.path.normcase(nt._serving_root()) == os.path.normcase(str(project.resolve()))
    assert nt.create_notebook(str(project / "abs.ipynb")).startswith("Created")
    assert (project / "abs.ipynb").exists()


def test_an_absolute_host_path_from_a_direct_caller_is_used_as_is(tmp_path, pinned):
    target = tmp_path / "direct.ipynb"
    nb = nbformat.v4.new_notebook()
    nt._save_notebook(nb, str(target))
    assert target.exists()
    assert json.loads(target.read_text(encoding="utf-8"))["nbformat"] == 4
