"""In-process AG-UI streaming path for the Jupyter sidebar — the wrapper's only
streaming path since core 1.0 (ADR 0003).

Drives the agent through the official ``ag-ui-langgraph`` adapter in-process (no
web server) and maps AG-UI events onto the ``chunk``-dict shape the React frontend
consumes — so the labextension is unchanged. Text, tool calls/results, and
interrupts (display + resume via ``forwarded_props.command.resume``) are all
supported.

NOTE: the AG-UI->chunk-dict mapping lives in the core
(``langstage_core.agui.iter_chunk_frames``) and is shared with langstage-cli;
this module keeps only the thin session/pump wrappers. The AG-UI runtime is a
base dependency (core's ``[agui]`` extra), so ``ensure_agui_available`` is a
belt-and-suspenders guard rather than an opt-in gate.
"""
import contextvars
from typing import Any, AsyncIterator, Callable, Dict, Optional

_IMPORT_HINT = 'the AG-UI path needs the agui extra: pip install "langstage-jupyter[agui]"'


def ensure_agui_available() -> None:
    """Raise a clean, actionable error if the AG-UI adapter isn't installed."""
    try:
        import ag_ui_langgraph  # noqa: F401
        from langstage_core.agui import build_agent  # noqa: F401
    except ImportError as e:  # pragma: no cover - exercised only without the extra
        raise RuntimeError(_IMPORT_HINT) from e


def build_session_agent(graph: Any, *, name: str = "langstage-jupyter") -> Any:
    """Wrap a compiled graph once (checkpointer attached by the core bridge) so
    multi-turn memory persists; thread_id is passed per run for per-chat state."""
    ensure_agui_available()
    from langstage_core.agui import build_agent

    return build_agent(graph, name=name)


async def agui_stream_updates(
    agent: Any, message: str, thread_id: str, resume: Any = None
) -> AsyncIterator[Dict[str, Any]]:
    """Drive ``agent.run()`` in-process and yield ``chunk``-dict updates.

    Maps: TextMessageContent -> text; ToolCall{Start,Args,End} -> tool_calls;
    ToolCallResult -> tool_result; CustomEvent(on_interrupt) -> interrupt;
    RunError -> error; one-shot MessagesSnapshot -> text. Ends with ``complete``.

    ``resume`` (a decision answering an interrupt) is delivered as
    ``forwarded_props.command.resume`` -> LangGraph ``Command(resume=...)``.

    The mapping itself lives in the core (``agui.iter_chunk_frames``, 0.6.17) —
    shared with langstage-cli — so a rendering fix lands once.
    """
    from langstage_core.agui import iter_chunk_frames

    async for frame in iter_chunk_frames(agent, message, thread_id, resume=resume):
        yield frame


# The frame a cancelled turn ends with: what the sidebar has always shown on Stop.
CANCELLED_FRAME: Dict[str, Any] = {"status": "cancelled", "message": "Execution cancelled by user"}

# How often a turn that is waiting on its next frame checks whether Stop was pressed.
_CANCEL_POLL_INTERVAL = 0.05


async def _anext_or_cancel(
    agen: AsyncIterator[Dict[str, Any]],
    should_cancel: Callable[[], bool],
    poll_interval: float,
) -> Any:
    """Await the next frame, but abort the turn if ``should_cancel`` fires meanwhile (gh #200).

    The next frame is awaited as its own task so the loop can wake on a timer and
    check ``should_cancel`` instead of blocking inside one ``__anext__`` until the
    in-flight node finishes. On cancel the task is cancelled, which throws
    ``CancelledError`` into the ag-ui run at its current await point: the graph run
    is torn down there, so no later graph step starts. Returns ``None`` when the turn
    was cancelled; otherwise the frame (or ``StopAsyncIteration`` at the natural end).
    Same approach as langstage-vscode's sidecar (vscode #93).
    """
    import asyncio

    task = asyncio.ensure_future(agen.__anext__())
    while True:
        done, _ = await asyncio.wait({task}, timeout=poll_interval)
        if task in done:
            return task.result()
        if should_cancel():
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001 - CancelledError / the agent's error, discarded on cancel
                pass
            return None


class _AgentLoop:
    """The one event loop every sidebar turn runs on, owned by a daemon thread (gh #215).

    A loop per turn, closed afterwards, broke every turn after the first for a
    ``ChatOpenAI``-based agent with "RuntimeError: Event loop is closed": the OpenAI
    SDK's cached async HTTP client keeps its connection pool bound to the loop that
    first used it. The handler runs each turn in a worker thread, not necessarily the
    same one, so a per-thread loop (langstage-hermes's fix) isn't enough here: one
    loop, on its own thread, serves every turn of every sidebar.

    Tasks are tagged with the turn that created them (a context variable read by the
    loop's task factory), so ending one turn cancels only that turn's tasks and never
    another sidebar's turn running on the same loop.
    """

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self._loop: Any = None
        self._thread: Any = None
        self._turn_tasks: Dict[object, set] = {}  # touched only on the loop's thread

    def get(self) -> Any:
        import asyncio
        import threading

        with self._lock:
            alive = self._thread is not None and self._thread.is_alive()
            if self._loop is None or self._loop.is_closed() or not alive:
                loop = asyncio.new_event_loop()
                loop.set_task_factory(self._task_factory)
                ready = threading.Event()

                def run() -> None:
                    asyncio.set_event_loop(loop)
                    loop.call_soon(ready.set)
                    loop.run_forever()

                thread = threading.Thread(target=run, name="langstage-jupyter-agent-loop", daemon=True)
                thread.start()
                ready.wait()
                self._loop, self._thread = loop, thread
            return self._loop

    def _task_factory(self, loop: Any, coro: Any, **kwargs: Any) -> Any:
        import asyncio

        context = kwargs.get("context")
        turn = context.get(_TURN) if context is not None else _TURN.get()
        task = asyncio.Task(coro, loop=loop, **kwargs)
        if turn is not None:
            tasks = self._turn_tasks.setdefault(turn, set())
            tasks.add(task)
            task.add_done_callback(lambda t, turn=turn: self._forget(turn, t))
        return task

    def _forget(self, turn: object, task: Any) -> None:
        tasks = self._turn_tasks.get(turn)
        if tasks is not None:
            tasks.discard(task)
            if not tasks:
                del self._turn_tasks[turn]

    def pending(self, turn: object) -> list:
        """This turn's unfinished tasks. Call on the loop's thread."""
        return [t for t in self._turn_tasks.get(turn, ()) if not t.done()]


_AGENT_LOOP = _AgentLoop()


# Which turn the running task belongs to; read by ``_AgentLoop._task_factory``.
_TURN: contextvars.ContextVar = contextvars.ContextVar("langstage_jupyter_turn", default=None)


def stream_updates_sync(
    agent: Any,
    message: str,
    thread_id: str,
    resume: Any = None,
    *,
    should_cancel: Optional[Callable[[], bool]] = None,
    poll_interval: float = _CANCEL_POLL_INTERVAL,
):
    """Sync bridge: pump the async AG-UI generator one chunk at a time.

    ``AgentWrapper.execute`` is a sync generator that the server handler runs in a
    worker thread. Each step runs on the shared agent loop (``_AgentLoop``, gh #215)
    and the worker thread blocks on its result, so streaming stays lazy (yield per
    chunk, not collect-then-yield) and model clients that cache an async HTTP pool
    keep working from one turn to the next.

    ``should_cancel`` (the sidebar's Stop, gh #200) is checked WHILE each frame is
    awaited. When it fires, the in-flight run is cancelled at once, ``CANCELLED_FRAME``
    is yielded and the stream ends: no later graph step starts after the user was
    told the turn was cancelled. A sync node or tool that is already running in a
    worker thread can't be interrupted from Python; it finishes in the background,
    but its result is discarded and the graph does not go on to the next step.
    """
    import asyncio

    loop = _AGENT_LOOP.get()
    turn = object()
    agen = agui_stream_updates(agent, message, thread_id, resume=resume)
    inflight: list = []

    def run(make: Callable[[], Any]) -> Any:
        """Run one step of this turn on the agent loop and wait for its result."""

        async def step() -> Any:
            _TURN.set(turn)  # tasks the step creates belong to this turn
            return await make()

        fut = asyncio.run_coroutine_threadsafe(step(), loop)
        inflight[:] = [fut]
        try:
            return fut.result()
        finally:
            inflight.clear()

    try:
        while True:
            try:
                if should_cancel is None:
                    yield run(agen.__anext__)
                    continue
                if should_cancel():
                    yield dict(CANCELLED_FRAME)
                    break
                frame = run(lambda: _anext_or_cancel(agen, should_cancel, poll_interval))
            except StopAsyncIteration:
                break
            if frame is None:
                yield dict(CANCELLED_FRAME)
                break
            yield frame
    finally:
        for fut in inflight:  # a step still running when the consumer went away
            fut.cancel()
        _close_quietly(loop, agen, turn)


_TEARDOWN_TIMEOUT = 10.0


def _close_quietly(loop: Any, agen: Any, turn: object) -> None:
    """Tear the turn down without "Task was destroyed but it is pending!" noise (gh #200).

    Cancel THIS turn's still-pending tasks (the ag-ui run driving the graph) and let
    them unwind FIRST. Only then ``aclose()`` the generator: closing it while the run
    task is still driving it raises "aclose(): asynchronous generator is already
    running". The shared loop stays open for the next turn (gh #215), and other
    turns' tasks on it are left alone.
    """
    import asyncio

    async def teardown() -> None:
        pending = _AGENT_LOOP.pending(turn)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        try:
            await agen.aclose()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass

    try:
        asyncio.run_coroutine_threadsafe(teardown(), loop).result(timeout=_TEARDOWN_TIMEOUT)
    except Exception:  # noqa: BLE001 - best-effort teardown
        pass
