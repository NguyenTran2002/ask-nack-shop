// The simulated order's confirmation. Minimal body: the look comes later.
import { formatOrderDate, type Order } from "../state/order";
import { formatMoney, lineSource, linePrice } from "../format";

export interface ConfirmationProps { order: Order; leaving: boolean; onContinue: () => void }

export function Confirmation({ order, leaving, onContinue }: ConfirmationProps) {
  return (
    <section className="receipt" aria-label="Order confirmation" data-leaving={leaving || undefined}>
      <h2>Order placed</h2>
      <p className="order-number">{order.number}</p>
      <p className="order-date">{formatOrderDate(order.placedAt)}</p>
      <ul className="order-lines">
        {order.lines.map((line) => (
          <li key={line.card.product_id}>
            <span>{line.card.title}</span> <span>{lineSource(line)}</span> <span>{linePrice(line)}</span>
          </li>
        ))}
      </ul>
      <p className="order-total"><span>Simulated total</span> <span>{formatMoney(order.subtotal)}</span></p>
      <button type="button" className="continue" disabled={leaving} onClick={onContinue}>Continue chatting</button>
    </section>
  );
}
