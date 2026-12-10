// Reading a listing's own words for the product detail view (ProductDetail.tsx): presentation only. The view never
// changes a listing's characters, only how they look: a title as long as a paragraph is set as the product's name (its
// separator drawn) with the rest of its line under it; a bullet's run-in lead ("Frame/Fork:", "NIPPLE FOR GROWING
// BABY.") is set apart, and shouting is set quieter, never re-cased; a category path shows as its last two levels. What
// goes is decoration only: marks before a bullet (✅ ★ 🦋 •; never a sign such as $ - + ~ ➖ ✖ that can belong to a
// value) and the 【】 around a lead's label. Markup the listing carries as text is drawn as that markup means: a stray
// tag (<b>, <br>) as nothing or a space, a character reference (&amp;) as its character. That is the listing's
// encoding, not its facts.

/** Where a listing title may be split: after a comma or a spaced bar, or before a parenthesis. Never at a dash: a dash
 *  can be a range ("Ages 3 - 5"), and a name line never ends in one; nor at a comma between digits, which is a number
 *  the 2020 data spaced ("1, 000 ml"). */
const SEPARATORS = [", ", " | ", " ("] as const;
/** A title this long or shorter is a name already. */
const SPLIT_FROM = 64;

export interface TitleParts {
  /** The product's name: the title up to the separator. */
  name: string;
  /** The separator's mark as the listing wrote it ("," or " |"; "" before a parenthesis), drawn at the end of the name. */
  sep: string;
  /** The rest of the title, from after the separator; null when the title is one name. */
  rest: string | null;
}

/** The title as a name and the rest of it: `name + sep + " " + rest` is the title. A title is split at its first
 *  separator between the 40th and the 90th character (else between the 28th and the 40th) that leaves the name's
 *  parentheses closed and at least eight characters after it. */
export function splitTitle(title: string): TitleParts {
  const whole: TitleParts = { name: title, sep: "", rest: null };
  if (title.length <= SPLIT_FROM) return whole;
  const cuts = SEPARATORS.flatMap((s) => {
    const at: number[] = [];
    for (let i = title.indexOf(s); i !== -1; i = title.indexOf(s, i + 1)) at.push(i);
    return at;
  }).sort((a, b) => a - b)
    .filter((i) => {
      const name = title.slice(0, i);
      const number = title.startsWith(", ", i) && /\d/.test(title.charAt(i - 1)) && /\d/.test(title.charAt(i + 2));
      return !number && (name.match(/\(/g) ?? []).length === (name.match(/\)/g) ?? []).length;
    });
  const at = cuts.find((i) => i >= 40 && i <= 90) ?? cuts.find((i) => i >= 28 && i < 40);
  if (at === undefined) return whole;
  const mark = SEPARATORS.find((s) => title.startsWith(s, at))!;
  const paren = mark === " (";
  const rest = title.slice(at + mark.length - (paren ? 1 : 0));
  if (rest.trim().length < 8) return whole;
  return { name: title.slice(0, at), sep: paren ? "" : mark.trimEnd(), rest };
}

/** A category path as a trail: its last two levels ("Bottle-Feeding › Nipples"). */
export function trailOf(path: string[]): string {
  return path.slice(-2).join(" › ");
}

export interface Point {
  /** The bullet's run-in lead exactly as the listing wrote it ("Frame/Fork:", "NIPPLE FOR GROWING BABY.", or the label
   *  a 【】 pair held, with a colon that followed it); null when it has none. */
  lead: string | null;
  /** The lead is shouted in capitals: the view sets it quieter (smaller, lighter, tracked), never in another case. */
  leadShouted: boolean;
  /** The rest of the bullet, as written. */
  body: string;
  /** The body is shouted in capitals (a whole sentence of them): set quieter too. */
  bodyShouted: boolean;
  /** The whole bullet as one line, as written but for its decorative marks: what shows when its lead isn't set apart. */
  line: string;
}

const LOWER = /\p{Ll}/u;
const capitalsIn = (s: string) => (s.match(/\p{Lu}/gu) ?? []).length;
/** Words in capitals only: no lower-case letter, and at least `least` capitals. */
const shouted = (s: string, least = 4) => !LOWER.test(s) && capitalsIn(s) >= least;

/** Marks a listing puts before a bullet, decoration only: emoji and pictographs, dingbats (✅ ✔ ✗ ❤ ➤), geometric shapes
 *  (■ ● ▶ ◆), stars and other miscellaneous symbols (★ ☑ ☀), the bullets • · ‣, and a √ or an arrow that a space
 *  follows; with the joiners, variation selectors and skin tones that ride on emoji. Never a sign that can belong to a
 *  value ($ - + ~ # < > ° ℃ % * and the like), a letter or a digit; and the dingbats and emoji that are signs or
 *  numerals are the listing's own characters, kept even first: ✕ ✖ (multiplication), ➕ ➖ ➗, the dingbat numerals ❶ to
 *  ➓ (U+2776–2793) and the digits with a stop or comma, 🄀 to 🄏 (U+1F100–1F10F). */
const MARK = "[\\u2022\\u00B7\\u2023\\u25A0-\\u25FF\\u2600-\\u26FF\\u2700-\\u2714\\u2717-\\u2775\\u2794\\u2798-\\u27BF" +
  "\\u2B00-\\u2BFF\\u{1F000}-\\u{1F0FF}\\u{1F110}-\\u{1FAFF}]";
const RIDER = "[\\uFE0E\\uFE0F\\u200D\\u20E3\\u{1F3FB}-\\u{1F3FF}]";
const LEADING_MARKS = new RegExp(`^(?:(?:${MARK}|[√\\u2190-\\u21FF](?=\\s))${RIDER}*\\s*)+`, "u");

/** A bullet without the decorative marks before it (LEADING_MARKS); a bullet that is nothing but marks stays whole. */
export function withoutMarks(text: string): string {
  const rest = text.replace(LEADING_MARKS, "");
  return rest.trim() === "" ? text : rest;
}

/** Named and numeric character references a listing may carry as text ("&amp;", "&#39;", "&nbsp;"). */
const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

/** A tag's attributes: `name=value` pairs only, so text that only looks like a tag ("<i love you>") isn't one. */
const ATTRS = `(?:\\s+[\\w-]+=(?:"[^"<>]*"|'[^'<>]*'|[^\\s"'<>]+))*\\s*\\/?>`;
/** Inline tags draw as nothing ("5<b>0</b>" is "50"); block tags as the break they stand for, a space. */
const INLINE_TAG = new RegExp(`<\\/?(?:b|i|u|em|strong|span|font)${ATTRS}`, "gi");
const BLOCK_TAG = new RegExp(`<\\/?(?:br|p|li|ul|ol|div)${ATTRS}`, "gi");

/** A listing's text as its own markup means it: an HTML tag left in it drawn as what it stands for (an inline tag as
 *  nothing, a block tag such as <br> as a space), and a character reference ("&amp;", "&#39;") as its character. Text
 *  that only looks like a tag ("<5 minutes", "<i love you>") is left alone: a tag here is a known name with only
 *  `name=value` attributes. Encoding, not facts: every character the listing means to show stays. */
export function plainText(text: string): string {
  return text
    .replace(INLINE_TAG, "")
    .replace(BLOCK_TAG, " ")
    .replace(/&(?:#(\d{1,7})|#x([\da-f]{1,6})|(amp|lt|gt|quot|apos|nbsp));/gi, (whole, dec, hex, name) => {
      if (name) return ENTITIES[name.toLowerCase()];
      const code = dec ? Number(dec) : parseInt(hex, 16);
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : whole;
    })
    .replace(/\s{2,}/g, " ")
    .trim();
}

/** A bullet as a run-in lead and its body, every character as the listing wrote it but the decorative marks before it
 *  (the view draws its own drop). A lead is the label a 【】 pair holds at its start (the pair is decoration and goes; a
 *  colon right after it joins the lead; anything else, a minus included, stays in the body), or the words before the
 *  first ": " or ". " in its first 64 characters: shouted in capitals (four letters or more), before either stop; or in
 *  mixed case, one to six words before a colon. Nothing is re-cased: shouting is the view's to set quieter. */
export function readPoint(item: string): Point {
  const text = withoutMarks(plainText(item));
  const line = text;
  const plain = { lead: null, leadShouted: false, body: text, bodyShouted: shouted(text, 12), line };
  const bracket = /^【\s*([^【】]{1,60}?)\s*】(\s*[:：])?\s*/u.exec(text);
  if (bracket && bracket[0].length < text.length) {
    const lead = `${bracket[1]}${(bracket[2] ?? "").trim()}`;
    const body = text.slice(bracket[0].length);
    return { lead, leadShouted: shouted(bracket[1]), body, bodyShouted: shouted(body, 12), line };
  }
  const found = /^(.{3,64}?)([:.])\s+(?=\S)/u.exec(text);
  if (!found) return plain;
  const [all, words, stop] = found;
  const body = text.slice(all.length);
  if (shouted(words)) return { lead: `${words}${stop}`, leadShouted: true, body, bodyShouted: shouted(body, 12), line };
  const count = words.trim().split(/\s+/).length;
  if (stop === ":" && count <= 6 && words.length <= 48 && !/https?:/.test(words)) {
    return { lead: `${words}:`, leadShouted: false, body, bodyShouted: false, line };
  }
  return plain;
}

/** A listing's bullets read as points. Leads are set apart only when at least half the bullets have one: a lone lead
 *  among plain bullets would read as emphasis, so there each bullet shows as its one line, as written. */
export function readPoints(items: string[]): Point[] {
  const points = items.map((item) => readPoint(item));
  if (points.filter((p) => p.lead !== null).length * 2 >= points.length) return points;
  return points.map((p) => ({ lead: null, leadShouted: false, body: p.line, bodyShouted: shouted(p.line, 12), line: p.line }));
}

/** Whether a title already begins with the brand as a whole word or words (so the brand needn't be said again): case,
 *  apostrophes and spacing aside. "Dr. Brown’s Natural…" names "Dr. Brown's"; "Legoland…" doesn't name "LEGO". */
export function titleNamesBrand(title: string, brand: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/[’']/g, "'").replace(/\s+/g, " ").trim();
  const t = norm(title);
  const b = norm(brand);
  return b !== "" && t.startsWith(b) && !/[\p{L}\p{N}]/u.test(t.charAt(b.length));
}
