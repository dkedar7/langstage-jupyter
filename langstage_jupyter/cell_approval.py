"""The code behind an approval that names a notebook cell only by its index (gh #246).

``execute_cell`` takes a path and an index, so its approval card showed
``cell_index: 0`` and the person approved code they couldn't see. The interrupt sent to
the sidebar now carries each such cell's source, read the way the tool itself will read
it, and an Approve is checked against the notebook again before it is sent.

That check can't see a change the agent asked for in the same message: the middleware
pauses before any of the message's calls run, so an ``insert_code_cell`` listed before the
``execute_cell`` runs after the Approve. The approved code is therefore also handed to the
tool, which refuses to act on anything else (gh #248).
"""

import threading
from typing import Any, Dict, List, Optional

#: Tools whose arguments name an existing cell without showing it.
CELL_TOOLS = ("execute_cell", "delete_cell")


def cell_preview(action: Any) -> Optional[Dict[str, str]]:
    """``{"cell", "source"}`` for an action on an existing cell, ``{"cell", "error"}`` when
    it can't be read, or ``None`` for any other action."""
    if not isinstance(action, dict) or action.get("name") not in CELL_TOOLS:
        return None
    args = action.get("args")
    path = args.get("notebook_path") if isinstance(args, dict) else None
    if not isinstance(path, str):
        return None
    index = args.get("cell_index", -1)
    label = f"{path}, cell {index}"
    from . import notebook_tools as nt

    try:
        nb = nt._load_notebook(nt._confine(path))
        index = int(index)
        problem = nt._check_index(nb, index)
        if problem:
            return {"cell": label, "error": problem.removeprefix("Error: ")}
        shown = index if index >= 0 else len(nb.cells) + index
        return {"cell": f"{path}, cell {shown}", "source": nb.cells[index].source}
    except nt.NotebookNotFound:
        return {"cell": label, "error": "The notebook doesn't exist."}
    except Exception as e:  # noqa: BLE001 - the approval must still be shown
        return {"cell": label, "error": f"{type(e).__name__}: {e}"}


#: Thread id -> its approved calls that haven't run yet: ``(call, the source shown)``.
_APPROVED: Dict[str, List[tuple]] = {}
_APPROVED_GUARD = threading.Lock()


def _call_key(name: Any, path: Any, index: Any) -> tuple:
    try:
        index = int(index)
    except (TypeError, ValueError):
        pass
    return name, path, index


def _approve(thread_id: str, calls: List[tuple]) -> None:
    with _APPROVED_GUARD:
        if calls:
            _APPROVED[thread_id] = calls
        else:
            _APPROVED.pop(thread_id, None)


def take_approved(thread_id: Any, name: str, path: Any, index: Any) -> Optional[Dict[str, str]]:
    """The preview a person approved for this call, once, or ``None`` if none was asked."""
    key = _call_key(name, path, index)
    with _APPROVED_GUARD:
        calls = _APPROVED.get(thread_id) or []
        for i, (call, preview) in enumerate(calls):
            if call == key:
                del calls[i]
                return preview
    return None


class CellApprovals:
    """The cells each paused thread's approvals showed, to notice one that changed."""

    def __init__(self) -> None:
        self._paused: Dict[str, List[Dict[str, Any]]] = {}

    def show(self, thread_id: str, interrupt: Dict[str, Any]) -> Dict[str, Any]:
        """``interrupt`` with ``cell_previews``, one entry per action, when it acts on a cell."""
        previews = [cell_preview(a) for a in interrupt.get("action_requests") or []]
        if any(previews):
            interrupt = {**interrupt, "cell_previews": previews}
        self._paused.setdefault(thread_id, []).append(interrupt)
        return interrupt

    def answer(self, thread_id: str, decisions: Any) -> List[Dict[str, Any]]:
        """Take the thread's approvals as answered, and return those to ask again.

        Empty when the answer can go to the agent. When an approved cell no longer holds
        the code that was shown, it is every approval of the pause with fresh previews,
        because they are answered together; the changed ones have ``cell_changed``.
        """
        paused = self._paused.pop(thread_id, [])
        _approve(thread_id, [])
        approved = []
        changed = False
        again = []
        for interrupt in paused:
            mine = decisions
            if isinstance(decisions, dict):
                mine = decisions.get(interrupt.get("interrupt_id"))
            mine = mine if isinstance(mine, list) else []
            shown = interrupt.get("cell_previews") or []
            interrupt = {k: v for k, v in interrupt.items() if k != "cell_changed"}
            if any(shown):
                now = [cell_preview(a) for a in interrupt["action_requests"]]
                for d, a, b, action in zip(mine, shown, now, interrupt["action_requests"]):
                    if not a or not isinstance(d, dict):
                        continue
                    if d.get("type") == "edit":
                        # An edit can name another cell. Its code wasn't on the card, so the
                        # tool refuses it, and the agent's next call shows it (gh #230).
                        edited = d.get("edited_action") or {}
                        args = edited.get("args") or {}
                        approved.append((_call_key(
                            edited.get("name"), args.get("notebook_path"), args.get("cell_index", -1)
                        ), a))
                        continue
                    if d.get("type") not in ("approve", "accept"):
                        continue
                    if a != b:
                        changed = interrupt["cell_changed"] = True
                    args = action["args"]
                    key = _call_key(
                        action["name"], args["notebook_path"], args.get("cell_index", -1)
                    )
                    approved.append((key, a))
                interrupt["cell_previews"] = now
            again.append(interrupt)
        if changed:
            return again
        _approve(thread_id, approved)
        return []

    def forget(self, thread_id: str) -> None:
        self._paused.pop(thread_id, None)
        _approve(thread_id, [])
