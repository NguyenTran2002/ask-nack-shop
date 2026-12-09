// NACK's answer, set straight onto the page in Mincho under a quiet "NACK": the focal point of the screen. The text is
// the model's, so it is untrusted: Markdown renders, but raw HTML is dropped, images are dropped, and a link (or a
// bare URL) stays plain words, so nothing in an answer ever leads off the store (F1). The one tag that survives is the
// store's own: a figure its checks couldn't verify, paired up before the HTML is dropped (unverified.ts) and shown
// flagged (Unverified.tsx, F51). It soaks in once, as it first appears (answer.css).
import type { CSSProperties } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { FLAG_PROPERTY, remarkUnverified } from "../unverified";
import { Unverified } from "./Unverified";
import "../styles/answer.css";

const plugins = [remarkGfm, remarkUnverified];

const components: Components = {
  a: ({ children }) => <span className="md-link">{children}</span>,
  img: () => null,
  // The verdigris numerals are a CSS counter (answer.css), so a list that resumes ("3.") starts its counter there.
  ol: ({ start, children }) => (
    <ol start={start} style={{ counterReset: `md-item ${(start ?? 1) - 1}` } as CSSProperties}>{children}</ol>
  ),
  // A wide table scrolls inside the column instead of pushing past it.
  table: ({ children }) => <div className="md-table"><table>{children}</table></div>,
  // A flagged figure is a span (unverified.ts); any other span renders as it came.
  span: ({ node, children, ...rest }) =>
    node?.properties?.[FLAG_PROPERTY] ? <Unverified>{children}</Unverified> : <span {...rest}>{children}</span>,
};

const NBSP = " ";

/** Display only: a price (flagged or not) keeps its "(" and a year keeps its "listing" or "range" on the same line. */
export function keepTogether(text: string): string {
  return text
    .replace(/(\$\d[\d,]*(?:\.\d+)?(?:<\/unverified>)?) \(/g, `$1${NBSP}(`)
    .replace(/\b(20\d\d) (listings?|range)\b/g, `$1${NBSP}$2`);
}

export function Answer({ text }: { text: string }) {
  return (
    <div className="answer">
      <span className="who">NACK</span>
      <Markdown remarkPlugins={plugins} skipHtml components={components}>{keepTogether(text)}</Markdown>
    </div>
  );
}
