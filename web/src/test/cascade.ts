// The page's stylesheets as rules jsdom can match, for tests that check what a rendered element's CSS does to it. Vitest
// blanks CSS imports, and jsdom neither runs animations nor expands an `animation` shorthand that holds a `var()`, so a
// test reads the sheets' text itself: every plain rule (not in @media or @keyframes), split into its selectors, matched
// against an element with the element's own `matches`.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export interface Rule { selector: string; declarations: string[]; sheet: string }

const STYLES = resolve(dirname(fileURLToPath(import.meta.url)), "../styles");

/** A stylesheet's text, without its comments. */
export const sheetText = (name: string): string => readFileSync(resolve(STYLES, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

/** Split on commas outside parentheses (`:not(.a, .b)` stays whole). */
function topLevel(text: string, sep: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (c === "(") depth++;
    else if (c === ")") depth--;
    else if (c === sep && depth === 0) {
      out.push(text.slice(start, i));
      start = i + 1;
    }
  }
  out.push(text.slice(start));
  return out.map((s) => s.trim()).filter(Boolean);
}

/** Every plain rule of the sheets, one per selector, in source order. @media and @keyframes blocks are skipped (the tests
 *  look at the wide page; a keyframe is read with `keyframes`). */
export function rules(...sheets: string[]): Rule[] {
  const out: Rule[] = [];
  for (const sheet of sheets) {
    const css = sheetText(sheet);
    let i = 0;
    while (i < css.length) {
      const open = css.indexOf("{", i);
      if (open < 0) break;
      const prelude = css.slice(i, open).trim();
      // the block's end: the matching brace (an at-rule's block holds rules of its own)
      let depth = 1;
      let close = open + 1;
      for (; close < css.length && depth > 0; close++) {
        if (css[close] === "{") depth++;
        else if (css[close] === "}") depth--;
      }
      if (!prelude.startsWith("@")) {
        const declarations = topLevel(css.slice(open + 1, close - 1), ";");
        for (const selector of topLevel(prelude, ",")) out.push({ selector, declarations, sheet });
      }
      i = close;
    }
  }
  return out;
}

/** The rules that apply to `el` itself (pseudo-elements left out) and declare any animation property, in source order,
 *  each as "selector { the animation declarations }". */
export function animationsOn(el: Element, all: Rule[]): string[] {
  return all
    .filter((r) => !r.selector.includes("::") && el.matches(r.selector))
    .map((r) => ({ r, anim: r.declarations.filter((d) => /^animation(-[a-z-]+)?\s*:/.test(d)) }))
    .filter(({ anim }) => anim.length > 0)
    .map(({ r, anim }) => `${r.selector} { ${anim.join("; ")} }`);
}

/** A @keyframes block's body, e.g. " from { … } ". */
export function keyframes(sheet: string, name: string): string {
  const m = new RegExp(`@keyframes ${name} \\{(.*)\\}\\s*$`, "m").exec(sheetText(sheet));
  if (!m) throw new Error(`no @keyframes ${name} in ${sheet}`);
  return m[1];
}
