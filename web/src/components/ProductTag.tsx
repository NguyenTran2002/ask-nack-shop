// A product NACK cited, as a deckled paper tag under the answer: the photo printed onto the washi, the title, the
// price with its listing year, then up to two quiet notes (the 2023 range, the model-judged color, or a partner's
// merchant). Tags rest at hand-placed angles and land on the page one after another (tag.css; when, motion/landing.ts).
// A tag is paper to look at, never a link (F1) and never a control.
import { useId, type CSSProperties, type ReactNode } from "react";
import type { ProductCard } from "../api/types";
import { COLOR_SWATCH, colorNote, priceText, priceYear, rangeLabel } from "../format";
import { LAND_AFTER_MS, LAND_APART_MS } from "../motion/landing";
import { Paper } from "../paper/Paper";
import { ProductPhoto } from "./ProductPhoto";
import "../styles/tag.css";

/** The mockup's resting angles for its three tags (CSS 125), cycled. */
const RESTS = ["rotate(-.6deg)", "rotate(.4deg) translateY(3px)", "rotate(-.2deg)"];
/** The mockup's deckle seeds for its three tags (`17 + 4 * 37`, then every other torn piece: each tag's photo box
 *  took the seed between), so the first three tear exactly as there. */
const tagSeed = (index: number) => 165 + index * 74;

function Swatches({ card }: { card: ProductCard }) {
  const colors = [...new Set([card.color_primary, card.color_secondary])].filter((c) => c != null);
  return (
    <span className="swatches" aria-hidden="true">
      {colors.map((c) => <span key={c} className="swatch" style={{ "--sw": COLOR_SWATCH[c] } as CSSProperties} />)}
    </span>
  );
}

/** Up to two quiet lines under the price: the range label, a partner's merchant, the judged color, in that order. */
function notes(card: ProductCard): ReactNode[] {
  const lines: ReactNode[] = [];
  const range = rangeLabel(card);
  if (range) lines.push(<p key="range" className="tag-note"><span className="range-label">{range}</span></p>);
  if (card.source === "partner") {
    const count = card.offer_count ?? 0;
    const from = `from ${card.merchant ?? "a partner merchant"}${count > 1 ? `, ${count} offers` : ""}`;
    const inferred = card.inferred_fields ?? [];
    lines.push(
      <p key="partner" className="tag-note partner">
        <span>{from}</span>
        {inferred.length > 0 && <em className="inferred" title={`Inferred by Shopify: ${inferred.join(", ")}`}>Inferred</em>}
      </p>,
    );
  }
  const color = colorNote(card);
  if (color) lines.push(<p key="color" className="tag-note"><Swatches card={card} />{color}</p>);
  return lines.slice(0, 2);
}

export interface ProductTagProps {
  card: ProductCard; index: number;
  /** ms before it lands; by default its place after an answer that has just appeared. */
  delay?: number;
  /** Shown by "+N more": it soaks in instead of landing, and can take focus (the button that revealed it is gone). */
  revealed?: boolean;
}

export function ProductTag({ card, index, delay = LAND_AFTER_MS + index * LAND_APART_MS, revealed = false }: ProductTagProps) {
  const price = priceText(card);
  const titleId = useId();
  return (
    <Paper
      as="article"
      seed={tagSeed(index)}
      className={revealed ? "tag revealed" : "tag"}
      aria-labelledby={titleId}
      tabIndex={revealed ? -1 : undefined}
      style={{ "--rest": RESTS[index % RESTS.length], "--land-delay": `${delay}ms` } as CSSProperties}
    >
      <div className="tag-photo"><ProductPhoto url={card.image_url} alt="" /></div>
      {/* Clamped to two lines; the whole title stays one hover away. */}
      <h3 className="tag-title" id={titleId} title={card.title}>{card.title}</h3>
      <p className="tag-price">
        {price !== null
          ? <><span className="price">{price}</span><span className="year">{priceYear(card)}</span></>
          : <span className="year">No listed price</span>}
      </p>
      {notes(card)}
    </Paper>
  );
}
