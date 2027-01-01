# Changelog

## 0.6.75 - 2027-01-01

### Fixed
- **A cell runs in its own notebook's kernel after a rename** (gh #255). Rename
  `Untitled.ipynb`, create another notebook, and the agent ran the new one's cells in the first
  one's kernel: it read and overwrote that notebook's variables and reported success.
- **Text typed on a cell's approval card can't pass for the cell's output** (gh #252).
  **Respond** skipped the cell but told the agent it had run, with your text as its result.
  The card for a tool that runs or changes a notebook no longer offers it, in any agent. To say why
  you reject, or what to do instead, type it before you press **Reject**: the agent is told the
  cell didn't run, with your words. Tools that ask you something keep Respond.
- **Editing an approval can't run a cell you weren't shown** (gh #230). Changing `cell_index`
  in **Edit** ran the other cell at once. Now nothing runs, and the agent asks again with that
  cell's code.
- **Smaller fixes** (gh #230):
  - A tool call you rejected says "rejected" on its card, not "failed".
  - The approval card's **Edit** button is no longer cut off in a narrow sidebar.
  - `execute_cell` gives the agent a progress bar as its last frame, not every frame, and at
    most about 20,000 characters of output (the start and the end). The notebook keeps it all.
  - Adding a cell to a notebook in format 4.4 or older no longer makes the file invalid.
  - Two `--serve-check` runs started together no longer pick the same port.

### Docs
- The README's custom agent is called `graph` throughout, so its commands load it as written,
  and `LANGSTAGE_MODEL_NAME` is in the settings table (gh #230).

## 0.6.74 - 2026-12-30

### Added
- **The default agent can ask before it runs a cell.** Set `LANGSTAGE_ASK_BEFORE_RUN=true`, or
  `ask_before_run = true` under `[jupyter]` in `langstage.toml`, and it waits for your approval
  before it runs or deletes a cell. Before, this needed your own agent file. It is off by
  default. A value that isn't true or false turns it on, with a note.

## 0.6.73 - 2026-12-30

### Fixed
- **Only the code you approved can run** (gh #248). When the agent added or edited a cell and
  ran it in the same message, the approval card showed the cell that was there before, and
  Approve ran the new one unseen. `execute_cell` and `delete_cell` now refuse a cell that
  isn't the one on the card, and the agent has to ask again with the current code.

## 0.6.72 - 2026-12-29

### Added
- **The approval card shows the code it will run** (gh #246). An approval for `execute_cell`
  showed only a path and `cell_index: 0`. It now shows the cell's source, and so does one
  for `delete_cell`. If the cell changes before you press Approve, nothing runs: the card
  shows the new code and asks again.

### Changed
- **Rejecting a plain `interrupt("Send it?")` no longer runs the action** (gh langstage
  #276). The answer was a dict, which is true in `if interrupt(...):`. Your graph now gets
  `True`, `False` or the typed text. If it reads `interrupt(...)["decisions"]`, add
  `"allowed_decisions": ["approve", "reject"]` to the payload. Needs langstage-core 1.1.0.

### Docs
- The README says that agents run cells without asking unless you turn approval on, and its
  example agent turns it on with `interrupt_on={"execute_cell": True}` (gh #245).

## 0.6.71 - 2026-12-28

### Added
- **A tool card shows what the tool returned** (gh #222). Open it to read the result under
  the arguments: a cell's output, or the traceback the agent saw. A call that failed says
  **failed** without opening it. After an approval, the result lands on the card you
  approved. Very long results are cut at 20,000 characters.

## 0.6.70 - 2026-12-28

### Fixed
- **Two approvals pending at once can be answered.** When parallel branches each paused for
  an approval, the sidebar showed only the last one, and every answer was refused because
  it didn't say which approval it was for. Each approval now has its own card. The answers
  go together after the last one, and can be changed until then. `POST /resume` takes
  `{interrupt_id: [decisions]}` for this, and a partial answer is a 400 with nothing sent.

### Added
- **Progress updates.** What a tool or node reports with LangGraph's `get_stream_writer()`
  or `dispatch_custom_event` ("checked 12/30 packages") shows under the typing dots while
  it works.

### Changed
- Needs langstage-core 1.0.82 or newer.

## 0.6.69 - 2026-12-28

### Fixed
- **Math in a reply is typeset, and its backslashes are kept** (gh #227). The sidebar
  rendered replies as plain markdown, where `\(` and `\[` are escapes, so a real
  model's `\( 17 + 25 \)` showed as `( 17 + 25 )`, and `\[ … \]` / `$$ … $$` were never
  typeset. Formulas are now typeset with JupyterLab's own MathJax, the typesetter
  notebook markdown cells use, so the sidebar adds no math library. A single `$`
  ("$5 and $10") stays text, code is untouched, and a delimiter that isn't math, such as
  the citation `\[1\]`, keeps its backslashes. Without MathJax, each formula shows as
  the exact source. The formula detection is the web stage's (langstage gh #233).
  `@jupyterlab/rendermime` and `mdast-util-from-markdown` are now declared
  dependencies. Both were already installed (by JupyterLab and react-markdown), so
  nothing new is downloaded.
- **Tables, task lists and strikethrough render** (gh #229). A table in a reply showed as
  one run-on line of `| a | b | |---|---|`; it is now a table, and a wide one scrolls
  inside the message. Bare web addresses are links too. This adds one dependency, `remark-gfm`.

### Changed
- A web link in a reply opens in a new browser tab instead of replacing JupyterLab.

## 0.6.68 - 2026-12-28

### Fixed
- **Several notebook calls in one message no longer lose cells or corrupt the notebook**
  (gh #240). Models often send a few `insert_code_cell` calls together, and the agent runs
  them in parallel. Each one loaded and saved the whole notebook, so usually one cell
  survived, all of them reported success, and the file could end up as invalid JSON. Calls
  on one notebook now take turns, in the order the model listed them, so "insert, then
  execute the last cell" runs the new cell. First runs sent together start one kernel, not
  one each.
- **`execute_cell` uses the notebook's own kernel** (gh #241). A notebook that wasn't
  already running always got `python3`, so one saved with a project or conda kernel ran
  in the wrong environment. If the named kernel isn't installed, the tool says so and
  runs nothing.

## 0.6.67 - 2026-12-27

### Changed
- **Typing in a notebook while the agent edits it: how to keep both** (gh #238). The "was
  not reloaded" note now names `jupyter-collaboration`, which merges the agent's edits
  into the open notebook, and the README explains when to install it.
- That note appears once per turn, not once for every tool that wrote the notebook.

## 0.6.66 - 2026-12-26

### Fixed
- **`execute_cell` notices a kernel that dies mid-cell** (gh #236). A kernel killed
  while running the agent's cell (out of memory, usually) left the tool waiting out the
  whole `EXECUTE_TIMEOUT` (300 s by default), then reporting a timeout or a "busy"
  kernel. While a cell is silent it now asks the kernel who it is every 2 seconds (on
  the control channel, which a busy kernel still answers): Jupyter restarts a dead
  kernel on the same ports, so a new answer means the old one died. A kernel that
  doesn't answer and whose heartbeat stays silent for 5 seconds counts as dead too. The
  tool then returns "the kernel died ... every variable is lost: re-run the earlier
  cells", with any output from before the death, within seconds. A long or GIL-bound
  cell is not mistaken for a crash.
- **The active cell stays put when the agent edits the open notebook** (gh #235).
  Reloading the tab after an agent write made cell 0 active, so the next "this cell"
  message pointed the agent at the wrong cell. The sidebar now restores the active
  cell after the reload, by cell id, else by index.

## 0.6.65 - 2026-12-24

### Fixed
- **Republished 0.6.64's fix with a clean frontend build.** The 0.6.64 wheel packaged a
  leftover sidebar bundle from an unreleased branch, so it did not contain the gh #232
  fix below. 0.6.65 is the same source as 0.6.64, built from scratch.

## 0.6.64 - 2026-12-24

### Fixed
- **Clear chat can't strand a running turn** (gh #232). Clicking Clear chat mid-turn made a
  new conversation without stopping the turn, so Stop then cancelled the new, idle thread
  (`not_found`): the agent kept running its remaining steps and its reply landed in the
  cleared chat. Clear chat is now off while a turn runs, like Reload, and Stop always
  cancels the thread the running turn was sent on. If the server finds nothing to stop,
  the sidebar says so.

## 0.6.63 - 2026-12-18

### Fixed
- **A multi-line message keeps its line breaks in the sidebar** (gh #225). A message
  typed with Shift+Enter, such as a pasted traceback or a few lines of code, was sent
  with its line breaks, but the YOU bubble showed it as one run-on paragraph and
  dropped leading spaces. The bubble now shows the text as typed. Assistant replies,
  which render as markdown, are unchanged.

## 0.6.62 - 2026-12-05

### Fixed
- **`--no-browser` gives you a way to log in** (gh #219). With the token the launcher
  generates, the banner and `Launching:` line hide it and JupyterLab prints
  `?token=...`, so `langstage-jupyter --no-browser` showed a login page and no token.
  On a terminal the launcher now prints `Open: http://localhost:PORT/lab?token=...`
  once to stderr, as plain `jupyter lab --no-browser` does. When stderr isn't a
  terminal (logs, CI) it prints a pointer instead, without the token:
  `run 'jupyter server list' for the login URL`. A token you set yourself isn't echoed.
- **A legacy `DEEPAGENT_*` variable's deprecation note prints once** (gh #220). The
  `jupyter lab` child resolved the config again and printed the same note in the
  middle of the server log. The child now also gets each such value under its
  `LANGSTAGE_*` name, so it reads it silently.

## 0.6.61 - 2026-12-01

### Added
- **The agent knows which cell is active** (gh #217). Each message sent while a
  notebook is focused now ends with a line such as
  `Active cell: index 1 (code, execution_count 2, last run raised an error)`, whether
  or not any text is selected. Before, the cell's index reached the agent only as a
  side effect of a selection, so "why did this cell fail?" with the cursor merely in
  the cell left it guessing. The bundled agent's prompt says "this cell" means the
  active cell and to read it with `read_cell` and `read_cell_outputs` first. Custom
  agents get the same line in the message; nothing else changes on the wire.

## 0.6.60 - 2026-11-30

### Fixed
- **Every turn after the first works with OpenAI-compatible models** (gh #215).
  Each sidebar turn, and each resume after **Approve**, ran on a fresh event loop
  that was closed afterwards. The OpenAI SDK, which `ChatOpenAI` uses for OpenAI,
  OpenRouter, vLLM, Ollama and other OpenAI-compatible servers, caches its async
  HTTP client with the connection pool bound to the loop that first used it. So
  every turn after the first failed with `RuntimeError: Event loop is closed`,
  including the turn that runs an approved tool.
  - All turns now run on one long-lived event loop on its own background thread.
  - Stop still cancels the turn at once (gh #200), and it cancels only that turn:
    another sidebar's turn on the same loop keeps running.

## 0.6.59 - 2026-11-28

### Fixed
- **Without a Jupyter server, notebook tools use the pinned workspace** (gh #213).
  Headless `--ask` and `--verify` never start a server, so the notebook tools fall
  back to the local disk. That fallback resolved paths against the process cwd and
  ignored a pinned `LANGSTAGE_WORKSPACE_ROOT` / `workspace.root`. The same agent's
  file tools used the pinned workspace, so `create_notebook` wrote into whatever
  directory the turn ran from while `ls` and `read_file` looked in the project, and
  both reported success.
  - Reads, writes, existence checks and new parent folders now resolve against
    `langstage_core.workspace_root()`, the root the file tools use: the pinned
    workspace, else the cwd as before.
  - Offline, an absolute path is placed against that same root, and `..` is still
    refused.

## 0.6.58 - 2026-11-26

### Fixed
- **An open notebook tab now reloads whichever way the agent spells its path** (gh #211).
  The reload after an agent write (gh #160) matched only the exact spelling of the
  tab's path. A write through `./a.ipynb`, `sub/./b.ipynb` or an absolute path inside
  the serving root changed the file, but the tab kept its old copy. The next save then
  raised JupyterLab's "File Changed" dialog, and **Overwrite** threw the agent's cells
  away.
  - The sidebar now folds the spellings the notebook tools accept (gh #187): `./`,
    repeated `/`, `.` segments and `\` separators.
  - It maps an absolute path inside the serving root to the notebook it names
    (gh #203), using the root that `/health` reports. On a Windows server the match
    ignores case, as the file system does.
  - The "unsaved changes, not reloaded" note names the notebook as the file browser
    does, not as the tool spelled it.

## 0.6.57 - 2026-11-19

### Changed
- **The sidebar saves every open notebook with unsaved changes before a turn**, not only
  the one you're looking at (gh #207 follow-up). A run in another tab now reaches the
  notebook tools too: ask "why did the sales cell fail?" from a different notebook and
  `read_cell_outputs` sees the traceback.
  - The saves run in parallel, each capped at 5 seconds, so many open tabs can't hold
    up the turn. Failed or slow saves are listed in one sidebar note, and the turn is
    sent anyway.
  - Only notebooks are saved. Text files and other documents are left alone: the
    notebook tools don't read them. Read-only and clean notebooks are skipped, as before.
  - Saved tabs are clean, so an agent write to any of them in the same turn reloads it
    (gh #160). "Unsaved changes" now only appears when you edit the tab while the turn
    runs.
  - Same switch: `save_before_turn = false` under `[jupyter]` turns it off.

## 0.6.56 - 2026-11-19

### Changed
- **The sidebar saves the notebook you're looking at before each turn** (gh #207). The
  notebook tools read a notebook as last saved, and JupyterLab autosaves every two
  minutes. So right after a run, "why did cell 0 fail?" got "no saved outputs" from
  `read_cell_outputs`, and `get_notebook_state` listed the cell as never run.
  - Before it sends a message, and before it sends an approval, the sidebar saves the
    focused notebook if it has unsaved changes. This is the same save as Ctrl+S. Other
    open tabs, read-only notebooks and clean notebooks are left alone.
  - A failed save doesn't stop the turn: the sidebar says the agent sees the copy
    last saved, and sends it. A save that takes longer than 5 seconds is left running
    (for example behind JupyterLab's "file changed on disk" dialog), and the turn is
    sent.
  - The saved tab is clean, so a notebook the agent then writes in the same turn
    reloads (gh #160). It's no longer skipped with "unsaved changes".
  - To turn it off, set `save_before_turn = false` under `[jupyter]` in
    `langstage.toml`, or `LANGSTAGE_SAVE_BEFORE_TURN=false`. `/health` reports the
    setting as `save_before_turn`.

## 0.6.55 - 2026-11-17

### Added
- **The agent can read a cell's saved outputs** (gh #205). Asked "why did cell 4 fail?",
  the agent had no way to see the error already in the notebook: `read_cell` returns the
  source and `execute_cell` returns outputs only by running the cell again, which repeats
  its side effects and may not reproduce the error.
  - New tool `read_cell_outputs(notebook_path, cell_index)`, in `NOTEBOOK_TOOLS`. It
    returns what the cell printed, its result, and its error with the traceback, as plain
    text, without starting or using a kernel and without writing anything.
  - The result says the outputs are the saved ones and gives the execution count
    (`In[7]`). They are as of the notebook's last save, so a run JupyterLab has not saved
    yet is not visible. A cell that never ran, and a markdown cell, say so.
  - Long output is capped at about 8,000 characters. The middle is dropped and the start
    and the end are kept, so the last traceback frame and the error survive.
  - `get_notebook_state` lists the cells whose saved outputs hold an error, for example
    `[4] KeyError: 'revenue'` (the first ten, then a count).
  - The bundled agent's prompt tells it to read a failed cell's outputs and not to re-run
    a cell only to see them.
  - `read_cell` is unchanged: it still returns only the source. A custom agent gets the
    new tool through `NOTEBOOK_TOOLS`, which now has nine tools.

### Fixed
- **An output with no text is a placeholder, never its raw data.** `execute_cell` returned
  the whole MIME bundle, base64 image included, for a result that had no `text/plain`. It
  now returns a placeholder naming the types, such as `<image/png>`, as the new tool does.
  A display without text reads `[display] <image/png>` where it used to read
  `[display] Rich content`.

## 0.6.54 - 2026-11-15

### Fixed
- **Notebook tools open the notebook an absolute path names** (gh #203). With
  `LANGSTAGE_VIRTUAL_MODE=false` the agent's file tools work in absolute host paths, and
  the notebook tools read every leading `/` as relative to the serving root. A notebook
  the file tools had just listed (`/home/me/proj/analysis.ipynb`) was reported "not
  found", and `create_notebook`, `insert_code_cell` and `execute_cell` then created,
  edited and ran a second notebook at `<root>/home/me/proj/analysis.ipynb` and reported
  success, while the user's notebook stayed untouched. On Windows the same path
  (`C:\Users\me\proj\analysis.ipynb`) was refused outright.
  - An absolute path inside the serving root now means that notebook. This covers a
    leading-`/` path in direct mode, and a drive-qualified or UNC path on Windows in
    either mode (also written `C:/...` or `/C:/...`). The root is matched as written and
    with symlinks resolved, and case-insensitively on Windows.
  - An absolute path outside the serving root is refused with an error that names the
    root. It is never re-rooted, so no nested copy is created. In direct mode on Linux
    and macOS this includes `/analysis.ipynb`: write `analysis.ipynb`.
  - The default virtual mode is unchanged: `/analysis.ipynb` is `<root>/analysis.ipynb`.
    One addition for a custom agent that uses a direct backend while the setting says
    virtual: a host path inside the serving root whose first segment names nothing under
    the root is opened as the host path.
  - Tools driven from another process learn the serving root from the server:
    `GET /langstage-jupyter/health` now includes `serving_root`. If a server answers
    without one (plain `jupyter lab` without the extension), an absolute path is refused
    with a message saying so. With no server listening the root is the working
    directory, where the disk fallback already reads and writes.

## 0.6.53 - 2026-11-12

### Fixed
- **The next turn works after Stop during a tool call** (core #237). Stopping a turn
  while a tool was running left the model's tool call in the thread with no result, and a
  model provider can reject the next message on that thread. langstage-core 1.0.62 adds
  a "cancelled" tool result for each unanswered call before the next turn starts. This
  release requires `langstage-core>=1.0.62` so every install gets it.

## 0.6.52 - 2026-11-10

### Fixed
- **Stop aborts the turn at once** (gh #200). Stop used to set a flag that was checked
  only when the next chunk arrived, and the stream was then abandoned without cancelling
  the run. So "Execution cancelled by user" appeared only after the running step
  finished, the graph's next step could still start and run its side effects after that,
  and its result was left out of the thread history. Every Stop also logged "Task was
  destroyed but it is pending!" and "aclose(): asynchronous generator is already running".
  The stream now checks for Stop while it waits for the next chunk and cancels the run
  right away (the approach langstage-vscode took in #93), so no later step starts and the
  thread history holds only what the graph finished. A sync node or tool that is already
  running in a worker thread can't be interrupted from Python: it finishes in the
  background, but its result is discarded and the graph does not move on. The teardown no
  longer logs those errors.

## 0.6.51 - 2026-11-08

### Fixed
- **Launcher usage and launch errors go to stderr** (gh #198). The `invalid --port value`
  usage error (exit 64) and the `'jupyter' command not found` failure (exit 1) printed to
  stdout, unlike every other `ERROR:` line. A script capturing `2>>launch.err` now records
  them.

## 0.6.50 - 2026-11-06

### Fixed
- **A refused approval answer is a 400 and the approval stays answerable** (langstage-core
  #227). `/resume` now checks the decisions against the thread's pending approval with
  `langstage_core.decision_problems` before streaming. An answer the approval middleware
  would refuse (a type the tool doesn't allow, an `edit` without `edited_action`, a
  `respond` without a `message`) gets a 400 with the reason. Nothing is sent, so the
  thread is still paused on the same approval. The sidebar shows the reason and keeps the
  approval card answerable. Requires langstage-core >= 1.0.58, which also checks every
  resume that reaches it and recovers a thread an older version left stuck on a refused
  answer.

## 0.6.49 - 2026-11-06

### Fixed
- **A failed agent load answers chat with the real cause (gh #195).** When the configured
  agent failed to load, every chat turn replied "Please create agent.py with your LangGraph
  agent or set JUPYTER_AGENT_PATH". This package reads neither, and the reply left out the
  load error that `/health` and the sidebar status line already showed. The reply is now
  `Agent not loaded: <error>. Fix the agent (-a / LANGSTAGE_AGENT_SPEC / agent.spec in
  langstage.toml), then press Reload agent.` Resumes get the same message, and `/health`
  and the sidebar name the same settings when no cause was recorded.
- Leftover old names in user-facing text: the load-failure note now says
  `LANGSTAGE_AGENT_SPEC` (was `DEEPAGENT_AGENT_SPEC`), and the package description no
  longer says "for DeepAgents".

## 0.6.48 - 2026-11-05

### Fixed
- **Stopping the launcher stops the JupyterLab server it started (gh #193).** The launcher
  ran JupyterLab with `subprocess.run` and handled only Ctrl+C, so SIGTERM or SIGHUP
  (`kill <pid>`, `timeout`, `docker stop`, supervisors, IDE stop buttons) killed the
  launcher and left the server running on its port with its kernels and the hidden token.
  The launcher now forwards SIGTERM, SIGHUP and (on Windows) Ctrl+Break to the server,
  waits up to 15 s for it to shut its kernels down, then kills it, and exits with the
  server's exit code (128 + the signal if the server died of one). On Linux the server
  also gets SIGTERM if the launcher is killed outright, and on Windows it runs in a job
  object, so `taskkill /F` on the launcher takes the server with it. Ctrl+C, and a
  `kill -INT` sent to the launcher alone, now stop the server instead of leaving it at
  JupyterLab's "Shutdown this Jupyter server?" prompt. The Ctrl+C message no longer says
  "DeepAgent Lab".

## 0.6.47 - 2026-10-31

### Fixed
- **`--ask` and `--serve-check` run each invocation on a fresh thread (gh #191).** `--ask`
  used the constant thread `ask` (and `--serve-check` the thread `serve-check`). With an
  agent that brings its own durable checkpointer, every run then saw the earlier runs'
  history, and one run that paused at an interrupt left every later `--ask` replaying it
  and exiting 2. Each run now gets its own `ask-<id>` thread. `--verify` gets the same
  fix from langstage-core 1.0.55 (the same bug there, core #221), so the core floor is now
  `>=1.0.55`.

## 0.6.46 - 2026-10-30

### Fixed
- **`execute_cell` no longer overwrites what was saved while the cell ran (gh #189).** It
  saved the copy of the notebook it read before the run, with the new outputs added, so a
  cell the user added, an edit, JupyterLab's autosave or another tool's write during a slow
  run was silently lost (and the sidebar's reload then showed the stale copy in the tab).
  It now re-reads the notebook after the run and puts the outputs into the cell that ran,
  found by its cell id (or, in a notebook without ids, by position and source), wherever it
  is now. If that cell was deleted, turned into markdown or can't be told apart from
  another, or the notebook itself was deleted, nothing is written and the result says so;
  the output is still returned to the agent. The result's `[N]` is the cell's index after
  the run, with a note when it moved or its source was edited during the run.

## 0.6.45 - 2026-10-28

### Fixed
- **`execute_cell("./a.ipynb")` runs in the notebook's open kernel (gh #187).** The session
  match only stripped `/`, so a spelling the contents API treats as the same file
  (`./a.ipynb`, `.//a.ipynb`, `sub/./b.ipynb`, or ` a.ipynb ` with stray spaces) missed the
  user's session. The tool started a second kernel, ran the cell there (a `NameError` on the
  user's variables) and saved that output into the user's notebook. Every tool now uses one
  normalized path for the contents URL, the session match, a new session and the cached
  kernel client. On Windows, where paths are case-insensitive and `\` is a separator,
  `A.ipynb` and `sub\b.ipynb` also reuse the open kernel. `..` segments and drive or UNC
  paths are still refused.

## 0.6.44 - 2026-10-24

### Security
- **Copying `.env.example` no longer turns on LangSmith tracing (gh #183).** The example
  shipped `LANGSMITH_TRACING=true` and a placeholder `LANGSMITH_API_KEY` uncommented, so
  following its "copy this file to .env" instruction made every turn, `--demo` included, try
  to upload a trace to api.smith.langchain.com. With a real LangSmith key already in the
  shell, notebook conversations were sent to that account without being asked. The LangSmith
  block is now commented out (uncomment it to opt in), and so is the placeholder
  `ANTHROPIC_API_KEY`, which made the key look set and hid the missing-key hint.

### Fixed
- **`execute_cell` returns plain text (gh #184).** IPython colors every traceback, and the
  ANSI escapes went straight into the tool result: about 44% of a failed cell's text was
  `[..m` noise. Escape sequences are now stripped from tracebacks, streams and results
  in what the agent reads and the sidebar shows. The notebook's saved outputs keep their
  colors.

## 0.6.43 - 2026-10-21

### Security
- **The launcher refuses the `.env.example` placeholder token (gh #181).** The example file
  shipped `LANGSTAGE_JUPYTER_TOKEN=change-me` uncommented, and the launcher picks up the
  project `.env`, so copying the example as it says pinned a publicly known auth token on a
  server that runs code. `LANGSTAGE_JUPYTER_SERVER_URL` and `LANGSTAGE_JUPYTER_TOKEN` are now
  commented out in `.env.example` (the launcher sets both and generates a fresh token), and a
  placeholder token (`change-me`, `changeme`, ...) from any source is a usage error (exit 64)
  with a message saying how to fix it. A real pinned token, and an explicitly empty
  `--IdentityProvider.token=` (auth off), work as before.

## 0.6.42 - 2026-10-19

### Fixed
- **An empty `-a` value is a usage error (gh #178).** `-a ""`, `-a=` and `--agent=` (for
  example `-a "$AGENT"` with `AGENT` unset) skipped the malformed-spec check, so the
  launcher quietly ran the `LANGSTAGE_AGENT_SPEC` / `langstage.toml` / default agent while
  `--show-config` reported `agent_spec = '' [override]`. They now exit 64 with core's
  "Invalid agent spec ''" message, the same as `-a "  "` or a colon-less spec. An empty
  `--ask ""` is still a valid (empty) prompt, as documented.

## 0.6.41 - 2026-10-15

### Fixed
- **The notebook tools work when JupyterLab runs with auth turned off (gh #176).** With
  `--IdentityProvider.token=` (an empty token), every tool that writes a notebook or
  starts a kernel failed with HTTP 403 `'_xsrf' argument missing from POST`, while reads
  still worked. Jupyter Server skips its XSRF check only for token-authenticated
  requests, and with auth off nothing is. Every API call now also sends a matching
  `X-XSRFToken` header and `_xsrf` cookie, so `create_notebook`, `insert_code_cell` and
  `execute_cell` work against such a server. A 403 from the XSRF check no longer says
  the token was rejected.
- `--check-connection` says when the server has authentication turned off, and it now
  tries a harmless write as well as a read: a server that accepts reads but refuses
  writes fails the check instead of reporting `token accepted`.
- **The approval card answers every tool call an interrupt asks about (gh #175).**
  Approve and Reject sent one decision even when the interrupt reviewed several tool
  calls at once, and HumanInTheLoopMiddleware raised `Number of human decisions (1) does
  not match number of hanging tool calls`. They now send one decision per action
  request, as the web app does. With several requests each one gets its own Edit
  button; editing one approves the rest. An edit is sent as
  `{"type": "edit", "edited_action": {"name", "args"}}`, the shape the middleware reads,
  so Edit works with HumanInTheLoopMiddleware too (it used to send only `args`, which is
  still included for custom `interrupt()` graphs).

## 0.6.40 - 2026-10-14

### Fixed
- **The sidebar's approval card can answer an agent's question (gh #173).** When an
  interrupt allows the `respond` decision (the agent is asking the user something, like
  the demo agent's `ask_user`), the card showed only `Tool: ask_user` and an Approve
  button: no question and no way to answer. It now shows the question (`args.question`),
  a text field and a **Respond** button that resumes with
  `{"type": "respond", "message": ...}`, one decision per action request, the same as the
  web app since dkedar7/langstage#195. Respond is disabled while the field is blank. The
  card also shows a request's other args, and a plain-string `interrupt("...")` request
  as its text. Each control still appears only when `allowed_decisions` permits it.
- An answered approval card stays disabled. Before, a second interrupt in the same chat
  turned the first card's buttons back on, and clicking them resumed the new interrupt.
- Two assistant messages from one node no longer run together into one paragraph. The
  sidebar now starts a new text run when a chunk's `message_id` changes, the rule
  langstage-core and the other surfaces apply (langstage-core#200).

## 0.6.39 - 2026-10-11

### Changed
- **Requires langstage-core 1.0.47**, so upgrading langstage-jupyter picks up two core fixes:
  - A turn resumed after an approval no longer re-sends what it said before it paused
    (1.0.46), so that part isn't shown twice.
  - The agent's own recursion limit is honored (1.0.47). Every agent, deepagents ones
    included, used to stop with `GraphRecursionError` after 25 steps.

## 0.6.38 - 2026-10-11

### Fixed
- **The sidebar works under a non-root `base_url` (gh #170).** Chat and resume POSTed
  to the hard-coded `/langstage-jupyter/chat` and `/langstage-jupyter/resume`, outside
  the server's prefix. Under `--ServerApp.base_url=/foo/`, and on every JupyterHub server
  (`/user/<name>/`), they got a 403, and the turn ended with no reply and no error while
  the status dot stayed green. Both requests now go through `ServerConnection`, like
  `health` and `reload`: the URL is built from the page's base URL with `URLExt.join`,
  and the request carries the XSRF header and any token. A non-2xx response now shows an
  error in the sidebar with the status and the server's message, e.g. `Chat request
  failed: 403 Forbidden`. The stream reader also keeps an SSE frame that a read (or a
  proxy) splits in two; before, that frame was dropped.
- **The sidebar shows the model's reasoning (dkedar7/langstage#196).** The server
  streams `{"status": "streaming", "reasoning": ...}` frames, but the sidebar only read
  `tool_calls`, `todo_list` and `chunk`, so the reasoning was dropped. It now accumulates
  into a collapsed **Thinking** block above the turn's answer, styled like a tool card.
  Reasoning that resumes after a tool call starts a new paragraph.
- Chat and resume now share one stream reader (`src/stream.ts`), so they can't drift.
  A resume that fails shows the same error message as a failed chat, not a system line.
- New tests: unit tests for the URL, error-message and stream helpers; Galata tests for
  the Thinking block and for failed chat and resume requests; and a second test server at
  `/user/alice/` (XSRF checks on) that runs a real chat turn and a resume under the base URL.

## 0.6.37 - 2026-09-26

### Fixed
- **The sidebar approval card names the action (gh #168).** The card read
  `action_requests[0].tool`, which no langstage-core interrupt shape sets, so it showed an
  empty `Tool:`, e.g. for the demo-tools agent's `ask_user`. It now reads the name the way
  the VS Code card does (langstage-vscode#101): `name` (HITL middleware), `action`
  (HumanInterrupt list), a nested `action_request.action` (single `interrupt({...})`),
  then `tool`, and falls back to "an action". It lists every requested action with its
  description, and the Edit prompt pre-fills the args from the same shapes. New Galata
  tests cover all three shapes.

## 0.6.36 - 2026-09-26

### Fixed
- **A second plain launch picks a free port (gh #165).** With one session already on
  8888, a second `langstage-jupyter` without `--port` still chose 8888 and failed. The
  auto-detect probe bound only the wildcard address, which Windows allows next to a
  `localhost` listener. It now bind-tests the wildcard address, `127.0.0.1` and `::1`
  (when present) from 8888 upward and takes the first port free on all of them; the
  notebook tools' `LANGSTAGE_JUPYTER_SERVER_URL` and the printed URL use that port. A
  pinned `--port` is still bound exactly (`port_retries=0`, gh #129) and `--port 0` is
  still refused (gh #155).

## 0.6.35 - 2026-09-25

### Changed
- **Family exit codes** ([langstage-core ADR 0007](https://github.com/dkedar7/langstage-core/blob/main/docs/adr/0007-family-exit-codes.md)):
  `0` ok, `1` failure, `2` paused on a HITL interrupt, `64` usage error. Usage errors that
  exited `1` now exit `64`: a flag without its value (`-a`, `--ask`), `--demo` with `-a`
  (its message now goes to stderr), a malformed `-a` spec and an invalid `--port`. A
  `jupyter lab` child that exits `2` is reported as `1`, since `2` only means "paused".
  Codes are defined locally in `langstage_jupyter.exit_codes`; no newer core is needed.
- No free port in the auto-detect range is a clean `ERROR:` line and exit `1` instead of
  a traceback.
- `--help` lists the exit codes; README has an "Exit codes" section.

## 0.6.34 - 2026-09-25

### Fixed
- **`execute_cell` names the cell it ran (gh #118).** The confirmation read
  `Executed cell [N]` with the kernel's `In[N]` counter in the slot every other notebook
  tool uses for the positional index. It now reports the index (with `-1` resolved) and
  the counter as a separate label: `Executed cell [2] (In[1]) in nb.ipynb:`.
- **The agent status line no longer claims the spec came from the environment (gh
  #119).** `--verify` / `--ask` / the sidebar printed `Using agent from environment:` for
  a spec set in `langstage.toml`, by `-a` or by `--demo`. It now prints `Using agent: ...`;
  `--show-config` remains the place that attributes the source.

## 0.6.33 - 2026-09-25

### Fixed
- **The missing-key preflight covers the default agent selected by name (gh #112).**
  `LANGSTAGE_AGENT_SPEC=langstage_jupyter.agent:agent` (the example in `.env.example`),
  `-a langstage_jupyter.agent:agent` or `LANGSTAGE_AGENT_MODULE=langstage_jupyter.agent`
  runs the bundled default agent, but `--verify`, `--ask` and `/health` only checked for
  `ANTHROPIC_API_KEY` when no agent was configured at all. Those paths now give the same
  "ANTHROPIC_API_KEY is not set" verdict instead of a raw provider `TypeError`.
- **`--show-config` credits `-a` / `--demo` to the flag (gh #121).** The launcher wrote
  the spec into `LANGSTAGE_AGENT_SPEC` before resolving, so the table and `--json` said
  `env:LANGSTAGE_AGENT_SPEC` for a variable the user never set. The source is now
  `cli:-a/--agent` or `cli:--demo`.
- **`--show-config --json` reads `labextension_version` from the installed bundle (gh
  #131).** A wheel installs the bundle under `share/jupyter/labextensions/`, where the
  launcher never looked, so it always reported the Python version and the drift check it
  exists for could not fail. It now reads the bundle JupyterLab loads (first match on the
  Jupyter data path, then a source checkout's copy) and is `null` when there is none.
- **The launcher honors `LANGSTAGE_JUPYTER_TOKEN` (gh #139).** It read only the bare
  `JUPYTER_TOKEN`, so the documented variable that `--show-config` showed was ignored and
  a random token was generated. Order: `--IdentityProvider.token` /
  `--ServerApp.token`, then `LANGSTAGE_JUPYTER_TOKEN` (legacy `DEEPAGENT_JUPYTER_TOKEN`
  with the one-time deprecation notice, or `jupyter.token` in `langstage.toml`), then
  `JUPYTER_TOKEN`, then a generated token.
- **An unusable `model_temperature` is ignored with a note (gh #144).** A negative,
  `nan` or `inf` value, or one above the provider's maximum (1 for Anthropic, 2 for
  OpenAI and Gemini), was shown as live by `--show-config`, used to build the default
  agent, and only failed as a provider 400 on the first turn. It now falls back to `0.0`
  with a `note:`, like other invalid values. Providers without a known maximum only get
  the `>= 0` and finite checks.
- **The README custom-agent recipe includes the notebook tools (gh #145).** It passed
  `tools=[]`, so an agent built from it had no notebook tools. It now passes
  `langstage_jupyter.notebook_tools.NOTEBOOK_TOOLS`, and a test runs the recipe and checks
  that all eight are bound.
- **`LANGSTAGE_WORKSPACE_ROOT` is set before your agent is imported (gh #148).** Without
  a pinned workspace the variable was published on the first chat message, after the
  import, so an agent reading it at import (as the README shows) got nothing or crashed.
  The server extension now records JupyterLab's root when it loads and publishes it
  before the first import. `--verify` and `--ask` publish the launch directory the same
  way.
- **Notebook tools and file tools use the same directory when a workspace is pinned
  (gh #150).** Notebook tools go through JupyterLab's contents API, so they work in the
  directory JupyterLab serves, while file tools used the pinned workspace. With a pinned
  `LANGSTAGE_WORKSPACE_ROOT` (env, `langstage.toml` or the launch dir's `.env`), the
  launcher now serves that directory (`--ServerApp.root_dir`). If you pass your own
  `--notebook-dir` / `--ServerApp.root_dir`, or start `jupyter lab` yourself, and it
  differs from the pinned workspace, the launcher and the server log print a warning
  naming both directories.

## 0.6.32 - 2026-09-24

### Fixed
- **An open notebook tab reloads after the agent writes it (gh #160).** The notebook tools
  save through the contents API, but without real-time collaboration an open tab kept its
  pre-agent copy, and its next save wrote that copy back over the agent's cells and
  outputs. The sidebar now reverts the open document when a writing tool's
  (`create_notebook`, `insert_*_cell`, `modify_cell`, `delete_cell`, `execute_cell`)
  result arrives. A tab with unsaved changes is not reverted, because that would discard
  them. Instead the sidebar says so and points to File > Reload Notebook from Disk. Covered
  by two new Galata tests.
- **`execute_cell` honors `clear_output` and `update_display_data` (gh #123).** Output
  cleared by `clear_output()` (progress bars, `tqdm.notebook`) was kept, and a display
  updated by `display_id` kept its first value, both in the saved notebook and in the text
  the agent reads back. Outputs are now kept the way JupyterLab keeps them.
- **`execute_cell` returns an `Error:` string when the server is unreachable (gh #124)**
  instead of raising `requests.ConnectionError` and ending the agent's turn.
- **Notebook paths containing `#` or `?` reach the right file (gh #127).** The path is
  percent-encoded into the contents-API URL, so `Experiment #3.ipynb` no longer creates a
  stray file named `Experiment `.
- **A trailing slash on `LANGSTAGE_JUPYTER_SERVER_URL` no longer breaks the notebook tools
  (gh #154).** The URL is normalized once in config, so the tools and
  `--check-connection` agree.
- **`--check-connection` gives a `[fail]` for a URL without an http(s) scheme (gh #149)**
  (`localhost`, `8888`, `//host:8888`) instead of a raw `ValueError` traceback.
- **A non-positive `execute_timeout` is rejected with a note (gh #142).** `0` or a
  negative value (env or `langstage.toml`) made every `execute_cell` time out before
  running. It now falls back to the default 300s, like a malformed value.
- **Launcher argument handling:**
  - A bare `--ask` / `-a` / `--agent`, or one followed by another flag, is a launcher error
    (exit 1). It used to boot a server and die in jupyter's argparse, or take the next flag
    as its value (`--ask --demo`) (gh #115). Use `--ask=VALUE` for a prompt that starts
    with `-`.
  - `-a=SPEC` is honored like `--agent=SPEC`. It used to be dropped, so the default agent
    ran and `--serve-check` gave a false green (gh #135).
  - `--ServerApp.port` is recognized as a port pin, so the launcher no longer adds its own
    `--port` and crashes jupyter with "got 2 values" (gh #138).
  - The launcher passes `--ServerApp.port_retries=0` (unless you set `port_retries`), so a
    busy port fails the launch. JupyterLab used to move to the next port while the agent's
    tools still called the old one (gh #129).
  - `--port 0` and out-of-range ports are refused with a clear error. `0` was read as "no
    port", so the launcher advertised `:8888` while the server bound a random port (gh #155).
## 0.6.31 - 2026-09-24

### Fixed
- **A malformed agent spec is an error, not a silent switch to the default agent
  (gh #151).** The local `split(':')` parser printed a warning for a colon-less spec such
  as `-a my_agent.py` and then loaded the bundled default agent, so the sidebar,
  `--verify`, `--ask` and `--serve-check` all ran a different agent than the one asked
  for. Specs now go through langstage-core's `parse_agent_spec`: `-a` is rejected up front
  with core's message (including the `'my_agent.py:graph'` hint) and exit 1; a malformed
  `LANGSTAGE_AGENT_SPEC` / `[agent] spec` gives a `[fail]` from `--verify`, `--ask` and
  `--serve-check`, and `/health` reports the spec error instead of loading anything.
- **The missing-key preflight works for a bare model name (gh #136).** `/health` and
  `--verify` / `--ask` read the provider only from a `provider:` prefix, so
  `LANGSTAGE_MODEL_NAME=claude-sonnet-4-5` without `ANTHROPIC_API_KEY` showed a green light
  and then failed the first turn with a raw provider error. The provider is now inferred
  with the same parser `init_chat_model` uses (`claude-*` -> Anthropic, `gpt-*` / `o3*`
  -> OpenAI, ...).
- **A quoted TOML boolean is coerced (gh #133).** `virtual_mode = "false"` in
  `langstage.toml` read as truthy and left the sandbox on. langstage-core 1.0.36 coerces
  quoted booleans with the same rules as the env var; an unrecognized value keeps the
  default with a note.
- **The HITL buttons follow the interrupt's allowed decisions.** The sidebar read
  `review_configs[0].allowed_decisions`, which the standard HumanInterrupt list shape
  doesn't have. It now reads core's top-level `allowed_decisions`.

### Changed
- Requires `langstage-core>=1.0.36`. Local copies of logic that now lives in core are
  removed: the spec parser (above), the malformed-`langstage.toml` footer and
  `config_dict` overrides (core reports a present-but-malformed file as `MALFORMED` in
  `--show-config` and as `malformed` / `malformed_files` in `--show-config --json`), and
  the launcher's `_print` helper (now `langstage_core.console.safe_print`, the same
  escaping, adopted from #141).
- A relative `[agent] spec` in `langstage.toml` now resolves against that file's
  directory rather than the cwd (a core 1.0.36 change), and `--show-config` shows the
  absolute path.

## 0.6.30 - 2026-09-23

### Security
- **Notebook tools refuse a path that leaves the JupyterLab serving root (gh #117).**
  `create_notebook("../x.ipynb")` (and every other notebook tool) accepted `..` segments:
  `requests` collapsed `/api/contents/../x.ipynb` into a URL the server 404s, and the disk
  fallback then honored the `..` against the agent process's cwd, so the file landed
  outside the root and the tool reported success. Every tool now rejects a path with a
  `..` segment (`/` or `\`), a drive letter, or a UNC prefix with an `Error: ... points
  outside the JupyterLab serving root` string, before the server or the disk is touched.
  A leading `/` still means root-relative, as in the contents API.
- **An auth failure (401/403) or server error no longer silently redirects notebook reads
  and writes to local disk (gh #125).** The notebook I/O primitives fell back to the local
  filesystem on any status other than 200/404, so a wrong or stale
  `LANGSTAGE_JUPYTER_TOKEN` made an existing server notebook read as "not found" and sent
  writes to the agent's cwd, both reported as success. The disk fallback now applies only
  when the server is unreachable (a connection error), as documented. Any other HTTP
  failure, or a non-connection request error such as a read timeout, is returned as an
  `Error:` naming the status; a 401/403 also points at `LANGSTAGE_JUPYTER_TOKEN` and
  `--check-connection`.
- **An unrecognized `LANGSTAGE_VIRTUAL_MODE` no longer turns the sandbox off (gh #134).**
  The field used a local lenient caster that read any value outside `true/1/yes/on` as
  `False`, so `LANGSTAGE_VIRTUAL_MODE=enabled` disabled the `FilesystemBackend` sandbox
  with no note while `--show-config` credited `[env]`. It now uses langstage-core's strict
  boolean caster (the one core's `debug` uses): an unrecognized value is ignored with a
  `note:` and resolution keeps the layer beneath env (a `langstage.toml` value, else the
  `True` default).

### Fixed
- **A timed-out `execute_cell` interrupts the kernel and keeps the cell's outputs
  (gh #116).** On `EXECUTE_TIMEOUT` the tool stopped reading and left the cell running, so
  the kernel stayed busy and every later `execute_cell` queued behind it and "timed out"
  too (an infinite loop wedged it for good). It also overwrote the cell's outputs with
  `[]` and its count with `None` when the cell had not even started. Now, when this cell
  is the one running, the tool interrupts the kernel through `POST
  /api/kernels/{id}/interrupt`, waits briefly for idle, and saves the partial output plus
  the `KeyboardInterrupt`. When the cell never started (the kernel is busy with another
  execution, such as a long cell the user ran), the kernel is not interrupted and the
  cell's existing outputs are left untouched; the tool returns an `Error:` saying so.
- **`execute_cell` no longer hangs on a cell that reads stdin (gh #128).** Cells ran with
  jupyter-client's default `allow_stdin=True`, but nothing serviced the stdin channel, so
  `input()` / `getpass` parked the kernel for the whole `EXECUTE_TIMEOUT` (300s by
  default) and then wedged it. Cells now run with `allow_stdin=False`, so such a cell
  fails immediately with `StdinNotImplementedError`, as `nbconvert --execute` does.
- **Console-encoding crashes on Windows (gh #122, #126, #130, #140), contributed by
  @shaurya703 in #141.** `--verify`, `--ask`, `--serve-check` and the `--show-config`
  table printed agent- and config-supplied text with a bare `print`, which raised
  `UnicodeEncodeError` on a cp1252 console for accented, CJK or emoji characters. Those
  lines now escape the characters the console can't encode instead of crashing.

## 0.6.29 - 2026-08-08

### Fixed
- **The launcher no longer prints the auth token in cleartext after the banner says it is
  "hidden for security" (gh #109).** The startup banner masked the token
  (`Token: ******************** (hidden for security)`), but the `Launching:` line four
  lines later printed the full `--IdentityProvider.token=<token>` it hands to the
  subprocess verbatim — so the secret still leaked to stdout, and thus to
  `nohup`/redirected logs, CI job output, systemd journals, terminal scrollback, and
  screen-shares, in exactly the places a `ps` snapshot never reaches. The masking was
  inconsistent: hidden on one line, cleartext on the next. The `Launching:` line now masks
  every jupyter-lab token argument (`--IdentityProvider.token` / `--ServerApp.token`, in
  both the equals and space forms, covering the launcher's own generated token AND a
  user-pinned one) with the same `****<last4>` fingerprint the banner and `--show-config`
  use (gh #105). The real token still rides through to the `subprocess` unchanged, so `ps`
  visibility is identical — the launcher just stops writing the secret to its own logged
  stdout after promising it is hidden.
- **`--serve-check` now honors the documented `LANGSTAGE_AGENT_SPEC` (and the split
  `LANGSTAGE_AGENT_MODULE` + `LANGSTAGE_AGENT_VARIABLE`), so the HTTP preflight smoke-tests
  the agent that will actually serve (gh #110).** `--serve-check` resolved the agent from
  the CLI `-a` flag alone; when the agent was selected via the primary documented
  mechanism — `LANGSTAGE_AGENT_SPEC` in the environment — it silently ignored it, booted
  the bundled keyless demo agent, streamed a turn through *that*, and reported a green
  `[ ok ]` / exit 0. A user who wired `--serve-check` into CI after configuring their real
  agent per the docs got a false GREEN that validated the wrong agent — the exact
  "preflight exercises a different path than the runtime" footgun the check exists to
  prevent. This is the `--serve-check` twin of #90 (which fixed `--verify`). `--serve-check`
  now resolves the agent through the SAME shared resolver `--verify` and the sidebar runtime
  (`AgentWrapper.resolve_agent_target`) use — `-a` → `LANGSTAGE_AGENT_SPEC` →
  `AGENT_MODULE`/`_VARIABLE` → keyless-demo fallback — so it boots the configured agent.
  The demo fallback stays only when nothing is configured at all (CI-safe by default).

## 0.6.28 - 2026-08-06

### Fixed
- **`--show-config` now shows `jupyter_server_url` and `jupyter_token` when the user set
  them (the documented manual-config flow), instead of hiding them unconditionally (gh
  #105).** Both keys were dropped by a fixed `omit` list in `launcher.py`. That's correct
  for the *launcher* flow, where the port is auto-detected and the token auto-minted — but
  they are exactly the two values the **"Alternative: Manual Configuration"** walkthrough
  has the user set (`LANGSTAGE_JUPYTER_SERVER_URL` / `LANGSTAGE_JUPYTER_TOKEN`, or
  `jupyter.server_url` / `jupyter.token` in `langstage.toml`), and `--check-connection`
  resolves and honors them. So in the one flow where they matter, `--show-config` couldn't
  confirm what would be probed, and `--check-connection`'s failure text pointed the user at
  a variable `--show-config` refused to display. The launcher now omits them **only when
  their resolved source is `default`**; when the user set them via env or `langstage.toml`,
  both appear — the server URL in full, the token **masked** (`****<last4>`, never the raw
  secret) with its source, so the manual-config → `--show-config` → `--check-connection`
  loop closes. The human table and `--show-config --json` stay in lockstep, and masking is
  centralized in `LabConfig` so both renderers redact the secret identically.
- **`POST /langstage-jupyter/chat` with a non-string `message` (int / object / array) now
  returns a clean `400` before streaming, instead of `200` with a raw Pydantic error leaked
  in-band (gh #106).** The `if not message:` guard rejected `null`/`""`/`0` but let a truthy
  non-string through to `UserMessage` construction, where Pydantic raised deep inside the
  agent; that error was caught and emitted as an in-band SSE `error` event at HTTP `200`,
  leaking an internal `pydantic`/`langchain` validation string at a success status. The same
  category of bad `message` input was thus handled two different ways. The guard is now
  `not isinstance(message, str) or not message`, so a wrong-typed `message` is a uniform
  pre-stream `400 "Message is required and must be a non-empty string"` — matching the
  `null`/`""` cases and the #53 body-shape guard. The browser sidebar always sends a string,
  so this only affected direct API integrators (the routes are documented for direct use).

## 0.6.27 - 2026-08-03

### Fixed
- **Default `LANGSTAGE_JUPYTER_SERVER_URL` is now `http://localhost:8888`, matching the
  docs and the launcher, so `--check-connection` no longer false-fails the documented
  manual setup (gh #99).** The resolved default was `http://localhost:8889`, but every
  other artifact in the manual-config flow uses `:8888` — the launcher's own port scan
  (`find_available_port(start_port=8888)`), the README's `jupyter lab --port 8888`
  walkthrough, and every `--check-connection` example. A user who relied on the default (or
  copied `.env.example`, which also said `:8889`) got a preflight that probed `:8889` and
  reported `[fail] … unreachable` against a Jupyter that was actually up and correctly
  configured at `:8888`. The `config.py` default and `.env.example` are now both `:8888`,
  and a test pins the default equal to the launcher's start port so they can't drift again.

### Added
- **`--ask "<prompt>"`: a headless one-shot chat that prints the agent's ACTUAL reply, then
  exits (gh #101).** `--verify` / `--serve-check` / `--check-connection` prove the *plumbing*
  is healthy but never show what the agent *said*, so confirming a custom agent produced the
  right *content* meant booting JupyterLab, digging the token out of the log, and hand-crafting
  an SSE `curl`. `langstage-jupyter -a my_agent.py:graph --ask "summarize data.csv"` now runs
  ONE turn and prints the reply — the terminal inner loop (change agent -> see what it says),
  no browser, no persistent server, no token juggling. It resolves the agent the SAME way
  `--verify` and the sidebar runtime do (honoring `-a` / `--demo` / `LANGSTAGE_AGENT_SPEC`
  and the split `LANGSTAGE_AGENT_MODULE` + `LANGSTAGE_AGENT_VARIABLE`), runs the turn through
  the shipped core one-shot primitive over the same chunk wire the sidebar's `/chat` serves
  (`collect_chunk_frames`), prints the reply to **stdout** and status/verdict to **stderr**
  (so `--ask … | grep` sees only the agent's words), and exits with the family's one-shot
  code: `0` complete / `1` error / `2` interrupted. Keyless via `--demo`, so it runs in CI
  with no API key: `langstage-jupyter --demo --ask "hello"`.

## 0.6.26 - 2026-07-31

### Fixed
- **`/health` no longer falsely reports "not ready — ANTHROPIC_API_KEY not set" for a
  keyless custom agent selected via `LANGSTAGE_AGENT_MODULE` + `LANGSTAGE_AGENT_VARIABLE`
  (gh #94).** gh #90 fixed this exact defect class for `--verify` but the parallel
  `/health` readiness gate was left behind, so the two preflight surfaces disagreed about
  the identical config: `--verify` ran a real turn and passed, while `/health` reported the
  agent as `needs_setup` (amber sidebar dot + a misleading "set `ANTHROPIC_API_KEY`"
  tooltip). Root cause: `handlers._missing_default_agent_key()` scoped the "is this the
  bundled default agent?" test to `AGENT_SPEC` **alone**, so an agent selected via the
  split module+variable form (which leaves `agent_spec` empty) fell through to the default
  model's provider-key check — the very mistake gh #90 called out. The gh #90
  `is_bundled_default` predicate (no spec **and** both `agent_module`/`agent_variable` from
  the `default` source) is now factored into one shared helper, `config.is_bundled_default`,
  that **both** `--verify` and `/health` call, so the two surfaces can't drift again.
- **`--serve-check` and `--verify` no longer report a false `[fail]` for a valid
  human-in-the-loop (interrupting) agent (gh #95).** Human-in-the-Loop is a headline
  feature and `--verify`/`--serve-check` are the advertised CI preflights, but a healthy
  HITL agent (whose first turn calls `interrupt()` to pause for approval) got a red build on
  every run — the preflights didn't recognize an `interrupt` frame as a legitimate turn
  outcome. Two parts:
  - **`--serve-check` (Jupyter-local):** `_summarize_sse()` ignored the `interrupt` status
    frame and `serve_check()` hard-required `chunks >= 1`, so a HITL turn (0 content chunks,
    `complete=True`, no error) produced the self-contradictory `[fail] … incomplete turn
    (streamed 0 chunk(s), complete=True)`. `_summarize_sse()` now captures `saw_interrupt`,
    and `serve_check()` treats `saw_interrupt and complete` as success with a distinct
    verdict: `[ ok ] served turn paused on interrupt (HITL agent) — endpoint healthy`.
  - **`--verify` (core's `verify()`):** the fix is delivered by raising the `langstage-core`
    floor to **>=1.0.31**, whose `verify()` treats a well-formed interrupt as a HEALTHY
    preflight (`ok=True`, "turn paused cleanly on an interrupt (HITL agent)"). The CI
    test-job's hand-listed core floor is bumped in lockstep (gh #78 precedent). **Requires
    `langstage-core >=1.0.31`.**
- **Notebook tools no longer attach to the WRONG kernel via a substring path match
  (gh #96).** `get_notebook_kernel_id()` matched a notebook to its running kernel session
  with `notebook_path in session["notebook"]["path"]` — Python **substring** containment —
  so a short name that is a suffix of a longer notebook wrongly resolved to that notebook's
  kernel (`"a.ipynb" in "data.ipynb"` is `True`). `execute_cell("a.ipynb")` then ran in
  `data.ipynb`'s kernel, silently sharing and clobbering its namespace while saving outputs
  back into `a.ipynb` — cross-notebook state bleed in the core execute path. The lookup now
  compares **normalized paths for equality**, so each notebook resolves only to its own
  session (and a notebook with no session gets a fresh, isolated kernel).
- **`create_notebook()` no longer crashes with an uncaught `FileNotFoundError` for a
  notebook in a non-existent subdirectory (gh #97).** `create_notebook("reports/x.ipynb")`
  when `reports/` didn't exist raised a raw traceback (the contents-API `PUT` 500s, then the
  filesystem fallback `nbformat.write` raises) — breaking the tool's `"Error: …"` contract,
  with **no** folder tool for the agent to recover with. `create_notebook()` now does a
  `mkdir -p` of the parent (server-first via the contents API `PUT {"type": "directory"}`,
  falling back to `os.makedirs` on disk) before writing, so the agent can organize notebooks
  under a subdirectory; any write failure returns a clean `"Error: …"` string rather than
  raising.

## 0.6.25 - 2026-07-26

### Fixed
- **`--verify` no longer crashes with a raw traceback when the agent export is not a
  runnable compiled graph (gh #92).** `--verify` is sold as a clean headless preflight
  that exits `0`/`1` with an actionable message, and it already handled a bad import and a
  missing default-agent key (gh #66) cleanly. But a third failure mode — the loaded object
  is **not a runnable compiled graph** — was unhandled:
  - **Wrong-type export** (`agent = {"hello": "world"}`, `None`, a function): `_core_verify`
    → `build_agent` raised `AttributeError: 'dict' object has no attribute 'nodes'`, which
    escaped uncaught as a full 30-line Python traceback (exit was correctly `1`, but the
    output was a raw stack trace with **zero** `[fail]` lines).
  - **Uncompiled `StateGraph`** (forgot `.compile()`): exited cleanly but leaked the
    internal `[fail] agent verification failed: agent errored: AttributeError: 'StateGraph'
    object has no attribute 'aget_state'` instead of the actionable "call `.compile()`"
    guidance the README's status-dot documents.

  The root-cause fix lives in `langstage-core` (**>=1.0.30**, now the floor): `build_agent`
  raises a clean actionable `TypeError` for a wrong-type / uncompiled export, and
  `verify()`/`averify()` build the agent **inside** their guarded run, so a bad export is a
  clean `ok=False` verdict — `--verify` now prints `[fail] agent verification failed:
  TypeError: build_agent expected a compiled LangGraph graph (CompiledStateGraph) ... but
  got dict.` and `[fail] agent verification failed: TypeError: ... an uncompiled StateGraph;
  call .compile() on it first.`. As belt-and-suspenders, the `_core_verify(graph)` call in
  `launcher.py` is now wrapped in the same `try/except` the loader already uses, so any
  non-runnable export that raises at this boundary is reported as `[fail] could not verify
  agent: …` (exit `1`) rather than crashing the launcher. **Requires `langstage-core
  >=1.0.30`.**

## 0.6.24 - 2026-07-25

### Fixed
- **`--verify` now preflights the agent selected via `LANGSTAGE_AGENT_MODULE` +
  `LANGSTAGE_AGENT_VARIABLE`, not the bundled default (gh #90).** `--verify` is sold as
  the preflight that proves *the agent the extension would run* can complete one real turn,
  and its own comment claims to "resolve the spec the same way" the runtime does. It didn't:
  it keyed the resolution off `agent_spec` **alone**. When the agent was selected via the
  separate `LANGSTAGE_AGENT_MODULE` + `LANGSTAGE_AGENT_VARIABLE` vars — a config path
  documented in `.env.example`, advertised by `--show-config` as the live source, and
  honored by the actual runtime (`AgentWrapper`) — `--verify` silently ignored them and
  preflighted the **bundled default agent** instead. So the check meant to prove the
  configured agent runs was checking a *different* agent, in both directions:
  - **False RED:** a user whose sidebar runs a working *keyless* custom agent (module+variable,
    no provider key) got a spurious `[fail] … ANTHROPIC_API_KEY is not set — the default
    agent's first turn would fail`, naming "the default agent" they never configured.
  - **False GREEN (the dangerous one):** if the module+variable agent was broken but a
    provider key happened to be set, `--verify` preflighted the *default* agent, passed, and
    reported green — waving through the broken agent the sidebar actually loads.

  Root cause: two resolvers had drifted. The runtime (`AgentWrapper.__init__`) resolves
  `agent_spec` → `agent_module` (+ `agent_variable`) → default; `--verify` resolved
  `agent_spec` → default, skipping the middle step entirely. The fix factors
  `AgentWrapper`'s resolution into two shared static helpers — `resolve_agent_target()`
  (config → `(module, variable)`, spec beats module+variable beats defaults) and
  `load_agent_from_target()` (the strict `module:variable` load via
  `langstage_core.load_agent_spec`, with the historical implicit `agent` → `graph`
  fallback) — and has **both** the sidebar runtime and `--verify` build the agent through
  them, so the two structurally *can't* diverge again. `--verify` drives the shared resolver
  off a live `LabConfig.resolve()`, which in a real launch matches the frozen `config.*`
  constants `AgentWrapper` reads. The bundled-default credential preflight (gh #60/#66,
  matching `/health` scoping) is now scoped to the case where the user configured **no**
  agent at all — no `agent_spec` *and* `agent_module`/`agent_variable` both unset — instead
  of firing for any empty `agent_spec`, so a keyless module+variable agent is no longer
  wrongly asked for a key. `--verify` still exits `0`/`1` on one real turn; the `agent_spec`
  and `-a`/`--demo` paths are unchanged.

## 0.6.23 - 2026-07-25

### Added
- **`--show-config --json`: a machine-readable view of the resolved config (gh #88).**
  `--show-config` is this package's config-diagnostic verb, but it emitted only an
  aligned human table, so a CI/tooling consumer that wanted to assert *which layer won*
  for a key (env vs `langstage.toml` vs default) had to regex the `[source]` bracket out
  of formatted text — brittle, and it breaks the moment the human layout is tweaked. That
  was the one gap in the package's preflight story: `--verify`, `--serve-check`, and
  `--check-connection` already run headless and exit `0`/`1` for a pipeline to gate on;
  config was the missing scriptable surface. Adding `--json` to `--show-config` emits a
  single JSON object to stdout and exits `0`:

  ```console
  $ langstage-jupyter --show-config --json --demo
  ```
  ```json
  {
    "version": "0.6.23",
    "labextension_version": "0.6.23",
    "config": {
      "agent_spec": {"value": "langstage_core.demo.stub:graph", "source": "env:LANGSTAGE_AGENT_SPEC", "env": "LANGSTAGE_AGENT_SPEC", "legacy_env": "DEEPAGENT_AGENT_SPEC", "toml": "agent.spec"},
      "model_name": {"value": "anthropic:claude-sonnet-4-6", "source": "default", "env": "LANGSTAGE_MODEL_NAME", "legacy_env": "DEEPAGENT_MODEL_NAME", "toml": "model.name"}
    },
    "toml": {"found": false, "path": null, "malformed": false}
  }
  ```

  - **`config` and `toml` are the same resolved data the human table renders**, straight
    from langstage-core 1.0.27's new `HostConfig.config_dict()` (the structured twin of
    `describe()`), with the *same* omit-list the human `--show-config` uses (`host`,
    `port`, `title`, `jupyter_token`, `jupyter_server_url`) — so the `source` values match
    the table verbatim (`default`, `env:LANGSTAGE_…`, `env:DEEPAGENT_…`,
    `toml (langstage.toml)`) and a consumer can assert
    `config.model_name.source == "toml (langstage.toml)"` without parsing prose.
  - **The malformed-`langstage.toml` state is surfaced as data**, not only as the stderr
    `note:` — the `toml` block carries `malformed: true` and names the found-but-unparseable
    file (`found: true`, `path: "…"`) for exactly the #86 case, mirroring the human footer.
    `LabConfig` overrides `config_dict()` to inject this, the same way it already overrides
    `describe()`.
  - **`version` / `labextension_version`** report the Python package version and the bundled
    JS extension's `package.json` version side by side, so a consumer can assert the two
    agree (the #82 drift is otherwise invisible to `pip`/`--version`).
  - Exit `0`; everything else (the malformed-TOML `note:`) stays on stderr so stdout is
    pure JSON — pipe-friendly: `langstage-jupyter --show-config --json | jq .config.model_name.source`.
  - `--show-config` *without* `--json` is byte-for-byte unchanged.

## 0.6.22 - 2026-07-23

### Fixed
- **`--show-config` no longer reports a present-but-malformed `langstage.toml` as absent
  (gh #86).** When a `langstage.toml` exists but has a syntax error, the *same* command
  printed two contradictory statements: the stderr note (from langstage-core) correctly
  said `note: ignoring malformed config /…/langstage.toml (TOMLDecodeError: …)` — the file
  *was* found — while the stdout footer said `TOML: no langstage.toml (or legacy
  deepagents.toml) found`, claiming it doesn't exist. A present-but-unparseable file
  rendered *identically* to no file at all, so a user debugging "why isn't my
  `langstage.toml` applied?" was pointed at file location / naming instead of the real
  cause (a syntax typo already flagged on stderr). The root cause is that
  `HostConfig.describe()`'s footer keys purely off the *successfully-parsed* paths
  (`_toml_paths`), which a malformed file leaves empty — collapsing it into the same
  branch as genuine absence. `LabConfig` now overrides `resolve()` / `describe()` to also
  consult langstage-core's malformed-file set (`_malformed_toml`, the #61/#42 tracking),
  intersected with the files actually on *this* resolve's search path (the nearest
  project `langstage.toml` / legacy `deepagents.toml` and the global config) so a stale
  entry from an unrelated resolve can't leak in. When a file was found but rejected, the
  footer now reads `TOML: found <path> but it is malformed (see the note above); using
  environment + defaults` — agreeing with the stderr note instead of contradicting it. A
  valid file still shows `TOML read from: <path>` and genuine absence still shows
  `no langstage.toml … found`; both are untouched.

## 0.6.21 - 2026-07-23

### Fixed
- **A malformed numeric env var no longer silently discards a valid `langstage.toml` value
  (gh #83).** The #75 fix stopped a bad `LANGSTAGE_MODEL_TEMPERATURE` / `LANGSTAGE_EXECUTE_TIMEOUT`
  from crashing every entrypoint, but it did so with a local `_lenient_number` wrapper that
  returned the field **default** directly on a bad value — short-circuiting config precedence. So a
  malformed env var of a key that a valid `langstage.toml` also set didn't just get ignored: it
  *clobbered* the user's explicit config with the built-in default, and `--show-config` mislabeled
  the source as `[env:...]` — actively confirming the wrong source to anyone debugging "why is my
  temperature 0.0?". The numeric casters are now plain `float`, delegating to
  `HostConfig.resolve()`, which since **langstage-core 1.0.23** (#104) catches the caster error,
  emits the note, and keeps the value from the layer *beneath* env — the `langstage.toml` value if
  one is set, else the default — with the source correctly attributed. This removes the local
  leniency shim entirely (one place, in core, handles it for every stage). Requires
  **langstage-core >= 1.0.23**.

## 0.6.20 - 2026-07-23

### Fixed
- **A release build can no longer ship a stale prebuilt labextension whose version
  lags the package (gh #82).** A clean `pip install langstage-jupyter==0.6.19`
  reported `0.6.19` for the Python package, the `--version` launcher, and the
  server extension, but `jupyter labextension list` showed **`v0.6.11`** — the
  bundled frontend asset (`share/jupyter/labextensions/langstage-jupyter/package.json`)
  was a stale `0.6.11` build. To a user, the standard way to confirm a labextension
  install then reads like a broken or half-applied upgrade, and JupyterLab's
  extension manager keys "update available" off that frozen version. The root cause
  is the `hatch-jupyter-builder` hook's `skip-if-exists`
  (`langstage_jupyter/labextension/static/style.js`): a `uv build` run against a
  working tree that still holds a *previous* release's `langstage_jupyter/labextension/`
  **reuses that stale JS bundle instead of rebuilding it** — the build log literally
  says `Skip-if-exists file(s) found` / `Skipping build`. The directory is
  git-ignored, so the drift never appears in `git status`, and a clean CI checkout
  has no stale artifact to reuse, so it never reproduces in CI. The mismatch is
  therefore invisible everywhere except the maintainer's local release build — which
  is exactly why this is the **third occurrence of the same drift** (previously
  #38 and #48, both closed 2026-07-03). Each prior fix rebuilt the bundle for *that*
  release and added `scripts/check_labext_version.py`, a pre-publish gate that asserts
  the built wheel's bundled labextension version == the wheel version — but it had to
  be run *by hand* before `uv publish` and simply wasn't before 0.6.19 shipped, so
  eight Python-only releases (0.6.12 → 0.6.19) all carried the stale 0.6.11 frontend.
  What makes it not recur this time: the same assertion now runs **inside the build
  itself**. A new custom hatchling build hook (`hatch_build.py`, registered as
  `[tool.hatch.build.hooks.custom]`) fires on every `uv build` / `pip wheel .` /
  editable install and **hard-fails the build** when a bundled
  `langstage_jupyter/labextension/` is present with a version that differs from
  `package.json` — the stale bundle can no longer be *packaged*, so there is no
  forgettable manual step and no wheel to accidentally publish. The check is narrow
  and order-independent: when the labextension dir is absent (a clean tree) the
  jupyter-builder hook rebuilds it fresh — matching `package.json` by construction —
  and the guard stays silent. The `labext-version` CI job now also runs `uv build`
  and asserts parity so the guard's own failure path is exercised, and a regression
  test pins that a deliberately-stale bundle raises.

## 0.6.19 - 2026-07-18

### Fixed
- **A wrong-TYPE value in `langstage.toml` no longer sails through as a `str` and detonates
  mid-notebook-run (gh #78).** Quoting a number — `execute_timeout = "300"`, one of the most
  common TOML mistakes — was accepted verbatim for a field declared `float`, and `--show-config`
  strips the quotes, so the bad value was *visually indistinguishable* from a correct one. The
  failure then surfaced far from its cause: `notebook_tools.py`'s
  `deadline = time.monotonic() + EXECUTE_TIMEOUT` died with a raw
  `TypeError: unsupported operand type(s) for +: 'float' and 'str'` that never mentioned
  `langstage.toml` or the offending key. This is the untreated sibling of the #75 env fix, whose
  own suggested fix named the right layer: the repair belongs in `langstage-core`'s
  `HostConfig._coerce`, which every stage resolves through, not in this one host. Requires
  **langstage-core >= 1.0.21**, which is what actually delivers it — a coercible value is now
  cast (`"300"` -> `300.0`), and an uncoercible one (`"warm"`, `true`) keeps the default, keeps
  the `[default]` source attribution so `--show-config` can't advertise it as live, and prints a
  one-line `note:` naming the file and key.
- **An auto-generated token that happens to start with `-` no longer stops JupyterLab from
  starting at all (gh #79).** The headline zero-config launcher generates its auth token with
  `secrets.token_urlsafe(32)` and injected it space-separated —
  `['--IdentityProvider.token', token]`. `token_urlsafe` draws from the **base64url** alphabet,
  which includes `-`, so roughly **1.57% of launches** (about 1 in 64) produced a token beginning
  with `-`; `jupyter lab`'s argparse then read that value as another option flag and aborted before
  the server ever booted: `argument --IdentityProvider.token: expected one argument`, exit 2. No
  `/lab`, no chat sidebar, no health endpoint — the documented "recommended, zero-configuration"
  entrypoint failed outright. The failure was maximally confusing to diagnose: it depended only on
  the random draw, so it looked flaky rather than broken, the error never named the token *value*,
  and re-running the identical command usually worked. The launcher now emits the **equals form**,
  `--IdentityProvider.token=<token>` — a single argv entry that can never be re-split, so a leading
  `-` is inert. This is the shape the launcher already *recognized* on input from users
  (`_find_user_token` handles both forms) and already *emitted* itself for `--serve-check`
  (`--ServerApp.token={token}`); only the auto path still used the fragile spelling. A
  leading-dash `JUPYTER_TOKEN` taken from the environment rides the same emission path and is now
  safe too. This is the third trigger in the launcher's arg-injection family, after #40 (duplicate
  `--port`) and #69 (duplicate user-pinned token), and it does not disturb either: the
  duplicate-token scan reads the *user's* args, never the argv the launcher builds, so a pinned
  token is still respected and still not doubled. New regression tests pin a leading-dash token
  deterministically and assert the emitted argv is accepted by traitlets'
  `KVArgParseConfigLoader` — the very parser that produced the crash.

## 0.6.18 - 2026-07-16

### Fixed
- **A malformed numeric env var no longer crashes every entrypoint with a raw `ValueError` (gh #75).**
  A non-numeric `LANGSTAGE_MODEL_TEMPERATURE` or `LANGSTAGE_EXECUTE_TIMEOUT` (or their legacy
  `DEEPAGENT_*` spellings) — e.g. `0,5` (the European decimal comma), `5m`, or `abc` — was coerced
  with a bare `float()` inside `LabConfig.resolve()`. Because config resolves at **import time**
  (`_cfg = LabConfig.resolve()` in `config.py`), the uncaught `ValueError` took down *every*
  entrypoint — `--version`/`--help`/`--show-config`/`--demo`, the `deepagent-lab` alias, the
  launcher, the Jupyter server extension, and even a bare `import langstage_jupyter` — with a
  traceback rooted in `langstage_core/host/config.py` that never named the offending variable.
  This was the untreated sibling of #42 (a malformed `langstage.toml`, already hardened), which
  degrades gracefully to `note: ignoring malformed config …; using environment + defaults instead`.
  The two numeric env casters are now **lenient**: a malformed value degrades to the field default
  and prints a one-line stderr note that names the variable, the bad value, and the default it fell
  back to (`note: ignoring malformed LANGSTAGE_MODEL_TEMPERATURE='0,5' (ValueError: …); using
  default 0.0 instead.`) — so a typo in one advertised config knob can no longer brick library
  import or the CLI. A well-formed value still parses; unset (and empty) still uses the default.

## 0.6.17 - 2026-07-15

### Fixed
- **The README's "Creating a Custom Agent" example is now valid, runnable Python (gh #72).**
  The custom-agent block — the file the docs tell you to save as `my_agent.py` — carried a
  placeholder line that is a `SyntaxError`:

      tools=[...your_custom_tools...]

  `[...your_custom_tools...]` does not parse, so a first-time user who copied the block verbatim,
  pointed `LANGSTAGE_AGENT_SPEC=./my_agent.py:agent` at it, and launched got an agent that **never
  loaded** (`[fail] could not load agent: invalid syntax. Perhaps you forgot a comma?`, 🔴
  `agent_not_loaded`) — a parse error that never pointed at the placeholder. Since the README
  frames the block as a complete file, the placeholder read as real code, and this sat on the
  headline "bring your own agent" onramp. The line is now the valid, self-documenting
  `tools=[],  # add your custom tools here, e.g. [my_tool, another_tool]`, so the documented file
  loads as-is and comes up as a langstage-jupyter agent. A new `tests/test_readme_examples.py`
  lifts the example straight out of README.md, compiles it, and loads it through the same
  `file.py:attr` host loader the launcher's `-a` uses — so the block can't silently regress.

### Fixed
- **Pinning the auth token no longer crashes the launcher (gh #69).** The launcher
  *unconditionally* injected its own `--IdentityProvider.token <auto>` before appending your
  pass-through args, so passing a token yourself — `--IdentityProvider.token=...` (or the
  `--ServerApp.token=` alias), a standard `jupyter lab` argument the README advertises as
  supported and uses in its Manual-Config section — made jupyter_server see the token twice and
  abort with `ValueError: token only accepts one value, got 2`, naming a value you never typed.
  The server never came up. This was the untreated token twin of the already-fixed `--port`
  duplicate (gh #40): the launcher now detects a user-supplied token, respects it (does **not**
  inject its own), and wires that same value into `LANGSTAGE_JUPYTER_TOKEN` so the agent's
  notebook tools authenticate against the server you launched. An explicitly empty
  `--IdentityProvider.token=` (auth disabled) is honored too.

### Added
- **The agent can now author and edit markdown cells (gh #70).** The notebook toolset only ever
  touched *code* cells — there was no way to insert a markdown cell, and `modify_cell` hard-refused
  any non-code cell (`Error: Cell N is not a code cell`) — so the agent could write and run code
  but could not add a title, a section header, or a paragraph of narrative, nor edit markdown the
  user already wrote. The gap was silent and confusing because `get_notebook_state` **shows**
  markdown cells to the agent, so the model would try to edit them and hit a dead end. Now:
  - a new **`insert_markdown_cell(text, notebook_path, cell_index=-1)`** tool (the markdown twin of
    `insert_code_cell`), registered in `NOTEBOOK_TOOLS` and documented in the agent's system prompt;
  - **`modify_cell` now edits markdown cells too** — it replaces the source of code *and* markdown
    cells (clearing outputs/execution count only for code). Its empty-string sentinel still refuses
    to blank a cell, for markdown as well, pointing you at `delete_cell`.

## 0.6.15 - 2026-07-13

### Changed
- **Port auto-detection now scans 100 ports instead of 10, so you can run many concurrent
  sessions.** `find_available_port()` probed only 8888-8897, which is effectively a cap on how
  many `langstage-jupyter` sessions can run side by side (each takes the next free port) — an
  11th concurrent session failed outright with "Could not find available port" rather than simply
  moving up. The window is now **8888-8987** by default and configurable via
  `LANGSTAGE_JUPYTER_PORT_ATTEMPTS`; `--port` still pins one explicitly. The exhaustion error now
  reports the exact range tried (it was off by one) and tells you how to fix it.

  Sessions are otherwise fully isolated: each launcher is its own process with its own port,
  token, agent spec and kernels, and the notebook tools only ever talk to their own Jupyter
  server. (Two sessions launched from the *same* directory do share that directory's notebooks
  on disk — launch from different directories if you want separate workspaces.)

## 0.6.14 - 2026-07-13

### Fixed
- **`create_notebook()` no longer destroys an existing notebook.** It wrote a fresh empty
  notebook over the path unconditionally — no existence check — so calling it on a notebook that
  already existed wiped every cell while cheerfully reporting "Created new notebook at ...". The
  agent's own system prompt opens its worked example with `create_notebook()`, so this was on the
  primary path and irrecoverable (no undo). It now refuses when the notebook exists and says so;
  destroying it requires an explicit `overwrite=True`.
- **Notebook reads and writes now use one authority, so they can't disagree.** Every tool *read*
  with `nbformat.read()` — resolved against the **agent process's cwd** — but *saved* through the
  Jupyter contents API — resolved against the **server's `root_dir`**. Whenever those differed
  (exactly the documented manual-config flow) the agent read one file and wrote another: inserts
  landed in the server copy while the cwd copy stayed empty, and `execute_cell` then crashed with
  a raw `IndexError`. All notebook I/O now goes through a single `_load_notebook` / `_save_notebook`
  pair anchored on the contents API (falling back to the filesystem together), so a read always
  sees what the last write produced.
- **`execute_cell` waits for the kernel before executing.** It called `start_channels()` and
  executed immediately; the iopub subscription isn't established synchronously (ZMQ slow-joiner),
  so a cold kernel's messages could be dropped — the tool saw no output, spun for the entire
  `EXECUTE_TIMEOUT` (300s by default) and reported a false timeout with `execution_count=None`,
  *even though the kernel had really run the code* (side effects applied, and the prompt then told
  the agent to re-execute). A `kernel_info` round-trip + iopub drain now precedes the first execute.
- **Tools return actionable errors instead of raising.** `execute_cell` indexed `cells[i]` with no
  bounds check (raw `IndexError`), and a missing notebook raised `FileNotFoundError` from
  `insert_code_cell` / `modify_cell` / `execute_cell` — none of which an agent can recover from,
  while their siblings returned clean `Error: ...` strings. All tools now share one bounds/exists
  check and report the same recoverable messages.
- **A restarted kernel no longer wedges the agent.** The `kernel_clients` cache was never
  invalidated, so restarting the kernel from the JupyterLab UI left a dead client behind and every
  later execute hung to the timeout. Dead clients are now detected and replaced.

### Changed
- **`modify_cell` no longer deletes.** Passing `new_code=""` silently removed the cell — a
  destructive sentinel the tool's name didn't advertise. It now returns an error pointing at the
  new **`delete_cell(notebook_path, cell_index)`** tool.
- **`insert_code_cell`'s `cell_idx` parameter is now `cell_index`**, matching every other tool
  (the surface previously used two names for one concept).
- `get_notebook_state` now includes a one-line preview of each cell, and a new **`read_cell`** tool
  returns a cell's full source — so the agent can see what's in the notebook instead of relying on
  remembering what it wrote.

### Internal
- The notebook tools moved from `agent.py` into **`langstage_jupyter/notebook_tools.py`**. They
  previously sat in the module that builds the chat model at import, so reaching them required an
  API key — which is why they had **no tests at all**. They now import standalone and ship with 20.
  The triplicated "save via API, else write to disk" block and the repeated load block collapse into
  the two shared primitives. Re-exported from `agent.py` for backwards compatibility.

## 0.6.13 - 2026-07-12

### Added
- **`langstage-jupyter --check-connection` — a preflight for the MANUAL-config path (gh #67).**
  The README's "Alternative: Manual Configuration" flow hands you two values that must match
  JupyterLab's startup parameters (`LANGSTAGE_JUPYTER_SERVER_URL`, `LANGSTAGE_JUPYTER_TOKEN`),
  but nothing confirmed they actually reach a running server — a typo, wrong port, or stale
  token loaded fine and only surfaced mid-chat when a notebook tool call silently failed to
  authenticate. The existing preflights don't cover it: `--verify` runs the agent in-process
  and never opens an HTTP connection, and `--serve-check` boots its *own* ephemeral server with
  a *freshly generated* token. `--check-connection` resolves the configured URL+token through
  the normal config chain and GETs `{server_url}/api/status` (an authenticated endpoint, so it
  actually exercises the token), printing a one-line verdict and exiting `0`/`1`. It names the
  distinct failure modes — server **unreachable** vs. token **rejected (403)** — and reports the
  Jupyter Server version on success. `--check-server` is an alias. Completes the preflight family
  (`--verify` / `--serve-check` / `--check-connection`), closing the last "documented surface
  with no verifier" gap.

## 0.6.12 - 2026-07-12

### Fixed
- **`--verify` on the bundled default agent with no `ANTHROPIC_API_KEY` now names the
  missing variable instead of dumping a raw provider `TypeError` (gh #66).** The README
  advertises `--verify` as the preflight that "catches a bad API key"; but the default
  agent's model is built lazily, so a missing key didn't fail until the first API call —
  and `core.verify()` (provider-agnostic) surfaced it as `TypeError: Could not resolve
  authentication method...`, which never mentions the key. The launcher already knows this
  branch is the default agent, so `--verify` now does the same cheap credential preflight
  `/health` does (gh #60) *before* building it, short-circuiting with `ANTHROPIC_API_KEY is
  not set — the default agent's first turn would fail. Set it and re-run.` The two
  preflights (`--verify` and the sidebar/`/health`) now say the same thing about the same
  failure. A custom/BYO agent (`-a`/spec) is unchanged — its credentials stay the
  operator's concern and it keeps the full one-real-turn check. Shares the provider-key
  lookup with `/health` via a new `handlers._missing_provider_key(model_name)` helper.

## 0.6.11 - 2026-07-09

### Fixed
- **The headline `langstage-jupyter` launcher died immediately when run as root (gh #64).**
  jupyter_server refuses to boot as root without `--allow-root`, so the primary zero-config
  command exited `1` (after the extension loaded) on the `jupyter/*` Docker images, Binder,
  CI runners, K8s notebook pods, and devcontainers — the exact root environments
  `--serve-check` was hardened for (gh #58). The launch path now mirrors that treatment:
  when `os.geteuid() == 0` and the user hasn't already passed it, it injects `--allow-root`
  (same rationale as #58 — a token-gated, localhost server). A non-root laptop is unchanged,
  and an explicit user `--allow-root` isn't duplicated.

## 0.6.10 - 2026-07-08

### Fixed
- **The launcher now propagates JupyterLab's exit code (gh #62).** `langstage-jupyter` ran
  `jupyter lab` via `subprocess.run(...)` but discarded the return code, so a startup
  failure (port in use, a fatal config error, the root guard) still exited **0** — masking
  the failure from `set -e`, CI steps, systemd, healthchecks, and `langstage-jupyter && …`.
  It now exits with the child's return code.

## 0.6.9 - 2026-07-07

### Fixed
- **The sidebar status no longer shows 🟢 "ready" for an agent that can't actually run a
  turn (gh #60).** Readiness was `agent is not None`, but the bundled default agent's model
  is built lazily — it constructs fine with no `ANTHROPIC_API_KEY` and only fails at the
  first API call — so a common first-run (no key) lit green, then the first message failed
  with a raw provider auth error. Readiness now reflects runnability: the `/health` endpoint
  returns a `ready` flag gated on the agent being a runnable graph **and** (for the default
  agent) its provider key being present, and the sidebar shows a distinct 🟠 `needs_setup`
  state with an actionable tooltip (e.g. "ANTHROPIC_API_KEY is not set — the first turn will
  fail") instead of green. A custom/BYO agent's credentials remain the operator's concern.

### Fixed
- **`--serve-check` now works when running as root — i.e. in CI and Docker, the
  environments it targets (gh #58).** `serve_check()` spawned its `jupyter_server`
  without `--allow-root`, so the server hit Jupyter's root guard and exited before it
  could serve; the spawned server now passes `--ServerApp.allow_root=True` (safe: an
  ephemeral, token-gated, localhost-only smoke server). And when the server exits before
  it is ready, the verdict now includes the server's own last output lines (the real
  cause — a root guard, a port clash, a config error) instead of a bare exit code.

## 0.6.7 - 2026-07-05

### Added
- **`langstage-jupyter --serve-check` — a headless HTTP smoke test of the deployed
  extension (gh #56).** The HTTP counterpart of `--verify`: where `--verify` proves the
  *agent object* completes a turn, `--serve-check` boots the server extension headlessly,
  polls `/langstage-jupyter/health` until the agent is loaded, POSTs one turn to
  `/langstage-jupyter/chat`, and asserts the SSE stream yields a non-empty chunk and
  completes — catching route/registration/handler regressions (e.g. the #53 empty-body
  500) that `--verify` structurally can't. Exits `0`/`1`; defaults to the keyless demo
  agent (CI-safe) and honors `-a` to smoke-test a real agent. `--smoke` is an alias.

### Docs
- Documented the two preflights (`--verify`, `--serve-check`) and the extension's served
  routes (`/<base_url>langstage-jupyter/{health,chat,resume,reload,cancel}`) in the README.

## 0.6.6 - 2026-07-04

### Changed
- **The chat sidebar is now branded "LangStage", not "Deep Agents" (dogfood).** The
  JupyterLab left-rail tab tooltip, launcher entry, and default agent-name fallback all
  said "Deep Agents" (the pre-rename name); they now read "LangStage". Command IDs and
  CSS classes (`deepagents:open-chat`, `.deepagents-*`) are unchanged, so nothing that
  targets them breaks.

### Docs
- Refreshed the README header to a `langstage-jupyter` SVG banner (was a remote
  `cover.png` labelled "DeepAgent Lab", the old name).

### Fixed
- **Empty POST body to `/chat`, `/resume`, `/cancel` returned HTTP 500 instead of
  400 (gh #53).** Jupyter Server's `get_json_body()` returns `None` for an empty
  body (it only raises on *invalid* JSON), so the handlers hit `None.get(...)` →
  unhandled `AttributeError` → 500. All three now guard `data is None` and raise
  `HTTPError(400, "Request body must be a JSON object")`, matching the adjacent
  malformed-input handling. Reachable from a frontend race, a proxy that drops the
  body, or a stray client.

## 0.6.4 - 2026-07-03

### Changed
- **Workspace root now flows through the shared `core.apply_workspace()` /
  `core.workspace_root()` source of truth (ADR 0005).** The extension used to apply
  the workspace via a bespoke dance — a mutable `config.WORKSPACE_ROOT` global,
  manual `os.environ` writes, and `set_root_dir()` mutating that global to re-root —
  which drifted into #45 (pinned root discarded) and #36 (dead re-root). Now
  `agent_wrapper` calls `apply_workspace()` (pinned root at init, else JupyterLab's
  live launch dir on each message) and the default agent reads `workspace_root()` —
  one source the env, the backend, and the rebuilt agent all agree on. Behavior is
  preserved (pinned still wins over the launch dir; re-root still happens on an
  actual change); the published env value is now the *resolved* absolute root.
  Requires `langstage-core>=1.0.7`.


### Added
- **`langstage-jupyter --verify`: preflight the agent with one real turn (ADR 0004).**
  The extension previously had no real readiness check — the `/health` endpoint only
  reports whether the agent object is non-None. `--verify` resolves the same spec the
  extension would run, loads it, and runs ONE real turn through the shared
  `langstage-core` primitive `core.verify()`, exiting **0** if it completed cleanly /
  **non-zero** otherwise (use `--demo` for a keyless check). Catches a missing key /
  broken tool / bad graph before you launch. Requires `langstage-core>=1.0.6`.

## 0.6.2 - 2026-07-03

### Fixed
- **The 0.6.1 wheel bundled a stale labextension reporting v0.6.0 (gh #48).** 0.6.1
  was a Python-only fix, and the build hook skips the labextension rebuild when a
  built copy already exists — so the published wheel shipped the previous release's
  JS bundle (correct behavior, wrong version label). Rebuilt cleanly so the bundled
  labextension version matches the package (verified `0.6.2` in the wheel before
  publish). No functional change to the extension.

## 0.6.1 - 2026-07-02

### Fixed
- **An explicit workspace root was silently discarded (gh #45).** `set_root_dir`
  runs on every chat message and re-rooted the agent (and overwrote
  `LANGSTAGE_WORKSPACE_ROOT`) to JupyterLab's launch dir — clobbering a workspace
  the operator had pinned via `LANGSTAGE_WORKSPACE_ROOT` / legacy
  `DEEPAGENT_WORKSPACE_ROOT` or `workspace.root` in `langstage.toml` (advertised ≠
  honored). A pinned root is now honored: the auto-follow only applies when no
  workspace is pinned. The pinned value is captured at wrapper init (before
  `set_root_dir` can mutate it).

## 0.6.0 - 2026-07-02

### Changed
- **AG-UI is now the chat sidebar's only streaming path (ADR 0003).** The
  built-in event-parser path (`stream_graph_updates`) is gone; `AgentWrapper.execute()`
  always streams through `langstage-core`'s in-process AG-UI adapter, yielding the
  **same** chunk shapes the React frontend already consumes — the UI is unchanged.
  Removed the `LANGSTAGE_JUPYTER_AGUI` opt-in env and the `config.AGUI` toggle
  (they gated a path that no longer exists).
- **Repointed to `langstage-core` 1.0** (the rename of `langgraph-stream-parser`;
  ADR 0003). The AG-UI runtime (`ag-ui-langgraph[fastapi]` + uvicorn, via core's
  `[agui]` extra) moved into **base dependencies**: since AG-UI is the only path,
  a bare `pip install langstage-jupyter` must be able to run a turn. The `[agui]`
  extra is now a redundant no-op alias.

### Fixed
- **Chat replies rendered fragmented under AG-UI.** The frontend accumulated each
  streamed chunk as a separate "intermediate" and overwrote content with the last
  chunk — built for the old path's cumulative per-message chunks. AG-UI streams
  token *deltas*, so a normal reply showed as many grey one-token fragments with
  only the last token as the message body. The stream handler now accumulates
  consecutive same-node deltas into one message (a node/tool break starts a new
  intermediate), so a reply renders as one clean block again — matching the
  pre-AG-UI rendering. (Surfaced by the Galata visual tests.)

### Removed
- The `stream_graph_updates`/`prepare_agent_input` imports and the legacy turn
  path in `execute()`; the `config.AGUI` flag and its env. Inputs are now validated
  before the agent is built, so a bad call fails fast.

## 0.5.9 - 2026-06-27

### Fixed
- **`--show-config` advertised more keys the launcher doesn't honor.** Completing
  the #30 fix: `title` is inherited from the web-app `HostConfig` but read
  nowhere in this stage, and `jupyter_token` / `jupyter_server_url` are
  auto-generated/-detected at startup and overridden by the launcher (a
  user-set `LANGSTAGE_JUPYTER_TOKEN` is silently discarded — pin via the
  standard `JUPYTER_TOKEN`). All three are now dropped from the launcher's
  `--show-config` via `describe(omit_keys=…)`, so it only advertises keys this
  stage actually honors. (Found by the dogfood routine, gh #34.)

## 0.5.8 - 2026-06-26

### Fixed
- **`.env` files were silently ignored at runtime.** `agent.py` and
  `agent_wrapper.py` called a bare `load_dotenv()`, which searches upward from
  the calling module — inside `site-packages` once installed — so a user's
  project `.env` (the documented "create a `.env` file" path, and the whole
  point of `.env.example`) was never found, and every setting in it silently
  fell back to defaults. Both now resolve via `load_dotenv(find_dotenv(usecwd=True))`,
  anchoring `.env` to the launch directory (matching how `langstage.toml` is
  already discovered). Exported shell env vars were unaffected. (Found by the
  dogfood routine, gh #32.)

## 0.5.7 - 2026-06-25

### Fixed
- **`--show-config` advertised `LANGSTAGE_PORT` / `LANGSTAGE_HOST`, which the
  launcher ignores.** Those keys are inherited from the shared `HostConfig`
  (real for the web-app stage), but JupyterLab's port is always the
  auto-detected port or `--port`, and the host is always `localhost`. So
  `--show-config` reported a value and a "source" env var with zero effect —
  teaching a wrong mental model ("I set `LANGSTAGE_PORT` but it didn't apply").
  The two inert rows are now dropped from `--show-config` via core's new
  `describe(omit_keys=…)` (requires `langgraph-stream-parser>=0.6.11`). (Found
  by the dogfood routine, gh #30.)

## 0.5.6 - 2026-06-22

### Fixed
- **JupyterLab → agent workspace hand-off only set the *legacy* env name.**
  `AgentWrapper.set_root_dir()` published the live JupyterLab root as
  `DEEPAGENT_WORKSPACE_ROOT` only, but the README's own custom-agent example
  (and the documented env table) read the canonical `LANGSTAGE_WORKSPACE_ROOT`.
  A user following the docs verbatim got `'.'` instead of their notebook project
  directory. The agent's *read* path was renamed in 0.5.4, but this *write* path
  still published the deprecated name. It now sets both (canonical + legacy).
  (Found by the dogfood routine.)

## 0.5.5 - 2026-06-21

### Fixed
- **`langstage-jupyter --help`** passed straight through to `jupyter lab` and never
  documented the launcher's own flags (`--demo`, `-a/--agent`, `--show-config`,
  `--version`). It now prints a short launcher usage block (ASCII-only, so it can't
  mojibake on a cp1252 console) and points at `jupyter lab --help` for the rest.
- **`--show-config` ignored `-a/--agent` and `--demo`** (it short-circuited before
  parsing them, always reporting `agent_spec=None`). Agent flags are now parsed
  first, so `--show-config` reflects the agent the same invocation would launch.
- **The cell-timeout warning** told users to set the deprecated
  `DEEPAGENT_EXECUTE_TIMEOUT`; it now names the canonical `LANGSTAGE_EXECUTE_TIMEOUT`.

### Docs
- Regenerated `.env.example` with canonical `LANGSTAGE_*` names (it was 100%
  pre-rename `DEEPAGENT_*` and referenced the old `deepagent-lab`/`deepagent-dash`
  identity), aligned to the current default model.

## 0.5.4 - 2026-06-20

### Fixed
- **`langstage.toml` was silently ignored by the default agent (gh #-dogfood).**
  The module-level config constants were resolved with `use_toml=False`, so the
  agent ran on env+defaults while `--show-config` advertised `langstage.toml` as a
  live source. The constants now resolve with TOML on, matching `--show-config`.
- **Canonical `LANGSTAGE_EXECUTE_TIMEOUT` was ignored** (only the deprecated
  `DEEPAGENT_EXECUTE_TIMEOUT` worked). `EXECUTE_TIMEOUT` now comes from the
  resolved `LabConfig` (canonical env + legacy + TOML), and the `get_config()`
  helper checks the canonical `LANGSTAGE_*` name first.
- **Workspace-root env precedence was inverted** — `agent.py` read
  `DEEPAGENT_WORKSPACE_ROOT` directly *before* the resolved config, so the legacy
  name overrode the canonical `LANGSTAGE_WORKSPACE_ROOT`. It now defers to the
  resolved `config.WORKSPACE_ROOT` (canonical wins, legacy warns).
- **Launcher booted the wrong Jupyter (gh #-dogfood).** It shelled out to a bare
  `jupyter` from `PATH`; when another Jupyter preceded the venv on `PATH` (common
  on Windows), the chat extension silently never loaded. It now launches via this
  interpreter (`sys.executable -m jupyterlab`), guaranteeing the env that owns the
  labextension + server-config.
- **`langstage-jupyter --version`** reported JupyterLab's version (it was passed
  through to `jupyter lab`); it now prints this package's version and exits.

## 0.5.3 - 2026-06-18

### Fixed
- **First-run launcher failure on a clean install (gh #24).** `jupyterlab` was pinned
  only in `[build-system].requires`, so `pip install langstage-jupyter` left the user
  without a Lab UI and the headline `langstage-jupyter` launcher died on
  `Jupyter command 'jupyter-lab' not found`. Declared `jupyterlab>=4.0.0,<5` as a runtime
  dependency. The launcher's old `except FileNotFoundError` guard never fired (the
  `jupyter` dispatcher *is* present), so it now pre-checks
  `importlib.util.find_spec("jupyterlab")` and prints an actionable `pip install jupyterlab`
  hint before launching.
- **Default agent name 400'd OpenAI-compatible providers (gh #23).** The shipped default
  `name="Default Agent"` flows into the LLM message `name` field, which OpenAI-compatible
  providers (e.g. via OpenRouter) require to match `^[^\s<|\\/>]+$` — no spaces — so the
  default agent hard-`400`'d on the second turn. Renamed the default to `default-agent`
  and bumped the core pin to `langgraph-stream-parser>=0.6.3`, which slugifies any unsafe
  display name as an upstream backstop for custom agents.

### CI
- The `test` job now installs `jupyterlab` (declared runtime dep) and pins
  `langgraph-stream-parser>=0.6.3` to match pyproject.

## 0.5.2 - 2026-06-16

### Changed
- Modernized the `langgraph-stream-parser` pin `>=0.3,<0.5` -> `>=0.6,<0.7` (and the
  `[agui]` extra) — it was several majors behind the rest of the family. CI now installs
  the package from pyproject for that dependency instead of a hardcoded stale range.


## 0.5.1 - 2026-06-16

### Fixed
- Declare previously-undeclared runtime dependencies that `langstage_jupyter/agent.py`
  imports at module top level — `langchain`, `requests`, `nbformat`, `jupyter_client`,
  `tornado`. They were only present transitively (langchain via deepagents, etc.), so a
  fresh `pip install langstage-jupyter` could `ModuleNotFoundError` on those paths. Found
  by rolling the family's minimal-install CI guard.

### CI
- Added a `minimal-install` job (install with no extras + deep import smoke incl. agent.py).


All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.5.0] - 2026-06-14

### Added

- Adopt AG-UI: widen the langgraph-stream-parser ceiling to `<0.5` and add an `[agui]` extra so this surface's agent can be served over AG-UI via `langstage-agui`. Additive; no runtime changes.

## [0.4.0] - 2026-06-12

**deepagent-lab is now `langstage-jupyter`** — the JupyterLab stage of the LangStage family ("every stage for your LangGraph agent").

### Changed

- Distribution `deepagent-lab` → **`langstage-jupyter`**; module `deepagent_lab` → **`langstage_jupyter`**; npm/labextension name `langstage-jupyter`. A deprecated alias package keeps `import deepagent_lab` working with a `DeprecationWarning`; the `deepagent-lab` launcher command remains as an alias of `langstage-jupyter`.
- Canonical config vocabulary via langgraph-stream-parser 0.3: `LANGSTAGE_*` env vars (`LANGSTAGE_AGENT_SPEC`, `LANGSTAGE_JUPYTER_SERVER_URL`, `LANGSTAGE_JUPYTER_TOKEN`, ...), project `langstage.toml`, global `~/.langstage/config.toml`. The full legacy `DEEPAGENT_*` / `deepagents.toml` vocabulary still resolves; the launcher exports both spellings so mixed old/new installs keep working.
- Parser pinned `>=0.3,<0.4`.

## [0.3.0] - 2026-06-10

### Added

- **`deepagent-lab -a/--agent <spec>`** — pick the agent straight from the launcher (`-a x`, `--agent x`, `--agent=x`). The launcher extracts the flag before passing the remaining args to `jupyter lab` and exports `DEEPAGENT_AGENT_SPEC` for the sidebar extension.
- **`deepagent-lab --demo`** — launch with the shared keyless echo agent (`langgraph_stream_parser.demo.stub:graph`): the whole extension runs with no API key.
- README: *One agent, every surface* family table + launcher flag docs.

### Changed

- `langgraph-stream-parser` pinned `>=0.2.2,<0.3` (the release that ships the demo stub).

## [0.2.1] - 2026-06-04

### Fixed
- **Chat sidebar now honors JupyterLab's light/dark theme.** It previously hardcoded a light palette and stayed light in dark mode (a jarring light island). The `--da-*` design tokens now resolve from JupyterLab's `--jp-*` theme variables (with light fallbacks).

### Changed
- **Design-coherence pass on the sidebar** to feel native to JupyterLab: flattened the styling (removed gradients, drop-shadows, hover transforms, and the infinite status-dot pulse), unified the rounding scale (anchored on `--jp-border-radius`), aligned fonts to `--jp-ui-font-size*` / `--jp-ui-font-family` and raised the smallest size from 10px to 11px, and themed the approval/interrupt alert off `--jp-warn-*` instead of hardcoded amber.

### Added
- Visual-regression gate (Galata) for the chat sidebar in light + dark, guarding the styling against regressions. Dev-only — not part of the published package.

## [0.2.0] - 2026-06-02

### Changed
- **Shared streaming runtime.** Streaming now routes through `langgraph-stream-parser` (typed events + `stream_graph_updates`); the in-tree parser was removed. New dependency: `langgraph-stream-parser>=0.2,<0.3`.
- **Shared config layer.** `LabConfig` subclasses the shared `HostConfig` and resolves through `defaults < deepagents.toml < DEEPAGENT_* env < overrides`, adding **`deepagents.toml`** support. `DEEPAGENT_AGENT_SPEC` is the canonical agent selector.
- Default model bumped to `claude-sonnet-4-6`.

### Fixed
- **`insert_code_cell` arg mismatch.** The system prompt documented a `position` argument, but the real parameter is `cell_idx` — models calling the documented name hit a `TypeError`.
- **`execute_cell` silent truncation.** The iopub poll used a bare `except:` with a 5s per-message timeout, so long-running cells returned partial output as if they had finished. Replaced with a total-time budget (`DEEPAGENT_EXECUTE_TIMEOUT`, default 300s) that polls until the kernel reports idle and surfaces timeouts explicitly in the returned text.
- **`MODEL_TEMPERATURE` ignored.** It was read from config but never passed to the model. The agent now builds a configured model via `init_chat_model` before handing it to `create_deep_agent`.

### Added
- Galata (Playwright) UI smoke test for the chat sidebar, plus a CI workflow. Runs against a model-free stub agent, so it needs no API key. Dev-only — not part of the published package.

## [0.1.4] - 2025-12-26

### Added
- **Zero-Configuration Launcher**: New `deepagent-lab` command that automatically configures Jupyter server settings
  - Auto-detects available ports using socket programming
  - Generates secure authentication tokens with `secrets.token_urlsafe(32)`
  - Sets `DEEPAGENT_JUPYTER_SERVER_URL` and `DEEPAGENT_JUPYTER_TOKEN` environment variables automatically
  - Supports all `jupyter lab` arguments (e.g., `--no-browser`, `--port`)
  - See [JUPYTER_AUTO_CONFIG.md](JUPYTER_AUTO_CONFIG.md) for details

- **Dynamic Agent Name Display**: Chat interface now displays custom agent names
  - Reads the `name` attribute from agent objects
  - Updates dynamically when agents are switched via `DEEPAGENT_AGENT_SPEC`
  - Falls back to "Deep Agents" if no name is set

- **Custom Logo Integration**: Extension now uses custom DeepAgent Lab logo
  - Theme-aware SVG icon in sidebar and command palette
  - Centralized icon definitions in `src/icons.ts`
  - Professional branding throughout the interface

### Changed
- **Improved README**: Completely restructured documentation
  - Launcher command featured as recommended approach
  - Manual configuration shown as alternative method
  - Dedicated "Using Custom Agents" section with clear examples
  - Simplified Quick Start instructions
  - Enhanced environment variables reference table

- **Icon-Only Sidebar Tab**: Cleaner sidebar appearance
  - Removed label text from sidebar tab (icon only)
  - Moved extension to bottom of sidebar for better organization
  - Agent name still displayed in chat window header
  - Tooltip shows "Deep Agents" on hover

### Technical Details
- Added `[project.scripts]` entry point in `pyproject.toml` for launcher command
- Created `deepagent_lab/launcher.py` with port detection and token generation
- Modified health check endpoint to return agent name when available
- Updated chat widget to display dynamic agent names
- Removed obsolete auto-configuration code from extension initialization

## [0.1.3] - 2025-12-14

### Added
- **LangGraph Utilities Module**: New `langgraph_utils.py` providing helper functions for LangGraph integration
  - Utility functions for agent state management and graph operations
  - Enhanced agent execution framework with better LangGraph support

### Changed
- **Improved Chat Message Styling**: Enhanced message content styling for better readability
  - Clearer visual hierarchy and structure
  - More responsive and polished UI design
  - Better spacing and typography for message content

- **Refactored Interrupt Handling**: Improved interrupt mechanism for human-in-the-loop interactions
  - More reliable interrupt processing
  - Better clarity in interrupt flow
  - Enhanced responsiveness during agent execution

- **Enhanced Notebook Cell Operations**: Updated to use Jupyter Server API for saving changes
  - Direct integration with Jupyter Server API for cell modifications
  - More reliable cell save operations
  - Better notebook state management

- **Agent Execution Refactoring**: Streamlined agent execution logic in `agent_wrapper.py`
  - Cleaner execution flow leveraging LangGraph utilities
  - Improved error handling and state management
  - Better integration with LangGraph graph structures

### Fixed
- Improved stability and reliability of notebook cell operations

## [0.1.2] - 2025-11-29

### Added
- **Centralized Configuration System**: New `config.py` module with `get_config()` function for hierarchical environment variable support
  - All configuration now uses `DEEPAGENT_` prefix (not `DEEPAGENT_LAB_`)
  - Full compatibility with [deepagent-dash](https://github.com/dkedar7/deepagent-dash)
  - Agents can be shared between deepagent-lab and deepagent-dash seamlessly

- **File Path Agent Loading**: Enhanced agent loading to support both module paths and file paths
  - `DEEPAGENT_AGENT_SPEC` environment variable in format `"module_or_file:variable"`
  - Support for relative paths (`./my_agent.py:agent`)
  - Support for absolute paths (`/path/to/agent.py:graph`)
  - Automatic detection of file vs module paths

- **Dynamic Workspace Configuration**: Workspace root now configurable via `DEEPAGENT_WORKSPACE_ROOT`
  - Automatic workspace discovery for agents
  - Environment variable set by extension for agent access
  - Dynamic workspace path resolution

### Changed
- **Standardized Environment Variables**: All variables now use `DEEPAGENT_` prefix for cross-library compatibility
  - `DEEPAGENT_AGENT_SPEC` replaces previous agent configuration
  - `DEEPAGENT_JUPYTER_SERVER_URL` for Jupyter server connection
  - `DEEPAGENT_JUPYTER_TOKEN` for authentication
  - `DEEPAGENT_MODEL_NAME` and `DEEPAGENT_MODEL_TEMPERATURE` for model configuration
  - `DEEPAGENT_VIRTUAL_MODE` for FilesystemBackend safety
  - `DEEPAGENT_WORKSPACE_ROOT` for dynamic workspace paths

- **Enhanced Security**: Updated default Jupyter token from `"12345"` to cryptographically secure random value
  - `.env.example` includes command to generate secure tokens: `python3 -c "import secrets; print(secrets.token_hex(16))"`
  - Default token: `8e2121e58cd3f9e13fc05fc020955c6e`

- **Streamlined Documentation**: Updated README.md with clearer, more concise instructions
  - Emphasized critical Jupyter server configuration requirements
  - Added environment variables reference table
  - Highlighted agent portability between deepagent-lab and deepagent-dash
  - Removed verbose sections to focus on essential information

- **Agent Initialization**: Updated `agent_wrapper.py` with improved loading mechanisms
  - Smart detection of file paths vs module paths
  - Support for `importlib.util` for file-based loading
  - Workspace root environment variable propagation

### Removed
- **Unused Environment Variables**: Removed `MODEL_MAX_TOKENS` and `LOG_LEVEL` (were defined but never used)

### Fixed
- **Jupyter Configuration**: Corrected Quick Start documentation to use hardcoded values matching `.env.example`
  - Fixed incorrect reference to non-existent `DEEPAGENT_JUPYTER_PORT` variable
  - Updated jupyter lab command with correct port and token values

## [0.1.1] - 2025-11-19

### Added
- **Stop Execution Button**: Added ability to cancel ongoing agent execution with a red stop button that replaces the send button during processing
  - Backend cancellation endpoint (`/cancel`) with thread-safe execution tracking
  - Graceful cancellation between streaming chunks
  - User feedback when execution is cancelled

- **Multi-line Input Support**: Input box now supports multiple lines for longer messages
  - Enter key sends message
  - Shift+Enter creates new line
  - Manual vertical resizing with drag handle
  - Auto-constrained between 40px and 200px height

- **Non-blocking Execution**: Agent operations now run in thread pool to keep Jupyter responsive
  - Notebooks remain interactive while agent is working
  - No UI freezing during long-running operations
  - Thread pool with 4 max workers for concurrent operations

### Changed
- Professional UI redesign with light color palette
  - Blue gradient send button with hover effects
  - Red gradient stop button with professional styling
  - Refined shadows, borders, and spacing throughout
  - System messages now left-aligned with subtle gray styling

- Improved markdown rendering with compact spacing
  - Reduced paragraph padding to 0.1em vertical
  - Tighter line height for efficient reading
  - Better typography consistency

### Fixed
- Fixed raw tool call dictionaries appearing in chat output
- Fixed todo list parsing to handle Python-style single quotes using `ast.literal_eval()`
- Fixed todo list display issues after content filtering

## [0.1.0] - 2025-11-17

### Added
- Initial release
- JupyterLab extension with chat interface
- DeepAgents integration
- Real-time streaming responses
- Tool call visualization
- Todo list tracking
- Human-in-the-loop interrupts
- Context awareness (current directory and focused widget)
