import { expect, IJupyterLabPageFixture, test } from '@jupyterlab/galata';

// The sidebar's /chat and /resume requests. They go through ServerConnection, which
// adds a cache-busting query (`?<time>`), so match with or without one.
const CHAT_URL = /\/langstage-jupyter\/chat(\?|$)/;
const RESUME_URL = /\/langstage-jupyter\/resume(\?|$)/;

/** Serve `frames` as the SSE body of the requests matching `url`. */
async function stubStream(page: IJupyterLabPageFixture, url: RegExp, frames: any[]) {
  await page.route(url, route =>
    route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: frames.map(f => `data: ${JSON.stringify(f)}\n\n`).join('')
    })
  );
}

/** Open the sidebar, wait for the agent, and send `text`. */
async function sendInHealthyChat(page: IJupyterLabPageFixture, text: string) {
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('deepagents:open-chat')
  );
  await expect(page.locator('.deepagents-status-healthy')).toBeVisible({
    timeout: 30_000
  });
  await page.locator('.deepagents-chat-input').fill(text);
  await page.locator('.deepagents-send-button').click();
}

/**
 * Smoke test: open the LangStage chat sidebar, confirm it connects to the
 * (stub) agent, send a message, and verify the streamed reply renders.
 *
 * The backend agent is the model-free stub (see stub_agent.py), so this runs
 * deterministically with no API key.
 */
test('chat sidebar connects to the agent and renders a reply', async ({
  page
}) => {
  // The extension activates on startup and registers an "open chat" command.
  await page.waitForCondition(
    async () =>
      await page.evaluate(() =>
        Boolean(
          (window as any).jupyterapp?.commands?.hasCommand(
            'deepagents:open-chat'
          )
        )
      )
  );
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('deepagents:open-chat')
  );

  const chat = page.locator('.deepagents-chat-container');
  await expect(chat).toBeVisible();

  // Health check fires ~2s after mount; wait for the "healthy" indicator.
  await expect(page.locator('.deepagents-status-healthy')).toBeVisible({
    timeout: 30_000
  });

  // Send a message.
  const input = page.locator('.deepagents-chat-input');
  await input.fill('ping');
  await page.locator('.deepagents-send-button').click();

  // User message echoed into the transcript.
  await expect(
    page.locator('.deepagents-message-user').filter({ hasText: 'ping' })
  ).toBeVisible();

  // Stub agent replies "stub reply: ping".
  await expect(
    page
      .locator('.deepagents-message-assistant')
      .filter({ hasText: 'stub reply: ping' })
  ).toBeVisible({ timeout: 30_000 });
});

// ── gh #225: a multi-line user message keeps its line breaks ────────────────────
//
// Shift+Enter puts line breaks in the message, and it is sent with them. The YOU
// bubble used to collapse them (and leading spaces) into one run-on paragraph.

test('a multi-line user message keeps its line breaks and indentation', async ({
  page
}) => {
  const lines = [
    'Why does this fail?',
    'Traceback (most recent call last):',
    '  File "<stdin>", line 1, in <module>',
    "KeyError: 'Oct'"
  ];
  await sendInHealthyChat(page, lines.join('\n'));

  // innerText is what's on screen: collapsed white-space reads as one line.
  const bubble = page
    .locator('.deepagents-message-user .deepagents-message-content')
    .filter({ hasText: 'Why does this fail?' });
  await expect(bubble).toBeVisible();
  expect((await bubble.innerText()).trim()).toBe(lines.join('\n'));
});

// ── gh #227: math in a reply is typeset, and nothing else is rewritten ───────────
//
// Rendered as plain markdown, `\(` and `\[` are backslash escapes, so a real
// model's `\( 17 + 25 \)` showed as `( 17 + 25 )` and nothing was typeset. Now
// JupyterLab's own MathJax (what notebook markdown cells use) typesets each formula.

test('math in a reply is typeset with JupyterLab MathJax; prices and citations stay text', async ({
  page
}) => {
  const reply = String.raw`The result of \( 17 + 25 \) is \( 42 \). Variance: \[ \sigma^2 = \frac{1}{n}\sum_i (x_i - \bar{x})^2 \] and $$E = mc^2$$. It costs $5 and $10, see \[1\]. Hostile: \( \href{javascript:alert(1)}{x} \)`;
  await stubStream(page, CHAT_URL, [
    { status: 'streaming', chunk: reply, node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'hi');

  const bubble = page
    .locator('.deepagents-message-assistant .deepagents-message-content')
    .filter({ hasText: 'The result of' });
  await expect(bubble).toBeVisible({ timeout: 15_000 });

  // Five formulas: two inline, \[ \], $$ $$, and the hostile one. A single $ is never math.
  await expect(bubble.locator('mjx-container')).toHaveCount(5, { timeout: 30_000 });
  await expect(bubble.locator('.math-wrap-display mjx-container')).toHaveCount(2);

  const shown = await bubble.innerText();
  expect(shown).not.toContain('( 17 + 25 )');
  expect(shown).toContain('It costs $5 and $10');
  expect(shown).toContain(String.raw`\[1\]`); // a citation keeps its backslashes

  // Untrusted TeX can't make a live javascript: link.
  expect(
    await bubble.evaluate(el =>
      Array.from(el.querySelectorAll('[href]')).filter(a =>
        (a.getAttribute('href') || '').trim().toLowerCase().startsWith('javascript')
      ).length
    )
  ).toBe(0);
});

// ── gh #229: a markdown table is a table, and a wide one scrolls ─────────────────

test('a table in a reply renders, and a wide one scrolls inside the message', async ({ page }) => {
  const cols = Array.from({ length: 12 }, (_, i) => `measurement_${i}`);
  const row = (cells: string[]) => `| ${cells.join(' | ')} |`;
  const reply = [row(cols), row(cols.map(() => '---')), row(cols.map(() => '1'))].join('\n');
  await stubStream(page, CHAT_URL, [
    { status: 'streaming', chunk: reply, node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'hi');

  const scroller = page.locator('.deepagents-message-assistant .deepagents-table-scroll');
  await expect(scroller.locator('th')).toHaveCount(12, { timeout: 15_000 });
  const [inner, outer] = await scroller.evaluate(el => [el.scrollWidth, el.clientWidth]);
  expect(inner).toBeGreaterThan(outer);
  // The message itself does not grow past the sidebar.
  const overflow = await page
    .locator('.deepagents-chat-messages')
    .evaluate(el => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
});

// ── gh #160: an open notebook tab follows what the agent writes ─────────────────
//
// When an agent tool writes a notebook that is open in a tab, the tab must reload
// it. Before, the tab kept its pre-agent model and its next save wrote that stale
// copy back over the agent's cells and outputs.
//
// The /chat stream is stubbed with the frames a real `insert_code_cell` turn emits
// (tool_calls, then tool_result, then complete). The "agent's write" is a
// contents-API save, which is exactly what the notebook tools do.

const AGENT_TEXT = 'written by the agent';

async function saveNotebook(page: IJupyterLabPageFixture, path: string, cells: any[]) {
  await page.evaluate(
    async ([notebookPath, notebookCells]) => {
      await (window as any).jupyterapp.serviceManager.contents.save(notebookPath, {
        type: 'notebook',
        format: 'json',
        content: {
          cells: notebookCells,
          // A kernelspec, so opening the notebook doesn't raise "Select Kernel".
          metadata: {
            kernelspec: {
              name: 'python3',
              display_name: 'Python 3',
              language: 'python'
            }
          },
          nbformat: 4,
          nbformat_minor: 4
        }
      });
    },
    [path, cells] as [string, any[]]
  );
}

const currentModelDirty = (page: IJupyterLabPageFixture) =>
  page.evaluate(() =>
    Boolean((window as any).jupyterapp.shell.currentWidget?.context?.model?.dirty)
  );

/** Whether the open tab for `path` has unsaved changes (null if none is open). */
const tabDirty = (page: IJupyterLabPageFixture, path: string) =>
  page.evaluate(notebookPath => {
    for (const widget of Array.from((window as any).jupyterapp.shell.widgets('main'))) {
      const context = (widget as any).context;
      if (context?.path === notebookPath) {
        return Boolean(context.model?.dirty);
      }
    }
    return null;
  }, path);

/** Open `path` like a user would, and save it once its kernel is up. */
async function openSavedNotebook(
  page: IJupyterLabPageFixture,
  path: string,
  cells: any[] = []
) {
  await saveNotebook(page, path, cells);
  await page.evaluate(
    notebookPath =>
      (window as any).jupyterapp.commands.execute('docmanager:open', {
        path: notebookPath
      }),
    path
  );
  await expect(page.locator('.jp-NotebookPanel')).toBeVisible();
  // Starting the kernel rewrites kernelspec/language_info metadata, which marks the
  // tab dirty. A user's notebook has been saved since, so save once it is idle.
  await page.waitForCondition(() =>
    page.evaluate(
      () =>
        (window as any).jupyterapp.shell.currentWidget?.sessionContext?.session
          ?.kernel?.status === 'idle'
    )
  );
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('docmanager:save')
  );
  await page.waitForCondition(async () => !(await currentModelDirty(page)));
}

/**
 * The sidebar sends a turn; during it the agent writes `path` and the sidebar
 * receives that tool call's frames. The write happens once the /chat request
 * arrives, as a real tool's does, so it comes after the sidebar's own save of the
 * open notebooks (gh #207). `duringTurn` runs then too, before the write: what the
 * user does while the agent works.
 */
async function runAgentWrite(
  page: IJupyterLabPageFixture,
  path: string,
  duringTurn?: () => Promise<void>,
  toolPath: string = path,
  written?: any[]
) {
  const frames = [
    {
      status: 'streaming',
      tool_calls: [
        {
          id: 'call-1',
          name: 'insert_code_cell',
          args: { code: `print('${AGENT_TEXT}')`, notebook_path: toolPath }
        }
      ]
    },
    {
      status: 'streaming',
      tool_result: `Inserted code cell at index 0 in ${path}`,
      id: 'call-1',
      name: 'insert_code_cell',
      tool_status: 'success'
    },
    // Then it runs the cell, a second write to the same notebook.
    {
      status: 'streaming',
      tool_calls: [
        { id: 'call-2', name: 'execute_cell', args: { cell_index: 0, notebook_path: toolPath } }
      ]
    },
    {
      status: 'streaming',
      tool_result: AGENT_TEXT,
      id: 'call-2',
      name: 'execute_cell',
      tool_status: 'success'
    },
    { status: 'streaming', chunk: 'Done.', node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ];
  await page.route(CHAT_URL, async route => {
    if (duringTurn) {
      await duringTurn();
    }
    await saveNotebook(page, path, written ?? [
      {
        cell_type: 'code',
        source: `print('${AGENT_TEXT}')`,
        metadata: {},
        execution_count: 1,
        outputs: [{ output_type: 'stream', name: 'stdout', text: `${AGENT_TEXT}\n` }]
      }
    ]);
    await route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: frames.map(f => `data: ${JSON.stringify(f)}\n\n`).join('')
    });
  });
  await sendInHealthyChat(page, 'add a cell');
  await expect(
    page.locator('.deepagents-message-assistant').filter({ hasText: 'Done.' })
  ).toBeVisible({ timeout: 15_000 });
}

const agentCell = (page: IJupyterLabPageFixture) =>
  page.locator('.jp-NotebookPanel .jp-Cell').filter({ hasText: AGENT_TEXT });

test('an open notebook reloads after an agent tool writes it', async ({
  page
}) => {
  // At the server root: the path the notebook tools pass is root-relative too.
  const path = `agent-write-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path);

  await runAgentWrite(page, path);

  await expect(agentCell(page)).toHaveCount(1, { timeout: 15_000 });
  await expect(
    page.locator('.jp-NotebookPanel .jp-OutputArea-output', { hasText: AGENT_TEXT })
  ).toBeVisible();
});

// gh #235: the reload made cell 0 active, so the next message's "Active cell" line
// pointed the agent at the wrong cell.
test('the active cell stays put when the agent edits the open notebook', async ({
  page
}) => {
  const path = `agent-active-${Date.now()}.ipynb`;
  const code = (source: string) => ({
    cell_type: 'code',
    source,
    metadata: {},
    execution_count: null,
    outputs: []
  });
  await openSavedNotebook(page, path, [code('a = 1'), code('b = 2'), code('c = 3')]);
  await page.evaluate(() => {
    (window as any).jupyterapp.shell.currentWidget.content.activeCellIndex = 2;
  });

  await runAgentWrite(page, path, undefined, path, [
    code('a = 1'),
    code('b = 2'),
    code(`c = 3  # ${AGENT_TEXT}`)
  ]);

  await expect(agentCell(page)).toHaveCount(1, { timeout: 15_000 });
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as any).jupyterapp.shell.currentWidget.content.activeCellIndex
      )
    )
    .toBe(2);
});

// gh #211: the notebook tools accept other spellings of the same notebook
// (`./a.ipynb` since #187, an absolute path inside the serving root since #203),
// and the open tab must reload for those too.
test('an open notebook reloads when the agent spells its path ./name', async ({
  page
}) => {
  const path = `agent-write-dot-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path);

  await runAgentWrite(page, path, undefined, `./${path}`);

  await expect(agentCell(page)).toHaveCount(1, { timeout: 15_000 });
});

test('an open notebook reloads when the agent uses its absolute path', async ({
  page
}) => {
  const path = `agent-write-abs-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path);
  const root: string = await page.evaluate(async () => {
    const response = await fetch('/langstage-jupyter/health');
    return (await response.json()).serving_root;
  });
  const sep = root.includes('\\') ? '\\' : '/';
  const absolute = `${root.replace(/[\\/]+$/, '')}${sep}${path}`;

  await runAgentWrite(page, path, undefined, absolute);

  await expect(agentCell(page)).toHaveCount(1, { timeout: 15_000 });
});

test('a tab with unsaved changes is not reloaded, and the user is told', async ({
  page
}) => {
  const path = `agent-write-dirty-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path);
  // Open tabs are saved before the turn (gh #207), so the tab can only have unsaved
  // changes the agent's write would clobber if the user edits it during the turn.
  await runAgentWrite(page, path, async () => {
    await page.evaluate(() =>
      (window as any).jupyterapp.commands.execute('notebook:insert-cell-below')
    );
    await page.waitForCondition(() => currentModelDirty(page));
  });

  const note = page
    .locator('.deepagents-message-system')
    .filter({ hasText: 'unsaved changes' });
  await expect(note).toBeVisible({ timeout: 15_000 });
  // It names the way to keep both sides, once per turn however many tools wrote (gh #238).
  await expect(note).toContainText('install jupyter-collaboration');
  await expect(note).toHaveCount(1);
  expect(await tabDirty(page, path)).toBe(true);
});

// ── gh #207: open notebooks are saved before a turn ──────────────────────────────
//
// The notebook tools read a notebook through the contents API, so they see it as
// last saved. A run the user had just done sat in the dirty tab until autosave (two
// minutes), so `read_cell_outputs` answered "no saved outputs" to "why did cell 0 fail?".

test('the focused notebook is saved before a turn, with the error it just raised', async ({
  page
}) => {
  const path = `save-before-turn-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path, [
    {
      cell_type: 'code',
      source: "sales = {'Jul': 120}\nsales['revenue']",
      metadata: {},
      execution_count: null,
      outputs: []
    }
  ]);
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('notebook:run-cell')
  );
  await expect(
    page.locator('.jp-NotebookPanel .jp-OutputArea-output', { hasText: 'KeyError' })
  ).toBeVisible({ timeout: 30_000 });
  await page.waitForCondition(() => currentModelDirty(page));

  await stubStream(page, CHAT_URL, [
    { status: 'streaming', chunk: 'Looking.', node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'why did cell 0 fail?');
  await expect(
    page.locator('.deepagents-message-assistant').filter({ hasText: 'Looking.' })
  ).toBeVisible({ timeout: 15_000 });

  // What the notebook tools read: the saved copy now holds the traceback.
  const saved = await page.evaluate(
    async notebookPath =>
      (await (window as any).jupyterapp.serviceManager.contents.get(notebookPath))
        .content,
    path
  );
  const errors = saved.cells[0].outputs.filter((o: any) => o.output_type === 'error');
  expect(errors.map((o: any) => o.ename)).toEqual(['KeyError']);
  expect(await currentModelDirty(page)).toBe(false);
});

test('a focused tab with unsaved changes is saved first, so the agent write reloads it', async ({
  page
}) => {
  const path = `agent-write-focused-dirty-${Date.now()}.ipynb`;
  await openSavedNotebook(page, path);
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('notebook:insert-cell-below')
  );
  await page.waitForCondition(() => currentModelDirty(page));

  await runAgentWrite(page, path);

  await expect(agentCell(page)).toHaveCount(1, { timeout: 15_000 });
  await expect(
    page.locator('.deepagents-message-system').filter({ hasText: 'unsaved changes' })
  ).toHaveCount(0);
});

test('a notebook in another tab is saved too, with the error it just raised', async ({
  page
}) => {
  const stamp = Date.now();
  const failing = `save-unfocused-${stamp}.ipynb`;
  const other = `save-unfocused-other-${stamp}.ipynb`;
  await openSavedNotebook(page, failing, [
    {
      cell_type: 'code',
      source: "sales = {'Jul': 120}\nsales['revenue']",
      metadata: {},
      execution_count: null,
      outputs: []
    }
  ]);
  await page.evaluate(() =>
    (window as any).jupyterapp.commands.execute('notebook:run-cell')
  );
  await expect(
    page.locator('.jp-NotebookPanel .jp-OutputArea-output', { hasText: 'KeyError' })
  ).toBeVisible({ timeout: 30_000 });
  await page.waitForCondition(() => currentModelDirty(page));

  // The user moves on to another notebook before asking. (Opened by hand:
  // openSavedNotebook expects a single notebook panel.)
  await saveNotebook(page, other, []);
  await page.evaluate(
    notebookPath =>
      (window as any).jupyterapp.commands.execute('docmanager:open', {
        path: notebookPath
      }),
    other
  );
  await page.waitForCondition(() =>
    page.evaluate(
      notebookPath =>
        (window as any).jupyterapp.shell.currentWidget?.context?.path === notebookPath,
      other
    )
  );
  expect(await tabDirty(page, failing)).toBe(true);

  await stubStream(page, CHAT_URL, [
    { status: 'streaming', chunk: 'Looking.', node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'why did the sales cell fail?');
  await expect(
    page.locator('.deepagents-message-assistant').filter({ hasText: 'Looking.' })
  ).toBeVisible({ timeout: 15_000 });

  // What the notebook tools read: the saved copy of the unfocused tab holds the traceback.
  const saved = await page.evaluate(
    async notebookPath =>
      (await (window as any).jupyterapp.serviceManager.contents.get(notebookPath))
        .content,
    failing
  );
  const errors = saved.cells[0].outputs.filter((o: any) => o.output_type === 'error');
  expect(errors.map((o: any) => o.ename)).toEqual(['KeyError']);
  expect(await tabDirty(page, failing)).toBe(false);
});

// ── gh #168: the approval card names the action for every interrupt shape ────────
//
// The card read `action_requests[0].tool`, which no langstage-core shape sets, so it
// showed an empty "Tool:" (e.g. the demo-tools agent's `ask_user`). The /chat stream
// is stubbed with the interrupt frame core emits for each request shape.

const INTERRUPT_SHAPES: Array<[string, Record<string, unknown>, string]> = [
  [
    'HumanInterrupt list (demo tools ask_user)',
    { action: 'ask_user', args: { question: 'What should I call you?' } },
    'ask_user'
  ],
  [
    'HITL middleware',
    { name: 'write_file', args: { path: 'a.txt' }, description: 'Write a.txt' },
    'write_file'
  ],
  [
    'nested single interrupt',
    { action_request: { action: 'confirm', args: {} }, description: 'Proceed?' },
    'confirm'
  ]
];

for (const [label, request, expected] of INTERRUPT_SHAPES) {
  test(`approval card names the action: ${label}`, async ({ page }) => {
    const frames = [
      {
        status: 'interrupt',
        interrupt: {
          action_requests: [request],
          review_configs: [],
          allowed_decisions: ['respond', 'approve']
        }
      },
      { status: 'complete', outcome: 'interrupted' }
    ];
    await stubStream(page, CHAT_URL, frames);
    await sendInHealthyChat(page, 'ask me');

    const card = page.locator('.deepagents-interrupt');
    await expect(card).toBeVisible({ timeout: 15_000 });
    await expect(card.locator('.deepagents-interrupt-description strong')).toHaveText(
      expected
    );
    await expect(card.locator('.deepagents-approve-btn')).toBeVisible();
  });
}

// ── langstage#196: the sidebar shows the model's reasoning ──────────────────────────
//
// The SSE loop handled only tool_calls, todo_list and chunk, so `reasoning` frames were
// dropped. They now accumulate into a collapsed "Thinking" block above the answer.

test('reasoning streams into a collapsed Thinking block above the answer', async ({
  page
}) => {
  await stubStream(page, CHAT_URL, [
    { status: 'streaming', reasoning: 'Let me reason about this step by step. ', node: 'agent' },
    { status: 'streaming', reasoning: 'The demo streams this as a reasoning frame.', node: 'agent' },
    { status: 'streaming', chunk: 'Done reasoning.', node: 'agent', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'think about it');

  const message = page
    .locator('.deepagents-message-assistant')
    .filter({ hasText: 'Done reasoning.' });
  await expect(message).toBeVisible({ timeout: 15_000 });
  const thinking = message.locator('details.deepagents-reasoning');
  await expect(thinking).toHaveCount(1);
  await expect(thinking.locator('summary')).toHaveText('Thinking');
  // Collapsed, and above the answer.
  expect(await thinking.evaluate(d => (d as HTMLDetailsElement).open)).toBe(false);
  await expect(thinking.locator('.deepagents-reasoning-content')).toBeHidden();
  expect(
    await message.evaluate(el => {
      const block = el.querySelector('.deepagents-reasoning')!;
      const answer = el.querySelector('.deepagents-message-content > p')!;
      return Boolean(
        block.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING
      );
    })
  ).toBe(true);

  await thinking.locator('summary').click();
  await expect(thinking.locator('.deepagents-reasoning-content')).toHaveText(
    'Let me reason about this step by step. The demo streams this as a reasoning frame.'
  );
});

// ── gh #170: a failed request shows an error, not an empty turn ─────────────────────

test('a failed chat request shows its status', async ({ page }) => {
  await page.route(CHAT_URL, route =>
    route.fulfill({
      status: 403,
      headers: { 'Content-Type': 'text/html' },
      body: '<html><title>403: Forbidden</title></html>'
    })
  );
  await sendInHealthyChat(page, 'hello');

  await expect(
    page
      .locator('.deepagents-message-error')
      .filter({ hasText: 'Chat request failed: 403' })
  ).toBeVisible({ timeout: 15_000 });
});

test('a failed resume request shows its status', async ({ page }) => {
  await stubStream(page, CHAT_URL, [
    {
      status: 'interrupt',
      interrupt: {
        action_requests: [{ action: 'ask_user', args: {} }],
        allowed_decisions: ['respond', 'approve']
      }
    },
    { status: 'complete', outcome: 'interrupted' }
  ]);
  await page.route(RESUME_URL, route =>
    route.fulfill({
      status: 500,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: 'agent crashed' })
    })
  );
  await sendInHealthyChat(page, 'ask me');
  await page.locator('.deepagents-approve-btn').click();

  await expect(
    page
      .locator('.deepagents-message-error')
      .filter({ hasText: 'Resume request failed: 500' })
      .filter({ hasText: 'agent crashed' })
  ).toBeVisible({ timeout: 15_000 });
});

// ── gh #173: the card shows the question and can answer it ──────────────────────────
//
// The card offered only approve/reject/edit and never showed the question, so an agent
// asking the user something (allowed_decisions includes `respond`) couldn't be answered.

const askInterrupt = (allowed: string[], request: unknown = {
  action: 'ask_user',
  args: { question: 'What should I call you?' }
}) => [
  {
    status: 'interrupt',
    interrupt: { action_requests: [request], review_configs: [], allowed_decisions: allowed }
  },
  { status: 'complete', outcome: 'interrupted' }
];

test('the card shows the question and sends a respond decision', async ({ page }) => {
  await stubStream(page, CHAT_URL, askInterrupt(['respond', 'approve']));
  const resumeBodies: any[] = [];
  await page.route(RESUME_URL, route => {
    resumeBodies.push(route.request().postDataJSON());
    return route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: [
        { status: 'streaming', chunk: 'Nice to meet you, Kedar.', node: 'agent', message_id: 'm2' },
        { status: 'complete', outcome: 'complete' }
      ]
        .map(f => `data: ${JSON.stringify(f)}\n\n`)
        .join('')
    });
  });
  await sendInHealthyChat(page, 'ask me');

  const card = page.locator('.deepagents-interrupt');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.locator('.deepagents-interrupt-question')).toHaveText(
    'What should I call you?'
  );
  const respond = card.locator('.deepagents-respond-btn');
  await expect(respond).toBeDisabled();
  const field = card.locator('.deepagents-interrupt-response');
  await field.fill('   ');
  await expect(respond).toBeDisabled();
  await field.fill('Kedar');
  await expect(respond).toBeEnabled();
  await respond.click();

  await expect(
    page.locator('.deepagents-message-assistant').filter({ hasText: 'Nice to meet you, Kedar.' })
  ).toBeVisible({ timeout: 15_000 });
  expect(resumeBodies).toHaveLength(1);
  expect(resumeBodies[0].decisions).toEqual([{ type: 'respond', message: 'Kedar' }]);
  // Answered: the card's controls are off.
  await expect(field).toBeDisabled();
  await expect(card.locator('.deepagents-approve-btn')).toBeDisabled();
});

test('no respond control when the interrupt does not allow it', async ({ page }) => {
  await stubStream(
    page,
    CHAT_URL,
    askInterrupt(['approve', 'reject'], {
      name: 'write_file',
      args: { path: 'a.txt' },
      description: 'Write a.txt'
    })
  );
  await sendInHealthyChat(page, 'write it');

  const card = page.locator('.deepagents-interrupt');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.locator('.deepagents-interrupt-description strong')).toHaveText('write_file');
  await expect(card.locator('.deepagents-interrupt-args')).toContainText('a.txt');
  await expect(card.locator('.deepagents-approve-btn')).toBeVisible();
  await expect(card.locator('.deepagents-reject-btn')).toBeVisible();
  await expect(card.locator('.deepagents-interrupt-response')).toHaveCount(0);
  await expect(card.locator('.deepagents-respond-btn')).toHaveCount(0);
});

// ── gh #252: text typed on a cell's card never passes for the cell's output ──────────

test('a cell card has no Respond, and Reject sends the typed reason', async ({ page }) => {
  // What `interrupt_on={"execute_cell": True}` in a custom agent sends.
  await stubStream(page, CHAT_URL, [
    {
      status: 'interrupt',
      interrupt: {
        action_requests: [
          { name: 'execute_cell', args: { notebook_path: 'a.ipynb', cell_index: 0 } }
        ],
        review_configs: [],
        allowed_decisions: ['reject', 'edit', 'respond', 'approve'],
        hitl: true
      }
    },
    { status: 'complete', outcome: 'interrupted' }
  ]);
  const resumeBodies: any[] = [];
  await page.route(RESUME_URL, route => {
    resumeBodies.push(route.request().postDataJSON());
    return route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: `data: ${JSON.stringify({ status: 'complete', outcome: 'complete' })}\n\n`
    });
  });
  await sendInHealthyChat(page, 'run it');

  const card = page.locator('.deepagents-interrupt');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.locator('.deepagents-respond-btn')).toHaveCount(0);
  await expect(card.locator('.deepagents-approve-btn')).toBeVisible();
  // The buttons wrap instead of running past the card's edge in a narrow sidebar (gh #230).
  const right = async (selector: string) => {
    const box = (await page.locator(selector).first().boundingBox())!;
    return box.x + box.width;
  };
  expect(await right('.deepagents-interrupt .deepagents-edit-btn')).toBeLessThanOrEqual(
    await right('.deepagents-interrupt')
  );
  await card.getByLabel('Reason for rejecting').fill('use a bar chart instead');
  await card.locator('.deepagents-reject-btn').click();
  await expect.poll(() => resumeBodies.length).toBe(1);
  expect(resumeBodies[0].decisions).toEqual([
    { type: 'reject', message: 'use a bar chart instead' }
  ]);
});

test('a plain-string request shows as its text', async ({ page }) => {
  await stubStream(page, CHAT_URL, askInterrupt(['respond'], 'Which branch should I use?'));
  await sendInHealthyChat(page, 'ask me');

  const card = page.locator('.deepagents-interrupt');
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.locator('.deepagents-interrupt-question')).toHaveText(
    'Which branch should I use?'
  );
  await expect(card.locator('.deepagents-interrupt-description strong')).toHaveCount(0);
  await expect(card.locator('.deepagents-respond-btn')).toBeVisible();
});

test('an answered card stays off when a later interrupt arrives', async ({ page }) => {
  await stubStream(page, CHAT_URL, askInterrupt(['approve']));
  await stubStream(
    page,
    RESUME_URL,
    askInterrupt(['approve'], { action: 'confirm', args: { question: 'Proceed?' } })
  );
  await sendInHealthyChat(page, 'ask me');

  const cards = page.locator('.deepagents-interrupt');
  await expect(cards).toHaveCount(1, { timeout: 15_000 });
  await cards.first().locator('.deepagents-approve-btn').click();
  await expect(cards).toHaveCount(2, { timeout: 15_000 });
  await expect(cards.nth(1).locator('.deepagents-approve-btn')).toBeEnabled();
  await expect(cards.first().locator('.deepagents-approve-btn')).toBeDisabled();
});

// ── gh #232: Clear chat during a turn left it unstoppable ──────────────────────────
//
// Clear made a new thread id without cancelling, and Stop then cancelled that new
// id (`not_found`), so the agent kept running and its reply landed in the cleared chat.

test('Clear chat is off while a turn runs, and Stop cancels the running turn', async ({ page }) => {
  let chatThread = '';
  let release: () => void = () => {};
  const held = new Promise<void>(resolve => (release = resolve));
  await page.route(CHAT_URL, async route => {
    chatThread = JSON.parse(route.request().postData() || '{}').thread_id;
    await held;
    await route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
      body: `data: ${JSON.stringify({ status: 'complete', outcome: 'complete' })}\n\n`
    });
  });
  const cancelled: string[] = [];
  await page.route(/\/langstage-jupyter\/cancel(\?|$)/, route => {
    cancelled.push(JSON.parse(route.request().postData() || '{}').thread_id);
    return route.fulfill({
      status: 200,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: 'success' })
    });
  });
  await sendInHealthyChat(page, 'go');

  const clear = page.locator('button[title="Clear chat"]');
  await expect(page.locator('button[title="Stop execution"]')).toBeVisible({ timeout: 15_000 });
  await expect(clear).toBeDisabled();
  await page.locator('button[title="Stop execution"]').click();
  await expect.poll(() => cancelled.length).toBe(1);
  expect(chatThread).not.toBe('');
  expect(cancelled[0]).toBe(chatThread);

  release();
  await expect(clear).toBeEnabled({ timeout: 15_000 });
});

// ── approvals of parallel branches, and progress updates (the real stub agent) ─────

test('two approvals of parallel branches each get their own answer', async ({ page }) => {
  await sendInHealthyChat(page, 'two approvals');

  const email = page.locator('section', { has: page.locator('strong', { hasText: 'send_email' }) });
  const note = page.locator('section', { has: page.locator('strong', { hasText: 'post_note' }) });
  await expect(email).toBeVisible({ timeout: 30_000 });
  await expect(note).toBeVisible();
  await expect(page.locator('.deepagents-interrupt-count')).toContainText('2 approvals are waiting');

  // The first answer is held, and can be changed.
  await email.locator('.deepagents-reject-btn').click();
  await expect(email.locator('.deepagents-interrupt-answer')).toContainText('Reject');
  await expect(email.locator('.deepagents-approve-btn')).toBeDisabled();
  await email.getByRole('button', { name: 'Change' }).click();
  await email.locator('.deepagents-approve-btn').click();
  await note.locator('.deepagents-reject-btn').click();

  // Both branches ran, each with its own answer.
  const chat = page.locator('.deepagents-chat-messages');
  await expect(chat).toContainText('send_email: approve', { timeout: 30_000 });
  await expect(chat).toContainText('post_note: reject');
  await expect(page.locator('.deepagents-message-error')).toHaveCount(0);
});

test("the agent's progress updates show while it works, and go when it replies", async ({
  page
}) => {
  await sendInHealthyChat(page, 'report progress');
  const progress = page.locator('.deepagents-progress');
  await expect(progress).toHaveText(/checked [2-7]\/8 packages/, { timeout: 30_000 });
  await expect(page.locator('.deepagents-chat-messages')).toContainText('All packages checked.', {
    timeout: 30_000
  });
  await expect(progress).toHaveCount(0);
});

// ── tool results (gh #222) ───────────────────────────────────────────────────────────

test('a tool card shows what the tool returned, and that it failed', async ({ page }) => {
  await stubStream(page, CHAT_URL, [
    {
      status: 'streaming',
      tool_calls: [
        { id: 'c1', name: 'read_cell', args: { cell_index: 0 } },
        { id: 'c2', name: 'execute_cell', args: { cell_index: 0 } }
      ]
    },
    { status: 'streaming', tool_result: "df['region']", id: 'c1', tool_status: 'success' },
    {
      status: 'streaming',
      tool_result: "Traceback:\n  KeyError: 'region'",
      id: 'c2',
      tool_status: 'error'
    },
    { status: 'streaming', chunk: 'It fails.', node: 'model', message_id: 'm1' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'why?');
  const cards = page.locator('.deepagents-tool-call');
  await expect(cards).toHaveCount(2);
  await expect(cards.nth(1).locator('summary')).toContainText('failed');
  await expect(cards.nth(0).locator('summary')).not.toContainText('failed');
  // Collapsed until asked for.
  const output = cards.nth(1).locator('.deepagents-tool-call-output');
  await expect(output).toBeHidden();
  await cards.nth(1).locator('summary').click();
  await expect(output).toBeVisible();
  await expect(output).toHaveText("Traceback:\n  KeyError: 'region'", { useInnerText: true });
});

test('an approved call gets its result on the card shown before the pause', async ({ page }) => {
  await stubStream(page, CHAT_URL, [
    { status: 'streaming', tool_calls: [{ id: 'c1', name: 'execute_cell', args: {} }] },
    {
      status: 'interrupt',
      interrupt: {
        action_requests: [{ name: 'execute_cell', args: {} }],
        allowed_decisions: ['approve', 'reject']
      }
    },
    { status: 'complete', outcome: 'interrupted' }
  ]);
  await stubStream(page, RESUME_URL, [
    { status: 'streaming', tool_result: 'ran it', id: 'c1', tool_status: 'success' },
    { status: 'streaming', chunk: 'All done.', node: 'model', message_id: 'm2' },
    { status: 'complete', outcome: 'complete' }
  ]);
  await sendInHealthyChat(page, 'run it');
  await page.locator('.deepagents-approve-btn').click();
  await expect(page.locator('.deepagents-chat-messages')).toContainText('All done.');
  const card = page.locator('.deepagents-tool-call');
  await expect(card).toHaveCount(1);
  await card.locator('summary').click();
  await expect(card.locator('.deepagents-tool-call-output')).toHaveText('ran it');
});

// ── gh #246: approving a cell shows its code ───────────────────────────────────────

test('the approval card shows the cell code, and says when it changed', async ({ page }) => {
  const frames = (source: string, cell_changed?: boolean) => [
    {
      status: 'interrupt',
      interrupt: {
        action_requests: [
          { name: 'execute_cell', args: { notebook_path: 'spending.ipynb', cell_index: 0 } }
        ],
        review_configs: [],
        allowed_decisions: ['approve', 'reject'],
        cell_previews: [{ cell: 'spending.ipynb, cell 0', source }],
        cell_changed
      }
    },
    { status: 'complete', outcome: 'interrupted' }
  ];
  await stubStream(page, CHAT_URL, frames('total = df["amount"].sum()\nprint(total)'));
  await stubStream(page, RESUME_URL, frames('print("something else")', true));
  await sendInHealthyChat(page, 'total my spending');

  const cards = page.locator('.deepagents-interrupt');
  await expect(cards).toHaveCount(1, { timeout: 15_000 });
  await expect(cards.first()).toContainText('spending.ipynb, cell 0');
  await expect(cards.first().getByLabel('Cell code')).toHaveText(
    'total = df["amount"].sum()\nprint(total)'
  );
  await expect(cards.first()).not.toContainText('cell_index');
  await expect(cards.first().locator('.deepagents-interrupt-changed')).toHaveCount(0);

  // The server found other code in the cell: the card comes back with it.
  await cards.first().locator('.deepagents-approve-btn').click();
  await expect(cards).toHaveCount(2, { timeout: 15_000 });
  await expect(cards.nth(1).locator('.deepagents-interrupt-changed')).toBeVisible();
  await expect(cards.nth(1).getByLabel('Cell code')).toHaveText('print("something else")');
  await expect(cards.nth(1).locator('.deepagents-approve-btn')).toBeEnabled();
});
