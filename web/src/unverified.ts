// Figures the store's checks couldn't verify (F51). The server keeps such a figure in the answer, wrapped in tags:
// "It is <unverified>$34.00</unverified> (2020 listing)." (src/nackshop/contracts/events.py says why tags, not spans).
// The tags are inline HTML, so Markdown reads each one as a node of its own; `remarkUnverified` pairs them, before the
// tree becomes HTML, into one node that renders as a span the answer's components turn into the flagged figure
// (Answer.tsx, Unverified.tsx). Anything else stays as it was, and a tag left unpaired (a figure whose closing tag is
// still on its way in a replay's next piece) is dropped with the rest of the raw HTML, so the figure shows plain until
// its pair arrives.

export const UNVERIFIED_OPEN = "<unverified>";
export const UNVERIFIED_CLOSE = "</unverified>";
/** The span property that marks a flagged figure in the HTML tree (`data-unverified`). */
export const FLAG_PROPERTY = "dataUnverified";

// A figure never holds "<", so the inside of a pair stops at the first one.
const PAIR = /<unverified>([^<]*)<\/unverified>/g;
// Any spelling of either tag (case, spaces, a self-closing slash, attributes), as the server strips them
// (contracts/events.py), and linear for the same reason: no two quantifiers can claim the same characters.
const TAG_SOURCE = String.raw`<\s*(?:\/\s*)?unverified(?:[\s/][^<>]*)?>`;
const TAG = new RegExp(TAG_SOURCE, "gi");
const HAS_TAG = new RegExp(TAG_SOURCE, "i");

/** `text` without any unverified tag, the figures kept. */
export const stripUnverified = (text: string): string => text.replace(TAG, "");
/** Whether `text` holds an unverified tag in any spelling. */
export const hasUnverifiedTag = (text: string): boolean => HAS_TAG.test(text);

/** The little of mdast this needs: a node with a value (text, inline code, code, html) or children. */
interface MdNode { type: string; value?: string; children?: MdNode[]; data?: Record<string, unknown> }
/** The little of hast a code block's children need: text, and the flagged figure's span. */
type HastNode = { type: "text"; value: string } | { type: "element"; tagName: "span"; properties: Record<string, unknown>; children: HastNode[] };

const flagged = (children: MdNode[]): MdNode =>
  ({ type: "unverified", children, data: { hName: "span", hProperties: { [FLAG_PROPERTY]: true } } });

/** A value that still holds tags (inside code, or text Markdown didn't read as HTML), split into pieces made by
 *  `plain`, each pair's inside made by `flag`; stray tags dropped. */
function split<T>(value: string, plain: (value: string) => T, flag: (figure: string) => T): T[] {
  const out: T[] = [];
  let at = 0;
  for (const pair of value.matchAll(PAIR)) {
    const before = stripUnverified(value.slice(at, pair.index));
    if (before) out.push(plain(before));
    out.push(flag(pair[1]));
    at = pair.index + pair[0].length;
  }
  const rest = stripUnverified(value.slice(at));
  if (rest) out.push(plain(rest));
  return out;
}

const isTag = (node: MdNode | undefined, tag: string) => node?.type === "html" && node.value === tag;

function pairUp(parent: MdNode): void {
  const kids = parent.children;
  if (!kids) return;
  const next: MdNode[] = [];
  for (let i = 0; i < kids.length; i++) {
    const node = kids[i];
    if (isTag(node, UNVERIFIED_OPEN)) {
      let close = i + 1;
      while (close < kids.length && !isTag(kids[close], UNVERIFIED_CLOSE) && !isTag(kids[close], UNVERIFIED_OPEN)) close++;
      if (isTag(kids[close], UNVERIFIED_CLOSE)) {
        const inside = { type: "unverified", children: kids.slice(i + 1, close) };
        pairUp(inside);
        next.push(flagged(inside.children));
        i = close;
        continue;
      }
    }
    if ((node.type === "text" || node.type === "inlineCode") && node.value && hasUnverifiedTag(node.value)) {
      const make = (value: string): MdNode => ({ type: node.type, value });
      next.push(...split(node.value, make, (figure) => flagged([make(figure)])));
      continue;
    }
    // A code block is one leaf in mdast, so it gets its HTML children directly (`hChildren`, which replace the text of
    // its <code>, keeping its language class and every space): the figure in it is flagged like any other.
    if (node.type === "code" && node.value && hasUnverifiedTag(node.value)) {
      const text = (value: string): HastNode => ({ type: "text", value });
      const span = (figure: string): HastNode =>
        ({ type: "element", tagName: "span", properties: { [FLAG_PROPERTY]: true }, children: [text(figure)] });
      node.data = { ...node.data, hChildren: split(`${node.value}\n`, text, span) };
    }
    pairUp(node);
    next.push(node);
  }
  parent.children = next;
}

/** The remark plugin: every `<unverified>…</unverified>` pair in the tree becomes one flagged span. */
export function remarkUnverified() {
  return (tree: MdNode) => pairUp(tree);
}
