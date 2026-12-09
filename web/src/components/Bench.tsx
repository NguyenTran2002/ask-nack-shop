// The bench: while NACK works, each tool call lays its own small piece on the page under the working line, one row a
// call, strung on a thread of verdigris ink from the working line's drop (the open steps list's look, so the bench is
// visibly what folds into "N steps"). A search lays its query as a slip and a blank tag lands for each product found;
// reading listings turns a card for each; a price comparison seeks along a quiet scale, then gathers a dot for each
// comparable listing; a count tallies; calculate and convert_units ink in their figures; a partner search visits
// storefronts, then names the merchants; a cart call slides its line into a small cart slip. Every word and figure is the
// call's own or its result's (tools.ts): a product's title, price or photo appears only from a cart line this turn
// received. It is drawn for the eye only: the thread's status region says what NACK is doing.
// Past four rows the bench keeps its height and the oldest rows slip up out of view. When the answer lands, TurnView
// takes the bench out of the flow (`leaving`): its rows lift away and the answer inks in where they were.
import type { CSSProperties, ReactNode } from "react";
import { formatMoney, priceYear } from "../format";
import { deckle } from "../paper/deckle";
import { Paper } from "../paper/Paper";
import type { Step } from "../state/conversation";
import {
  benchSteps, calcFigures, calcResult, convertFigures, convertResult, facetSlip, searchSlip, summaryCount, toolKind, type ToolKind,
} from "../tools";
import { CheckoutIcon, PartnersIcon } from "./Icons";
import { ProductPhoto } from "./ProductPhoto";
import "../styles/tools.css";

/** Rows in view at once; older ones slip up out of it. */
export const BENCH_ROWS = 4;
const MAX_TAGS = 10;
const MAX_CARDS = 6;
const MAX_DOTS = 12;
const MAX_TALLY = 25;
const MAX_SHOPS = 4;
/** Each tag lands this long after the one before; the summary follows the last. */
const TAG_APART_MS = 45;

const css = (vars: Record<string, string | number>) => vars as CSSProperties;

/** A tiny torn tag's edge: a finer, shallower tear than a slip's, the same for an index on every render. */
const MINI_EDGES = Array.from({ length: 12 }, (_, i) => deckle(911 + i * 37, 0.9, 10));
/** Tiny pieces lie at hand-placed angles, cycled. */
const TILTS = ["-3deg", "2deg", "-1deg", "3deg", "-2deg", "1.5deg"];
const ROW_TILTS = ["-.6deg", ".45deg", "-.3deg", ".6deg"];

/** A product as a tiny blank tag: the place of its photo and two lines of ink for its words. It carries no title, price
 *  or photo: while NACK works, no card has arrived to give it one. `k` is its place in its row (it lands, turns and
 *  inks in that many steps after the first); `look` picks its torn edge and angle (by default its place). */
function Mini({ k, look = k, className = "" }: { k: number; look?: number; className?: string }) {
  return (
    <span className={className ? `mini ${className}` : "mini"}
      style={css({ "--deckle": MINI_EDGES[look % MINI_EDGES.length], "--tt": TILTS[look % TILTS.length], "--k": k })}>
      <i />
    </span>
  );
}

function Note({ text, delay = 0 }: { text?: string; delay?: number }) {
  return text ? <span className="t-note" style={css({ "--note-delay": `${delay}ms` })}>{text}</span> : null;
}

const Ghosts = ({ n }: { n: number }) => <>{Array.from({ length: n }, (_, k) => <Mini key={`g${k}`} k={k} className="ghost" />)}</>;

/** A blot of ink where a result will be written; it inks in `k` places into its row's figures. */
const Blot = ({ k = 0 }: { k?: number }) => <i className="blot" style={css({ "--k": k })} />;

interface VisualProps { step: Step; seed: number; photo?: string }

function SearchVisual({ step, seed, photo }: VisualProps) {
  const slip = searchSlip(step.args ?? {});
  const ids = step.productIds ?? [];
  const shown = Math.min(ids.length, MAX_TAGS);
  return (
    <>
      <Paper className="t-slip" seed={seed}>
        {slip.photo && photo && <img className="t-photo" src={photo} alt="" />}
        {slip.text && <span className="t-text">{slip.text}</span>}
        {slip.photo && !photo && !slip.text && <span className="t-text">your photo</span>}
        {slip.range && <span className="t-range">2023 range</span>}
      </Paper>
      <span className="t-found">
        {step.done ? Array.from({ length: shown }, (_, k) => <Mini key={k} k={k} />) : <Ghosts n={3} />}
        {step.done && ids.length > MAX_TAGS && <span className="t-more">+{ids.length - MAX_TAGS}</span>}
      </span>
      {step.done && <Note text={step.summary} delay={shown * TAG_APART_MS + 250} />}
    </>
  );
}

/** Tally marks in fives: four strokes and a fifth across them. */
function Tally({ n, ghost }: { n: number; ghost?: boolean }) {
  const marks: ReactNode[] = [];
  for (let k = 0; k < n; k++) {
    const group = Math.floor(k / 5);
    const slash = k % 5 === 4;
    marks.push(
      <i key={k} className={`stroke${slash ? " slash" : ""}${ghost ? " ghost" : ""}`}
        style={css({ "--x": `${group * 24 + (slash ? 0 : (k % 5) * 4.5)}px`, "--k": k })} />,
    );
  }
  return <span className="tally" style={css({ "--groups": Math.max(1, Math.ceil(n / 5)) })}>{marks}</span>;
}

function FacetsVisual({ step, seed }: VisualProps) {
  const slip = facetSlip(step.args ?? {});
  const count = Math.min(summaryCount(step.summary) ?? 0, MAX_TALLY);
  return (
    <>
      {slip && <Paper className="t-slip" seed={seed}><span className="t-text">{slip}</span></Paper>}
      {step.done ? <Tally n={count} /> : <Tally n={4} ghost />}
      {step.done && <Note text={step.summary} delay={count * 50 + 250} />}
    </>
  );
}

function ReadVisual({ step }: VisualProps) {
  const ids = Array.isArray(step.args?.ids) ? (step.args.ids as unknown[]) : [];
  const n = Math.min(ids.length || 3, MAX_CARDS);
  const read = new Set(step.productIds ?? []);
  return (
    <>
      <span className="fan">
        {Array.from({ length: n }, (_, k) => {
          const done = step.done ? (read.has(ids[k] as string) ? " read" : " missing") : "";
          return <Mini key={k} k={k} look={k + 3} className={`card${done}`} />;
        })}
      </span>
      {step.done && <Note text={step.summary} delay={n * 80 + 300} />}
    </>
  );
}

function PricesVisual({ step }: VisualProps) {
  const n = Math.min(step.productIds?.length ?? summaryCount(step.summary) ?? 0, MAX_DOTS);
  return (
    <>
      <Mini k={0} look={7} className="subject" />
      <span className="scale">
        {step.done
          ? Array.from({ length: n }, (_, k) => <i key={k} className="scale-dot" style={css({ "--x": (k + 0.5) / n, "--k": k })} />)
          : <i className="scale-seek" />}
      </span>
      {step.done && <Note text={step.summary} delay={n * 70 + 300} />}
    </>
  );
}

function CalcVisual({ step }: VisualProps) {
  const figures = calcFigures(step.args ?? {});
  const result = calcResult(step.summary);
  return (
    <>
      <span className="figures">
        {figures?.map((f, k) => (
          <span key={k} className={f.kind === "n" ? "fig-n" : "fig-o"} style={css({ "--k": k })}>{f.text}</span>
        ))}
        {figures && (result !== null || !step.done) && <span className="fig-eq" style={css({ "--k": figures.length })}>=</span>}
        {result !== null ? <span className="fig-result">{result}</span> : !step.done && <Blot k={(figures?.length ?? 0) + 1} />}
      </span>
      {step.done && result === null && <Note text={step.summary} />}
    </>
  );
}

/** A hairline arrow, drawn from left to right. */
const Arrow = () => (
  <svg className="fig-arrow" width="22" height="8" viewBox="0 0 22 8" fill="none" stroke="currentColor" strokeWidth="1"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M1 4h19M17 1.2 20.2 4 17 6.8" />
  </svg>
);

function ConvertVisual({ step }: VisualProps) {
  const figures = convertFigures(step.args ?? {});
  const result = convertResult(step.summary);
  return (
    <>
      <span className="figures">
        {figures && <span className="fig-n">{figures.from}</span>}
        {figures && <Arrow />}
        {result !== null
          ? <span className="fig-result">{result}</span>
          : !step.done && figures && <><Blot k={3} /><span className="fig-unit" style={css({ "--k": 3 })}>{figures.to}</span></>}
      </span>
      {step.done && result === null && <Note text={step.summary} />}
    </>
  );
}

function PartnersVisual({ step, seed }: VisualProps) {
  const request = step.tool === "ask_partners" && typeof step.args?.request === "string" ? step.args.request.trim() : "";
  const merchants = step.merchants;
  return (
    <>
      {request && <Paper className="t-slip" seed={seed}><span className="t-text">{request}</span></Paper>}
      <span className="shops">
        {merchants !== undefined
          ? merchants.slice(0, MAX_SHOPS).map((m, k) => (
            <Paper key={m} className="shop" seed={seed + 11 * (k + 1)} style={css({ "--tt": TILTS[k % TILTS.length], "--k": k })}>{m}</Paper>
          ))
          : (
            <>
              {[0, 1, 2].map((k) => (
                <Paper key={`g${k}`} className="shop ghost" seed={seed + 7 * (k + 1)} style={css({ "--tt": TILTS[(k + 1) % TILTS.length], "--k": k })}>
                  <PartnersIcon size={13} strokeWidth={1.4} />
                </Paper>
              ))}
              <i className="hop" />
            </>
          )}
        {merchants !== undefined && merchants.length > MAX_SHOPS && <span className="t-more">+{merchants.length - MAX_SHOPS}</span>}
      </span>
      {step.tool === "ask_partners" && step.done && <Note text={step.summary} delay={500} />}
    </>
  );
}

function CartVisual({ step, seed }: VisualProps) {
  const line = step.line ?? null;
  const viewing = step.tool === "cart_view";
  const classes = ["line-slip", line ? "" : "blank", step.lineGone ? "gone" : ""].filter(Boolean).join(" ");
  return (
    <>
      <Paper className="cart-slip" seed={seed}><CheckoutIcon size={17} strokeWidth={1.4} /></Paper>
      {!viewing && (
        <Paper className={classes} seed={seed + 5}>
          {line ? (
            <>
              <span className="line-photo"><ProductPhoto url={line.card.image_url} alt="" /></span>
              <span className="line-text">
                <span className="line-title">{line.card.title}</span>
                <span className="line-meta">{`× ${line.quantity} · ${formatMoney(line.unit_price)} ${priceYear(line.card)}`}</span>
              </span>
            </>
          ) : <><i className="line-ph" /><i className="line-hair" /></>}
        </Paper>
      )}
      {step.done && (viewing || !line) && <Note text={step.summary} delay={200} />}
    </>
  );
}

function OtherVisual({ step }: VisualProps) {
  return (
    <>
      <Mini k={0} look={9} className="page" />
      {step.done ? <Note text={step.summary} /> : <Blot k={2} />}
    </>
  );
}

const VISUALS: Record<ToolKind, (p: VisualProps) => ReactNode> = {
  search: SearchVisual, facets: FacetsVisual, read: ReadVisual, prices: PricesVisual, calculate: CalcVisual,
  convert: ConvertVisual, partners: PartnersVisual, cart: CartVisual, other: OtherVisual,
};

/** A row is done once its result is in (a partner search, once its report named the merchants). */
const isDone = (step: Step, kind: ToolKind) => step.done || (kind === "partners" && step.merchants !== undefined);

export interface BenchProps {
  steps: Step[];
  /** The shopper's photo for this turn (its slip's preview), for a search by photo. */
  photo?: string;
  /** The answer has landed: the bench is out of the flow and its rows lift away. */
  leaving?: boolean;
}

export function Bench({ steps, photo, leaving = false }: BenchProps) {
  const items = benchSteps(steps);
  if (items.length === 0) return null;
  const off = Math.max(0, items.length - BENCH_ROWS);
  return (
    <div className={leaving ? "bench leaving" : "bench"} aria-hidden="true"
      style={css({ "--rows": Math.min(items.length, BENCH_ROWS), "--off": off })}>
      <ol className="bench-list">
        {items.map((step, i) => {
          const kind = toolKind(step)!;
          const Visual = VISUALS[kind];
          const gone = i < off;
          const vars: Record<string, string | number> = { "--tilt": ROW_TILTS[i % ROW_TILTS.length] };
          if (!gone) vars["--j"] = i - off;
          return (
            <li key={step.callId ?? `step-${i}`} className={gone ? "tool gone" : "tool"} data-kind={kind}
              data-state={isDone(step, kind) ? "done" : "working"} style={css(vars)}>
              <Visual step={step} seed={401 + i * 29} photo={photo} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}
