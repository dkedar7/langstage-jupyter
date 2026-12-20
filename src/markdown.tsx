/**
 * The sidebar's renderer for assistant markdown, with TeX math (gh #227) and GitHub's
 * tables, task lists and strikethrough (gh #229).
 *
 * Models write math as `\( … \)`, `\[ … \]` and `$$ … $$`. Rendered as plain
 * markdown, `\(` and `\[` are backslash escapes, so `\( 17 + 25 \)` showed as
 * `( 17 + 25 )`. `prepareMath` (ported from the web stage, langstage gh #233) lifts
 * each formula out before parsing; each comes back as a `<span>` holding the exact
 * source, which JupyterLab's own typesetter (the MathJax that notebook markdown
 * cells use) then typesets. Only those spans are typeset, so a single `$` ("$5 and
 * $10") stays text. With no typesetter the reader sees the source, never a rewrite.
 */
import React, { createContext, useContext, useEffect, useMemo, useRef } from 'react';
import ReactMarkdown, { type Options } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { IRenderMime } from '@jupyterlab/rendermime';
import { hasMathCandidate, prepareMath, type PreparedMath } from './mathSyntax';
import { remarkLiteralMathDelimiters, remarkMathSegments } from './mathPlugins';

type Plugins = NonNullable<Options['remarkPlugins']>;
type Plugin = Plugins[number];

interface MathContextValue {
  prepared: PreparedMath | null;
  typesetter: IRenderMime.ILatexTypesetter | null;
}

const MathContext = createContext<MathContextValue>({ prepared: null, typesetter: null });

/**
 * One formula. React renders the span empty and never touches its children, so the
 * typesetter can replace them; a re-render with the same source leaves them alone.
 */
function MathSpan(props: { index: number; className?: string }) {
  const { prepared, typesetter } = useContext(MathContext);
  const ref = useRef<HTMLSpanElement>(null);
  const source = prepared?.segments[props.index]?.source ?? '';
  useEffect(() => {
    const el = ref.current;
    if (!el || !typesetter) return;
    el.textContent = source;
    try {
      const done = typesetter.typeset(el);
      if (done && typeof (done as Promise<void>).catch === 'function') {
        (done as Promise<void>).catch(err => {
          console.warn('LangStage: math could not be typeset', err);
          el.textContent = source;
        });
      }
    } catch (err) {
      // The formula stays as the source the agent wrote.
      console.warn('LangStage: math could not be typeset', err);
      el.textContent = source;
    }
  }, [source, typesetter]);
  if (!typesetter) {
    // No MathJax (a JupyterLab without the mathjax extension): the exact source.
    return <span className={props.className}>{source}</span>;
  }
  return <span ref={ref} className={props.className} />;
}

type SpanProps = React.HTMLAttributes<HTMLSpanElement> & { node?: unknown };

/** `remarkMathSegments` marks a formula's span with `data-math-index`. */
function Span(props: SpanProps) {
  const { node: _node, ...rest } = props;
  const index = (rest as Record<string, unknown>)['data-math-index'];
  if (index !== undefined && index !== null) {
    return <MathSpan index={Number(index)} className={rest.className} />;
  }
  return <span {...rest} />;
}

/** A wide table scrolls inside its message instead of being cut off (gh #229). */
function Table(props: React.TableHTMLAttributes<HTMLTableElement> & { node?: unknown }) {
  const { node: _node, ...rest } = props;
  return (
    <div className="deepagents-table-scroll">
      <table {...rest} />
    </div>
  );
}

/** Web links open a new tab: following one in place would close JupyterLab. */
function Anchor(props: React.AnchorHTMLAttributes<HTMLAnchorElement> & { node?: unknown }) {
  const { node: _node, ...rest } = props;
  return /^https?:/i.test(rest.href ?? '') ? (
    <a {...rest} target="_blank" rel="noopener noreferrer" />
  ) : (
    <a {...rest} />
  );
}

const components = { span: Span, table: Table, a: Anchor };

/** The remark plugins for one render. Exported for tests. */
export function markdownPlugins(prepared: PreparedMath | null): Plugins {
  const plugins: Plugins = [
    // `~~x~~` is struck through; a single `~` ("~5 min") stays text.
    [remarkGfm, { singleTilde: false }] as Plugin,
    remarkLiteralMathDelimiters as Plugin
  ];
  // Always mark the spans: without a typesetter MathSpan shows the source.
  if (prepared) plugins.push([remarkMathSegments, { prepared, render: true }] as Plugin);
  return plugins;
}

export function AssistantMarkdown(props: {
  children: string;
  typesetter?: IRenderMime.ILatexTypesetter | null;
}) {
  const { children } = props;
  const typesetter = props.typesetter ?? null;
  const prepared = useMemo(() => {
    if (!hasMathCandidate(children)) return null;
    const p = prepareMath(children);
    return p.segments.length ? p : null;
  }, [children]);
  const value = useMemo(() => ({ prepared, typesetter }), [prepared, typesetter]);
  return (
    <MathContext.Provider value={value}>
      <ReactMarkdown remarkPlugins={markdownPlugins(prepared)} components={components}>
        {prepared ? prepared.text : children}
      </ReactMarkdown>
    </MathContext.Provider>
  );
}
