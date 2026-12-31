"""Small findings collected in gh #230."""
import nbformat
import pytest

from langstage_jupyter import launcher
from langstage_jupyter import notebook_tools as nt


@pytest.mark.parametrize("minor", [4, 5])
@pytest.mark.parametrize("insert", [nt.insert_code_cell, nt.insert_markdown_cell])
def test_inserting_a_cell_keeps_the_notebook_valid(monkeypatch, minor, insert):
    """Cell ids came with nbformat 4.5; an older notebook with one is invalid."""
    nb = nbformat.from_dict(
        {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": minor})
    monkeypatch.setattr(nt, "_load_notebook", lambda p: nb)
    monkeypatch.setattr(nt, "_save_notebook", lambda nb, p: None)
    assert "Inserted" in insert("x", "a.ipynb")
    assert ("id" in nb.cells[0]) is (minor == 5)
    nbformat.validate(nb)


def _stream(text, name="stdout"):
    return nbformat.v4.new_output("stream", name=name, text=text)


def test_a_progress_bar_reads_as_its_last_frame():
    run = nt._Run()
    for i in range(0, 101, 10):
        run.add(_stream(f"\rbacktest: {i}%", "stderr"))
    run.add(_stream("\n", "stderr"))
    run.add(_stream("best 0.93\r\ndone\n"))
    assert run.summary() == "[stderr] backtest: 100%\n\n[stdout] best 0.93\ndone\n"
    assert len(run.outputs) == 13, "the notebook keeps what the kernel sent"


def test_a_shorter_line_overwrites_only_its_start():
    assert nt._overwrite("abcdef\rxy") == "xycdef"
    assert nt._overwrite("working...\r          \rdone") == "done"


def test_a_huge_output_is_cut_and_keeps_its_end_and_the_notes():
    run = nt._Run()
    for i in range(60000):
        run.add(_stream(f"row {i}\n"))
    run.notes.append("[langstage-jupyter] a note")
    text = run.summary()
    assert len(text) < nt.RUN_OUTPUT_BUDGET + 500
    assert text.startswith("[stdout] row 0\n") and "omitted from the middle" in text
    assert "row 59999" in text and text.endswith("a note")


def test_serve_check_uses_its_own_port_and_never_moves_to_another(monkeypatch):
    """Two checks started together took the same port, and one waited on the other's server."""
    commands = []

    class Exited:
        returncode, stdout = 1, None

        def __init__(self, command, **kwargs):
            commands.append(command)

        def poll(self):
            return 1

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 1

    monkeypatch.setattr(launcher.subprocess, "Popen", Exited)
    assert launcher.serve_check() == launcher.serve_check() == 1
    ports = {a for c in commands for a in c if a.startswith("--ServerApp.port=")}
    assert len(ports) == 2
    assert all("--ServerApp.port_retries=0" in c for c in commands)
