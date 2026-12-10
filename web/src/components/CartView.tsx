// The cart, the sheet's cart panel under its head (styles/cart.css; mockup markup 425–440, CSS 166–178): a line that
// says NACK filled it, then one line per product (its photo on a white mount, its title, the merchant that sells a
// partner product, and its price, with the quantity when there is more than one), then the total and Place order. The
// total is the server's `subtotal`, as given: nothing here adds anything up. No listing year or catalog label: to the
// shopper a store price is simply the store's (the product detail view names the source). A line opens its product's
// detail view: its title is the button, reaching over the line (cart.css).
//
// The lede and the lines are the panel's scrolling body (the Sheet resets it to the top on each cart change, through
// `bodyRef`); the total and Place order follow the last line, and stay in view at the sheet's foot when the lines
// outgrow it. Each change NACK makes shows where it happened: a new line soaks in, a line whose quantity or price
// changed inks its price in again, the total inks in again when it changes, and a removed line fades for a moment
// before it leaves. The lines the cart opens with arrive with the sheet, without any of this.
import { useEffect, useState, type AnimationEvent, type Ref } from "react";
import type { Cart, CartLine } from "../api/types";
import { formatMoney, linePrice, lineSource, safeHref } from "../format";
import { useCalm } from "../hooks/useCalm";
import { useOpenDetail } from "../state/detail";
import "../styles/sheet.css";
import "../styles/cart.css";
import { ProductPhoto } from "./ProductPhoto";

export interface CartViewProps {
  cart: Cart; busy: boolean; onPlaceOrder: () => void;
  /** The scrolling body (lede and lines), for the Sheet's scroll reset. */
  bodyRef?: Ref<HTMLDivElement>;
}

const LEDE = "NACK filled this from your conversation. Ask NACK to add or remove anything.";
const EMPTY = "Your cart is empty. Ask NACK to add something.";
const STILL_WORKING = "NACK is still working";
/** A removed line stays this long: it fades (`fade-ink`, 0.4 s lift), then, where the browser can animate a height,
 *  its space closes (0.35 s soak) so nothing below it jumps; then it leaves (cart.css). */
const CLOSES = typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("interpolate-size", "allow-keywords");
const LEAVE_MS = CLOSES ? 750 : 400;

const idOf = (line: CartLine) => line.card.product_id;

/** What the last changes marked, kept until each mark's animation has played (so a re-render never cuts one short). */
interface Marks { entered: ReadonlySet<string>; inked: ReadonlySet<string>; total: boolean }
/** A line NACK removed, fading where it was (`at`, its place in the cart before). */
interface Leaving { line: CartLine; at: number }
interface Seen { cart: Cart; marks: Marks; leaving: Leaving[] }

const NO_MARKS: Marks = { entered: new Set(), inked: new Set(), total: false };
const NO_LEAVING: Leaving[] = [];

/** The cart after a change NACK made: new marks join those still playing; removed lines start to leave. */
function afterChange(seen: Seen, cart: Cart, calm: boolean): Seen {
  const before = new Map(seen.cart.lines.map((line) => [idOf(line), line]));
  const ids = new Set(cart.lines.map(idOf));
  const still = (set: ReadonlySet<string>) => [...set].filter((id) => ids.has(id));
  const entered = cart.lines.filter((line) => !before.has(idOf(line))).map(idOf);
  const inked = cart.lines.filter((line) => {
    const old = before.get(idOf(line));
    return old !== undefined && (old.quantity !== line.quantity || old.unit_price !== line.unit_price);
  }).map(idOf);
  const removed = seen.cart.lines.flatMap((line, at) => (ids.has(idOf(line)) ? [] : [{ line, at }]));
  // A line put back while it was still leaving is simply there again. Unchanged, the list keeps its identity, so the
  // lines already leaving keep their timer.
  const kept = seen.leaving.filter((l) => !ids.has(idOf(l.line)));
  const same = removed.length === 0 && kept.length === seen.leaving.length;
  const leaving = calm ? NO_LEAVING : same ? seen.leaving : [...kept, ...removed];
  return {
    cart,
    marks: {
      entered: new Set([...still(seen.marks.entered), ...entered]),
      inked: new Set([...still(seen.marks.inked), ...inked]),
      total: seen.marks.total || seen.cart.subtotal !== cart.subtotal,
    },
    leaving,
  };
}

const without = (set: ReadonlySet<string>, id: string) => new Set([...set].filter((x) => x !== id));

/** The cart's lines with the leaving ones back in the places they had. */
function rowsOf(cart: Cart, leaving: Leaving[]): { line: CartLine; leaving: boolean }[] {
  const rows = cart.lines.map((line) => ({ line, leaving: false }));
  for (const l of [...leaving].sort((a, b) => a.at - b.at)) rows.splice(Math.min(l.at, rows.length), 0, { line: l.line, leaving: true });
  return rows;
}

export function CartView({ cart, busy, onPlaceOrder, bodyRef }: CartViewProps) {
  const calm = useCalm();
  const open = useOpenDetail();
  // The cart as last seen and what its changes marked: adjusted while rendering when NACK sends a new cart.
  const [seen, setSeen] = useState<Seen>(() => ({ cart, marks: NO_MARKS, leaving: NO_LEAVING }));
  let now = seen;
  if (seen.cart !== cart) {
    now = afterChange(seen, cart, calm);
    setSeen(now);
  }
  const { marks, leaving } = now;

  // Removed lines leave once they have faded.
  useEffect(() => {
    if (leaving.length === 0) return;
    const timer = setTimeout(() => setSeen((s) => ({ ...s, leaving: NO_LEAVING })), LEAVE_MS);
    return () => clearTimeout(timer);
  }, [leaving]);

  // A mark is cleared when its own animation ends (not one bubbling up from inside, such as a photo soaking in).
  const played = (clear: (m: Marks) => Marks, name: string) => (e: AnimationEvent) => {
    if (e.target === e.currentTarget && e.animationName === name) setSeen((s) => ({ ...s, marks: clear(s.marks) }));
  };

  const empty = cart.lines.length === 0;
  const waits = busy || empty;
  const rows = rowsOf(cart, leaving);

  return (
    <>
      <div className="sheet-body cart-body" ref={bodyRef}>
        {empty ? <p className="sheet-lede cart-empty">{EMPTY}</p> : <p className="sheet-lede">{LEDE}</p>}
        {rows.length > 0 && (
          <ul className="lines">
            {rows.map(({ line, leaving: gone }) => {
              const id = idOf(line);
              const partner = line.label === "partner, today";
              const source = lineSource(line);
              const photo = line.card.image_url ? safeHref(line.card.image_url) : null;
              return (
                <li
                  key={id}
                  className="line"
                  data-enter={(!gone && marks.entered.has(id)) || undefined}
                  data-leaving={gone || undefined}
                  aria-hidden={gone || undefined}
                  onAnimationEnd={played((m) => ({ ...m, entered: without(m.entered, id) }), "soak")}
                >
                  <ProductPhoto url={photo} alt="" className="line-photo" />
                  <div>
                    <p className="line-title">
                      <button type="button" className="line-open" aria-haspopup="dialog" tabIndex={gone ? -1 : undefined}
                        onClick={() => open({ kind: "card", card: line.card })}>
                        <span>{line.card.title}</span>
                      </button>
                    </p>
                    {source && <p className={partner ? "line-src partner" : "line-src"}>{source}</p>}
                  </div>
                  {/* Keyed by what it says, so a second change while the first still inks in starts afresh. */}
                  <p
                    key={`${line.quantity}×${line.unit_price}`}
                    className="line-price"
                    data-ink={(!gone && marks.inked.has(id)) || undefined}
                    onAnimationEnd={played((m) => ({ ...m, inked: without(m.inked, id) }), "ink-in-rest")}
                  >
                    {linePrice(line)}
                  </p>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <div className="cart-foot">
        {!empty && (
          <>
            <p className="total">
              <span>Total</span>
              <span
                key={cart.subtotal}
                className="total-num"
                data-ink={marks.total || undefined}
                onAnimationEnd={played((m) => ({ ...m, total: false }), "ink-in-rest")}
              >
                {formatMoney(cart.subtotal)}
              </span>
            </p>
          </>
        )}
        <button
          type="button"
          className="place"
          disabled={waits}
          aria-disabled={waits || undefined}
          title={busy ? STILL_WORKING : undefined}
          onClick={onPlaceOrder}
        >
          Place order
        </button>
      </div>
    </>
  );
}
