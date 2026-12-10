// A product NACK cited, as a deckled paper tag under the answer: the photo printed onto the washi, the title and the
// price, and for a partner product the merchant whose offer it shows. No listing year, catalog or judged color: to the
// shopper a store price is simply the store's, and where the product comes from is the detail view's to say (F54).
// Tags rest at hand-placed angles and land on the page one after another (tag.css; when, motion/landing.ts). The whole
// tag opens the product detail view: its title is the button (named by the title), stretched over the tag. Never a
// link out (F1).
import { useId, type CSSProperties } from "react";
import type { ProductCard } from "../api/types";
import { priceText } from "../format";
import { LAND_AFTER_MS, LAND_APART_MS } from "../motion/landing";
import { Paper } from "../paper/Paper";
import { useOpenDetail } from "../state/detail";
import { ProductPhoto } from "./ProductPhoto";
import "../styles/tag.css";

/** The mockup's resting angles for its three tags (CSS 125), cycled. */
const RESTS = ["rotate(-.6deg)", "rotate(.4deg) translateY(3px)", "rotate(-.2deg)"];
/** The mockup's deckle seeds for its three tags (`17 + 4 * 37`, then every other torn piece: each tag's photo box
 *  took the seed between), so the first three tear exactly as there. */
const tagSeed = (index: number) => 165 + index * 74;

/** A partner product's merchant, and how many offers its group has. */
function partnerNote(card: ProductCard): string {
  const count = card.offer_count ?? 0;
  return `from ${card.merchant ?? "a partner merchant"}${count > 1 ? `, ${count} offers` : ""}`;
}

export interface ProductTagProps {
  card: ProductCard; index: number;
  /** ms before it lands; by default its place after an answer that has just appeared. */
  delay?: number;
  /** Shown by "+N more": it soaks in instead of landing. */
  revealed?: boolean;
}

export function ProductTag({ card, index, delay = LAND_AFTER_MS + index * LAND_APART_MS, revealed = false }: ProductTagProps) {
  const open = useOpenDetail();
  const price = priceText(card);
  const titleId = useId();
  return (
    <Paper
      as="article"
      seed={tagSeed(index)}
      className={revealed ? "tag revealed" : "tag"}
      aria-labelledby={titleId}
      style={{ "--rest": RESTS[index % RESTS.length], "--land-delay": `${delay}ms` } as CSSProperties}
    >
      <div className="tag-photo"><ProductPhoto url={card.image_url} alt="" /></div>
      {/* Clamped to two lines; the whole title stays one hover away. */}
      <h3 className="tag-title" id={titleId} title={card.title}>
        <button type="button" className="tag-open" aria-haspopup="dialog" onClick={() => open({ kind: "card", card })}>
          <span>{card.title}</span>
        </button>
      </h3>
      <p className="tag-price">
        {price !== null ? <span className="price">{price}</span> : <span className="no-price">No listed price</span>}
      </p>
      {card.source === "partner" && <p className="tag-note partner">{partnerNote(card)}</p>}
    </Paper>
  );
}
