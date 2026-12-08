// The side sheet: partner offers or the cart. Always mounted; closed, it is inert and hidden from
// assistive technology. Minimal body: the look comes later.
import type { Cart, SignedPartnerReport } from "../api/types";
import { conditionLabel, formatMoney, linePrice, lineSource, totalNote } from "../format";
import type { SheetTab } from "../state/conversation";

export interface SheetProps {
  open: boolean; tab: SheetTab; report: SignedPartnerReport | null; cart: Cart | null; busy: boolean;
  onTab: (tab: SheetTab) => void; onClose: () => void; onPlaceOrder: () => void;
}

function Offers({ report }: { report: SignedPartnerReport | null }) {
  if (!report) return <p>No partner offers yet.</p>;
  return (
    <ul className="offers">
      {report.report.records.map((record) => (
        <li key={record.partner_id}>
          <p>{record.title}</p>
          <ul>
            {record.offers.map((offer, i) => (
              <li key={i}>
                {offer.merchant}: {formatMoney(offer.price, offer.currency)}
                {conditionLabel(offer.condition) ? `, ${conditionLabel(offer.condition)?.toLowerCase()}` : ""}
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

function CartView({ cart, busy, onPlaceOrder }: { cart: Cart | null; busy: boolean; onPlaceOrder: () => void }) {
  const empty = !cart || cart.lines.length === 0;
  return (
    <div className="cart">
      {empty ? (
        <p>Your cart is empty. Ask NACK to add something.</p>
      ) : (
        <ul className="lines">
          {cart.lines.map((line) => (
            <li key={line.card.product_id}>
              <span>{line.card.title}</span> <span>{lineSource(line)}</span> <span>{linePrice(line)}</span>
            </li>
          ))}
        </ul>
      )}
      {!empty && (
        <>
          <p className="total"><span>Simulated total</span> <span>{formatMoney(cart.subtotal)}</span></p>
          <p className="total-note">{totalNote(cart)}</p>
        </>
      )}
      <button type="button" className="place" disabled={busy || empty} title={busy ? "NACK is still working" : undefined} onClick={onPlaceOrder}>
        Place order
      </button>
    </div>
  );
}

export function Sheet({ open, tab, report, cart, busy, onTab, onClose, onPlaceOrder }: SheetProps) {
  const both = report !== null && cart !== null;
  return (
    <aside className="sheet" aria-label={tab === "partners" ? "Partner offers" : "Your cart"} aria-hidden={open ? undefined : true} inert={!open}>
      <button type="button" className="sheet-close" onClick={onClose}>Close</button>
      {both && (
        <div role="tablist" aria-label="Sheet">
          <button type="button" role="tab" aria-selected={tab === "partners"} onClick={() => onTab("partners")}>Offers</button>
          <button type="button" role="tab" aria-selected={tab === "cart"} onClick={() => onTab("cart")}>Cart</button>
        </div>
      )}
      {tab === "partners" ? <Offers report={report} /> : <CartView cart={cart} busy={busy} onPlaceOrder={onPlaceOrder} />}
    </aside>
  );
}
