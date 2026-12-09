// What one tool call draws on the page, in the paper vocabulary, at about a fifth of the answer's tags: a search lays its
// query as a slip and a blank tag lands for each product found; reading listings turns a hand of cards; a price comparison
// seeks along a washi ruler, then gathers a dot for each comparable listing; a count tallies; calculate and convert_units
// ink in their figures; a partner search visits storefronts, then names the merchants; a cart call slides its line into a
// cart slip (or out of it). Every word and figure is the call's own or its result's (tools.ts): a product's title, price
// or photo appears only from a cart line this turn received.
// One component, two places: the bench draws each step with it while NACK works (Bench.tsx), and the opened steps draw the
// same step with it once the answer is in (Steps.tsx), `settled`: every piece at rest where the bench left it, nothing
// arriving again. A step's place among the turn's drawn steps (`index`) picks its row's tilt and its pieces' torn edges, so
// it looks the same in both. The result's words (its caption) ink in the moment its pieces start to land, never after.
import type { CSSProperties, ReactNode } from "react";
import { formatMoney, lineSource } from "../format";
import { deckle } from "../paper/deckle";
import { Paper } from "../paper/Paper";
import type { Step } from "../state/conversation";
import {
  calcFigures, calcResult, convertFigures, convertResult, facetSlip, searchSlip, summaryCount, toolKind, type ToolKind,
} from "../tools";
import { CheckoutIcon, PartnersIcon } from "./Icons";
import { ProductPhoto } from "./ProductPhoto";
import "../styles/tools.css";

const MAX_TAGS = 5;
const MAX_CARDS = 6;
const MAX_DOTS = 12;
const MAX_TALLY = 25;
/** Merchant slips in a row: four, or two after a request slip (which may be 220 px), so the row keeps room for its
 *  caption beside them on the bench; "+N" says the rest. */
const MAX_SHOPS = 4;
const MAX_SHOPS_AFTER_REQUEST = 2;
/** What a partner report with no merchants says, where ask_partners would show its summary (the Partners button has none). */
const NO_OFFERS = "No partner offers found";
const NBSP = "\u00a0";

const css = (vars: Record<string, string | number>) => vars as CSSProperties;

/** A tag's torn edge and its photo window's: finer tears than a slip's, the same for an index on every render. */
const TAG_EDGES = Array.from({ length: 12 }, (_, i) => deckle(911 + i * 37, 1.2, 14));
const WINDOW_EDGES = Array.from({ length: 12 }, (_, i) => deckle(1307 + i * 41, 0.8, 10));
/** Tags lie at hand-placed angles within 3° of straight, cycled. */
const TILTS = ["-3deg", "2deg", "-1deg", "3deg", "-2deg", "1.5deg"];
const ROW_TILTS = ["-.6deg", ".45deg", "-.3deg", ".6deg"];

/** A product as a blank tag (40 × 52): a white photo window and two lines of ink for its words. It carries no title,
 *  price or photo: while NACK works, no card has arrived to give it one. `k` is its place in its row (it lands, turns and
 *  inks in that many steps after the first); `look` picks its torn edges; `tilt` overrides its angle. */
function Tag({ k, look = k, tilt, className = "" }: { k: number; look?: number; tilt?: string; className?: string }) {
  return (
    <span className={className ? `mini ${className}` : "mini"}
      style={css({
        "--deckle": TAG_EDGES[look % TAG_EDGES.length], "--deckle-w": WINDOW_EDGES[look % WINDOW_EDGES.length],
        "--tt": tilt ?? TILTS[look % TILTS.length], "--k": k,
      })}>
      <i />
    </span>
  );
}

/** The words a result came back with: they ink in as its pieces start to land (tools.css), so the shopper reads what
 *  happened while it is drawn, not after. */
const Note = ({ text }: { text?: string }) => (text ? <span className="t-note">{text}</span> : null);

/** "+N" for what a row has no room to draw. */
const More = ({ n }: { n: number }) => (n > 0 ? <span className="t-more">+{n}</span> : null);

const Ghosts = ({ n }: { n: number }) => <>{Array.from({ length: n }, (_, k) => <Tag key={`g${k}`} k={k} className="ghost" />)}</>;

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
      </Paper>
      <span className="t-found">
        {step.done ? Array.from({ length: shown }, (_, k) => <Tag key={k} k={k} />) : <Ghosts n={3} />}
        {step.done && <More n={ids.length - MAX_TAGS} />}
      </span>
      {step.done && <Note text={step.summary} />}
    </>
  );
}

/** Tally marks in fives: four strokes and a fifth across them. */
function Tally({ n, ghost }: { n: number; ghost?: boolean }) {
  const marks: ReactNode[] = [];
  for (let k = 0; k < n; k++) {
    const slash = k % 5 === 4;
    marks.push(
      <i key={k} className={`stroke${slash ? " slash" : ""}${ghost ? " ghost" : ""}`}
        style={css({ "--x": `${Math.floor(k / 5) * 30 + (slash ? 0 : (k % 5) * 6)}px`, "--k": k })} />,
    );
  }
  return <span className="tally" style={css({ "--groups": Math.max(1, Math.ceil(n / 5)) })}>{marks}</span>;
}

function FacetsVisual({ step, seed }: VisualProps) {
  const slip = facetSlip(step.args ?? {});
  const count = summaryCount(step.summary) ?? 0;
  const drawn = Math.min(count, MAX_TALLY);
  return (
    <>
      {slip && <Paper className="t-slip" seed={seed}><span className="t-text">{slip}</span></Paper>}
      {step.done ? <Tally n={drawn} /> : <Tally n={4} ghost />}
      {step.done && <More n={count - MAX_TALLY} />}
      {step.done && <Note text={step.summary} />}
    </>
  );
}

/** A hand of cards fans within 6° either side of straight, around their bottom edge. */
const fanTilt = (k: number, n: number) => `${n === 1 ? 0 : Math.round((-6 + (12 * k) / (n - 1)) * 10) / 10}deg`;

function ReadVisual({ step }: VisualProps) {
  const ids = Array.isArray(step.args?.ids) ? (step.args.ids as unknown[]) : [];
  const n = Math.min(ids.length || 1, MAX_CARDS); // a call that named no ids reads at least one listing: one card
  const read = new Set(step.productIds ?? []);
  return (
    <>
      <span className="fan">
        {Array.from({ length: n }, (_, k) => {
          const done = step.done ? (read.has(ids[k] as string) ? " read" : " missing") : "";
          return <Tag key={k} k={k} look={k + 3} tilt={fanTilt(k, n)} className={`card${done}`} />;
        })}
      </span>
      {step.done && <Note text={step.summary} />}
    </>
  );
}

function PricesVisual({ step, seed }: VisualProps) {
  const count = step.productIds?.length ?? summaryCount(step.summary) ?? 0;
  const n = Math.min(count, MAX_DOTS);
  return (
    <>
      <Tag k={0} look={7} className="subject" />
      {/* A washi ruler: a line with end ticks, no axis and no labels. Its dots are evenly spaced, one per comparable
          listing, since no price is known yet. */}
      <Paper className="ruler" seed={seed}>
        <span className="scale">
          {step.done
            ? Array.from({ length: n }, (_, k) => <i key={k} className="scale-dot" style={css({ "--x": (k + 0.5) / n, "--k": k })} />)
            : <span className="scale-seek"><i /><i /></span>}
        </span>
      </Paper>
      {step.done && <More n={count - MAX_DOTS} />}
      {step.done && <Note text={step.summary} />}
    </>
  );
}

function CalcVisual({ step }: VisualProps) {
  const figures = calcFigures(step.args ?? {});
  const result = calcResult(step.summary);
  const KIND = { n: "fig-n", o: "fig-o", s: "fig-s" } as const;
  return (
    <>
      <span className="figures">
        {figures?.map((f, k) => <span key={k} className={KIND[f.kind]} style={css({ "--k": k })}>{f.text}</span>)}
        {figures && (result !== null || !step.done) && <span className="fig-eq" style={css({ "--k": figures.length })}>=</span>}
        {result !== null ? <span className="fig-result">{result}</span> : !step.done && <Blot k={(figures?.length ?? 0) + 1} />}
      </span>
      {step.done && result === null && <Note text={step.summary} />}
    </>
  );
}

/** A hairline arrow, drawn from left to right. */
const Arrow = () => (
  <svg className="fig-arrow" width="30" height="10" viewBox="0 0 30 10" fill="none" stroke="currentColor" strokeWidth="1.2"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    <path d="M1 5h27M24.5 1.5 28 5l-3.5 3.5" />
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
  const room = request ? MAX_SHOPS_AFTER_REQUEST : MAX_SHOPS;
  // A search that came back without a report (refused, failed) stops visiting: its storefronts rest.
  const resting = merchants === undefined && step.done;
  // ask_partners's own summary says what it found; a report that found no merchant says so for the Partners button too.
  const said = step.tool === "ask_partners" && step.done ? step.summary : merchants?.length === 0 ? NO_OFFERS : undefined;
  return (
    <>
      {request && <Paper className="t-slip" seed={seed}><span className="t-text">{request}</span></Paper>}
      <span className="shops">
        {merchants !== undefined
          ? merchants.slice(0, room).map((m, k) => (
            <Paper key={m} className="shop" seed={seed + 11 * (k + 1)} style={css({ "--tt": TILTS[k % TILTS.length], "--k": k })}>{m}</Paper>
          ))
          : (
            <>
              {[0, 1, 2].map((k) => (
                <Paper key={`g${k}`} className={resting ? "shop ghost still" : "shop ghost"} seed={seed + 7 * (k + 1)}
                  style={css({ "--tt": TILTS[(k + 1) % TILTS.length], "--k": k })}>
                  <PartnersIcon size={18} strokeWidth={1.4} />
                </Paper>
              ))}
              {!resting && <i className="hop" />}
            </>
          )}
        {merchants !== undefined && <More n={merchants.length - room} />}
      </span>
      <Note text={said} />
    </>
  );
}

function CartVisual({ step, seed }: VisualProps) {
  const line = step.line ?? null;
  // No listing year beside a store line's price (the store's price is simply its price); a partner line names its seller.
  const source = line ? lineSource(line) : null;
  const viewing = step.tool === "cart_view";
  // The direction is the tool's: a removal always slides its line out of the cart (with what is left, or struck through
  // when nothing is); an add slides it in. The content is the cart's.
  const classes = ["line-slip", line ? "" : "blank", step.tool === "cart_remove" ? "out" : "", step.lineGone ? "gone" : ""];
  return (
    <>
      <Paper className="cart-slip" seed={seed}><CheckoutIcon size={22} strokeWidth={1.4} /></Paper>
      {!viewing && (
        <Paper className={classes.filter(Boolean).join(" ")} seed={seed + 5}>
          {line ? (
            <>
              <span className="ls-photo"><ProductPhoto url={line.card.image_url} alt="" /></span>
              <span className="ls-text">
                <span className="ls-title">{line.card.title}</span>
                <span className="ls-meta">
                  <span className="ls-qty">× {line.quantity}</span>{" "}
                  <span className="ls-price">{formatMoney(line.unit_price)}</span>
                  {source && <>{NBSP}<span className="ls-src">{source}</span></>}
                </span>
              </span>
            </>
          ) : <><i className="line-ph" /><i className="line-hair" /></>}
        </Paper>
      )}
      {step.done && (viewing || !line) && <Note text={step.summary} />}
    </>
  );
}

function OtherVisual({ step }: VisualProps) {
  return (
    <>
      <Tag k={0} look={9} className="page" />
      {step.done ? <Note text={step.summary} /> : <Blot k={1} />}
    </>
  );
}

const VISUALS: Record<ToolKind, (p: VisualProps) => ReactNode> = {
  search: SearchVisual, facets: FacetsVisual, read: ReadVisual, prices: PricesVisual, calculate: CalcVisual,
  convert: ConvertVisual, partners: PartnersVisual, cart: CartVisual, other: OtherVisual,
};

/** A row is done once its result is in (a partner search, once its report named the merchants). */
const isDone = (step: Step, kind: ToolKind) => step.done || (kind === "partners" && step.merchants !== undefined);

export interface StepVisualProps {
  step: Step;
  /** The step's place among its turn's drawn steps (`benchSteps`): its row's tilt and its pieces' torn edges. */
  index: number;
  /** The shopper's photo for this turn (its slip's preview), for a search by photo. */
  photo?: string;
  /** The opened steps' record: every piece at rest, with no arrival motion and no waiting loop (tools.css). */
  settled?: boolean;
  /** The row's element: an item of the bench's list, or a block inside an item of the steps list. */
  as?: "li" | "div";
  className?: string;
  style?: Record<string, string | number>;
  /** The Partners button's own step, whose words open its turn: on a later turn the row waits for the scroll with them. */
  opening?: boolean;
  /** While it runs, what the step is doing, in its caption's place: the bench gives it to every row of a batch of calls
   *  made together (the working line names only the last), so no row works without words. Its result's take over. */
  doing?: string;
}

/** One step's row of pieces, or nothing for a step the bench draws nothing for (no tool call, and not the Partners
 *  button's search: a repair round, say). Drawn for the eye only: each place that shows it says the step in words. */
export function StepVisual({
  step, index, photo, settled = false, as: Row = "div", className, style, opening = false, doing,
}: StepVisualProps) {
  const kind = toolKind(step);
  if (kind === null) return null;
  const Visual = VISUALS[kind];
  const done = isDone(step, kind);
  const classes = ["tool", settled ? "settled" : "", className ?? ""].filter(Boolean).join(" ");
  return (
    <Row className={classes} data-kind={kind} data-state={done ? "done" : "working"}
      data-opening={opening || undefined} aria-hidden="true"
      style={css({ "--tilt": ROW_TILTS[index % ROW_TILTS.length], ...style })}>
      <Visual step={step} seed={401 + index * 29} photo={photo} />
      {!done && <Note text={doing} />}
    </Row>
  );
}
