import React, { useState, useEffect, useRef } from 'react';
import { ReactWidget } from '@jupyterlab/apputils';
import { JupyterFrontEnd } from '@jupyterlab/application';
import { IFileBrowserFactory } from '@jupyterlab/filebrowser';
import { NotebookPanel } from '@jupyterlab/notebook';
import { postStream, requestAPI } from './handler';
import { AgentWriteTracker, candidatePaths, reloadOpenDocument } from './reload';
import { saveOpenNotebooks, saveOutcomesNote } from './save';
import { ActiveCellInfo, describeActiveCell } from './activeCell';
import {
  addInterrupt,
  answerLabel,
  displayArgs,
  editDecisions,
  offersRespond,
  respondDecisions,
  summarizeActions,
  uniformDecisions
} from './interrupt';
import {
  attachResult,
  SSELineBuffer,
  TodoItem,
  toolBadge,
  ToolCall,
  TurnAccumulator
} from './stream';
import type { IRenderMime } from '@jupyterlab/rendermime';
import { AssistantMarkdown } from './markdown';
import { Send, RotateCw, Trash2, Square, Circle, CheckCircle2, ArrowRight } from 'lucide-react';

/**
 * Action request interface for interrupts
 */
interface ActionRequest {
  // The name arrives as `name`, `action`, a nested `action_request.action` or `tool`
  // depending on the interrupt shape; read it with `summarizeActions` (gh #168).
  name?: string;
  action?: string;
  tool?: string;
  action_request?: { action?: string; name?: string; args?: Record<string, any> };
  tool_call_id?: string;
  args?: Record<string, any>;
  description?: string;
}

/**
 * Review config interface
 */
interface ReviewConfig {
  allowed_decisions: string[];
}

/**
 * Interrupt data interface
 */
interface InterruptData {
  /** Which approval this is; answers are keyed by it when several are pending. */
  interrupt_id?: string;
  action_requests: ActionRequest[];
  review_configs?: ReviewConfig[];
  /**
   * The verbs this interrupt permits, normalized by langstage-core across interrupt
   * shapes (HumanInterrupt list, HITL middleware review_configs, plain dict). The
   * HumanInterrupt list shape has no review_configs at all, so this is the field to read.
   */
  allowed_decisions?: string[];
  /** The request comes from HumanInTheLoopMiddleware, whose reject can carry a message. */
  hitl?: boolean;
  /** The code of each action's cell, when the action names one by index (gh #246). */
  cell_previews?: (CellPreview | null)[];
  /** An approved cell changed after it was shown, so the approval is asked again. */
  cell_changed?: boolean;
}

/** The cell an action acts on: its source, or why that couldn't be read. */
interface CellPreview {
  cell: string;
  source?: string;
  error?: string;
}

/**
 * The decisions an interrupt allows: core's top-level `allowed_decisions` (accurate since
 * langstage-core 1.0.36), else the first review_config's list for an older core.
 */
function allowedDecisions(interrupt?: InterruptData): string[] {
  if (!interrupt) {
    return [];
  }
  if (Array.isArray(interrupt.allowed_decisions)) {
    return interrupt.allowed_decisions;
  }
  return interrupt.review_configs?.[0]?.allowed_decisions ?? [];
}

/**
 * Decision interface
 */
interface Decision {
  type: 'approve' | 'reject' | 'edit' | 'respond';
  args?: Record<string, any>;
  /** An `edit` decision's replacement call (gh #175). */
  edited_action?: { name: string; args: Record<string, unknown> };
  explanation?: string;
  /** A `respond` decision's answer (gh #173), or why a `reject` was chosen (gh #252). */
  message?: string;
}

/** A decision list, or one per `interrupt_id` when several approvals are pending. */
type Answer = Decision[] | Record<string, Decision[]>;

/**
 * Interrupt card props
 */
interface InterruptCardProps {
  interrupt: InterruptData;
  /** False once the interrupt is answered, or while a turn is running. */
  active: boolean;
  onDecide: (decisions: Decision[]) => void;
}

/**
 * The approval card for one interrupt: what the agent asks, and a control for each
 * decision the interrupt allows. When `respond` is allowed (the agent asked the user
 * something), it shows the question and a text field with a Respond button, like the
 * web app (gh #173, langstage#195). Otherwise the text field takes a reason for a Reject.
 */
const InterruptCard: React.FC<InterruptCardProps> = ({ interrupt, active, onDecide }) => {
  const [response, setResponse] = useState('');
  const allowed = allowedDecisions(interrupt);
  const actions = summarizeActions(interrupt.action_requests);
  const canRespond = offersRespond(interrupt.action_requests, allowed);
  // A plain `interrupt()` gets `False` for a reject, with no room for a reason.
  const canGiveReason = interrupt.hitl === true && allowed.includes('reject');

  // Edit request `idx`'s args in a prompt, then approve the rest (gh #175).
  const handleEdit = (idx: number) => {
    const newArgsStr = prompt(
      'Edit arguments (JSON):',
      JSON.stringify(actions[idx]?.args ?? {}, null, 2)
    );
    if (newArgsStr) {
      try {
        onDecide(editDecisions(interrupt.action_requests, idx, JSON.parse(newArgsStr)));
      } catch (e) {
        alert('Invalid JSON');
      }
    }
  };
  // With several requests, each row gets its own Edit button.
  const editPerAction = allowed.includes('edit') && actions.length > 1;

  const handleRespond = () => {
    const decisions = respondDecisions(interrupt.action_requests, response);
    if (decisions.length) {
      onDecide(decisions);
    }
  };

  return (
    <div className="deepagents-interrupt">
      <div className="deepagents-interrupt-header">
        Approval required
      </div>
      {interrupt.cell_changed && (
        <div className="deepagents-interrupt-changed" role="status">
          The cell changed after you were shown it, so nothing ran. Check the code below and
          answer again.
        </div>
      )}
      {actions.map((action, idx) => {
        const cell = interrupt.cell_previews?.[idx];
        const args = displayArgs(action);
        return (
          <div key={idx} className="deepagents-interrupt-description">
            {action.text !== undefined ? (
              <div className="deepagents-interrupt-question">{action.text}</div>
            ) : (
              <>
                Tool: <strong>{action.name}</strong>
                {action.description && (
                  <div className="deepagents-interrupt-action-description">
                    {action.description}
                  </div>
                )}
                {action.question && (
                  <div className="deepagents-interrupt-question">{action.question}</div>
                )}
                {cell && (
                  <div className="deepagents-interrupt-cell">
                    <div className="deepagents-interrupt-cell-name">{cell.cell}</div>
                    {cell.source !== undefined ? (
                      <pre className="deepagents-interrupt-args" tabIndex={0} aria-label="Cell code">
                        {cell.source || '(empty cell)'}
                      </pre>
                    ) : (
                      <div>The cell&apos;s code couldn&apos;t be loaded. {cell.error}</div>
                    )}
                  </div>
                )}
                {args && cell?.source === undefined && (
                  <pre className="deepagents-interrupt-args">
                    {JSON.stringify(args, null, 2)}
                  </pre>
                )}
                {editPerAction && (
                  <button
                    className="deepagents-decision-btn deepagents-edit-btn"
                    onClick={() => handleEdit(idx)}
                    disabled={!active}
                  >
                    Edit
                  </button>
                )}
              </>
            )}
          </div>
        );
      })}
      {canRespond && (
        <form
          className="deepagents-interrupt-respond"
          onSubmit={e => {
            e.preventDefault();
            handleRespond();
          }}
        >
          <input
            type="text"
            className="deepagents-interrupt-response"
            aria-label="Your response"
            placeholder="Type your response..."
            value={response}
            onChange={e => setResponse(e.target.value)}
            disabled={!active}
          />
          <button
            type="submit"
            className="deepagents-decision-btn deepagents-respond-btn"
            disabled={!active || !response.trim()}
          >
            Respond
          </button>
        </form>
      )}
      {canGiveReason && !canRespond && (
        <div className="deepagents-interrupt-respond">
          <input
            type="text"
            className="deepagents-interrupt-response"
            aria-label="Reason for rejecting (optional)"
            placeholder="Reason, if you reject"
            value={response}
            onChange={e => setResponse(e.target.value)}
            disabled={!active}
          />
        </div>
      )}
      <div className="deepagents-action-decisions">
        {allowed.includes('approve') && (
          <button
            className="deepagents-decision-btn deepagents-approve-btn"
            onClick={() => onDecide(uniformDecisions(interrupt.action_requests, 'approve'))}
            disabled={!active}
          >
            Approve
          </button>
        )}
        {allowed.includes('reject') && (
          <button
            className="deepagents-decision-btn deepagents-reject-btn"
            onClick={() =>
              onDecide(
                uniformDecisions(
                  interrupt.action_requests,
                  'reject',
                  canGiveReason ? response : ''
                )
              )
            }
            disabled={!active}
          >
            Reject
          </button>
        )}
        {allowed.includes('edit') && !editPerAction && (
          <button
            className="deepagents-decision-btn deepagents-edit-btn"
            onClick={() => handleEdit(0)}
            disabled={!active}
          >
            Edit
          </button>
        )}
      </div>
    </div>
  );
};

/**
 * A card for each approval a turn paused on. When parallel branches each wait for one,
 * the graph resumes with all the answers together: each card's answer is held, and can
 * be changed, until the last one is chosen.
 */
const InterruptCards: React.FC<{
  interrupts: InterruptData[];
  active: boolean;
  onDecide: (answer: Answer) => void;
}> = ({ interrupts, active, onDecide }) => {
  const [answers, setAnswers] = useState<Record<string, Decision[]>>({});
  if (interrupts.length === 1) {
    return <InterruptCard interrupt={interrupts[0]} active={active} onDecide={onDecide} />;
  }
  const idOf = (interrupt: InterruptData) => interrupt.interrupt_id ?? '';
  const choose = (id: string, decisions: Decision[]) => {
    const next = { ...answers, [id]: decisions };
    setAnswers(next);
    if (interrupts.every(i => next[idOf(i)])) {
      onDecide(next);
    }
  };
  const reopen = (id: string) =>
    setAnswers(prev => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
  return (
    <>
      <div className="deepagents-interrupt-count">
        {interrupts.length} approvals are waiting. The agent continues once you have answered
        all of them.
      </div>
      {interrupts.map((interrupt, i) => {
        const id = idOf(interrupt);
        const answer = answers[id];
        return (
          <section key={id} aria-label={`Approval ${i + 1} of ${interrupts.length}`}>
            <InterruptCard
              interrupt={interrupt}
              active={active && !answer}
              onDecide={decisions => choose(id, decisions)}
            />
            {answer && (
              <div className="deepagents-interrupt-answer">
                <span>{answerLabel(answer)}</span>
                {active && (
                  <button className="deepagents-decision-btn" onClick={() => reopen(id)}>
                    Change
                  </button>
                )}
              </div>
            )}
          </section>
        );
      })}
    </>
  );
};

/**
 * Message interface for chat messages
 */
interface Message {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: Date;
  error?: boolean;
  intermediates?: string[];
  reasoning?: string;
  toolCalls?: ToolCall[];
  todoList?: TodoItem[];
  /** Every approval this turn paused on: several when parallel branches each wait. */
  interrupts?: InterruptData[];
}

/**
 * Chat component props
 */
interface ChatComponentProps {
  shell: JupyterFrontEnd.IShell | null;
  browserFactory: IFileBrowserFactory | null;
  /** JupyterLab's MathJax typesetter, for math in replies (gh #227). */
  latexTypesetter?: IRenderMime.ILatexTypesetter | null;
  onAgentNameChange?: (name: string) => void;
}

/**
 * Chat component
 */
const ChatComponent: React.FC<ChatComponentProps> = ({ shell, browserFactory, latexTypesetter, onAgentNameChange }) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [inputValue, setInputValue] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  // What the running agent last said it is doing (langstage-core#282).
  const [progress, setProgress] = useState('');
  const [agentStatus, setAgentStatus] = useState<'unknown' | 'healthy' | 'needs_setup' | 'error'>('unknown');
  const [agentStatusMessage, setAgentStatusMessage] = useState<string>('');
  const [agentName, setAgentName] = useState<string>('LangStage');
  const [threadId, setThreadId] = useState<string>(() => crypto.randomUUID());
  // The assistant message whose interrupt awaits a decision. Only that card's
  // controls are live, so an answered card can't resume a later interrupt (gh #173).
  const [pendingInterruptId, setPendingInterruptId] = useState<string | null>(null);
  // Save open notebooks before each turn (gh #207). The server's /health says
  // whether `jupyter.save_before_turn` is on; until it answers, it is on.
  const saveBeforeTurnRef = useRef(true);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // The thread the running turn was sent on. Stop cancels this one, never a thread
  // created after the turn started (gh #232).
  const runningThreadRef = useRef<string | null>(null);

  // Auto-scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Lazy load agent - delay health check to avoid blocking JupyterLab startup
  useEffect(() => {
    const timer = setTimeout(() => {
      checkAgentHealth();
    }, 2000); // Wait 2 seconds to let JupyterLab finish loading

    return () => clearTimeout(timer);
  }, []);

  const checkAgentHealth = async () => {
    try {
      const response = await requestAPI<any>('health', {
        method: 'GET'
      });

      // `ready` (not merely `agent_loaded`) gates the 🟢 indicator: the agent can
      // actually run a turn. A loaded-but-not-ready agent — an uncompiled graph, or the
      // default agent with no provider key — shows a distinct 🟠 state with an actionable
      // message instead of a green "ready" that fails on the first turn (gh #60).
      const message = response.message || '';
      setAgentStatusMessage(message);
      saveBeforeTurnRef.current = response.save_before_turn !== false;
      // Where JupyterLab serves from, so an agent write through an absolute path
      // reloads the open tab it names (gh #211).
      writeTracker.current.servingRoot =
        typeof response.serving_root === 'string' ? response.serving_root : null;
      if (response.ready) {
        setAgentStatus('healthy');

        // Update agent name if available
        const name = response.agent_name || 'LangStage';
        setAgentName(name);
        if (onAgentNameChange) {
          onAgentNameChange(name);
        }

        addSystemMessage('Agent is ready and connected');
      } else if (response.agent_loaded) {
        // Loaded, but not runnable yet (e.g. missing API key) — amber, not green.
        setAgentStatus('needs_setup');
        if (response.agent_name) {
          setAgentName(response.agent_name);
        }
        addSystemMessage(message || 'Agent loaded but not ready to run a turn.');
      } else {
        setAgentStatus('error');
        addSystemMessage(
          message ||
            'Agent not loaded. Set the agent (-a / LANGSTAGE_AGENT_SPEC / agent.spec in langstage.toml).'
        );
      }
    } catch (error) {
      console.error('Error checking agent health:', error);
      setAgentStatus('error');
      setAgentStatusMessage('Failed to connect to agent service');
      addSystemMessage('Failed to connect to agent service');
    }
  };

  const addSystemMessage = (content: string) => {
    const systemMessage: Message = {
      id: Date.now().toString(),
      role: 'system',
      content,
      timestamp: new Date()
    };
    setMessages(prev => [...prev, systemMessage]);
  };

  // Say it once per turn: an edit-and-run turn writes the notebook twice (gh #238).
  const addSystemMessageOnce = (content: string) => {
    setMessages(prev => {
      const turnStart = prev.map(m => m.role).lastIndexOf('user');
      return prev.slice(turnStart + 1).some(m => m.role === 'system' && m.content === content)
        ? prev
        : [...prev, { id: Date.now().toString(), role: 'system', content, timestamp: new Date() }];
    });
  };

  // Reload an open notebook tab once an agent tool that wrote it returns, so the
  // tab's next save can't write a stale copy over the agent's cells and outputs
  // (gh #160). The tracker outlives one stream: an interrupt can split a tool call
  // (send stream) from its result (resume stream).
  const writeTracker = useRef(new AgentWriteTracker());
  const reloadAgentWrite = async (path: string) => {
    const root = writeTracker.current.servingRoot;
    const { skippedDirty } = await reloadOpenDocument(shell, path, root);
    if (skippedDirty > 0) {
      // Name the notebook the way the file browser does, not the tool's spelling.
      const names = candidatePaths(path, root);
      const name = names[names.length - 1] ?? path;
      addSystemMessageOnce(
        `The agent changed ${name}, but its open tab has unsaved changes, so it was ` +
          "not reloaded. Saving that tab would overwrite the agent's version. To see " +
          "the agent's version, use File > Reload Notebook from Disk (this discards " +
          'the unsaved changes). To keep both sides when you type while the agent ' +
          'works, install jupyter-collaboration and restart JupyterLab.'
      );
    }
  };
  const syncAgentWrites = (data: any) => {
    const tracker = writeTracker.current;
    if (Array.isArray(data.tool_calls)) {
      tracker.noteCalls(data.tool_calls);
    }
    if (data.tool_result !== undefined) {
      const path = tracker.takeResult(data.id);
      if (path) {
        void reloadAgentWrite(path);
      }
    }
    // A finished turn (not one paused on an interrupt, whose pending call may still
    // run after the resume) reloads anything whose result frame never arrived.
    const ended =
      (data.status === 'complete' && data.outcome !== 'interrupted') ||
      data.status === 'error' ||
      data.status === 'cancelled';
    if (ended) {
      tracker.takeAll().forEach(path => void reloadAgentWrite(path));
    }
  };

  // Put `fields` on the assistant message `id`, creating it if it isn't shown yet.
  const upsertAssistantMessage = (id: string, fields: Partial<Message>) => {
    setMessages(prev =>
      prev.some(m => m.id === id)
        ? prev.map(m => (m.id === id ? { ...m, ...fields } : m))
        : [
            ...prev,
            { id, role: 'assistant' as const, content: '', timestamp: new Date(), ...fields }
          ]
    );
  };

  // Put a result on the latest message that has the call it answers (gh #222).
  const attachToEarlierCall = (frame: any) => {
    setMessages(prev => {
      for (let i = prev.length - 1; i >= 0; i--) {
        const toolCalls = attachResult(prev[i].toolCalls, frame);
        if (toolCalls) {
          return prev.map((m, j) => (j === i ? { ...m, toolCalls } : m));
        }
      }
      return prev;
    });
  };

  // Show a failed request (e.g. a non-2xx status) as the turn's error message,
  // rather than ending the turn with nothing (gh #170).
  const showTurnError = (id: string, error: unknown, fallback: string) => {
    const errorMessage: Message = {
      id,
      role: 'assistant',
      content: `Error: ${error instanceof Error ? error.message : fallback}`,
      timestamp: new Date(),
      error: true
    };
    setMessages(prev =>
      prev.some(m => m.id === id)
        ? prev.map(m => (m.id === id ? errorMessage : m))
        : [...prev, errorMessage]
    );
  };

  /**
   * Read one turn's SSE stream (from /chat or /resume) into the assistant message
   * `assistantMessageId`. The first streaming or interrupt frame creates it.
   */
  const readTurnStream = async (
    response: Response,
    assistantMessageId: string,
    label: string
  ) => {
    if (!response.body) {
      throw new Error('No response body');
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    const lines = new SSELineBuffer();
    const turn = new TurnAccumulator();
    let interrupts: InterruptData[] = [];

    const turnFields = (): Partial<Message> => {
      const t = turn.snapshot();
      return {
        content: t.content,
        intermediates: t.intermediates,
        reasoning: t.reasoning || undefined,
        toolCalls: t.toolCalls.length > 0 ? t.toolCalls : undefined,
        todoList: t.todoList.length > 0 ? t.todoList : undefined
      };
    };

    const handleFrame = (data: any) => {
      console.log(`${label} SSE data:`, data);
      syncAgentWrites(data);

      if (data.status === 'streaming' && 'progress' in data) {
        setProgress(data.text || '');
      } else if (data.status === 'streaming') {
        setProgress('');
        if (
          data.tool_result !== undefined &&
          !turn.snapshot().toolCalls.some(call => call.id === data.id)
        ) {
          // The call was made before a pause: its card is in an earlier message.
          attachToEarlierCall(data);
          return;
        }
        turn.add(data);
        upsertAssistantMessage(assistantMessageId, turnFields());
      } else if (data.status === 'interrupt') {
        // Show the decision UI.
        setPendingInterruptId(assistantMessageId);
        interrupts = addInterrupt(interrupts, data.interrupt);
        upsertAssistantMessage(assistantMessageId, { interrupts });
      } else if (data.status === 'complete') {
        // The message keeps its intermediates, reasoning and tool calls.
        console.log(`${label} stream complete`);
      } else if (data.status === 'cancelled') {
        addSystemMessage(data.message || 'Execution cancelled by user');
      } else if (data.status === 'error') {
        console.error(`${label} stream error:`, data.error);
        setMessages(prev => [
          ...prev,
          {
            id: `${assistantMessageId}-error`,
            role: 'assistant' as const,
            content: data.error || 'An error occurred',
            timestamp: new Date(),
            error: true
          }
        ]);
      }
    };

    while (true) {
      const { done, value } = await reader.read();
      const payloads = done
        ? lines.end()
        : lines.push(decoder.decode(value, { stream: true }));
      for (const payload of payloads) {
        try {
          handleFrame(JSON.parse(payload));
        } catch (e) {
          console.error(`Error parsing ${label} SSE data:`, e);
        }
      }
      if (done) {
        break;
      }
    }
  };

  /**
   * Save every open notebook with unsaved changes, so the agent's notebook tools read
   * what the user sees (gh #207). The saves run in parallel, each capped, so many tabs
   * can't stall the turn. A failed or slow save is noted once in the sidebar and the
   * turn is sent anyway.
   */
  const saveNotebooksBeforeTurn = async () => {
    if (!saveBeforeTurnRef.current || !shell) {
      return;
    }
    const contexts = [];
    for (const widget of shell.widgets('main')) {
      if (widget instanceof NotebookPanel) {
        contexts.push(widget.context);
      }
    }
    const note = saveOutcomesNote(await saveOpenNotebooks(contexts));
    if (note) {
      addSystemMessage(note);
    }
  };

  const handleSendMessage = async () => {
    if (!inputValue.trim() || isLoading) return;

    const userMessage: Message = {
      id: Date.now().toString(),
      role: 'user',
      content: inputValue,
      timestamp: new Date()
    };

    setMessages(prev => [...prev, userMessage]);
    const savedInput = inputValue;
    setInputValue('');
    setIsLoading(true);

    // Get current directory and focused widget
    let currentDirectory = '';
    let focusedWidget = '';

    if (browserFactory) {
      const browser = browserFactory.tracker.currentWidget;
      if (browser) {
        currentDirectory = browser.model.path;
      }
    }

    // Get the currently focused widget from the shell
    if (shell && shell.currentWidget) {
      const current = shell.currentWidget;
      const title = current.title.label;

      // Check if it has a context (files like notebooks, text files, etc.)
      if ((current as any).context?.path) {
        focusedWidget = (current as any).context.path;
      } else if (title === 'Launcher') {
        focusedWidget = 'JupyterLab Launcher';
      } else if (title.startsWith('Terminal')) {
        focusedWidget = `Terminal: ${title}`;
      } else if (title) {
        // Generic widget with a title
        focusedWidget = title;
      }
    }

    // Get text selection from notebook or editor
    let selectedText = '';
    let selectionMetadata = '';
    // The notebook cell the cursor is in, sent with or without a selection so
    // "why did this cell fail?" names a cell (gh #217).
    let activeCellInfo: ActiveCellInfo | null = null;
    if (shell && shell.currentWidget) {
      const current = shell.currentWidget;

      // Check if it's a notebook
      if (current instanceof NotebookPanel) {
        const notebook = current.content;
        const activeCell = notebook.activeCell;
        if (activeCell && notebook.activeCellIndex >= 0) {
          activeCellInfo = describeActiveCell(
            notebook.activeCellIndex,
            activeCell.model.toJSON() as any
          );
        }

        if (activeCell && activeCell.editor) {
          const editor = activeCell.editor;
          const selection = editor.getSelection();

          if (selection.start.line !== selection.end.line ||
              selection.start.column !== selection.end.column) {
            selectedText = editor.model.sharedModel.getSource().substring(
              editor.getOffsetAt(selection.start),
              editor.getOffsetAt(selection.end)
            );

            // Get cell index
            const cells = notebook.model?.cells;
            let cellIndex = -1;
            if (cells) {
              for (let i = 0; i < cells.length; i++) {
                if (cells.get(i) === activeCell.model) {
                  cellIndex = i;
                  break;
                }
              }
            }

            if (cellIndex >= 0) {
              selectionMetadata = `cell_${cellIndex}`;
            }
          }
        }
      }
      // Check if it's a file editor (text, python, etc.)
      else if ((current as any).content?.editor) {
        const editor = (current as any).content.editor;
        const selection = editor.getSelection();

        if (selection.start.line !== selection.end.line ||
            selection.start.column !== selection.end.column) {
          selectedText = editor.model.sharedModel.getSource().substring(
            editor.getOffsetAt(selection.start),
            editor.getOffsetAt(selection.end)
          );

          // Get line numbers (1-indexed for user display)
          const startLine = selection.start.line + 1;
          const endLine = selection.end.line + 1;
          if (startLine === endLine) {
            selectionMetadata = `line_${startLine}`;
          } else {
            selectionMetadata = `lines_${startLine}-${endLine}`;
          }
        }
      }
    }

    console.log('Sending message with thread_id:', threadId);
    console.log('Current directory:', currentDirectory);
    console.log('Focused widget:', focusedWidget);
    console.log('Selected text:', selectedText ? `${selectedText.length} characters at ${selectionMetadata}` : 'none');

    // The turn's reply streams into this assistant message.
    const assistantMessageId = (Date.now() + 1).toString();

    try {
      runningThreadRef.current = threadId;
      await saveNotebooksBeforeTurn();
      const response = await postStream('chat', {
        message: savedInput,
        stream: true,
        thread_id: threadId,
        current_directory: currentDirectory,
        focused_widget: focusedWidget,
        selected_text: selectedText,
        selection_metadata: selectionMetadata,
        active_cell: activeCellInfo
      });
      await readTurnStream(response, assistantMessageId, 'Chat');
    } catch (error) {
      console.error('Error sending message:', error);
      showTurnError(assistantMessageId, error, 'Failed to send message');
    } finally {
      runningThreadRef.current = null;
      setProgress('');
      setIsLoading(false);
      inputRef.current?.focus();
    }
  };

  const handleResumeFromInterrupt = async (decisions: Answer) => {
    const answeredId = pendingInterruptId;
    setPendingInterruptId(null);
    setIsLoading(true);
    const assistantMessageId = (Date.now() + 1).toString();

    try {
      let response: Response;
      runningThreadRef.current = threadId;
      // The user may have run cells while the approval waited.
      await saveNotebooksBeforeTurn();
      try {
        response = await postStream('resume', {
          decisions: decisions,
          thread_id: threadId
        });
      } catch (error) {
        // Refused before anything was sent (core #227): the approval is still
        // pending, so keep its card answerable.
        setPendingInterruptId(answeredId);
        throw error;
      }
      await readTurnStream(response, assistantMessageId, 'Resume');
    } catch (error) {
      console.error('Error resuming from interrupt:', error);
      showTurnError(assistantMessageId, error, 'Failed to resume');
    } finally {
      runningThreadRef.current = null;
      setProgress('');
      setIsLoading(false);
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSendMessage();
    }
  };

  const handleReloadAgent = async () => {
    setIsLoading(true);
    try {
      await requestAPI<any>('reload', {
        method: 'POST'
      });
      addSystemMessage('Agent reloaded successfully');
      await checkAgentHealth();
    } catch (error) {
      console.error('Error reloading agent:', error);
      addSystemMessage('Failed to reload agent');
    } finally {
      setIsLoading(false);
    }
  };

  const cancelExecution = async () => {
    const target = runningThreadRef.current ?? threadId;
    try {
      const result = await requestAPI<any>('cancel', {
        method: 'POST',
        body: JSON.stringify({ thread_id: target })
      });
      console.log('Cancellation requested for thread:', target);
      if (result?.status === 'not_found' && runningThreadRef.current) {
        // The server has no turn running on this thread: say so instead of
        // leaving the user to think the agent was stopped (gh #232).
        addSystemMessage('Nothing was stopped: no running turn was found for this chat.');
      }
    } catch (error) {
      console.error('Error cancelling execution:', error);
    }
  };

  const clearChat = () => {
    // Clearing mid-turn left the turn running on the old thread, unstoppable, with
    // its reply landing in the cleared chat; the button is off while a turn runs
    // (gh #232).
    if (isLoading) {
      return;
    }
    setMessages([]);
    setPendingInterruptId(null);
    // Generate new thread_id for fresh conversation
    setThreadId(crypto.randomUUID());
  };

  const formatTime = (date: Date) => {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  };

  const formatToolArgs = (args: Record<string, any>, maxLength: number = 150): string => {
    const truncated: Record<string, any> = {};
    for (const [key, value] of Object.entries(args)) {
      const strValue = JSON.stringify(value);
      if (strValue.length > maxLength) {
        truncated[key] = strValue.substring(0, maxLength) + '...';
      } else {
        truncated[key] = value;
      }
    }
    return JSON.stringify(truncated);
  };

  return (
    <div className="deepagents-chat-container">
      {/* Header */}
      <div className="deepagents-chat-header">
        <h2 className="deepagents-chat-title">{agentName}</h2>
        <div className="deepagents-chat-controls">
          <span
            className={`deepagents-status-indicator deepagents-status-${agentStatus}`}
            title={
              agentStatusMessage ||
              (agentStatus === 'healthy' ? 'Agent connected' : 'Agent not available')
            }
          />
          <button
            className="deepagents-icon-button"
            onClick={handleReloadAgent}
            disabled={isLoading}
            title="Reload agent"
          >
            <RotateCw size={14} />
          </button>
          <button
            className="deepagents-icon-button"
            onClick={clearChat}
            disabled={isLoading}
            title="Clear chat"
          >
            <Trash2 size={14} />
          </button>
        </div>
      </div>

      {/* Messages */}
      <div className="deepagents-chat-messages">
        {messages.length === 0 ? (
          <div className="deepagents-chat-empty">
            <p>Start a conversation with your agent</p>
          </div>
        ) : (
          messages.map(message => (
            <div
              key={message.id}
              className={`deepagents-message deepagents-message-${message.role} ${
                message.error ? 'deepagents-message-error' : ''
              }`}
            >
              <div className="deepagents-message-header">
                <span className="deepagents-message-role">
                  {message.role === 'user' ? 'You' : message.role === 'assistant' ? 'Agent' : 'System'}
                </span>
                <span className="deepagents-message-time">
                  {formatTime(message.timestamp)}
                </span>
              </div>
              <div className="deepagents-message-content">
                {message.reasoning && (
                  <details className="deepagents-reasoning">
                    <summary className="deepagents-reasoning-summary">Thinking</summary>
                    <div className="deepagents-reasoning-content">{message.reasoning}</div>
                  </details>
                )}
                {message.intermediates && message.intermediates.length > 1 && (
                  <div className="deepagents-message-intermediates">
                    {message.intermediates.slice(0, -1).map((intermediate, idx) => (
                      <div key={idx} className="deepagents-intermediate-message">
                        {intermediate}
                      </div>
                    ))}
                  </div>
                )}
                {message.toolCalls && message.toolCalls.length > 0 && (
                  <div className="deepagents-tool-calls">
                    {message.toolCalls.map((toolCall, idx) => (
                      <details key={idx} className="deepagents-tool-call">
                        <summary className="deepagents-tool-call-summary">
                          {toolCall.name}
                          {toolCall.failed && (
                            <span className="deepagents-tool-call-failed">
                              {toolBadge(toolCall)}
                            </span>
                          )}
                        </summary>
                        <div className="deepagents-tool-call-args">
                          {formatToolArgs(toolCall.args)}
                        </div>
                        {toolCall.result !== undefined && (
                          <div
                            className="deepagents-tool-call-output"
                            role="region"
                            aria-label={`Result of ${toolCall.name}`}
                            tabIndex={0}
                          >
                            {toolCall.result || '(no output)'}
                          </div>
                        )}
                      </details>
                    ))}
                  </div>
                )}
                {message.todoList && message.todoList.length > 0 && (
                  <div className="deepagents-todo-list">
                    {message.todoList.map((todo, idx) => (
                      <div key={idx} className={`deepagents-todo-item deepagents-todo-${todo.status}`}>
                        <span className="deepagents-todo-marker">
                          {todo.status === 'completed' ? (
                            <CheckCircle2 size={16} />
                          ) : todo.status === 'in_progress' ? (
                            <ArrowRight size={16} />
                          ) : (
                            <Circle size={16} />
                          )}
                        </span>
                        <span className="deepagents-todo-content">{todo.content}</span>
                      </div>
                    ))}
                  </div>
                )}
                {message.interrupts && (
                  <InterruptCards
                    interrupts={message.interrupts}
                    active={pendingInterruptId === message.id && !isLoading}
                    onDecide={handleResumeFromInterrupt}
                  />
                )}
                {message.role === 'assistant' ? (
                  <AssistantMarkdown typesetter={latexTypesetter}>{message.content}</AssistantMarkdown>
                ) : (
                  // gh #225: keep the line breaks and indentation the user typed
                  <div className="deepagents-user-text">{message.content}</div>
                )}
              </div>
            </div>
          ))
        )}
        {isLoading && (
          <div className="deepagents-message deepagents-message-assistant">
            <div className="deepagents-message-header">
              <span className="deepagents-message-role">Agent</span>
            </div>
            <div className="deepagents-message-content deepagents-typing-indicator">
              <span></span>
              <span></span>
              <span></span>
            </div>
            {progress && (
              <div className="deepagents-progress" role="status">
                {progress}
              </div>
            )}
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Input */}
      <div className="deepagents-chat-input-container">
        <textarea
          ref={inputRef}
          className="deepagents-chat-input"
          placeholder="Type your message... (Shift+Enter for new line)"
          value={inputValue}
          onChange={e => setInputValue(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={isLoading}
          rows={1}
        />
        {isLoading ? (
          <button
            className="deepagents-stop-button"
            onClick={cancelExecution}
            title="Stop execution"
            aria-label="Stop execution"
          >
            <Square size={16} fill="currentColor" />
          </button>
        ) : (
          <button
            className="deepagents-send-button"
            onClick={handleSendMessage}
            disabled={!inputValue.trim()}
            title="Send message"
            aria-label="Send message"
          >
            <Send size={18} />
          </button>
        )}
      </div>
    </div>
  );
};

/**
 * A Lumino Widget that wraps a ChatComponent.
 */
export class ChatWidget extends ReactWidget {
  private shell: JupyterFrontEnd.IShell | null;
  private browserFactory: IFileBrowserFactory | null;
  private latexTypesetter: IRenderMime.ILatexTypesetter | null;

  constructor(
    shell: JupyterFrontEnd.IShell | null = null,
    browserFactory: IFileBrowserFactory | null = null,
    latexTypesetter: IRenderMime.ILatexTypesetter | null = null
  ) {
    super();
    this.addClass('deepagents-chat-widget');
    this.shell = shell;
    this.browserFactory = browserFactory;
    this.latexTypesetter = latexTypesetter;
  }

  /**
   * Update the widget title with the agent name
   * Note: We don't update title.label to keep the sidebar showing only the icon
   */
  updateAgentName(name: string): void {
    // Don't update title.label - we want icon-only in sidebar
    // The agent name will still appear in the chat header
  }

  render(): JSX.Element {
    return <ChatComponent
      shell={this.shell}
      browserFactory={this.browserFactory}
      latexTypesetter={this.latexTypesetter}
      onAgentNameChange={(name) => this.updateAgentName(name)}
    />;
  }
}
