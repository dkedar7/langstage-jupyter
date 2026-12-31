/**
 * Read the requested action(s) out of an interrupt's `action_requests` (gh #168).
 *
 * Plain logic with no JupyterLab import. Mirrors langstage-vscode's `summarizeActions`
 * (vscode#101), since the same langstage-core interrupt frames reach both surfaces.
 * Three request shapes reach the wire:
 *
 * - HumanInTheLoopMiddleware: `{"name", "args", "description"}`;
 * - a HumanInterrupt list unwrapped by core: `{"action", "args"}` (e.g. the demo-tools
 *   agent's `ask_user`);
 * - a single `interrupt({...})` object, nested:
 *   `{"action_request": {"action", "args"}, "description"}`.
 *
 * An older keyed-dict request may name a `tool`. A bare `interrupt("...")` value
 * arrives as a plain string: the text is the whole request (gh #173).
 */

/** One row of the approval card: the action the agent wants to take. */
export interface ActionSummary {
  name: string;
  description?: string;
  args?: unknown;
  /** What the agent asked, from `args.question` (e.g. the demo's `ask_user`). */
  question?: string;
  /** A plain-string request's text, shown as-is with no action name. */
  text?: string;
}

export const UNNAMED_ACTION = 'an action';

export function summarizeActions(actionRequests: unknown): ActionSummary[] {
  const requests = Array.isArray(actionRequests) ? actionRequests : [];
  const out: ActionSummary[] = [];
  for (const raw of requests) {
    if (typeof raw === 'string') {
      if (raw) {
        out.push({ name: '', text: raw });
      }
      continue;
    }
    if (!raw || typeof raw !== 'object') {
      continue;
    }
    const req = raw as Record<string, unknown>;
    const nested =
      req.action_request && typeof req.action_request === 'object'
        ? (req.action_request as Record<string, unknown>)
        : undefined;
    const src = nested ?? req;
    const name = src.name ?? src.action ?? req.tool ?? UNNAMED_ACTION;
    const description = req.description ?? src.description;
    const args = src.args;
    const question =
      args && typeof args === 'object' ? (args as Record<string, unknown>).question : undefined;
    out.push({
      name: String(name),
      description:
        typeof description === 'string' && description ? description : undefined,
      args,
      question: typeof question === 'string' && question ? question : undefined
    });
  }
  return out.length ? out : [{ name: UNNAMED_ACTION }];
}

/**
 * The args worth showing on the card under the question: everything but the
 * `question` itself, which the card already shows as text. `undefined` when nothing
 * is left.
 */
export function displayArgs(action: ActionSummary): Record<string, unknown> | undefined {
  const args = action.args;
  if (!args || typeof args !== 'object' || Array.isArray(args)) {
    return undefined;
  }
  const rest: Record<string, unknown> = { ...(args as Record<string, unknown>) };
  if (action.question !== undefined) {
    delete rest.question;
  }
  return Object.keys(rest).length ? rest : undefined;
}

/** The decision that answers the agent's question with the user's text (gh #173). */
export interface RespondDecision {
  type: 'respond';
  message: string;
}

/**
 * Tools that run or change a notebook. `respond` makes the typed text the tool's own result, so the
 * agent would believe it had happened (gh #252).
 */
const CELL_TOOLS = [
  'execute_cell',
  'delete_cell',
  'modify_cell',
  'insert_code_cell',
  'insert_markdown_cell',
  'create_notebook'
];

const isCellTool = (action: ActionSummary) => CELL_TOOLS.includes(action.name);

/**
 * Whether the card offers Respond. Not when it only asks to run or delete cells, which a
 * custom agent's `interrupt_on={"execute_cell": True}` allows: Reject takes the text there.
 */
export function offersRespond(actionRequests: unknown, allowed: string[]): boolean {
  return (
    allowed.includes('respond') &&
    !(allowed.includes('reject') && summarizeActions(actionRequests).every(isCellTool))
  );
}

/**
 * Answer an interrupt with `text`: one `respond` decision per action request (a
 * single one when the interrupt lists none), the shape the web app sends
 * (langstage#195). A cell to run, asked about next to a question, is rejected: the text
 * answers the question (gh #252). Blank text answers nothing, so it returns no decisions.
 */
export function respondDecisions(
  actionRequests: unknown,
  text: string
): (RespondDecision | ActionDecision)[] {
  const message = text.trim();
  if (!message) {
    return [];
  }
  const actions = summarizeActions(actionRequests);
  const asks = !actions.every(isCellTool);
  return Array.from({ length: requestCount(actionRequests) }, (_, i) =>
    asks && actions[i] && isCellTool(actions[i])
      ? { type: 'reject' as const }
      : { type: 'respond' as const, message }
  );
}

/** An approve, reject or edit decision for one action request (gh #175). */
export interface ActionDecision {
  type: 'approve' | 'reject' | 'edit';
  /** An `edit` decision's replacement call, the shape HumanInTheLoopMiddleware reads. */
  edited_action?: { name: string; args: Record<string, unknown> };
  /** The same edited args, for a custom `interrupt()` graph that reads them here. */
  args?: Record<string, unknown>;
  /** Why a `reject` was chosen. The agent reads it with the rejection. */
  message?: string;
}

function requestCount(actionRequests: unknown): number {
  return Array.isArray(actionRequests) && actionRequests.length ? actionRequests.length : 1;
}

/**
 * Approve or reject everything the interrupt asks about: one decision per action
 * request (a single one when it lists none). HumanInTheLoopMiddleware raises when an
 * interrupt reviewing several tool calls gets fewer decisions than requests; the web
 * app sends one per request (gh #175). `reason` is what the user typed with a reject.
 */
export function uniformDecisions(
  actionRequests: unknown,
  type: 'approve' | 'reject',
  reason = ''
): ActionDecision[] {
  const message = reason.trim();
  return Array.from({ length: requestCount(actionRequests) }, () =>
    type === 'reject' && message ? { type, message } : { type }
  );
}

/**
 * Edit request `index` with `args` and approve the rest, as the web app's dialog does
 * (gh #175).
 */
export function editDecisions(
  actionRequests: unknown,
  index: number,
  args: Record<string, unknown>
): ActionDecision[] {
  const name = summarizeActions(actionRequests)[index]?.name ?? UNNAMED_ACTION;
  return Array.from({ length: requestCount(actionRequests) }, (_, i) =>
    i === index ? { type: 'edit' as const, edited_action: { name, args }, args } : { type: 'approve' as const }
  );
}

/** One pending approval, as an `interrupt` frame carries it. */
interface IIdentified {
  interrupt_id?: string;
}

/**
 * The turn's pending approvals plus one more. Parallel branches each send their own
 * `interrupt` frame; one asked again (the same id), or one with no id to tell it apart
 * (an older core), replaces what it repeats.
 */
export function addInterrupt<T extends IIdentified>(pending: T[], next: T): T[] {
  if (!next.interrupt_id || pending.some(p => !p.interrupt_id)) {
    return [next];
  }
  return [...pending.filter(p => p.interrupt_id !== next.interrupt_id), next];
}

/** What a chosen answer is called while the other approvals wait for theirs. */
export function answerLabel(decisions: ReadonlyArray<{ type: string; message?: string }>): string {
  const types = new Set(decisions.map(d => d.type));
  if (types.has('edit')) {
    return 'Approve with edits';
  }
  if (types.has('respond')) {
    return `Respond: ${decisions.find(d => d.type === 'respond')?.message ?? ''}`;
  }
  if (types.has('reject')) {
    return decisions[0].message ? `Reject: ${decisions[0].message}` : 'Reject';
  }
  return 'Approve';
}
