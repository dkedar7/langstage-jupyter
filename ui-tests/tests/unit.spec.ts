import { expect, test } from '@playwright/test';
import { apiUrl, requestFailedMessage } from '../../src/handler';
import {
  addInterrupt,
  answerLabel,
  displayArgs,
  editDecisions,
  offersRespond,
  respondDecisions,
  summarizeActions,
  uniformDecisions
} from '../../src/interrupt';
import { attachResult, resultText, SSELineBuffer, toolBadge, TurnAccumulator } from '../../src/stream';
import {
  needsSave,
  saveBeforeTurn,
  saveOpenNotebooks,
  saveOutcomeNote,
  saveOutcomesNote
} from '../../src/save';
import {
  activeCellAfterReload,
  AgentWriteTracker,
  candidatePaths,
  normalizePath,
  samePath
} from '../../src/reload';

/**
 * Unit tests for the sidebar's plain logic. They import `src/` directly and need
 * no browser; Playwright is just the runner this repo already has.
 */

test.describe('tool results (gh #222)', () => {
  const calls = [
    { id: 'c1', name: 'read_cell', args: {} },
    { id: 'c2', name: 'execute_cell', args: {} }
  ];
  const result = (id: string, text: unknown, tool_status = 'success') => ({
    status: 'streaming',
    tool_result: text,
    id,
    tool_status
  });

  test('each result goes on the call it answers', () => {
    const turn = new TurnAccumulator();
    turn.add({ status: 'streaming', tool_calls: calls });
    const before = turn.snapshot();
    turn.add(result('c2', 'KeyError: region', 'error'));
    turn.add(result('c1', ''));
    const [first, second] = turn.snapshot().toolCalls;
    expect([first.result, first.failed]).toEqual(['', false]);
    expect([second.result, second.failed]).toEqual(['KeyError: region', true]);
    // React state already holds the earlier snapshot, so it must not change.
    expect(before.toolCalls[1].result).toBeUndefined();
  });

  test('a call the user rejected says so, not that it failed (gh #230)', () => {
    const badge = (text: string, status: string) =>
      toolBadge(attachResult(calls, result('c2', text, status))![1]);
    expect(badge('User rejected the tool call for `execute_cell` with id c2.', 'error')).toBe(
      'rejected'
    );
    expect(badge('KeyError: region', 'error')).toBe('failed');
    expect(badge('ran it', 'success')).toBeUndefined();
  });

  test('a result for a call that is not there, or has one, attaches to nothing', () => {
    expect(attachResult(calls, result('c9', 'x'))).toBeUndefined();
    expect(attachResult(undefined, result('c1', 'x'))).toBeUndefined();
    expect(attachResult([{ ...calls[0], result: 'old' }], result('c1', 'x'))).toBeUndefined();
    expect(attachResult(calls, { tool_result: 'x' })).toBeUndefined();
  });

  test('terminal colors are dropped, objects are JSON, and a huge result is cut', () => {
    expect(resultText('\u001b[0;31mKeyError\u001b[0m: 1')).toBe('KeyError: 1');
    expect(resultText({ a: 1 })).toBe('{\n  "a": 1\n}');
    expect(resultText(null)).toBe('null');
    const long = resultText('x'.repeat(20050));
    expect(long.endsWith('… (50 more characters)')).toBe(true);
  });
});

test.describe('apiUrl (gh #170)', () => {
  test('a root base URL', () => {
    expect(apiUrl('chat', '/')).toBe('/langstage-jupyter/chat');
    expect(apiUrl('resume', 'http://localhost:8888/')).toBe(
      'http://localhost:8888/langstage-jupyter/resume'
    );
  });

  test('a JupyterHub user base URL', () => {
    expect(apiUrl('chat', '/user/alice/')).toBe('/user/alice/langstage-jupyter/chat');
    expect(apiUrl('resume', 'https://hub.example.com/user/alice/')).toBe(
      'https://hub.example.com/user/alice/langstage-jupyter/resume'
    );
  });
});

test.describe('requestFailedMessage (gh #170)', () => {
  test('names the endpoint and status, and ignores an HTML body', () => {
    expect(
      requestFailedMessage('chat', 403, 'Forbidden', '<html><title>403</title></html>')
    ).toBe('Chat request failed: 403 Forbidden');
  });

  test("quotes the server's JSON message, shortened", () => {
    expect(
      requestFailedMessage('resume', 400, 'Bad Request', '{"message": "No thread"}')
    ).toBe('Resume request failed: 400 Bad Request (No thread)');
    const long = requestFailedMessage('chat', 500, '', JSON.stringify({ message: 'x'.repeat(500) }));
    expect(long.startsWith('Chat request failed: 500 (')).toBe(true);
    expect(long.length).toBeLessThan(240);
  });
});

test.describe('SSELineBuffer', () => {
  test('keeps a frame split across reads', () => {
    const lines = new SSELineBuffer();
    expect(lines.push('data: {"a": 1}\n\ndata: {"b"')).toEqual(['{"a": 1}']);
    expect(lines.push(': 2}\n\n')).toEqual(['{"b": 2}']);
    expect(lines.push('data: {"c": 3}')).toEqual([]);
    expect(lines.end()).toEqual(['{"c": 3}']);
  });
});

test.describe('TurnAccumulator (langstage#196)', () => {
  const streaming = (fields: Record<string, unknown>) => ({ status: 'streaming', ...fields });

  test('accumulates reasoning deltas apart from the answer', () => {
    const turn = new TurnAccumulator();
    turn.add(streaming({ reasoning: 'Let me reason. ', node: 'agent' }));
    turn.add(streaming({ reasoning: 'Step two.', node: 'agent' }));
    turn.add(streaming({ chunk: 'Done ', node: 'agent' }));
    turn.add(streaming({ chunk: 'reasoning.', node: 'agent' }));

    const t = turn.snapshot();
    expect(t.reasoning).toBe('Let me reason. Step two.');
    expect(t.content).toBe('Done reasoning.');
    expect(t.intermediates).toEqual(['Done reasoning.']);
  });

  test('reasoning after a tool call starts a new paragraph', () => {
    const turn = new TurnAccumulator();
    turn.add(streaming({ reasoning: 'First I look.', node: 'agent' }));
    turn.add(streaming({ tool_calls: [{ id: 'c1', name: 'search', args: {} }] }));
    turn.add(streaming({ reasoning: 'Now I answer.', node: 'agent' }));

    const t = turn.snapshot();
    expect(t.reasoning).toBe('First I look.\n\nNow I answer.');
    expect(t.toolCalls.map(c => c.name)).toEqual(['search']);
  });

  test('text runs still split at a node or tool break', () => {
    const turn = new TurnAccumulator();
    turn.add(streaming({ chunk: 'Planning.', node: 'planner' }));
    turn.add(streaming({ chunk: 'Look', node: 'agent' }));
    turn.add(streaming({ chunk: 'ing.', node: 'agent' }));
    turn.add(streaming({ tool_calls: [{ id: 'c1', name: 'search', args: {} }] }));
    turn.add(streaming({ chunk: 'Answer.', node: 'agent' }));

    const t = turn.snapshot();
    expect(t.intermediates).toEqual(['Planning.', 'Looking.', 'Answer.']);
    expect(t.content).toBe('Answer.');
    expect(t.reasoning).toBe('');
  });
});

test.describe('TurnAccumulator message_id (langstage-core#200)', () => {
  const streaming = (fields: Record<string, unknown>) => ({ status: 'streaming', ...fields });

  test('a new message_id in the same node starts a new run', () => {
    const turn = new TurnAccumulator();
    turn.add(streaming({ chunk: 'Routing ', node: 'agent', message_id: 'm1' }));
    turn.add(streaming({ chunk: 'to math.', node: 'agent', message_id: 'm1' }));
    turn.add(streaming({ chunk: 'The answer ', node: 'agent', message_id: 'm2' }));
    turn.add(streaming({ chunk: 'is 4.', node: 'agent', message_id: 'm2' }));

    const t = turn.snapshot();
    expect(t.intermediates).toEqual(['Routing to math.', 'The answer is 4.']);
    expect(t.content).toBe('The answer is 4.');
  });

  test('frames without a message_id still join by node', () => {
    const turn = new TurnAccumulator();
    turn.add(streaming({ chunk: 'Hel', node: 'agent' }));
    turn.add(streaming({ chunk: 'lo.', node: 'agent' }));
    expect(turn.snapshot().intermediates).toEqual(['Hello.']);
  });
});

test.describe('summarizeActions (gh #173)', () => {
  test('reads the question out of args', () => {
    const [action] = summarizeActions([
      { action: 'ask_user', args: { question: 'What should I call you?' } }
    ]);
    expect(action.name).toBe('ask_user');
    expect(action.question).toBe('What should I call you?');
    // The question shows as text, so it is not repeated in the args block.
    expect(displayArgs(action)).toBeUndefined();
  });

  test('labels the action from name, action, or tool', () => {
    expect(summarizeActions([{ name: 'write_file' }])[0].name).toBe('write_file');
    expect(summarizeActions([{ action: 'ask_user' }])[0].name).toBe('ask_user');
    expect(summarizeActions([{ tool: 'run_query' }])[0].name).toBe('run_query');
    expect(summarizeActions([{ action_request: { action: 'confirm' } }])[0].name).toBe(
      'confirm'
    );
  });

  test('a plain-string request is shown as its text', () => {
    const [action] = summarizeActions(['Deploy to production?']);
    expect(action.text).toBe('Deploy to production?');
    expect(action.name).toBe('');
  });

  test('other args stay visible', () => {
    const [action] = summarizeActions([
      { name: 'write_file', args: { path: 'a.txt', question: 'Overwrite?' } }
    ]);
    expect(action.question).toBe('Overwrite?');
    expect(displayArgs(action)).toEqual({ path: 'a.txt' });
  });
});

test.describe('respondDecisions (gh #173)', () => {
  test('one respond decision per action request, trimmed', () => {
    expect(respondDecisions([{ action: 'a' }, { action: 'b' }], '  Kedar ')).toEqual([
      { type: 'respond', message: 'Kedar' },
      { type: 'respond', message: 'Kedar' }
    ]);
  });

  test('a single decision when the interrupt lists no requests', () => {
    expect(respondDecisions([], 'yes')).toEqual([{ type: 'respond', message: 'yes' }]);
  });

  test('a cell asked about next to a question is rejected, not answered (gh #252)', () => {
    expect(respondDecisions([{ name: 'execute_cell' }, { name: 'ask_user' }], 'Acme')).toEqual([
      { type: 'reject' },
      { type: 'respond', message: 'Acme' }
    ]);
  });

  test('a card that only runs or deletes cells offers no Respond (gh #252)', () => {
    const all = ['approve', 'edit', 'reject', 'respond'];
    expect(offersRespond([{ name: 'execute_cell' }], all)).toBe(false);
    expect(offersRespond([{ name: 'execute_cell' }, { name: 'delete_cell' }], all)).toBe(false);
    expect(offersRespond([{ name: 'ask_user' }], all)).toBe(true);
    expect(offersRespond([{ name: 'execute_cell' }, { name: 'ask_user' }], all)).toBe(true);
    expect(offersRespond(['Which branch?'], all)).toBe(true);
    expect(offersRespond([], all)).toBe(true);
    expect(offersRespond([{ name: 'ask_user' }], ['approve', 'reject'])).toBe(false);
    // Without Reject the text would have nowhere to go.
    expect(offersRespond([{ name: 'execute_cell' }], ['approve', 'respond'])).toBe(true);
  });

  test('blank text answers nothing', () => {
    expect(respondDecisions([{ action: 'a' }], '   ')).toEqual([]);
  });
});

test.describe('approve, reject and edit decisions (gh #175)', () => {
  const two = [
    { name: 'write_file', args: { path: 'a.txt' } },
    { name: 'execute', args: { command: 'ls' } }
  ];

  test('approve and reject answer every action request', () => {
    expect(uniformDecisions(two, 'approve')).toEqual([{ type: 'approve' }, { type: 'approve' }]);
    expect(uniformDecisions(two, 'reject')).toEqual([{ type: 'reject' }, { type: 'reject' }]);
  });

  test('a reject carries the reason to every request, trimmed (gh #252)', () => {
    const why = { type: 'reject', message: 'use a bar chart' };
    expect(uniformDecisions(two, 'reject', ' use a bar chart ')).toEqual([why, why]);
    expect(uniformDecisions(two, 'reject', '  ')).toEqual([{ type: 'reject' }, { type: 'reject' }]);
    expect(uniformDecisions([], 'approve', 'text')).toEqual([{ type: 'approve' }]);
    expect(answerLabel([why])).toBe('Reject: use a bar chart');
  });

  test('a single decision when the interrupt lists no requests', () => {
    expect(uniformDecisions([], 'approve')).toEqual([{ type: 'approve' }]);
  });

  test('edit replaces one request and approves the rest', () => {
    expect(editDecisions(two, 1, { command: 'pwd' })).toEqual([
      { type: 'approve' },
      {
        type: 'edit',
        edited_action: { name: 'execute', args: { command: 'pwd' } },
        args: { command: 'pwd' }
      }
    ]);
  });
});

test.describe('saveBeforeTurn (gh #207)', () => {
  /** A stand-in for a notebook's document context. */
  const context = (overrides: Record<string, any> = {}) => {
    const calls = { save: 0 };
    const ctx: any = {
      path: 'analysis.ipynb',
      isReady: true,
      isDisposed: false,
      model: { dirty: true, readOnly: false },
      contentsModel: { writable: true },
      save: async () => {
        calls.save += 1;
      },
      ...overrides
    };
    return { ctx, calls };
  };

  test('saves a notebook with unsaved changes', async () => {
    const { ctx, calls } = context();
    expect(await saveBeforeTurn(ctx)).toEqual({ kind: 'saved', path: 'analysis.ipynb' });
    expect(calls.save).toBe(1);
  });

  test('leaves a clean, read-only, unwritable or unready notebook alone', async () => {
    for (const overrides of [
      { model: { dirty: false } },
      { model: { dirty: true, readOnly: true } },
      { contentsModel: { writable: false } },
      { isReady: false },
      { isDisposed: true }
    ]) {
      const { ctx, calls } = context(overrides);
      expect(needsSave(ctx)).toBe(false);
      expect(await saveBeforeTurn(ctx)).toEqual({ kind: 'skipped' });
      expect(calls.save).toBe(0);
    }
    expect(await saveBeforeTurn(null)).toEqual({ kind: 'skipped' });
  });

  test('a failed save is reported, never thrown', async () => {
    const { ctx } = context({
      save: async () => {
        throw new Error('Permission denied');
      }
    });
    const outcome = await saveBeforeTurn(ctx);
    expect(outcome).toEqual({
      kind: 'failed',
      path: 'analysis.ipynb',
      reason: 'Permission denied'
    });
    expect(saveOutcomeNote(outcome)).toBe(
      'Could not save analysis.ipynb before this turn (Permission denied). ' +
        'The agent sees the copy last saved.'
    );
  });

  test('a save that hangs stops waiting at the timeout', async () => {
    const { ctx } = context({ save: () => new Promise<void>(() => undefined) });
    const started = Date.now();
    const outcome = await saveBeforeTurn(ctx, 50);
    expect(outcome).toEqual({ kind: 'timeout', path: 'analysis.ipynb' });
    expect(Date.now() - started).toBeLessThan(2000);
    expect(saveOutcomeNote(outcome)).toContain('still saving');
  });

  test('a successful or skipped save says nothing', () => {
    expect(saveOutcomeNote({ kind: 'saved', path: 'a.ipynb' })).toBeNull();
    expect(saveOutcomeNote({ kind: 'skipped' })).toBeNull();
  });
});

test.describe('saveOpenNotebooks: every open notebook, not just the focused one (gh #207)', () => {
  const notebook = (path: string, overrides: Record<string, any> = {}) => {
    const calls = { save: 0 };
    const ctx: any = {
      path,
      isReady: true,
      isDisposed: false,
      model: { dirty: true, readOnly: false },
      contentsModel: { writable: true },
      save: async () => {
        calls.save += 1;
      },
      ...overrides
    };
    return { ctx, calls };
  };

  test('saves two dirty tabs and leaves read-only and clean ones alone', async () => {
    const a = notebook('a.ipynb');
    const b = notebook('sub/b.ipynb');
    const readOnly = notebook('ro.ipynb', { model: { dirty: true, readOnly: true } });
    const clean = notebook('clean.ipynb', { model: { dirty: false } });
    const outcomes = await saveOpenNotebooks([a.ctx, readOnly.ctx, b.ctx, clean.ctx, null]);
    expect(outcomes).toEqual([
      { kind: 'saved', path: 'a.ipynb' },
      { kind: 'saved', path: 'sub/b.ipynb' }
    ]);
    expect([a.calls.save, b.calls.save, readOnly.calls.save, clean.calls.save]).toEqual([
      1, 1, 0, 0
    ]);
    expect(saveOutcomesNote(outcomes)).toBeNull();
  });

  test('a context shown in two views is saved once', async () => {
    const a = notebook('a.ipynb');
    expect(await saveOpenNotebooks([a.ctx, a.ctx])).toHaveLength(1);
    expect(a.calls.save).toBe(1);
  });

  test('one failing save does not stop the others, and is noted', async () => {
    const ok = notebook('ok.ipynb');
    const bad = notebook('bad.ipynb', {
      save: async () => {
        throw new Error('Permission denied');
      }
    });
    const outcomes = await saveOpenNotebooks([bad.ctx, ok.ctx]);
    expect(outcomes).toEqual([
      { kind: 'failed', path: 'bad.ipynb', reason: 'Permission denied' },
      { kind: 'saved', path: 'ok.ipynb' }
    ]);
    expect(ok.calls.save).toBe(1);
    // A single problem reads exactly as the one-notebook note did.
    expect(saveOutcomesNote(outcomes)).toBe(saveOutcomeNote(outcomes[0]));
  });

  test('hanging saves run in parallel, so the step waits about one timeout', async () => {
    const hang = () => new Promise<void>(() => undefined);
    const tabs = ['h1.ipynb', 'h2.ipynb', 'h3.ipynb', 'h4.ipynb'].map(p =>
      notebook(p, { save: hang })
    );
    const started = Date.now();
    const outcomes = await saveOpenNotebooks(
      tabs.map(t => t.ctx),
      200
    );
    // Serial saves would take 4 x 200 ms.
    expect(Date.now() - started).toBeLessThan(700);
    expect(outcomes.every(o => o.kind === 'timeout')).toBe(true);
  });

  test('several problems are listed in one note', () => {
    expect(
      saveOutcomesNote([
        { kind: 'failed', path: 'a.ipynb', reason: 'Permission denied' },
        { kind: 'saved', path: 'b.ipynb' },
        { kind: 'failed', path: 'c.ipynb', reason: 'Disk full' },
        { kind: 'timeout', path: 'd.ipynb' }
      ])
    ).toBe(
      'Could not save a.ipynb (Permission denied), c.ipynb (Disk full) before this turn. ' +
        'd.ipynb is still saving. The agent sees the copies last saved.'
    );
    expect(saveOutcomesNote([])).toBeNull();
  });
});

test.describe('agent-write paths (gh #211)', () => {
  test('normalizePath folds the spellings the notebook tools accept', () => {
    expect(normalizePath('a.ipynb')).toBe('a.ipynb');
    expect(normalizePath('./a.ipynb')).toBe('a.ipynb');
    expect(normalizePath('/a.ipynb')).toBe('a.ipynb');
    expect(normalizePath('.//a.ipynb')).toBe('a.ipynb');
    expect(normalizePath('sub/./b.ipynb')).toBe('sub/b.ipynb');
    expect(normalizePath(' sub//b.ipynb/ ')).toBe('sub/b.ipynb');
    expect(normalizePath(String.raw`sub\b.ipynb`)).toBe('sub/b.ipynb');
    expect(normalizePath('.')).toBe('');
  });

  test('a root-relative spelling has one candidate', () => {
    expect(candidatePaths('./a.ipynb', '/home/me/ws')).toEqual(['a.ipynb']);
    expect(candidatePaths('sub/./b.ipynb', null)).toEqual(['sub/b.ipynb']);
  });

  test('an absolute path inside the serving root maps to its root-relative form', () => {
    expect(candidatePaths('/home/me/ws/a.ipynb', '/home/me/ws')).toEqual([
      'home/me/ws/a.ipynb',
      'a.ipynb'
    ]);
    expect(candidatePaths('/home/me/ws/./sub//b.ipynb', '/home/me/ws/')).toContain(
      'sub/b.ipynb'
    );
  });

  test('an absolute path outside the serving root is not mapped', () => {
    expect(candidatePaths('/home/me/other/a.ipynb', '/home/me/ws')).toEqual([
      'home/me/other/a.ipynb'
    ]);
    // A sibling whose name starts with the root's is outside it.
    expect(candidatePaths('/home/me/ws2/a.ipynb', '/home/me/ws')).toEqual([
      'home/me/ws2/a.ipynb'
    ]);
    // Without a known root nothing is mapped.
    expect(candidatePaths('/home/me/ws/a.ipynb', null)).toEqual(['home/me/ws/a.ipynb']);
  });

  test('Windows roots: drive letters, either separator, any case', () => {
    const root = String.raw`C:\Users\me\ws`;
    expect(candidatePaths(String.raw`C:\Users\me\ws\a.ipynb`, root)).toContain('a.ipynb');
    expect(candidatePaths('c:/users/ME/ws/sub/b.ipynb', root)).toContain('sub/b.ipynb');
    expect(candidatePaths(String.raw`D:\ws\a.ipynb`, root)).not.toContain('a.ipynb');
    expect(
      candidatePaths(String.raw`\\host\share\ws\a.ipynb`, String.raw`\\host\share\ws`)
    ).toContain('a.ipynb');
  });

  test('samePath ignores case only on a Windows server', () => {
    expect(samePath('A.ipynb', 'a.ipynb', String.raw`C:\ws`)).toBe(true);
    expect(samePath('A.ipynb', 'a.ipynb', '/home/me/ws')).toBe(false);
    expect(samePath('./sub/a.ipynb', 'sub/a.ipynb', '/home/me/ws')).toBe(true);
  });

  test('the tracker keeps the spelling until the result, and skips non-writes', () => {
    const tracker = new AgentWriteTracker();
    tracker.noteCalls([
      { id: '1', name: 'insert_code_cell', args: { notebook_path: './a.ipynb' } },
      { id: '2', name: 'read_notebook', args: { notebook_path: 'b.ipynb' } },
      { id: '3', name: 'modify_cell', args: { notebook_path: './' } }
    ]);
    expect(tracker.takeResult('2')).toBeUndefined();
    expect(tracker.takeResult('3')).toBeUndefined();
    expect(tracker.takeResult('1')).toBe('./a.ipynb');
  });
});

test('the active cell after a reload follows its id, else its index (gh #235)', () => {
  // The agent inserted a cell above the user's: same cell, one index down.
  expect(activeCellAfterReload(['new', 'a', 'b', 'c'], 'c', 2)).toBe(3);
  // The id is gone (a notebook without ids gets fresh ones on reload): same index.
  expect(activeCellAfterReload(['x', 'y', 'z'], 'c', 2)).toBe(2);
  // Cells were deleted: clamp to the last one.
  expect(activeCellAfterReload(['x'], undefined, 5)).toBe(0);
  expect(activeCellAfterReload([], 'c', 2)).toBe(-1);
});

test.describe('several approvals of one turn', () => {
  test('each new id is added; a repeated id, or none, replaces', () => {
    const a = { interrupt_id: 'a', n: 1 };
    const b = { interrupt_id: 'b', n: 2 };
    expect(addInterrupt(addInterrupt([], a), b)).toEqual([a, b]);
    expect(addInterrupt([a, b], { interrupt_id: 'a', n: 3 })).toEqual([b, { interrupt_id: 'a', n: 3 }]);
    const old = { n: 4 } as { interrupt_id?: string; n: number };
    expect(addInterrupt([a as typeof old], old)).toEqual([old]);
    expect(addInterrupt([old], a)).toEqual([a]);
  });

  test('a held answer is named', () => {
    expect(answerLabel([{ type: 'approve' }])).toBe('Approve');
    expect(answerLabel([{ type: 'approve' }, { type: 'edit' }])).toBe('Approve with edits');
    expect(answerLabel([{ type: 'reject' }])).toBe('Reject');
    expect(answerLabel([{ type: 'respond', message: 'main' }])).toBe('Respond: main');
  });
});

test('no tool that changes a notebook offers Respond (gh #252)', () => {
  const all = ['approve', 'edit', 'reject', 'respond'];
  for (const name of ['modify_cell', 'insert_code_cell', 'insert_markdown_cell', 'create_notebook']) {
    expect(offersRespond([{ name, args: {} }], all)).toBe(false);
  }
  expect(offersRespond([{ name: 'ask_user', args: {} }], all)).toBe(true);
});
