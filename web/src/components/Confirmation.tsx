// The simulated order's confirmation (styles/confirmation.css; mockup markup 467–488): one large washi sheet, centered
// on the bare page, with Flow, "Order placed", the order number and date, each line with where its price comes from, the
// simulated total and a note that nothing was paid or sent. A verdigris seal sits pressed at its top right, and
// Continue chatting lies under it. The sheet lands, its ink soaks in and the seal is pressed each time it appears;
// `leaving` (the return) lifts it away and Continue fades, disabled, before the fresh Start page inks in. The take-over
// that clears the conversation before it lands is the stage's (styles/takeover.css, App). The total is the order's
// `subtotal`, the server's, as given.
import { useLayoutEffect, useRef } from "react";
import { formatMoney, linePrice, lineSource } from "../format";
import { Paper } from "../paper/Paper";
import { formatOrderDate, type Order } from "../state/order";
import "../styles/confirmation.css";

export interface ConfirmationProps { order: Order; leaving: boolean; onContinue: () => void }

/** The mockup's deckle seed for the confirmation (its fourteenth torn piece, `17 + 13 * 37`). */
const RECEIPT_SEED = 498;

export function Confirmation({ order, leaving, onContinue }: ConfirmationProps) {
  // The page under the shopper has just been cleared: reading starts at the heading.
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => heading.current?.focus({ preventScroll: true }), []);

  return (
    <section className="receipt" aria-label="Order confirmation" data-leaving={leaving || undefined}>
      <div className="rc-wrap">
        <Paper seed={RECEIPT_SEED} large className="rc">
          <div className="rc-in">
            <p className="rc-brand">Flow</p>
            <h2 className="rc-title" tabIndex={-1} ref={heading}>Order placed</h2>
            <p className="rc-sim">A simulated order</p>
            <dl className="rc-meta">
              <dt>Order</dt><dd>{order.number}</dd>
              <dt>Date</dt><dd>{formatOrderDate(order.placedAt)}</dd>
            </dl>
            <ul className="rc-items">
              {order.lines.map((line) => (
                <li key={line.card.product_id}>
                  <span className="rc-item">{line.card.title}</span>
                  <span className="rc-price">{linePrice(line)}</span>
                  <small className={line.label === "partner, today" ? "partner" : undefined}>{lineSource(line)}</small>
                </li>
              ))}
            </ul>
            <div className="rc-total"><span>Simulated total</span><b>{formatMoney(order.subtotal)}</b></div>
            <p className="rc-note">No payment taken. Nothing was sent to any merchant.</p>
          </div>
          <div className="seal" role="img" aria-label="Flow seal, simulated"><b>Flow</b><small>simulated</small></div>
          <div className="seal-bloom" aria-hidden="true" />
        </Paper>
      </div>
      <button type="button" className="continue" disabled={leaving} onClick={onContinue}>Continue chatting</button>
    </section>
  );
}
