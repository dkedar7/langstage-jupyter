"""
Wrapper for LangGraph agent to provide a consistent API for the extension.
"""
import importlib
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional

from dotenv import find_dotenv, load_dotenv
# Resolve .env from the user's working (launch) directory, not the installed
# package location. A bare load_dotenv() searches upward from this module inside
# site-packages, so the user's project .env is never found and silently ignored.
# (gh #32)
load_dotenv(find_dotenv(usecwd=True))

# Import configuration.
from . import config
from langstage_core import apply_workspace, load_agent_spec, workspace_root
from langstage_core.host import parse_agent_spec

from .cell_approval import CellApprovals


# Where the agent comes from; the chat error and /health name these (gh #195).
AGENT_SETTING_HINT = "-a / LANGSTAGE_AGENT_SPEC / agent.spec in langstage.toml"


def not_loaded_message(load_error: Optional[str]) -> str:
    """The chat reply when no agent is loaded: the real cause, then the real settings."""
    if isinstance(load_error, str) and load_error:
        return (
            f"Agent not loaded: {load_error}. Fix the agent ({AGENT_SETTING_HINT}), "
            "then press Reload agent."
        )
    return f"Agent not loaded. Set the agent ({AGENT_SETTING_HINT}), then press Reload agent."


_CELL_TYPES = ("code", "markdown", "raw")


def describe_active_cell(cell: Any) -> str:
    """The context line naming the notebook cell the cursor is in, or ``""``.

    The sidebar sends ``{"index", "cell_type", "execution_count", "has_error"}``
    with every message while a notebook is focused (gh #217), so "this cell" can
    be resolved without the user counting cells. Anything malformed is dropped
    rather than guessed at: the line is a hint, not a requirement.
    """
    if not isinstance(cell, dict):
        return ""
    index = cell.get("index")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return ""
    cell_type = cell.get("cell_type")
    if cell_type not in _CELL_TYPES:
        cell_type = "code"
    details = [cell_type]
    if cell_type == "code":
        count = cell.get("execution_count")
        if isinstance(count, int) and not isinstance(count, bool):
            details.append(f"execution_count {count}")
        else:
            details.append("not run yet")
        if cell.get("has_error") is True:
            details.append("last run raised an error")
    return f"Active cell: index {index} ({', '.join(details)})"


class AgentWrapper:
    """Wrapper class for LangGraph agent."""

    def __init__(self, agent_module_path: Optional[str] = None, agent_variable_name: Optional[str] = None):
        """
        Initialize the agent wrapper.

        Priority for agent resolution:
        1. LANGSTAGE_AGENT_SPEC environment variable (format: "module_or_file:variable")
        2. Function parameters (agent_module_path, agent_variable_name)
        3. Default values from config module

        Args:
            agent_module_path: Path to the module or file containing the agent.
                              Can be a module path (e.g., "my_package.agent")
                              or a file path (e.g., "./my_agent.py" or "/abs/path/agent.py")
                              Defaults to config.AGENT_MODULE if not provided.
            agent_variable_name: Name of the variable to load from the module.
                                Defaults to None (will try 'agent' then 'graph').
        """
        self.agent = None
        # Why the agent is not loaded, for /health (None when it loaded, or before a load).
        self.load_error: Optional[str] = None

        # Resolve WHICH agent to load — an explicit spec beats module+variable beats the
        # config defaults. Factored into resolve_agent_target() so the launcher's --verify
        # preflight resolves the agent through the EXACT same precedence the sidebar runtime
        # does, instead of keying off agent_spec alone and silently preflighting the bundled
        # default whenever the agent was selected via LANGSTAGE_AGENT_MODULE +
        # LANGSTAGE_AGENT_VARIABLE (gh #90).
        # A malformed spec (e.g. colon-less 'my_agent.py') is an error, never a silent
        # fallback to the bundled default agent (gh #151). The server keeps booting with no
        # agent, and /health reports the spec error instead of a different agent's status.
        self._spec_error: Optional[str] = None
        try:
            self.agent_module_path, self.agent_variable_name = self.resolve_agent_target(
                config.AGENT_SPEC,
                config.AGENT_MODULE,
                config.AGENT_VARIABLE,
                agent_module_path,
                agent_variable_name,
            )
        except ValueError as e:
            self._spec_error = str(e)
            self.agent_module_path, self.agent_variable_name = None, None
            print(f"Error: {e}")

        # Whether the operator pinned an explicit workspace root — via
        # LANGSTAGE_WORKSPACE_ROOT / legacy DEEPAGENT_WORKSPACE_ROOT, or
        # workspace.root in langstage.toml. config.WORKSPACE_ROOT is None only when
        # the source is "default" (unset). If pinned, set_root_dir() must honor it
        # rather than silently re-rooting to JupyterLab's launch dir. (gh #45)
        self._workspace_pinned = config.WORKSPACE_ROOT is not None
        self._pinned_root = str(config.WORKSPACE_ROOT) if config.WORKSPACE_ROOT else None
        # Apply the pinned root as the shared source of truth (ADR 0005) BEFORE
        # loading the agent, so the default agent module builds its FilesystemBackend
        # rooted there via core.workspace_root().
        # Unpinned, publish the serving root (JupyterLab's root_dir, recorded by the server
        # extension at load; the process cwd outside a server) BEFORE loading too. The
        # README tells a custom agent it can read LANGSTAGE_WORKSPACE_ROOT at import, and
        # that only held when pinned: unpinned, the var appeared on the first /chat, after
        # the import had already read nothing (gh #148).
        root = self._pinned_root if self._workspace_pinned else (_SERVING_ROOT or os.getcwd())
        apply_workspace(root)
        self._load_agent()
        # The root the agent's backend was just built from. set_root_dir() compares
        # against this so it only rebuilds when JupyterLab's live root actually
        # differs. (gh #36)
        self._applied_root = self._resolve_root(root)

    @staticmethod
    def resolve_agent_target(agent_spec, agent_module, agent_variable,
                             agent_module_path=None, agent_variable_name=None):
        """Resolve a configuration to the ``(module_path, variable_name)`` to load.

        The single source of truth for *which* agent a configuration selects, so the
        sidebar runtime and the launcher's ``--verify`` preflight can't diverge (gh #90):

        1. an explicit ``agent_spec`` (``"module_or_file:variable"``) wins;
        2. otherwise the module + variable, with explicit call params overriding config.

        Raises ``ValueError`` (core's ``parse_agent_spec`` message) for a malformed
        ``agent_spec``; it never falls back to the module + variable or the default (gh #151).

        ``AgentWrapper.__init__`` calls this with the frozen ``config.*`` constants (the
        runtime's source); the launcher's ``--verify`` calls it with a live
        ``LabConfig.resolve()`` — in a real launch the two see the same environment, so
        they resolve the same agent. Kept a static method (no ``config`` reads inside) so
        ``--verify`` can drive it off live config without re-importing the frozen constants.
        """
        if agent_spec:
            # langstage-core's parser, the one load_agent_spec uses: strips whitespace,
            # splits on the LAST ':' (so a Windows 'C:\...:var' path survives), and
            # raises ValueError for a colon-less or otherwise malformed spec. The old local
            # split(':') printed a warning and silently fell back to the default agent, so a
            # typo'd -a / LANGSTAGE_AGENT_SPEC ran a different agent than asked (gh #151).
            module_path, variable = parse_agent_spec(agent_spec)
            # No source claimed: the spec may come from env, langstage.toml, -a or --demo,
            # and --show-config is what attributes it (gh #119).
            print(f"Using agent: {module_path}:{variable}")
            return module_path, variable
        return (agent_module_path or agent_module,
                agent_variable_name or agent_variable)

    @staticmethod
    def load_agent_from_target(agent_module_path, agent_variable_name):
        """Build the compiled agent for a resolved ``(module_path, variable_name)``.

        The load half of the runtime's resolution, factored out so ``--verify`` builds the
        agent through the EXACT same path the sidebar does (gh #90): the strict
        ``module:variable`` spec via ``langstage_core.load_agent_spec`` (handles both file
        paths and dotted module paths), plus the extension's historical implicit ``agent``
        → ``graph`` fallback when no variable was named.

        Returns ``(agent, loaded_spec)`` — ``loaded_spec`` is the ``"module:variable"`` that
        actually resolved (so callers can report which name loaded). Propagates the loader
        error on failure; ``_load_agent`` swallows it (the long-running server keeps
        booting), ``--verify`` turns it into a clean verdict.
        """
        var = agent_variable_name or "agent"
        spec = f"{agent_module_path}:{var}"
        try:
            return load_agent_spec(spec), spec
        except (ValueError, FileNotFoundError, ImportError, AttributeError):
            # No explicit variable requested → try the legacy 'graph' name.
            if agent_variable_name is None:
                graph_spec = f"{agent_module_path}:graph"
                return load_agent_spec(graph_spec), graph_spec
            raise

    def _load_agent(self):
        """Load the agent via the shared host loader.

        Delegates to ``load_agent_from_target`` (the same resolver ``--verify`` uses) to
        build the agent from the resolved module path + variable name, then swallows a
        load failure into ``self.agent = None`` with a warning so the long-running server
        keeps booting instead of crashing.
        """
        # Invalidate any cached AG-UI wrapper so it rebuilds around the fresh graph.
        self._agui_agent = None
        spec_error = getattr(self, "_spec_error", None)
        if spec_error is not None:
            # The configured spec is malformed: load nothing rather than a fallback (gh #151).
            self.agent, self.load_error = None, spec_error
            return
        self.load_error = None
        try:
            self.agent, loaded_spec = self.load_agent_from_target(
                self.agent_module_path, self.agent_variable_name
            )
            print(f"Loaded agent: {loaded_spec}")
        except (ValueError, FileNotFoundError, ImportError, AttributeError) as e:
            print(f"Warning: Could not load agent '{self.agent_module_path}': {e}")
            if config.AGENT_SPEC:
                print(f"Note: LANGSTAGE_AGENT_SPEC is set to: {config.AGENT_SPEC}")
            self.agent, self.load_error = None, str(e)
        except Exception as e:
            print(f"Error loading agent: {e}")
            if config.DEBUG:
                import traceback
                traceback.print_exc()
            self.agent, self.load_error = None, str(e)

    def reload_agent(self):
        """Reload the agent module (useful for development)."""
        # Clear the module from sys.modules if it's there
        # Clear the agent module (and its submodules) from sys.modules so the next
        # load re-imports it. Match exactly or on a dotted-submodule prefix — a
        # bare substring check also nuked unrelated modules (the module path
        # 'langstage_jupyter.agent' is a substring of '...agent_wrapper'). (gh #36)
        path = self.agent_module_path or ""  # None when the spec was malformed (gh #151)
        modules_to_remove = [
            mod_name for mod_name in sys.modules
            if ((path and (mod_name == path or mod_name.startswith(path + ".")))
                or mod_name.startswith('custom_agent_'))
        ]
        for mod_name in modules_to_remove:
            del sys.modules[mod_name]

        # Reload
        self._load_agent()

    @staticmethod
    def _resolve_root(root: str) -> str:
        """Normalize a root path for change comparison (absolute, expanded)."""
        try:
            return str(Path(root).expanduser().resolve())
        except Exception:
            return str(root)

    def set_root_dir(self, root_dir: str):
        """
        Re-point the agent's filesystem backend at JupyterLab's live root.
        Also publishes the workspace root as an environment variable for agents
        to discover. Called on every chat message; the agent is rebuilt only when
        the resolved root actually changes.

        Args:
            root_dir: The root directory path (JupyterLab launch directory)
        """
        # Honor an explicitly pinned workspace root (LANGSTAGE_WORKSPACE_ROOT /
        # workspace.root in langstage.toml) — don't silently re-root to JupyterLab's
        # launch dir. The auto-follow below is only for the default (unpinned) case.
        # Re-apply the pinned root as the source of truth (idempotent; re-publishes
        # the env + active workspace). (gh #45, ADR 0005)
        if getattr(self, "_workspace_pinned", False):
            pinned = getattr(self, "_pinned_root", None)
            if pinned:
                apply_workspace(pinned)
            return

        # Unpinned: follow JupyterLab's live launch dir. apply_workspace publishes it
        # as the shared source of truth — the canonical + legacy env vars (the
        # README's custom-agent example reads canonical LANGSTAGE_WORKSPACE_ROOT) and
        # the active workspace core.workspace_root() the rebuilt agent reads. (ADR 0005)
        apply_workspace(root_dir)

        # Re-root only on an actual change — set_root_dir runs on every message,
        # and rebuilding each time would be wasteful and reset agent state.
        resolved = self._resolve_root(root_dir)
        if resolved == getattr(self, "_applied_root", None):
            return
        self._applied_root = resolved

        # Fast path: an agent exposing a mutable filesystem backend is re-pointed
        # in place. deepagents' CompiledStateGraph does NOT expose `.backend`, so
        # this is for custom agents / future deepagents. (The old import path,
        # `deepagents.tools.filesystem`, never existed — it's `deepagents.backends`.)
        if self.agent is not None and hasattr(self.agent, 'backend'):
            try:
                from deepagents.backends import FilesystemBackend
                # Root at the shared source of truth (the resolved root apply_workspace
                # just published), so the backend, env, and workspace_root() agree.
                applied = str(workspace_root())
                self.agent.backend = FilesystemBackend(
                    root_dir=applied,
                    virtual_mode=config.VIRTUAL_MODE,
                )
                print(f"Set agent backend root_dir to: {applied}")
                return
            except ImportError:
                pass
            except Exception as e:
                print(f"Warning: Could not set agent backend root_dir: {e}")

        # General path (the bundled default and `create_deep_agent` agents): their
        # FilesystemBackend is built from `core.workspace_root()` at import time, so
        # rebuild the agent — apply_workspace() above already updated the active
        # workspace, so the reloaded agent module re-roots at the live directory.
        # Previously this branch was dead (wrong import + a guard that's never true
        # for a CompiledStateGraph), so the documented re-root never happened. (gh #36)
        try:
            self.reload_agent()
            print(f"Re-rooted agent filesystem to: {root_dir}")
        except Exception as e:
            print(f"Warning: Could not re-root agent to {root_dir}: {e}")

    def _append_context_to_message(self, message: str, context: Optional[Dict[str, Any]]) -> str:
        """
        Append context information to the message.

        Args:
            message: The original user message
            context: Context dict with current_directory, focused_widget, selected_text, and selection_metadata

        Returns:
            Message with appended context
        """
        if not context:
            return message

        context_parts = []
        if context.get("current_directory"):
            context_parts.append(f"Current directory: {context['current_directory']}")
        if context.get("focused_widget"):
            focused = context['focused_widget']
            # Check if it's a file path or special widget
            if '/' in focused or focused.endswith(('.ipynb', '.py', '.txt', '.md')):
                context_parts.append(f"Currently focused file: {focused}")
            else:
                context_parts.append(f"Currently focused: {focused}")
        if context.get("selected_text"):
            selected = context['selected_text']
            selection_metadata = context.get("selection_metadata", "")

            # Truncate very long selections to avoid token bloat
            max_length = 2000
            if len(selected) > max_length:
                selected = selected[:max_length] + f"\n... (truncated, {len(selected) - max_length} more characters)"

            # Format location information
            location_info = ""
            if selection_metadata:
                if selection_metadata.startswith("cell_"):
                    cell_idx = selection_metadata.replace("cell_", "")
                    location_info = f" from cell index {cell_idx}"
                elif selection_metadata.startswith("line_"):
                    line_num = selection_metadata.replace("line_", "")
                    location_info = f" from line {line_num}"
                elif selection_metadata.startswith("lines_"):
                    line_range = selection_metadata.replace("lines_", "")
                    location_info = f" from lines {line_range}"

            context_parts.append(f"User has selected the following text{location_info}:\n```\n{selected}\n```")

        active = describe_active_cell(context.get("active_cell"))
        if active:
            context_parts.append(active)

        if context_parts:
            return f"{message}\n\n" + "\n".join(context_parts)
        return message

    def execute(
        self,
        message: Optional[str] = None,
        decisions: Any = None,
        config: Optional[Dict[str, Any]] = None,
        thread_id: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """
        Execute the agent with either a message or resume from interrupt.

        This unified method handles both regular streaming and interrupt resumption,
        providing true decoupling from LangGraph-specific abstractions.

        Args:
            message: Optional user message to send to the agent
            decisions: Optional list of decisions to resume from interrupt, or such a
                list for each ``interrupt_id`` when several approvals are pending
            config: Optional configuration for the agent
            thread_id: Optional thread ID for conversation history
            context: Optional context with current_directory and focused_widget
            should_cancel: Optional callable checked while the turn runs; when it
                returns True the run is cancelled at once and a ``cancelled`` chunk
                ends the stream (gh #200).

        Yields:
            Dict containing chunks of the agent's response

        Note:
            Must provide exactly one of: message or decisions
        """
        if self.agent is None:
            yield {
                "error": not_loaded_message(self.load_error),
                "status": "error"
            }
            return

        # Prepare config with thread_id if provided
        agent_config = config or {}
        if thread_id:
            agent_config["configurable"] = agent_config.get("configurable", {})
            agent_config["configurable"]["thread_id"] = thread_id

        # Resolve inputs before building the agent, so a bad call fails fast.
        tid = "jupyter"
        if isinstance(agent_config, dict):
            tid = agent_config.get("configurable", {}).get("thread_id", "jupyter")

        if message is not None:
            agui_msg = self._append_context_to_message(message, context)
            resume = None
        elif decisions is not None:
            from langstage_core.adapters.session import decisions_resume

            # A list, or lists keyed by interrupt id when several approvals are pending.
            agui_msg, resume = "", decisions_resume(decisions)
        else:
            yield {"error": "Must provide either 'message' or 'decisions'", "status": "error"}
            return

        # Since core 1.0 (ADR 0003) streaming routes ONLY through the in-process
        # AG-UI adapter, yielding the SAME chunk shape the frontend consumes.
        from .agui_stream import build_session_agent, stream_updates_sync

        try:
            if self._agui_agent is None:
                self._agui_agent = build_session_agent(self.agent)
        except RuntimeError as e:
            yield {"error": str(e), "status": "error"}
            return

        # Approvals that act on a cell show its code, and ask again if it changed (gh #246).
        cells = self.__dict__.setdefault("_cell_approvals", CellApprovals())
        if resume is None:
            cells.forget(tid)
        else:
            again = cells.answer(tid, decisions)
            if again:
                for interrupt in again:
                    yield {"status": "interrupt", "interrupt": cells.show(tid, interrupt)}
                yield {"status": "complete", "outcome": "interrupted"}
                return

        try:
            for chunk in stream_updates_sync(
                self._agui_agent, agui_msg, tid, resume=resume, should_cancel=should_cancel
            ):
                if chunk.get("status") == "interrupt" and isinstance(chunk.get("interrupt"), dict):
                    chunk = {**chunk, "interrupt": cells.show(tid, chunk["interrupt"])}
                yield chunk
        except Exception as e:
            yield {"error": f"Error executing agent: {str(e)}", "status": "error"}

    async def decision_problems(self, decisions: Any, thread_id: str) -> list:
        """Why ``decisions`` would be refused by the thread's pending approval, or ``[]``.

        Reads the interrupt the thread is paused on and checks the answer with
        ``langstage_core.decision_problems`` (core #227), so the resume handler can
        answer 400 before anything is sent. ``[]`` when there's nothing to check
        against (no agent yet, no pending approval, state unreadable): the resume
        then runs and core's own check still applies.

        When parallel branches each wait on an approval, ``decisions`` must hold a list
        for every pending ``interrupt_id``: they resume together.
        """
        if self._agui_agent is None:
            return []
        try:
            from langstage_core import decision_problems

            state = await self._agui_agent.graph.aget_state(
                {"configurable": {"thread_id": thread_id}}
            )
            pending = {i.id: i.value for t in state.tasks for i in t.interrupts}
        except Exception:
            return []
        if not pending:
            return []
        if not isinstance(decisions, dict):
            if len(pending) > 1:
                return [
                    f"{len(pending)} approvals are pending: answer each one by its "
                    "interrupt_id, as {interrupt_id: [decisions]}"
                ]
            decisions = dict.fromkeys(pending, decisions)
        problems = [f"no approval {iid!r} is pending" for iid in decisions if iid not in pending]
        for iid, value in pending.items():
            if not isinstance(decisions.get(iid), list):
                problems.append(f"approval {iid!r} still needs an answer")
            else:
                problems += decision_problems({"decisions": decisions[iid]}, value)
        return problems

    def resume_from_interrupt(self, decisions: Any, config: Optional[Dict[str, Any]] = None, thread_id: Optional[str] = None, should_cancel: Optional[Callable[[], bool]] = None) -> Iterator[Dict[str, Any]]:
        """
        Resume execution after a human-in-the-loop interrupt.

        This is a convenience wrapper around execute() for backward compatibility.

        Args:
            decisions: List of decision objects with 'type' and optional fields, or such
                a list for each ``interrupt_id``
            config: Optional configuration for the agent
            thread_id: Thread ID to resume

        Yields:
            Dict containing chunks of the agent's response
        """
        for chunk in self.execute(decisions=decisions, config=config, thread_id=thread_id, should_cancel=should_cancel):
            yield chunk

    def stream(self, message: str, config: Optional[Dict[str, Any]] = None, thread_id: Optional[str] = None, context: Optional[Dict[str, Any]] = None, should_cancel: Optional[Callable[[], bool]] = None) -> Iterator[Dict[str, Any]]:
        """
        Stream responses from the agent.

        This is a convenience wrapper around execute() for backward compatibility.

        Args:
            message: The user message to send to the agent
            config: Optional configuration for the agent
            thread_id: Optional thread ID for conversation history
            context: Optional context with current_directory and focused_notebook

        Yields:
            Dict containing chunks of the agent's response
        """
        for chunk in self.execute(message=message, config=config, thread_id=thread_id, context=context, should_cancel=should_cancel):
            yield chunk


# Global agent instance
_agent_instance: Optional[AgentWrapper] = None

# JupyterLab's serving root (``ServerApp.root_dir``), recorded when the server extension
# loads so the agent is rooted there from its first import (gh #148).
_SERVING_ROOT: Optional[str] = None


def set_serving_root(root_dir: Optional[str]) -> None:
    """Record JupyterLab's serving root, and warn if a pinned workspace differs (gh #150)."""
    global _SERVING_ROOT
    _SERVING_ROOT = str(root_dir) if root_dir else None
    # The notebook tools place an absolute path against the same root (gh #203).
    from . import notebook_tools

    notebook_tools.set_serving_root(_SERVING_ROOT)
    if config.WORKSPACE_ROOT is not None:
        warn_if_roots_disagree(_SERVING_ROOT, str(config.WORKSPACE_ROOT))


def warn_if_roots_disagree(serving_root: Optional[str], pinned_root: Optional[str]) -> None:
    """Print :func:`config.workspace_serving_mismatch`'s warning when there is one."""
    message = config.workspace_serving_mismatch(serving_root, pinned_root)
    if message:
        print(message)


def get_agent() -> AgentWrapper:
    """Get or create the global agent instance."""
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = AgentWrapper()
    return _agent_instance
