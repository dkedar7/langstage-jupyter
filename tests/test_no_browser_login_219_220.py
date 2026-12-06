"""``--no-browser`` gives the user a way in (gh #219); a legacy note prints once (gh #220).

#219: with a launcher-minted token, the banner and ``Launching:`` line hide it (gh #109)
and JupyterLab prints ``?token=...``, so ``langstage-jupyter --no-browser`` gave a login
page and no token. A terminal now gets the login URL once; redirected output gets a
pointer without the secret.

#220: the ``jupyter lab`` child resolved the config again and printed each legacy
``DEEPAGENT_*`` deprecation note a second time. The child now gets the value under its
canonical name too.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

from langstage_jupyter import launcher
from langstage_jupyter.launcher import _child_env, _no_browser_login_hint, _opens_no_browser, main


class _Tty(io.StringIO):
    def isatty(self):
        return True


def test_a_terminal_gets_the_login_url():
    assert _no_browser_login_hint("http://localhost:9", "s3cret", _Tty()) == (
        "Open: http://localhost:9/lab?token=s3cret"
    )


def test_redirected_output_gets_no_secret():
    line = _no_browser_login_hint("http://localhost:9", "s3cret", io.StringIO())
    assert "s3cret" not in line
    assert "jupyter server list" in line


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--no-browser"], True),
        (["--ServerApp.open_browser=False"], True),
        (["--port", "9"], False),
        (["--ServerApp.open_browser=True"], False),
    ],
)
def test_no_browser_forms(args, expected):
    assert _opens_no_browser(args) is expected


def _launch(argv, monkeypatch, capsys, tty):
    seen = {}

    def fake_run(cmd, env=None):
        seen["cmd"], seen["env"] = cmd, env
        return MagicMock(returncode=0)

    monkeypatch.setattr(launcher, "_run_child", fake_run)
    monkeypatch.setattr("sys.argv", ["langstage-jupyter", "--demo", *argv])
    for var in ("JUPYTER_TOKEN", "LANGSTAGE_JUPYTER_TOKEN", "DEEPAGENT_JUPYTER_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: tty, raising=False)
    with pytest.raises(SystemExit):
        main()
    out = capsys.readouterr()
    token = next(a.split("=", 1)[1] for a in seen["cmd"] if a.startswith("--IdentityProvider.token="))
    return seen, out, token


def test_minted_token_no_browser_on_a_terminal_prints_the_url_once(monkeypatch, capsys):
    _, out, token = _launch(["--no-browser", "--port", "18933"], monkeypatch, capsys, tty=True)
    assert out.err.count(f"Open: http://localhost:18933/lab?token={token}") == 1
    assert token not in out.out  # the banner and Launching: line stay masked (gh #109)


def test_minted_token_no_browser_redirected_prints_the_pointer(monkeypatch, capsys):
    _, out, token = _launch(["--no-browser", "--port", "18933"], monkeypatch, capsys, tty=False)
    assert token not in out.out + out.err
    assert "jupyter server list" in out.err


def test_a_browser_launch_prints_no_hint(monkeypatch, capsys):
    _, out, token = _launch(["--port", "18933"], monkeypatch, capsys, tty=True)
    assert token not in out.out + out.err
    assert "jupyter server list" not in out.err


def test_a_token_the_user_chose_is_not_echoed(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["x"])
    seen = {}
    monkeypatch.setattr(launcher, "_run_child", lambda cmd, env=None: seen.update(cmd=cmd) or MagicMock(returncode=0))
    monkeypatch.setattr("sys.argv", ["langstage-jupyter", "--demo", "--no-browser", "--port", "18933"])
    monkeypatch.setenv("JUPYTER_TOKEN", "mine-not-minted-123")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    with pytest.raises(SystemExit):
        main()
    out = capsys.readouterr()
    assert "mine-not-minted-123" not in out.out + out.err
    assert "jupyter server list" not in out.err


# --- gh #220 ---------------------------------------------------------------


def test_the_child_gets_the_canonical_name(monkeypatch, capsys, tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.delenv("LANGSTAGE_WORKSPACE_ROOT", raising=False)
    monkeypatch.setenv("DEEPAGENT_WORKSPACE_ROOT", str(proj))
    seen, _, _ = _launch(["--no-browser", "--port", "18950"], monkeypatch, capsys, tty=False)
    assert seen["env"]["LANGSTAGE_WORKSPACE_ROOT"] == str(proj)
    assert seen["env"]["DEEPAGENT_WORKSPACE_ROOT"] == str(proj)


def test_a_canonical_value_already_set_is_left_alone(monkeypatch):
    from langstage_core.host import config as core_config

    monkeypatch.setattr(core_config, "_warned_legacy_env", {"DEEPAGENT_MODEL"})
    env = _child_env({"DEEPAGENT_MODEL": "old", "LANGSTAGE_MODEL": "new"})
    assert env["LANGSTAGE_MODEL"] == "new"


def test_a_legacy_name_the_launcher_never_read_is_not_mirrored(monkeypatch):
    from langstage_core.host import config as core_config

    monkeypatch.setattr(core_config, "_warned_legacy_env", set())
    env = _child_env({"DEEPAGENT_SOMETHING": "x"})
    assert "LANGSTAGE_SOMETHING" not in env


def test_the_child_resolving_config_prints_no_second_note(monkeypatch, tmp_path):
    """End to end: a real child process resolves LabConfig with the env the launcher hands it."""
    from langstage_core.host import config as core_config

    proj = tmp_path / "proj"
    proj.mkdir()
    base = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    base.pop("LANGSTAGE_WORKSPACE_ROOT", None)
    base.pop("LANGSTAGE_SUPPRESS_LEGACY_NOTICE", None)
    base["DEEPAGENT_WORKSPACE_ROOT"] = str(proj)
    code = "from langstage_jupyter.config import LabConfig; print(LabConfig.resolve().workspace_root)"

    def run(env):
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=tmp_path)

    before = run(base)
    assert "DEEPAGENT_WORKSPACE_ROOT is deprecated" in before.stderr  # the launcher's one note

    monkeypatch.setattr(core_config, "_warned_legacy_env", {"DEEPAGENT_WORKSPACE_ROOT"})
    child = run(_child_env(base))
    assert child.returncode == 0, child.stderr
    assert "is deprecated" not in child.stderr
    assert str(proj) in child.stdout
