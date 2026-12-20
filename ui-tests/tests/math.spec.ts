/**
 * TeX math in assistant replies (gh #227). Unit tests, no browser.
 *
 *  1. the delimiter pre-pass, ported with the web stage's (langstage gh #233) tests;
 *  2. the sidebar's markdown renderer to static HTML with no typesetter: every
 *     formula shows as the exact source, and nothing is rewritten.
 *
 * Typesetting with JupyterLab's MathJax is covered in langstage-jupyter.spec.ts.
 */
import { expect, test } from '@playwright/test';
// The extension's own React, not ui-tests' copy: two Reacts break hooks.
import { createElement } from '../../node_modules/react';
import { renderToStaticMarkup } from '../../node_modules/react-dom/server';
import { AssistantMarkdown } from '../../src/markdown';
import { MAX_TEX_LENGTH, prepareMath } from '../../src/mathSyntax';

/** The issue's keyless reply. */
const REPLY = String.raw`The result of \( 17 + 25 \) is \( 42 \). Variance: \[ \sigma^2 = \frac{1}{n}\sum_i (x_i - \bar{x})^2 \] and inline $e^{i\pi}+1=0$.`;

const tex = (src: string, streaming = false) =>
  prepareMath(src, { streaming }).segments.map(s => s.tex);

/** Render the way the sidebar does, without a typesetter. */
const html = (src: string) =>
  renderToStaticMarkup(createElement(AssistantMarkdown, { children: src }));

/** Visible text of rendered HTML: tags dropped, entities decoded. */
const text = (markup: string) =>
  markup
    .replace(/<[^>]+>/g, '')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, '&');

test.describe('math delimiters (pre-pass)', () => {
  test('finds \\( \\), \\[ \\] and $$ $$; a single $ is never math', () => {
    const p = prepareMath(REPLY);
    expect(p.segments.map((s) => [s.tex, s.display])).toEqual([
      ['17 + 25', false],
      ['42', false],
      [String.raw`\sigma^2 = \frac{1}{n}\sum_i (x_i - \bar{x})^2`, true]
    ]);
    // The single-dollar formula and everything else is still there, untouched.
    expect(p.text).toContain(String.raw`inline $e^{i\pi}+1=0$.`);
    expect(p.segments[0].source).toBe(String.raw`\( 17 + 25 \)`);

    expect(tex('It costs $5 and $10, or $5-$10 a month.')).toEqual([]);
    expect(tex('$$ E = mc^2 $$')).toEqual(['E = mc^2']);
    expect(tex('Total:\n$$\n\\int_0^1 x\\,dx\n$$\ndone')).toEqual(['\\int_0^1 x\\,dx']);
  });

  test('text without math comes back as the same string', () => {
    for (const src of ['plain text', '$5 and $10', 'a \\* b', 'cost: \\$\\$ each']) {
      expect(prepareMath(src).text).toBe(src);
    }
  });

  test('code is never rewritten: spans, fences, indented blocks, inside lists and quotes', () => {
    const cases = [
      'Use `\\(x\\)` for inline math.',
      'Use ``\\[ a `b` \\]`` here.',
      '```latex\n\\[ x^2 \\]\n$$ y^2 $$\n```',
      '~~~\n\\( x \\)\n~~~',
      'Text\n\n    \\( indented code \\)\n',
      '- item\n\n  ```\n  \\[ x^2 \\]\n  ```',
      '> ```\n> $$ x^2 $$\n> ```',
      '```\nstill streaming \\( x'
    ];
    for (const src of cases) {
      expect(prepareMath(src).segments, src).toEqual([]);
      expect(prepareMath(src, { streaming: true }).segments, src).toEqual([]);
    }
    // Math next to code is still found, and the code is left alone.
    const mixed = prepareMath('`\\(a\\)` then \\(b\\) then `$$c$$`');
    expect(mixed.segments.map((s) => s.tex)).toEqual(['b']);
    expect(mixed.text).toContain('`\\(a\\)` then ');
    expect(mixed.text).toContain(' then `$$c$$`');
  });

  test('escaped dollars and backslashes do not open math', () => {
    expect(tex('\\$\\$ not math \\$\\$')).toEqual([]);
    expect(tex('a \\\\( b \\\\) c')).toEqual([]); // `\\(` is an escaped backslash, then a paren
    expect(tex('price \\$$ x^2 $$')).toEqual([]); // `\$` then a lone `$`
    expect(tex('$$$ three $$$')).toEqual([]);
  });

  test('paths and escaped brackets are not math', () => {
    for (const src of [
      'Open C:\\[temp\\] first.',
      'In C:\\Users\\(old\\)\\file.txt',
      'data\\[1\\] and data\\(2\\)',
      'As shown\\[1\\] and here \\[2\\], or \\[a\\].',
      'A claim \\[citation needed\\] here.',
      'Thai Place ($$) and Chez Acme ($$)',
      'from $$ to $$ per person',
      'range: $$ - $$'
    ]) {
      expect(tex(src), src).toEqual([]);
    }
    // Real display math with the same delimiters still is.
    expect(tex('\\[ 42 \\]')).toEqual(['42']);
    expect(tex('\\[ x \\]')).toEqual(['x']);
    expect(tex('\\[E = mc^2\\]')).toEqual(['E = mc^2']);
    expect(tex('$$x$$')).toEqual(['x']);
  });

  test('nested brackets, nested delimiters and TeX line breaks', () => {
    expect(tex('\\[ \\left[ a + b \\right] \\]')).toEqual(['\\left[ a + b \\right]']);
    expect(tex('\\( f(g(x)) \\)')).toEqual(['f(g(x))']);
    expect(tex('\\[ \\text{where \\(x\\) is real} \\]')).toEqual(['\\text{where \\(x\\) is real}']);
    expect(tex('\\( \\text{a \\(b\\) c} \\)')).toEqual(['\\text{a \\(b\\) c}']);
    expect(tex('\\[ a \\\\[2pt] b \\]')).toEqual(['a \\\\[2pt] b']);
    expect(tex('$$ \\text{costs \\$5} $$')).toEqual(['\\text{costs \\$5}']);
  });

  test('multi-line display math is one formula, whatever its lines start with', () => {
    const src = 'So:\n\\[\nx = a\n+ b\n- c\n\\]\nand then';
    const p = prepareMath(src);
    expect(p.segments.map((s) => s.tex)).toEqual(['x = a\n+ b\n- c']);
    expect(p.text.split('\n')).toHaveLength(3); // the formula is now one inline marker
  });

  test('unclosed delimiters: left alone when final, held as source while streaming', () => {
    const src = 'The variance is \\[ \\sigma^2 = \\frac{1}{n';
    expect(prepareMath(src).segments).toEqual([]);
    expect(prepareMath(src).text).toBe(src);

    const s = prepareMath(src, { streaming: true });
    expect(s.segments).toEqual([
      { source: '\\[ \\sigma^2 = \\frac{1}{n', tex: '', display: true, pending: true }
    ]);
    // A paragraph break ends the search: math never spans one.
    expect(prepareMath('a \\( b\n\nc \\) d', { streaming: true }).segments).toEqual([]);
    expect(prepareMath('a \\( b\n \t\nc \\) d').segments).toEqual([]);
    // A stray closer is nothing.
    expect(tex('a \\) b \\] c')).toEqual([]);
  });

  test('oversized and empty formulas are left as text', () => {
    expect(tex('\\(' + 'x'.repeat(MAX_TEX_LENGTH + 1) + '\\)')).toEqual([]);
    expect(tex('\\(' + 'x'.repeat(100) + '\\)')).toHaveLength(1);
    expect(tex('\\(\\) and \\[ \\] and $$$$ and $$ $$')).toEqual([]);
  });

  test('a marker already in the text cannot collide', () => {
    const src = 'odd \u2063m0\u2063 text and \\(x\\)';
    const p = prepareMath(src);
    expect(p.marker).toBe('\u2063\u2063m');
    expect(text(html(src))).toBe(src);
  });
});

test.describe('sidebar renderer without a typesetter', () => {
  test('the reply reads exactly as the agent wrote it (the old ( and [ rewrite is gone)', () => {
    const out = html(REPLY);
    expect(text(out)).toBe(REPLY);
    expect(out).not.toContain('( 17 + 25 )');
    // Each formula is a span the typesetter can find, display math marked as such.
    expect((out.match(/class="math-wrap/g) || []).length).toBe(3);
    expect((out.match(/math-wrap-display/g) || []).length).toBe(1);
  });

  test('$$ … $$ is a formula too', () => {
    const out = html('and $$E = mc^2$$.');
    expect(text(out)).toBe('and $$E = mc^2$$.');
    expect(out).toContain('math-wrap-display');
  });

  test('delimiters that are not math keep their backslashes', () => {
    for (const src of [
      'As shown \\[1\\] and \\[citation needed\\].',
      'Open C:\\[temp\\] first.',
      'An unmatched \\( here.',
      'A stray closer \\) and \\] here.'
    ]) {
      expect(text(html(src)), src).toBe(src);
      expect(html(src), src).not.toContain('math-wrap');
    }
  });

  test('prices and code are untouched', () => {
    expect(text(html('It costs $5 and $10.'))).toBe('It costs $5 and $10.');
    const code = html('Use `\\(x\\)` here.\n\n```\n\\[ x^2 \\]\n```');
    expect(code).not.toContain('math-wrap');
    expect(text(code)).toContain('\\(x\\)');
    expect(text(code)).toContain('\\[ x^2 \\]');
  });

  test('math inside emphasis, lists and links still renders as one span each', () => {
    const out = html('- *see \\( a_1 * b_2 \\)*\n- [link \\(x\\)](https://example.org)');
    expect((out.match(/class="math-wrap/g) || []).length).toBe(2);
    expect(text(out)).toContain('\\( a_1 * b_2 \\)');
  });
});

// ── gh #229: tables, task lists and strikethrough ────────────────────────────────
test.describe('GitHub-flavored markdown', () => {
  const TABLE = '| month | revenue |\n|---|---|\n| Jul | 120 |\n| Aug | \\( x|y \\) |';

  test("the issue's reply is a table and a ticked task", () => {
    const out = html(`Revenue by month:\n\n${TABLE}\n\n- [x] checked`);
    expect((out.match(/<tr>/g) || []).length).toBe(3);
    expect(out).toContain('<td>120</td>');
    expect(out).toMatch(/<input type="checkbox" disabled="" checked=""\/>/);
    expect(text(out)).not.toContain('|---|');
  });

  test('a formula with a pipe stays in its cell', () => {
    const out = html(TABLE);
    expect((out.match(/<td>/g) || []).length).toBe(4);
    expect(text(out)).toContain('\\( x|y \\)');
  });

  test('two tildes strike text; one does not', () => {
    expect(html('~~gone~~')).toContain('<del>gone</del>');
    expect(html('a~b~c takes ~5 min')).not.toContain('<del>');
  });

  test('web links open a new tab', () => {
    const out = html('See https://example.org/a and [here](#note).');
    expect(out).toContain('<a href="https://example.org/a" target="_blank" rel="noopener noreferrer">');
    expect(out).toContain('<a href="#note">here</a>');
  });
});
