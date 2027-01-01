"""Notebook tools the agent uses to write, edit and execute cells.

Split out of ``agent.py`` so the tools can be imported (and unit-tested) without
constructing a chat model / agent — which needed an API key just to reach them.

Every tool goes through exactly two primitives:

* :func:`_load_notebook` — read a notebook
* :func:`_save_notebook` — write a notebook

Both resolve the path through the **Jupyter Server contents API**, so the server's
``root_dir`` is the single source of truth. Previously reads used
``nbformat.read()`` (resolved against the *agent process's cwd*) while writes used
the contents API (resolved against the *server's root_dir*): whenever those two
differed — precisely the documented manual-config flow — the agent read one file
and wrote another, edits vanished, and ``execute_cell`` crashed with a raw
``IndexError``. Both primitives fall back to the local filesystem together, so the
read and the write can never disagree about which file they mean. On disk, paths
resolve against the workspace the file tools use (``langstage_core.workspace_root()``:
the pinned workspace, else the cwd), so the two can't split either (gh #213).

That fallback is ONLY for an unreachable server (a connection error). A server
that answers is the authority even when it refuses: a 401/403 (wrong or stale
token) or a 5xx surfaces as a tool error instead of quietly redirecting the read
or write to the agent process's cwd (gh #125). And every path is confined to the
serving root before any of this runs (gh #117).
"""
from __future__ import annotations

import functools
import inspect
import itertools
import os
import posixpath
import queue
import re
import secrets
import threading
import time
import urllib.parse
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Any, Optional

import nbformat
import requests
from jupyter_client import BlockingKernelClient, find_connection_file

from langstage_jupyter import config
from langstage_jupyter.cell_approval import take_approved

try:
    from langgraph.prebuilt import ToolRuntime
except ImportError:  # an older langgraph: calls still take turns, in arrival order
    ToolRuntime = Any  # type: ignore[misc,assignment]

JUPYTER_SERVER_URL = config.JUPYTER_SERVER_URL
JUPYTER_TOKEN = config.JUPYTER_TOKEN
EXECUTE_TIMEOUT = config.EXECUTE_TIMEOUT

#: Seconds to wait for a freshly started kernel to answer before executing.
KERNEL_READY_TIMEOUT = 60.0

#: HTTP timeout for contents/session API calls.
_HTTP_TIMEOUT = 30.0

#: Seconds to wait, after interrupting a timed-out cell, for the kernel to go idle.
_INTERRUPT_GRACE = 10.0

#: notebook_path -> BlockingKernelClient (validated for liveness before reuse).
kernel_clients: dict[str, BlockingKernelClient] = {}

#: notebook_path -> id of the kernel its cached client is attached to.
_client_kernels: dict[str, str] = {}


class NotebookNotFound(Exception):
    """The notebook doesn't exist (in the server's root, or on disk)."""


class NotebookToolError(Exception):
    """A failure a tool reports to the agent as an ``Error: ...`` string."""


class PathOutsideRoot(NotebookToolError):
    """The path would resolve outside the JupyterLab serving root (gh #117)."""


class ServerRefused(NotebookToolError):
    """The server answered, but not with success: auth failure, 5xx, ... (gh #125)."""


# ── one call at a time per notebook (gh #240) ────────────────────────

# A model often puts several notebook calls in one message, and the agent's tool node
# runs them in parallel threads. Every writing tool loads the notebook, changes it and
# saves the whole file, so unguarded calls lost each other's cells, and overlapping saves
# left invalid JSON on disk. Two locks per notebook: ``edit`` covers one load, change and
# save; ``run`` covers connecting the kernel and running a cell, which can take minutes
# and must not block edits from elsewhere.


class _Locks:
    def __init__(self) -> None:
        self.edit = threading.RLock()
        self.run = threading.RLock()


_LOCKS: dict[str, _Locks] = {}
_LOCKS_GUARD = threading.Lock()


def _locks(notebook_path: str) -> _Locks:
    """The locks of a notebook, whichever way its (confined) path is spelled."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(_session_key(notebook_path), _Locks())


class _Batch:
    """The notebook calls of one message: which have started, and which are done."""

    def __init__(self) -> None:
        self.changed = threading.Condition()
        self.started: set[int] = set()
        self.done: set[int] = set()


#: Requesting message -> its batch. Guarded by _LOCKS_GUARD.
_BATCHES: "OrderedDict[tuple, _Batch]" = OrderedDict()
_BATCH_LIMIT = 256

#: How long a call waits for an earlier one of its message to *start*. The tool node
#: starts them in order within milliseconds; one that hasn't by then isn't going to run
#: now (its arguments were invalid, or it waits for an approval).
_START_GRACE = 1.0


def _batch_position(runtime: Any) -> Optional[tuple]:
    """``(batch key, this call's index, the indexes it must follow)``, or None for a call
    that came alone or from outside a tool node."""
    call_id = getattr(runtime, "tool_call_id", None)
    state = getattr(runtime, "state", None)
    messages = state.get("messages") if isinstance(state, dict) else getattr(state, "messages", None)
    if not call_id or not messages:
        return None
    answered = set()
    for place in range(len(messages) - 1, -1, -1):
        message = messages[place]
        calls = getattr(message, "tool_calls", None) or []
        ids = tuple(str(call.get("id") or "") for call in calls)
        if call_id not in ids:
            answered.add(getattr(message, "tool_call_id", None))  # e.g. a rejected call
            continue
        index = ids.index(call_id)

        def notebook(call) -> Optional[str]:
            path = (call.get("args") or {}).get("notebook_path")
            named = call.get("name") in _TOOL_NAMES and isinstance(path, str)
            return _session_key(path) if named else None

        mine = notebook(calls[index])
        earlier = [
            i for i in range(index)
            if mine is not None and notebook(calls[i]) == mine and ids[i] not in answered
        ]
        # Call ids are only unique within one message, so the message names the batch.
        config_ = getattr(runtime, "config", None) or {}
        thread = (config_.get("configurable") or {}).get("thread_id")
        return (thread, getattr(message, "id", None) or place, ids), index, earlier
    return None


@contextmanager
def _in_requested_order(runtime: Any):
    """Hold a call back until the earlier calls of its message on the same notebook are
    done, so ``insert, insert, execute`` means what the model wrote."""
    position = _batch_position(runtime)
    if position is None:
        yield
        return
    key, index, earlier = position
    with _LOCKS_GUARD:
        batch = _BATCHES.setdefault(key, _Batch())
        _BATCHES.move_to_end(key)
        while len(_BATCHES) > _BATCH_LIMIT:
            _BATCHES.popitem(last=False)
    give_up = time.monotonic() + _START_GRACE
    with batch.changed:
        batch.started.add(index)
        batch.done.discard(index)
        batch.changed.notify_all()
        while any(
            i not in batch.done and (i in batch.started or time.monotonic() < give_up)
            for i in earlier
        ):
            batch.changed.wait(0.1)
    try:
        yield
    finally:
        with batch.changed:
            batch.done.add(index)
            batch.changed.notify_all()


#: Names of the tools below, filled in by the decorator.
_TOOL_NAMES: set[str] = set()


#: What the person was shown when they approved the call now running, if they were asked.
_APPROVED_CELL: ContextVar[Optional[dict]] = ContextVar("approved_cell", default=None)


def _check_approved(cell, action: str) -> None:
    """Refuse to act on a cell that isn't the code its approval showed (gh #248)."""
    shown = _APPROVED_CELL.get()
    if shown is not None and shown.get("source") != cell.source:
        raise NotebookToolError(
            f"nothing was {action}. The person approved other code than this cell holds now: "
            "the notebook changed after they were asked, for example by an earlier call in the "
            "same message, or they changed the call to name another cell. Make this call again, "
            "on its own, so they can see the current code."
        )


def _notebook_tool(fn=None, *, locked: bool = True):
    """What every notebook tool shares.

    * A :class:`NotebookToolError` raised anywhere in it becomes its ``Error: ...``
      string, keeping the "strings, never raw exceptions" contract without a try/except
      around every primitive call.
    * Calls on one notebook take turns (gh #240): in the order the model listed them,
      which the tool node's ``runtime`` tells (the model never sees that argument), and
      under the notebook's ``edit`` lock. ``locked=False`` is for a tool that takes the
      locks itself.
    """
    if fn is None:
        return functools.partial(_notebook_tool, locked=locked)
    signature = inspect.signature(fn)
    _TOOL_NAMES.add(fn.__name__)

    @functools.wraps(fn)
    def wrapper(*args, runtime=None, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        path = bound.arguments["notebook_path"]
        with _in_requested_order(runtime):
            config_ = getattr(runtime, "config", None) or {}
            approved = _APPROVED_CELL.set(take_approved(
                (config_.get("configurable") or {}).get("thread_id"),
                fn.__name__, path, bound.arguments.get("cell_index"),
            ))
            try:
                if not locked:
                    return fn(*args, **kwargs)
                with _locks(_confine(path)).edit:
                    return fn(*args, **kwargs)
            except NotebookToolError as e:
                return f"Error: {e}"
            finally:
                _APPROVED_CELL.reset(approved)

    runtime_param = inspect.Parameter(
        "runtime", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=ToolRuntime
    )
    wrapper.__signature__ = signature.replace(
        parameters=[*signature.parameters.values(), runtime_param]
    )
    wrapper.__annotations__ = {**fn.__annotations__, "runtime": ToolRuntime}
    return wrapper


# ── the two I/O primitives ───────────────────────────────────────────


#: The XSRF token every API call presents alongside the Jupyter token (gh #176).
_XSRF = secrets.token_hex(16)


def auth_headers(token: str) -> dict:
    """Headers that authenticate a contents/sessions/kernels API call.

    ``Authorization`` alone used to be enough, because Jupyter Server skips its XSRF
    check for a token-authenticated request. With auth turned off
    (``--IdentityProvider.token=``) nothing is token-authenticated, so every PUT and
    POST was refused with 403 ``'_xsrf' argument missing`` while GETs passed
    (gh #176). Tornado's check only needs the ``X-XSRFToken`` header to match the
    ``_xsrf`` cookie, so every call sends a matching pair; a server that does check
    the token ignores it.
    """
    headers = {"X-XSRFToken": _XSRF, "Cookie": f"_xsrf={_XSRF}"}
    if token:
        headers["Authorization"] = f"token {token}"
    return headers


def _headers() -> dict:
    return auth_headers(JUPYTER_TOKEN)


def _norm(notebook_path: str) -> str:
    """The one spelling of a root-relative path that every tool uses (gh #187).

    The contents API treats ``a.ipynb``, ``./a.ipynb``, ``/a.ipynb``, ``.//a.ipynb``
    and ``sub/./b.ipynb`` as the same file, so they must also bind to the same kernel
    session; stripping only ``/`` let ``./a.ipynb`` miss the user's session, start a
    second kernel and save that kernel's output into the user's notebook. Surrounding
    whitespace goes too, and on Windows ``\\`` is a separator like ``/``.
    """
    path = notebook_path.strip()
    if os.sep == "\\":
        path = path.replace("\\", "/")
    path = posixpath.normpath(path).lstrip("/") if path else ""
    return "" if path == "." else path


def _session_key(notebook_path: str) -> str:
    """How two normalized paths compare when matching sessions and cached clients.

    Windows paths are case-insensitive, so ``A.ipynb`` is the user's ``a.ipynb``
    there and must reuse its kernel rather than start another one (gh #187)."""
    path = _norm(notebook_path)
    return path.casefold() if os.name == "nt" else path


#: JupyterLab's serving root, recorded by the server extension when it loads (the agent
#: runs in the server's process, so this is how the tools normally learn it).
_SERVING_ROOT: Optional[str] = None

#: server URL -> the root that server's ``/langstage-jupyter/health`` reported, for tools
#: driven from another process (``None``: it answered without one).
_REPORTED_ROOTS: dict[str, Optional[str]] = {}


def absolute_root(root_dir) -> Optional[str]:
    """A serving root as an absolute path, or None.

    Jupyter Server's ``server_root_dir`` setting abbreviates the home directory to
    ``~`` (it is what the UI shows), so it is expanded before anything is compared
    against it."""
    if not root_dir:
        return None
    return os.path.abspath(os.path.expanduser(str(root_dir)))


def set_serving_root(root_dir: Optional[str]) -> None:
    """Record the directory JupyterLab serves, so an absolute path can be placed (gh #203)."""
    global _SERVING_ROOT
    _SERVING_ROOT = absolute_root(root_dir)


def _known_root() -> Optional[str]:
    """The serving root if it is already known, without asking the server."""
    return _SERVING_ROOT or _REPORTED_ROOTS.get(JUPYTER_SERVER_URL)


def _disk_root() -> str:
    """The directory the disk fallback reads and writes when no server is listening.

    The workspace the agent's file tools use: ``langstage_core.workspace_root()``,
    which is a pinned ``LANGSTAGE_WORKSPACE_ROOT`` / ``workspace.root`` or else the
    process cwd. Resolving against the bare cwd split a headless ``--ask`` turn: the
    notebook landed in the directory it ran from while ``ls`` and ``read_file`` looked
    in the pinned workspace, and both reported success (gh #213). With a server
    running, the launcher serves that same workspace (gh #150)."""
    try:
        from langstage_core import workspace_root

        return str(workspace_root())
    except Exception:  # an older or broken core: the cwd, as before
        return os.getcwd()


def _disk_path(notebook_path: str) -> str:
    """A confined, root-relative notebook path as a host path under :func:`_disk_root`.

    The tools pass paths through :func:`_confine` first, so they arrive root-relative.
    An absolute host path from a direct caller is used as it is."""
    if os.path.isabs(notebook_path.strip()):
        return notebook_path.strip()
    rel = _norm(notebook_path)
    root = _disk_root()
    return os.path.join(root, *rel.split("/")) if rel else root


def _serving_root() -> Optional[str]:
    """The absolute directory the contents API serves, or None if it can't be learned.

    In the server's process the extension recorded it. From another process the
    server is asked once (``/langstage-jupyter/health``). With no server listening it
    is :func:`_disk_root`, the directory the disk fallback reads and writes."""
    if _SERVING_ROOT:
        return _SERVING_ROOT
    if JUPYTER_SERVER_URL in _REPORTED_ROOTS:
        return _REPORTED_ROOTS[JUPYTER_SERVER_URL]
    try:
        resp = requests.get(
            f"{JUPYTER_SERVER_URL}/langstage-jupyter/health",
            headers=_headers(),
            timeout=_HTTP_TIMEOUT,
        )
    except requests.RequestException as e:
        return _disk_root() if _unreachable(e) else None
    root = None
    if getattr(resp, "status_code", None) == 200:
        try:
            root = resp.json().get("serving_root")
        except Exception:
            root = None
    root = root if isinstance(root, str) and root else None
    _REPORTED_ROOTS[JUPYTER_SERVER_URL] = root
    return root


def _under(path: str, root: str, pathmod=os.path) -> Optional[str]:
    """``path`` relative to ``root`` (``/``-separated) if it is the root or inside it."""
    path, root = pathmod.normpath(path), pathmod.normpath(root)
    cpath, croot = pathmod.normcase(path), pathmod.normcase(root)
    if cpath == croot:
        return ""
    prefix = croot if croot.endswith(pathmod.sep) else croot + pathmod.sep
    if not cpath.startswith(prefix):
        return None
    # normcase only changes case (and, on Windows, `/` to `\`, which normpath already
    # did), so the prefix has the same length in the original spelling.
    return path[len(prefix):].replace(pathmod.sep, "/")


def _host_relative(path: str, root: str, pathmod=os.path) -> Optional[str]:
    """The root-relative form of an absolute host path, or None if it is outside the root.

    Compared as written and again with symlinks resolved: the file tools report
    resolved paths, and the serving root may be reached through a link (``/tmp`` on
    macOS)."""
    rel = _under(path, root, pathmod)
    # A UNC path is not resolved: looking up a share that isn't the root's would only
    # stall the tool on a network timeout before the same refusal.
    if rel is None and pathmod is os.path and not path.startswith("\\\\"):
        try:
            rel = _under(os.path.realpath(path), os.path.realpath(root))
        except OSError:
            rel = None
    return rel


def _host_path(raw: str, pathmod=os.path) -> Optional[str]:
    """``raw`` as an absolute host path if it is spelled as one on this platform.

    Windows: drive-qualified (``C:\\a``, ``C:/a``, and ``/C:/a`` as a URI-style tool
    writes it) or UNC. POSIX: a leading ``/``. A drive-relative ``C:a.ipynb`` is not
    absolute and is refused by the caller."""
    if pathmod.sep == "\\":
        candidate = raw.replace("/", "\\")
        stripped = candidate.lstrip("\\")
        if re.match(r"^[A-Za-z]:\\", stripped):
            return stripped
        if raw.startswith("\\\\") and pathmod.splitdrive(candidate)[0]:
            return candidate
        return None
    return raw if raw.startswith("/") else None


_OUTSIDE = (
    "{path!r} points outside the JupyterLab serving root. Use a path relative to the "
    "root, without '..' segments or a drive/UNC prefix."
)


def _place(notebook_path: str, host: str) -> str:
    """An absolute host path as its root-relative form, or :class:`PathOutsideRoot`."""
    root = _serving_root()
    rel = _host_relative(host, root) if root else None
    if rel is None:
        where = (
            f"the JupyterLab serving root {root}"
            if root
            else "the JupyterLab serving root, which this server did not report"
        )
        raise PathOutsideRoot(
            f"{notebook_path!r} is an absolute path outside {where}. Notebook tools "
            "only reach notebooks under that root: pass a path relative to it, or an "
            "absolute path inside it."
        )
    return _norm(rel)


def _confine(notebook_path: str) -> str:
    """Normalize a tool's ``notebook_path`` and refuse one that leaves the serving root.

    A ``..`` segment used to escape it: ``requests`` collapsed ``/api/contents/../x``
    to a URL the server 404s, and the disk fallback then honored the ``..`` against
    the process cwd — so ``create_notebook("../x.ipynb")`` wrote outside the root and
    reported success (gh #117). Any ``..`` segment (with ``/`` or ``\\``) is refused
    before the server or the disk is touched.

    An absolute host path means the file it names (gh #203). With
    ``LANGSTAGE_VIRTUAL_MODE=false`` the agent's file tools speak absolute host paths,
    and reading every leading ``/`` as root-relative sent ``/home/me/proj/a.ipynb`` to
    ``<root>/home/me/proj/a.ipynb``: a nested copy was created, edited and run while
    the user's notebook stayed untouched. Now:

    * a drive-qualified or UNC path (Windows), in either mode, and a leading-``/``
      path in direct mode, maps to its root-relative form when it is inside the
      serving root and is refused when it is outside it. It is never re-rooted;
    * in virtual mode a leading ``/`` stays root-relative, the contents API's and the
      virtual file tools' convention, except for a path that is spelled as a host
      path inside the serving root and names nothing under the root-relative reading
      (a custom agent with a direct backend): that one is mapped too.
    """
    # Checked on the raw spelling: normalizing first would fold "sub/../../x" into
    # "../x" (still refused) but also "sub/../x" into "x", and a `..` is refused outright.
    raw = notebook_path.strip()
    if ".." in re.split(r"[\\/]", raw):
        raise PathOutsideRoot(_OUTSIDE.format(path=notebook_path))

    host = _host_path(raw)
    legacy_refused = bool(
        re.match(r"^[\\/]*[A-Za-z]:", raw) or raw.lstrip("/").startswith("\\")
    )
    if os.sep == "\\":
        # Windows: a drive-qualified or UNC path is a host path in either mode.
        if host is not None:
            return _place(notebook_path, host)
        if legacy_refused:  # drive-relative ("C:a.ipynb") or a lone leading backslash
            raise PathOutsideRoot(_OUTSIDE.format(path=notebook_path))
        return _norm(notebook_path)

    if legacy_refused:  # a drive or UNC spelling on a platform without them
        raise PathOutsideRoot(_OUTSIDE.format(path=notebook_path))
    if host is not None:
        if not config.VIRTUAL_MODE:
            return _place(notebook_path, host)
        # Virtual mode: `/x` is `<root>/x`, unless it is plainly a host path: inside
        # the serving root as written, with no `<root>/<first segment>` for the
        # root-relative reading to mean.
        root = _known_root()
        rel = _host_relative(host, root) if root else None
        first = _norm(raw).split("/", 1)[0]
        if rel and first and not os.path.lexists(os.path.join(root, first)):
            return _norm(rel)
    return _norm(notebook_path)


def _contents_url(notebook_path: str) -> str:
    # Percent-encode the path (keeping its '/' separators). Interpolated raw, a legal
    # filename such as "Experiment #3.ipynb" was cut at the '#' (or '?') by the HTTP
    # layer, so every tool silently worked on a truncated path (gh #127).
    return f"{JUPYTER_SERVER_URL}/api/contents/{urllib.parse.quote(notebook_path, safe='/')}"


def _refused(resp, action: str, notebook_path: str) -> ServerRefused:
    """The error for a response that is neither success nor a plain 404."""
    hint = ""
    if resp.status_code == 403 and "_xsrf" in (getattr(resp, "text", "") or ""):
        hint = (
            " The server refused the request's XSRF check; set LANGSTAGE_JUPYTER_TOKEN "
            "to the server's token, or launch JupyterLab with one."
        )
    elif resp.status_code in (401, 403):
        hint = (
            " The token was rejected: check that LANGSTAGE_JUPYTER_TOKEN matches the "
            "running server's token (`langstage-jupyter --check-connection` verifies it)."
        )
    return ServerRefused(
        f"the Jupyter server at {JUPYTER_SERVER_URL} returned HTTP {resp.status_code} "
        f"for {action} {notebook_path!r}; nothing was read from or written to local "
        f"disk instead.{hint}"
    )


def _unreachable(e: requests.RequestException) -> bool:
    """Is this the one failure the disk fallback exists for: no server listening?

    Anything else (a read timeout, an invalid URL, ...) means the server is there or
    the config is wrong, and quietly using the local disk would split the files."""
    return isinstance(e, requests.ConnectionError)


def _request_failed(e: requests.RequestException, action: str, notebook_path: str):
    return ServerRefused(
        f"request to the Jupyter server at {JUPYTER_SERVER_URL} failed for {action} "
        f"{notebook_path!r}: {e}"
    )


def _load_notebook(notebook_path: str) -> nbformat.NotebookNode:
    """Read a notebook from the Jupyter server (falling back to disk if the
    server is unreachable). Raises :class:`NotebookNotFound` if it doesn't exist,
    :class:`ServerRefused` if the server answers with any other failure."""
    try:
        # NB: only `type` here. The contents API's `format` accepts text/base64 (for
        # files); sending format=json for a notebook makes it reject the request, and
        # we'd silently fall through to the filesystem — the very split we're fixing.
        resp = requests.get(
            _contents_url(notebook_path),
            headers=_headers(),
            params={"type": "notebook"},
            timeout=_HTTP_TIMEOUT,
        )
    except requests.RequestException as e:
        if not _unreachable(e):
            raise _request_failed(e, "reading", notebook_path) from e
        resp = None  # server unreachable → fall through to the filesystem

    if resp is not None:
        if resp.status_code == 200:
            return nbformat.from_dict(resp.json()["content"])
        if resp.status_code == 404:
            raise NotebookNotFound(notebook_path)
        raise _refused(resp, "reading", notebook_path)

    try:
        return nbformat.read(_disk_path(notebook_path), as_version=4)
    except FileNotFoundError as e:
        raise NotebookNotFound(notebook_path) from e


def _ensure_parent_dirs(notebook_path: str) -> None:
    """Best-effort ``mkdir -p`` for a notebook's parent directory (gh #97).

    ``create_notebook("reports/summary.ipynb")`` must work even when ``reports/``
    doesn't exist yet — the toolset ships no separate folder tool, so if the parent
    is missing the agent is otherwise stuck (the contents-API ``PUT`` 500s and the
    filesystem fallback ``nbformat.write`` raises an uncaught ``FileNotFoundError``).
    Walk each ancestor segment and create it through the server contents API (so the
    server's ``root_dir`` stays the single authority), falling back to
    ``os.makedirs`` on disk when the server is unreachable — the same server-first /
    disk-fallback shape as the two I/O primitives above."""
    parent = _norm(notebook_path).rpartition("/")[0]
    if not parent:
        return  # a bare filename — no parent to create

    segments = parent.split("/")
    try:
        built = ""
        for seg in segments:
            built = f"{built}/{seg}" if built else seg
            resp = requests.put(
                _contents_url(built),
                headers=_headers(),
                json={"type": "directory"},
                timeout=_HTTP_TIMEOUT,
            )
            # A directory PUT is idempotent (an existing dir returns 200/201). Any
            # other status is the server refusing: surface it, never create the
            # directory on local disk behind its back (gh #125).
            if resp.status_code not in (200, 201):
                raise _refused(resp, "creating directory", built)
    except requests.RequestException as e:
        if not _unreachable(e):
            raise _request_failed(e, "creating directory", parent) from e
        os.makedirs(_disk_path(parent), exist_ok=True)


def _save_notebook(nb: nbformat.NotebookNode, notebook_path: str) -> None:
    """Write a notebook back through the same authority :func:`_load_notebook`
    read it from — the server first, then disk, only if the server is unreachable.

    A server write does not by itself update a notebook open in a tab (that needs
    real-time collaboration). The sidebar reloads an open, unmodified tab when the
    tool's result arrives (gh #160)."""
    try:
        resp = requests.put(
            _contents_url(notebook_path),
            headers=_headers(),
            json={"type": "notebook", "format": "json", "content": nb},
            timeout=_HTTP_TIMEOUT,
        )
    except requests.RequestException as e:
        if not _unreachable(e):
            raise _request_failed(e, "writing", notebook_path) from e
    else:
        if resp.status_code in (200, 201):
            return
        raise _refused(resp, "writing", notebook_path)
    # Ensure the parent exists so a notebook in a not-yet-created subdirectory writes
    # cleanly instead of raising an uncaught FileNotFoundError (gh #97). No-op for a
    # bare filename or an already-present dir.
    target = _disk_path(notebook_path)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    nbformat.write(nb, target)


def _notebook_exists(notebook_path: str) -> bool:
    try:
        resp = requests.get(
            _contents_url(notebook_path), headers=_headers(), timeout=_HTTP_TIMEOUT
        )
    except requests.RequestException as e:
        if not _unreachable(e):
            raise _request_failed(e, "checking", notebook_path) from e
        return os.path.exists(_disk_path(notebook_path))
    if resp.status_code == 200:
        return True
    if resp.status_code == 404:
        return False
    raise _refused(resp, "checking", notebook_path)


def _check_index(nb: nbformat.NotebookNode, cell_index: int) -> Optional[str]:
    """Return an actionable error string if ``cell_index`` isn't addressable."""
    n = len(nb.cells)
    if n == 0:
        return "Error: Notebook has no cells."
    if cell_index < -n or cell_index >= n:
        return f"Error: Cell index {cell_index} out of range (0-{n - 1})"
    return None


# ── kernel ───────────────────────────────────────────────────────────


def _notebook_kernel_name(notebook_path: str) -> str:
    """The kernel the notebook names in its metadata, else ``python3`` (gh #241)."""
    try:
        spec = _load_notebook(notebook_path).metadata.get("kernelspec") or {}
    except NotebookNotFound:
        return "python3"
    name = spec.get("name") if isinstance(spec, dict) else None
    return name if isinstance(name, str) and name.strip() else "python3"


def _installed_kernels() -> Optional[list[str]]:
    """The kernels the server offers, or None if it can't be asked."""
    try:
        resp = requests.get(
            f"{JUPYTER_SERVER_URL}/api/kernelspecs", headers=_headers(), timeout=_HTTP_TIMEOUT
        )
        return sorted(resp.json()["kernelspecs"]) if resp.status_code == 200 else None
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def start_notebook_kernel(notebook_path: str) -> str:
    """Start (or reuse) the kernel session for a notebook; returns its kernel id.

    A new session gets the kernel the notebook names, as opening it in JupyterLab would.
    It used to be ``python3`` always, so a notebook saved with a project's kernel ran in
    JupyterLab's own environment, and nothing said so (gh #241)."""
    try:
        return get_notebook_kernel_id(notebook_path)
    except ValueError:
        pass

    kernel_name = _notebook_kernel_name(notebook_path)
    response = requests.post(
        f"{JUPYTER_SERVER_URL}/api/sessions",
        headers=_headers(),
        json={"path": _norm(notebook_path), "type": "notebook", "kernel": {"name": kernel_name}},
        timeout=_HTTP_TIMEOUT,
    )
    if response.status_code not in (200, 201):
        installed = _installed_kernels()
        if installed is not None and kernel_name not in installed:
            raise ValueError(
                f"the notebook uses the kernel {kernel_name!r}, which is not installed on "
                f"this Jupyter server (installed: {', '.join(installed) or 'none'}). Nothing "
                "was run. Ask the user to install that kernel, or to open the notebook in "
                "JupyterLab and pick another one"
            )
        raise ValueError(f"Failed to start kernel for {notebook_path}: {response.text}")
    return response.json()["kernel"]["id"]


def get_notebook_kernel_id(notebook_path: str) -> str:
    """Kernel id of the notebook's running session, else ValueError."""
    response = requests.get(
        f"{JUPYTER_SERVER_URL}/api/sessions", headers=_headers(), timeout=_HTTP_TIMEOUT
    )
    if response.status_code != 200:
        raise ValueError(f"Cannot connect to Jupyter server at {JUPYTER_SERVER_URL}")
    # Match the session by EXACT normalized path, not substring containment. The old
    # ``notebook_path in session[...]["path"]`` test is Python substring containment,
    # so a short name that is a suffix of a longer notebook wrongly matched its
    # session — ``"a.ipynb" in "data.ipynb"`` is True — and execute_cell("a.ipynb")
    # ran in data.ipynb's kernel, silently sharing/clobbering its namespace while
    # saving outputs back into a.ipynb (gh #96). Both sides are normalized the same
    # way so the comparison is on the real path, not raw containment.
    # Equivalent spellings ("./a.ipynb", "sub/./b.ipynb", "A.ipynb" on Windows) are
    # one notebook, so they match its session too (gh #187).
    target = _session_key(notebook_path)
    for session in response.json():
        if _session_key(session.get("notebook", {}).get("path", "")) == target:
            return session["kernel"]["id"]
    raise ValueError(f"No running kernel found for {notebook_path}")


def _await_ready(client: BlockingKernelClient, timeout: float) -> None:
    """Block until the kernel actually answers, then drain iopub.

    We do the handshake ourselves rather than calling ``wait_for_ready()``, which
    gates on ``is_alive()`` — that reads the heartbeat channel, and on a client we
    just attached to a *pre-existing* kernel the heartbeat isn't beating yet, so
    it reports the kernel dead and raises. A ``kernel_info`` round-trip on the
    shell channel is what really proves the channels are up; draining iopub
    afterwards ensures the SUB subscription is live, so the next execute's output
    can't be dropped (ZMQ slow-joiner).
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        client.kernel_info()
        try:
            msg = client.get_shell_msg(timeout=1.0)
        except queue.Empty:
            continue
        if msg["header"]["msg_type"] == "kernel_info_reply":
            while True:  # flush anything already queued on iopub
                try:
                    client.get_iopub_msg(timeout=0.2)
                except queue.Empty:
                    break
            return
    raise RuntimeError(f"kernel did not become ready within {timeout}s")


def _connect_kernel(notebook_path: str) -> BlockingKernelClient:
    """Return a *ready* kernel client for the notebook, reusing a live cached one.

    Three fixes live here:

    * readiness — the old code called ``start_channels()`` and executed immediately.
      The iopub SUB subscription isn't established synchronously (ZMQ slow-joiner),
      so a cold kernel's ``execute_input`` / ``stream`` / ``idle`` messages could be
      dropped: the tool then saw *no* output, spun for the whole ``EXECUTE_TIMEOUT``
      (300s by default) and reported a false timeout with ``execution_count=None`` —
      even though the kernel had really run the code. :func:`_await_ready` forces a
      round-trip first.
    * liveness — the cache was never invalidated, so restarting the kernel from the
      JupyterLab UI left a dead client behind and every later execute hung.
    * which kernel — a path isn't a notebook for good: rename ``Untitled.ipynb``, create
      another, and the cached client was still the first one's. The server is asked every
      time, and a client attached to another kernel isn't reused (gh #255).
    """
    key = _session_key(notebook_path)  # one cached client per notebook (gh #187)
    kernel_id = start_notebook_kernel(notebook_path)
    client = kernel_clients.get(key)
    if client is not None:
        try:
            if _client_kernels.get(key) == kernel_id and client.is_alive():
                return client
        except Exception:  # noqa: BLE001 - a dead client can fail in many ways
            pass
        try:
            client.stop_channels()
        except Exception:  # noqa: BLE001
            pass
        kernel_clients.pop(key, None)

    client = BlockingKernelClient()
    client.load_connection_file(find_connection_file(kernel_id))
    client.start_channels()
    _await_ready(client, KERNEL_READY_TIMEOUT)
    kernel_clients[key] = client
    _client_kernels[key] = kernel_id
    return client


# ── tools ────────────────────────────────────────────────────────────


@_notebook_tool
def get_notebook_state(notebook_path: Annotated[str, "Notebook filename"]) -> str:
    """Summarize a notebook: cell count, which cells ran, and where to insert next.

    Includes a one-line preview of each cell's source so you can see what's already
    there without guessing.
    """
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return f"Error: Notebook not found at {notebook_path}"

    executed, unexecuted, previews, failed = [], [], [], []
    for idx, cell in enumerate(nb.cells):
        first = (cell.source or "").splitlines()[0] if (cell.source or "").strip() else ""
        previews.append(f"  [{idx}] ({cell.cell_type}) {first[:60]}")
        if cell.cell_type == "code":
            if cell.execution_count is not None:
                executed.append(f"[{idx}] (count: {cell.execution_count})")
            else:
                unexecuted.append(f"[{idx}]")
            error = _saved_error(cell)
            if error:
                failed.append(f"  [{idx}] {error}")

    lines = [
        f"Notebook state for {notebook_path}:",
        f"- Total cells: {len(nb.cells)}",
        f"- Code cells: {sum(1 for c in nb.cells if c.cell_type == 'code')}",
        f"- Markdown cells: {sum(1 for c in nb.cells if c.cell_type == 'markdown')}",
        f"- Executed cells: {', '.join(executed) if executed else 'None'}",
        f"- Unexecuted code cells: {', '.join(unexecuted) if unexecuted else 'None'}",
        f"- Next insertion index: {len(nb.cells)} (end of notebook)",
    ]
    if failed:
        # Where to look for "why did it fail?", without re-running anything (gh #205).
        lines.append("- Cells with a saved error (read_cell_outputs shows the traceback):")
        lines.extend(failed[:_MAX_LISTED_ERRORS])
        if len(failed) > _MAX_LISTED_ERRORS:
            lines.append(f"  ... and {len(failed) - _MAX_LISTED_ERRORS} more")
    if previews:
        lines.append("- Cells:")
        lines.extend(previews)
    return "\n".join(lines)


@_notebook_tool
def read_cell(
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index of the cell to read"],
) -> str:
    """Return the full source of one cell, so you can modify it accurately."""
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return f"Error: Notebook not found at {notebook_path}"
    err = _check_index(nb, cell_index)
    if err:
        return err
    cell = nb.cells[cell_index]
    return f"Cell [{cell_index}] ({cell.cell_type}) in {notebook_path}:\n{cell.source}"


@_notebook_tool
def read_cell_outputs(
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index of the code cell whose saved outputs to read"],
) -> str:
    """Return the outputs saved in a code cell, WITHOUT running it: what it printed,
    its result, and its error with the traceback.

    Use this to see why a cell failed or what it produced. Running the cell again
    would repeat its side effects and may not reproduce the error. These are the
    outputs as of the notebook's last save, so they can be older than the cell's
    current source.
    """
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return f"Error: Notebook not found at {notebook_path}"
    err = _check_index(nb, cell_index)
    if err:
        return err
    idx = cell_index if cell_index >= 0 else len(nb.cells) + cell_index
    cell = nb.cells[idx]
    if cell.cell_type != "code":
        return (
            f"Cell [{idx}] in {notebook_path} is a {cell.cell_type} cell, so it has no "
            "outputs. Use read_cell to read its text."
        )
    outputs = cell.get("outputs") or []
    count = cell.get("execution_count")
    if not outputs and count is None:
        return (
            f"Cell [{idx}] in {notebook_path} has no saved outputs: it has not been run, "
            "its outputs were cleared, or a run in JupyterLab has not been saved yet."
        )
    ran = f" (In[{count}])" if count is not None else ""
    text = _outputs_text(outputs) or "(no output)"
    return (
        f"Saved outputs of cell [{idx}]{ran} in {notebook_path}, as of the notebook's "
        f"last save (the cell was not run now):\n{_clip(text, SAVED_OUTPUT_BUDGET)}"
    )


@_notebook_tool
def create_notebook(
    notebook_path: Annotated[str, "Notebook filename"],
    overwrite: Annotated[bool, "Replace an existing notebook, DESTROYING its cells"] = False,
) -> str:
    """Create a new empty notebook.

    Refuses if the notebook already exists — pass ``overwrite=True`` only when you
    really mean to throw its contents away. (It used to overwrite unconditionally
    and report success, silently destroying a user's work.)
    """
    notebook_path = _confine(notebook_path)
    if not overwrite and _notebook_exists(notebook_path):
        return (
            f"Notebook already exists at {notebook_path} — kept as-is (nothing was "
            "overwritten). Use it directly, or call create_notebook with "
            "overwrite=True to replace it, which DESTROYS its existing cells."
        )
    # mkdir -p the parent so a notebook in a not-yet-created subdirectory is created
    # instead of crashing with an uncaught FileNotFoundError — there's no separate
    # folder tool, so this is the only way the agent can organize notebooks under a
    # subdir (gh #97). Never raises: return a clean Error string if the write fails.
    try:
        _ensure_parent_dirs(notebook_path)
        _save_notebook(nbformat.v4.new_notebook(), notebook_path)
    except OSError as e:
        return f"Error: could not create notebook at {notebook_path}: {e}"
    return f"Created new notebook at {notebook_path}"


def _add_cell(nb: nbformat.NotebookNode, cell, cell_index: int) -> int:
    """Put ``cell`` at ``cell_index`` (-1 appends) and return its index."""
    if nb.get("nbformat_minor", 5) < 5:
        cell.pop("id", None)  # cell ids came with nbformat 4.5; older files forbid them
    if cell_index == -1:
        cell_index = len(nb.cells)
    elif not 0 <= cell_index <= len(nb.cells):
        raise NotebookToolError(f"Cell index {cell_index} out of range (0-{len(nb.cells)})")
    nb.cells.insert(cell_index, cell)
    return cell_index


@_notebook_tool
def insert_code_cell(
    code: Annotated[str, "Python code for the cell"],
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index to insert at (-1 appends at the end)"] = -1,
) -> str:
    """Insert a new code cell into an existing notebook."""
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return (
            f"Error: Notebook not found at {notebook_path}. "
            "Create it first with create_notebook."
        )

    cell_index = _add_cell(nb, nbformat.v4.new_code_cell(source=code), cell_index)
    _save_notebook(nb, notebook_path)
    return f"Inserted code cell at index {cell_index} in {notebook_path}"


@_notebook_tool
def insert_markdown_cell(
    text: Annotated[str, "Markdown text for the cell"],
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index to insert at (-1 appends at the end)"] = -1,
) -> str:
    """Insert a new markdown cell into an existing notebook.

    The markdown twin of :func:`insert_code_cell` — for titles, section headers,
    and the narrative prose that a notebook interleaves with its code. Markdown
    cells are never executed, so there's no execute step after inserting one.
    """
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return (
            f"Error: Notebook not found at {notebook_path}. "
            "Create it first with create_notebook."
        )

    cell_index = _add_cell(nb, nbformat.v4.new_markdown_cell(source=text), cell_index)
    _save_notebook(nb, notebook_path)
    return f"Inserted markdown cell at index {cell_index} in {notebook_path}"


@_notebook_tool
def modify_cell(
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index of cell to modify"],
    new_code: Annotated[str, "New source for the cell (code or markdown)"],
) -> str:
    """Replace a cell's source. Works on **code and markdown** cells alike.

    For a code cell, the stale outputs/execution count are cleared. A markdown
    cell has neither, so only its source is replaced (this is how you edit a
    title, header, or paragraph — gh #70).

    Does **not** delete: an empty ``new_code`` used to silently remove the cell.
    Use :func:`delete_cell` to remove one.
    """
    notebook_path = _confine(notebook_path)
    if new_code == "":
        return (
            "Error: modify_cell no longer deletes a cell when new_code is empty. "
            "Use delete_cell(notebook_path, cell_index) to remove it."
        )
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return f"Error: Notebook not found at {notebook_path}"
    err = _check_index(nb, cell_index)
    if err:
        return err

    cell = nb.cells[cell_index]
    cell.source = new_code
    # Only code cells carry outputs / an execution count to invalidate; a markdown
    # cell has neither, so the old code-only guard was the only thing blocking a
    # markdown edit (gh #70).
    if cell.cell_type == "code":
        cell.outputs = []
        cell.execution_count = None

    _save_notebook(nb, notebook_path)
    return f"Modified cell at index {cell_index} in {notebook_path}"


@_notebook_tool
def delete_cell(
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index of cell to delete"],
) -> str:
    """Delete a cell from the notebook."""
    notebook_path = _confine(notebook_path)
    try:
        nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return f"Error: Notebook not found at {notebook_path}"
    err = _check_index(nb, cell_index)
    if err:
        return err

    _check_approved(nb.cells[cell_index], "deleted")
    nb.cells.pop(cell_index)
    _save_notebook(nb, notebook_path)
    return f"Deleted cell at index {cell_index} in {notebook_path}"


def _drop_client(notebook_path: str, client) -> None:
    """Forget a cached client whose kernel died, so the next call attaches afresh."""
    key = _session_key(notebook_path)
    if kernel_clients.get(key) is client:
        kernel_clients.pop(key, None)
    try:
        client.stop_channels()
    except Exception:  # noqa: BLE001
        pass


@_notebook_tool(locked=False)
def execute_cell(
    notebook_path: Annotated[str, "Notebook filename"],
    cell_index: Annotated[int, "Index of cell to execute (-1 = last)"] = -1,
) -> str:
    """Execute a code cell in the notebook's kernel and store its outputs.

    Reuses the notebook's existing kernel session (so the agent shares state with
    the cells the user runs in the UI), starting one if needed.
    """
    notebook_path = _confine(notebook_path)
    # Runs take turns: they share the notebook's one kernel client, and two first runs
    # would each start a kernel (gh #240).
    with _locks(notebook_path).run:
        return _execute_cell(notebook_path, cell_index)


def _execute_cell(notebook_path: str, cell_index: int) -> str:
    """:func:`execute_cell` on a confined path, holding the notebook's ``run`` lock."""
    try:
        with _locks(notebook_path).edit:
            nb = _load_notebook(notebook_path)
    except NotebookNotFound:
        return (
            f"Error: Notebook not found at {notebook_path}. "
            "Create it first with create_notebook."
        )
    err = _check_index(nb, cell_index)
    if err:
        return err

    cell = nb.cells[cell_index]
    if cell.cell_type != "code":
        return f"Error: Cell {cell_index} is not a code cell"
    _check_approved(cell, "run")

    try:
        client = _connect_kernel(notebook_path)
    except requests.RequestException as e:
        # Kernels only exist on the server, so there is no disk fallback here: an
        # unreachable server is an Error string like every other tool's, not a raw
        # requests.ConnectionError that ends the agent's turn (gh #124).
        return (
            f"Error: could not start/attach a kernel for {notebook_path}: the Jupyter "
            f"server at {JUPYTER_SERVER_URL} could not be reached ({type(e).__name__}). "
            "Check that JupyterLab is running (`langstage-jupyter --check-connection`)."
        )
    except (ValueError, RuntimeError) as e:
        return f"Error: could not start/attach a kernel for {notebook_path}: {e}"

    # allow_stdin=False: nothing here services the stdin channel, so with the client's
    # default (True) an `input()` cell parked the kernel on an input_request for the
    # whole EXECUTE_TIMEOUT and then left it wedged. False makes the kernel raise
    # StdinNotImplementedError at once, as `nbconvert --execute` does (gh #128).
    identity = _kernel_identity(client, 2.0)  # to tell a restarted kernel (gh #236)
    msg_id = client.execute(cell.source, allow_stdin=False)

    run = _Run()
    try:
        finished = _collect(client, msg_id, run, time.monotonic() + EXECUTE_TIMEOUT,
                            identity)
        died = False
    except KernelDied:
        finished, died = True, True
        _drop_client(notebook_path, client)

    start_idx = cell_index if cell_index >= 0 else len(nb.cells) + cell_index
    died_note = (
        f"Error: the kernel died while running cell [{start_idx}] in {notebook_path} "
        "(often out of memory). Jupyter restarts it on its own, but every variable is "
        "lost: re-run the earlier cells this one needs before running it again."
    )
    if died and not run.started:
        # Nothing of this run reached us: keep the cell's earlier outputs.
        return died_note

    if not finished:
        budget = (
            f"[langstage-jupyter] Cell exceeded EXECUTE_TIMEOUT={EXECUTE_TIMEOUT}s. "
            "Set LANGSTAGE_EXECUTE_TIMEOUT to raise the budget."
        )
        if not run.started:
            # The kernel never started this cell: it is busy with another execution
            # (a long cell the user ran, say). Interrupting would kill THAT, so leave
            # the kernel alone, and leave the cell's existing outputs untouched: they
            # used to be overwritten with [] and execution_count None (gh #116).
            return (
                f"Error: cell {cell_index} in {notebook_path} did not start within "
                f"EXECUTE_TIMEOUT={EXECUTE_TIMEOUT}s because the kernel is busy with "
                "another execution. The kernel was not interrupted and the cell's "
                "existing outputs were kept. The request is still queued and may run "
                "once the kernel is free."
            )
        # Our cell is the one running: interrupt it so the kernel is free for the
        # next call. Without this every later execute queued behind the runaway and
        # "timed out" too, and an infinite loop wedged the kernel for good (gh #116).
        failure = _interrupt_kernel(notebook_path)
        if failure:
            budget += f" It could not interrupt the kernel ({failure}); it may still be busy."
        elif _collect(client, msg_id, run, time.monotonic() + _INTERRUPT_GRACE):
            budget += " The kernel was interrupted and is idle again."
        else:
            budget += (
                f" The kernel was interrupted but did not go idle within {_INTERRUPT_GRACE}s;"
                " it may need a restart from JupyterLab."
            )
        run.notes.append(budget + " Output above may be incomplete.")

    # The run can take minutes, and the notebook may have been saved meanwhile (a cell
    # the user added, an autosave, another tool). Re-read it and put the outputs into
    # the cell that ran, wherever it is now, instead of saving the copy read before
    # the run over everything saved since (gh #189).
    count = f" (In[{run.execution_count}])" if run.execution_count is not None else ""
    header = f"Executed cell [{start_idx}]{count} in {notebook_path}"
    with _locks(notebook_path).edit:
        try:
            current = _load_notebook(notebook_path)
        except NotebookNotFound:
            return (
                f"{header}:\n{run.summary()}\n[langstage-jupyter] {notebook_path} was deleted "
                "or renamed while the cell ran, so its outputs were not saved."
            )
        idx = _find_ran_cell(current, cell, start_idx)
        if idx is None:
            return (
                f"{header}:\n{run.summary()}\n[langstage-jupyter] The cell was deleted or "
                f"changed while it ran, so its outputs were not saved to {notebook_path}."
            )
        target = current.cells[idx]
        # A run that started replaces the cell's outputs with its own, partial ones
        # included (that is what running a cell means in JupyterLab too).
        target.execution_count = run.execution_count
        target.outputs = run.outputs
        _save_notebook(current, notebook_path)

    # [...] is the positional index, as in every other tool; the kernel's In[N] counter
    # is a separate label so an index-tracking agent isn't pointed at another cell (gh #118).
    # It's the index the cell has now, since cells may have moved during the run.
    notes = []
    if idx != start_idx:
        notes.append(f"The cell moved from [{start_idx}] to [{idx}] while it ran.")
    if target.source != cell.source:
        notes.append("The cell's source was edited while it ran; the outputs are from "
                     "the version that ran.")
    extra = "".join(f"\n[langstage-jupyter] {n}" for n in notes)
    if died:
        return f"{died_note}\nOutput before it died:\n{run.summary()}{extra}"
    return f"Executed cell [{idx}]{count} in {notebook_path}:\n{run.summary()}{extra}"


def _find_ran_cell(nb: nbformat.NotebookNode, ran, start_idx: int) -> Optional[int]:
    """Index of the cell that ran in ``nb`` (re-read after the run), or None if it's gone.

    Matches by cell ``id`` (nbformat 4.5). A notebook without ids falls back to the
    same position with the same source, then to the one code cell with that source;
    anything ambiguous is treated as gone rather than guessed (gh #189)."""
    cells = nb.cells
    cell_id = ran.get("id")
    if cell_id:
        for i, c in enumerate(cells):
            if c.get("id") == cell_id:
                return i if c.cell_type == "code" else None
        return None
    if 0 <= start_idx < len(cells):
        c = cells[start_idx]
        if c.cell_type == "code" and c.source == ran.source:
            return start_idx
    same = [i for i, c in enumerate(cells)
            if c.cell_type == "code" and c.source == ran.source]
    return same[0] if len(same) == 1 else None


class _Run:
    """What one execution has produced so far, kept the way JupyterLab keeps it.

    ``clear_output`` and ``update_display_data`` are applied as they arrive, so the
    saved outputs and the summary match what the tab renders. Before, both messages
    were ignored: pre-clear output was kept and a display updated by ``display_id``
    kept its first value (gh #123)."""

    def __init__(self):
        self.outputs: list = []
        self.notes: list[str] = []
        self.execution_count: Optional[int] = None
        self.started = False
        self._clear_on_next_output = False
        #: display_id -> the output nodes that display it (for update_display_data).
        self._displays: dict[str, list] = {}

    def add(self, output, display_id: Optional[str] = None) -> None:
        if self._clear_on_next_output:  # clear_output(wait=True) is applied lazily
            self.outputs = []
            self._clear_on_next_output = False
        self.outputs.append(output)
        if display_id:
            self._displays.setdefault(display_id, []).append(output)

    def clear(self, wait: bool) -> None:
        if wait:
            self._clear_on_next_output = True
        else:
            self.outputs = []
            self._clear_on_next_output = False

    def update_display(self, display_id: Optional[str], data: dict, metadata: dict) -> None:
        for output in self._displays.get(display_id or "", []):
            output["data"] = data
            output["metadata"] = metadata

    def summary(self) -> str:
        text = _clip(_outputs_text(self.outputs), RUN_OUTPUT_BUDGET)
        return "\n".join([text, *self.notes] if text else self.notes) or "(no output)"


# Terminal control sequences (CSI, e.g. ``\x1b[31m``): IPython colors every traceback and
# libraries color their stream output. They only cost the agent tokens (gh #184).
_ANSI_CSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _plain(text: str) -> str:
    return _ANSI_CSI.sub("", text)


def _text(value) -> str:
    """A notebook string as one str. On disk nbformat allows a list of lines."""
    if isinstance(value, (list, tuple)):
        return "".join(str(v) for v in value)
    return "" if value is None else str(value)


def _bundle_text(data) -> str:
    """The text a MIME bundle shows: its ``text/plain``, else a one-line placeholder
    naming the types it holds. The bundle itself is never returned: an image is
    base64, which used to reach the agent when a result had no ``text/plain``."""
    if not isinstance(data, dict):
        return _text(data)
    if "text/plain" in data:
        return _text(data["text/plain"])
    return f"<{', '.join(sorted(str(k) for k in data)) or 'empty'}>"


def _output_text(output) -> str:
    """The text the agent reads for one output, from ``execute_cell`` or from a cell's
    saved outputs (``read_cell_outputs``), as plain text. The notebook's saved outputs
    keep their colors. A saved notebook can be hand-edited or written by another tool,
    so a missing field reads as empty instead of raising."""
    kind = output.get("output_type")
    if kind == "stream":
        return f"[{output.get('name', 'stdout')}] {_overwrite(_plain(_text(output.get('text'))))}"
    if kind == "execute_result":
        return _plain(_bundle_text(output.get("data", {})))
    if kind == "display_data":
        return _plain(f"[display] {_bundle_text(output.get('data', {}))}")
    if kind == "error":
        traceback = output.get("traceback") or []
        if not isinstance(traceback, (list, tuple)):
            traceback = [traceback]
        return _plain(
            f"ERROR: {_text(output.get('ename'))}: {_text(output.get('evalue'))}\n"
            + "\n".join(_text(line) for line in traceback)
        )
    return f"[{kind or 'unknown'} output]"


def _overwrite(text: str) -> str:
    """``text`` as a terminal shows it: a carriage return goes back to the start of the
    line, so a progress bar reads as its last frame."""
    lines = text.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if "\r" in line:
            shown = ""
            for part in line.split("\r"):
                shown = part + shown[len(part):]
            lines[i] = shown.rstrip()
    return "\n".join(lines)


def _outputs_text(outputs) -> str:
    """The text the agent reads for a cell's outputs. What one stream wrote in a row reads
    as one text, however many messages it came in, so a progress bar is one line."""
    texts: list[str] = []
    for (kind, name), run in itertools.groupby(
        outputs, lambda o: (o.get("output_type"), o.get("name"))
    ):
        if kind == "stream":
            text = "".join(_text(o.get("text")) for o in run)
            run = [{"output_type": kind, "name": name or "stdout", "text": text}]
        texts += map(_output_text, run)
    return "\n".join(texts)


#: How much output text one ``execute_cell`` call returns, in characters. A cell that
#: prints a whole table returned all of it, a million characters and more.
RUN_OUTPUT_BUDGET = 20000

#: How much saved-output text one ``read_cell_outputs`` call returns, in characters.
#: Past it the middle is dropped: the start says what the cell was doing, and the end
#: holds the last traceback frame and the error itself.
SAVED_OUTPUT_BUDGET = 8000

#: How many failing cells ``get_notebook_state`` lists before "... and N more".
_MAX_LISTED_ERRORS = 10


def _clip(text: str, budget: int) -> str:
    """``text`` within ``budget`` characters, keeping its head and (the larger part) its
    tail, cut at line ends where one is near."""
    if len(text) <= budget:
        return text
    head_len = budget // 3
    tail_len = budget - head_len
    head, tail = text[:head_len], text[-tail_len:]
    cut = head.rfind("\n")
    if cut >= head_len // 2:
        head = head[:cut]
    cut = tail.find("\n")
    if 0 <= cut < tail_len // 2:
        tail = tail[cut + 1:]
    dropped = text[len(head):len(text) - len(tail)]
    return (
        f"{head}\n[... {len(dropped):,} characters ({dropped.count(chr(10)):,} lines) "
        f"omitted from the middle ...]\n{tail}"
    )


def _saved_error(cell) -> Optional[str]:
    """``"KeyError: 'revenue'"`` for a code cell whose saved outputs hold an error, on
    one short line; None otherwise."""
    for output in cell.get("outputs") or []:
        if output.get("output_type") == "error":
            name = _plain(_text(output.get("ename"))) or "Error"
            value = " ".join(_plain(_text(output.get("evalue"))).split())
            if len(value) > 80:
                value = value[:79] + "\u2026"
            return f"{name}: {value}" if value else name
    return None


#: How long the kernel's heartbeat must stay silent, with no output either, before a
#: running cell is reported as a dead kernel (gh #236). The heartbeat runs on its own
#: thread in the kernel, so a cell that holds the GIL keeps it beating; several seconds
#: of silence is a crash (out of memory, a segfault), not a busy cell.
_DEAD_AFTER = 5.0

#: While a cell is silent, how often to ask the kernel who it is (gh #236).
_PROBE_EVERY = 2.0


class KernelDied(Exception):
    """The kernel stopped answering its heartbeat while a cell ran (gh #236)."""


def _beating(client) -> bool:
    """The client's heartbeat says the kernel is alive (a client without one: assume so)."""
    check = getattr(client, "is_alive", None)
    if check is None:
        return True
    try:
        return bool(check())
    except Exception:  # noqa: BLE001 - a dead client can fail in many ways
        return False


def _kernel_identity(client, timeout: float) -> Optional[str]:
    """The session id of the kernel process answering ``client``, or None.

    Asked with ``kernel_info_request`` on the control channel, which a kernel answers
    even while a cell runs. Every kernel process has its own session id, so a
    different answer means the kernel was restarted: Jupyter Server restarts a kernel
    that died on the same ports, where the old client reaches the new kernel and its
    heartbeat looks healthy (gh #236).
    """
    channel = getattr(client, "control_channel", None)
    session = getattr(client, "session", None)
    if channel is None or session is None:
        return None
    try:
        request = session.msg("kernel_info_request")
        channel.send(request)
        wanted = request["header"]["msg_id"]
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            reply = client.get_control_msg(timeout=remaining)
            if (reply.get("parent_header") or {}).get("msg_id") == wanted:
                return (reply.get("header") or {}).get("session") or None
    except queue.Empty:
        return None
    except Exception:  # noqa: BLE001 - a dead client can fail in many ways
        return None


def _collect(client, msg_id: str, run: _Run, deadline: float,
             identity: Optional[str] = None) -> bool:
    """Read iopub messages for ``msg_id`` into ``run`` until the kernel reports idle
    (returns True) or ``deadline`` passes (returns False).

    Raises :class:`KernelDied` when the kernel is gone: a dead kernel never sends
    ``idle``, so waiting out the deadline only hides the crash. While nothing
    arrives, the kernel is asked who it is every ``_PROBE_EVERY`` seconds; another
    session than ``identity`` (taken before the cell was sent) is a restarted kernel.
    No answer and a heartbeat silent for ``_DEAD_AFTER`` seconds is a dead one.
    """
    silent_since: Optional[float] = None
    next_probe = time.monotonic() + _PROBE_EVERY
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        try:
            msg = client.get_iopub_msg(timeout=min(1.0, remaining))
        except queue.Empty:
            now = time.monotonic()
            if identity and now >= next_probe:
                next_probe = now + _PROBE_EVERY
                current = _kernel_identity(client, 1.0)
                if current and current != identity:
                    raise KernelDied()
            if _beating(client):
                silent_since = None
            else:
                now = time.monotonic()
                silent_since = silent_since or now
                if now - silent_since >= _DEAD_AFTER:
                    raise KernelDied()
            continue
        silent_since = None
        if msg["parent_header"].get("msg_id") != msg_id:
            continue

        msg_type, content = msg["header"]["msg_type"], msg["content"]
        if msg_type == "status" and content["execution_state"] == "idle":
            return True
        run.started = True
        display_id = (content.get("transient") or {}).get("display_id")
        if msg_type == "execute_input":
            run.execution_count = content["execution_count"]
        elif msg_type == "stream":
            run.add(nbformat.v4.new_output("stream", name=content["name"], text=content["text"]))
        elif msg_type == "execute_result":
            run.add(nbformat.v4.new_output(
                "execute_result", data=content["data"], metadata=content.get("metadata", {}),
                execution_count=content["execution_count"]), display_id)
        elif msg_type == "display_data":
            run.add(nbformat.v4.new_output(
                "display_data", data=content["data"], metadata=content.get("metadata", {})),
                display_id)
        elif msg_type == "update_display_data":
            run.update_display(display_id, content["data"], content.get("metadata", {}))
        elif msg_type == "clear_output":
            run.clear(bool(content.get("wait")))
        elif msg_type == "error":
            run.add(nbformat.v4.new_output(
                "error", ename=content["ename"], evalue=content["evalue"],
                traceback=content["traceback"]))


def _interrupt_kernel(notebook_path: str) -> Optional[str]:
    """Interrupt the notebook's kernel through the server; ``None`` on success, else
    a short reason. The REST call works for any kernel the server manages, local or
    not, which a connection-file client cannot do."""
    try:
        kernel_id = get_notebook_kernel_id(notebook_path)
        resp = requests.post(
            f"{JUPYTER_SERVER_URL}/api/kernels/{kernel_id}/interrupt",
            headers=_headers(),
            timeout=_HTTP_TIMEOUT,
        )
    except (ValueError, requests.RequestException) as e:
        return str(e)
    if resp.status_code not in (200, 204):
        return f"HTTP {resp.status_code}"
    return None


#: The notebook toolset handed to the agent.
NOTEBOOK_TOOLS = [
    get_notebook_state,
    read_cell,
    read_cell_outputs,
    create_notebook,
    insert_code_cell,
    insert_markdown_cell,
    modify_cell,
    delete_cell,
    execute_cell,
]
