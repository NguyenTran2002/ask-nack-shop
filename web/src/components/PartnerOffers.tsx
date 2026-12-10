// Partner offers, the body of the sheet's partner panel (styles/sheet.css; mockup markup 441–465, CSS 179–193): what
// NACK's partner search understood it was looking for, then each partner product with its photo, its title, how many
// merchants offer it, the spread of their prices on a short rule (three offers or more), and the offers themselves,
// cheapest first: the three cheapest, then "+N more" for the rest (a group can carry many offers, some from sellers
// whose listing is something else; the detail view lists them all). Each offer is a link to its merchant (new tab), its
// price, its condition and the fields Shopify marks as inferred. A product's photo and title open the product detail
// view, and so does a click anywhere on an offer's row but its link. Where the offers came from (Shopify's catalog) is
// the detail view's to say, not the list's. Everything here came from merchants: it is shown as plain text, and an
// offer's URL becomes a link only if it is http or https.
import { useEffect, useId, useRef, useState, type MouseEvent } from "react";
import type { PartnerOffer, PartnerProduct, SignedPartnerReport } from "../api/types";
import { conditionLabel, formatMoney, safeHref } from "../format";
import { byPrice, fieldWords, offersSummary } from "../partner";
import { useOpenDetail } from "../state/detail";
import "../styles/tag.css"; // .inferred, shared with the tags
import "../styles/sheet.css";
import { ExternalIcon } from "./Icons";
import { ProductPhoto } from "./ProductPhoto";

const NO_MATCH = "No partner merchant had a match.";
const LEAD_IN = "Searched partner merchants for";
/** Two offers read well enough as two lines; the rule earns its place from three. */
const RANGE_FROM = 3;
/** The range's dots run from 4% to 96% of the rule, as the mockup's sit, so the end dots stay clear of its ends. */
const TRACK_FROM = 4;
const TRACK_SPAN = 92;

/** Offers a group shows before "+N more". */
export const OFFERS_SHOWN = 3;

/** Where each offer sits between the lowest and highest price, when there are three or more prices in one currency to
 *  compare (0 is the lowest, 1 the highest). Null for fewer offers, mixed currencies, or a single price. */
function priceSpread(offers: PartnerOffer[]): { currency: string; min: number; max: number; at: number[] } | null {
  if (offers.length < RANGE_FROM) return null;
  const currency = offers[0].currency;
  if (offers.some((o) => o.currency !== currency)) return null;
  const prices = offers.map((o) => o.price);
  const min = Math.min(...prices);
  const max = Math.max(...prices);
  if (max === min) return null;
  return { currency, min, max, at: prices.map((p) => (p - min) / (max - min)) };
}

const fieldNames = (fields: string[]) => fields.map(fieldWords).join(", ");

function Merchant({ offer }: { offer: PartnerOffer }) {
  const href = safeHref(offer.url);
  if (!href) return <span className="m">{offer.merchant}</span>;
  return (
    <a className="m" href={href} target="_blank" rel="noopener noreferrer">
      {offer.merchant}
      <span className="visually-hidden">, opens in a new tab</span>
      <ExternalIcon className="m-out" />
    </a>
  );
}

function Offer({ offer, onOpen }: { offer: PartnerOffer; onOpen: () => void }) {
  const condition = conditionLabel(offer.condition);
  const inferred = offer.inferred_fields.length > 0;
  // A click on the row opens the product (its offers in full); the merchant link keeps going to the merchant. The
  // product's own button above is the keyboard's way in.
  const open = (e: MouseEvent<HTMLLIElement>) => {
    if (!(e.target as Element).closest("a")) onOpen();
  };
  return (
    <li className="offer" onClick={open}>
      <Merchant offer={offer} />
      <span className="o-cost">
        <span className="o-price">{formatMoney(offer.price, offer.currency)}</span>
      </span>
      {(condition || inferred) && (
        <span className="o-meta">
          {condition && <span className="o-cond">{condition}</span>}
          {inferred && <em className="inferred">Inferred: {fieldNames(offer.inferred_fields)}</em>}
        </span>
      )}
    </li>
  );
}

function OfferGroup({ record, titleId }: { record: PartnerProduct; titleId: string }) {
  const open = useOpenDetail();
  const ranked = byPrice(record.offers);
  const offers = ranked.map((r) => r.offer);
  const spread = priceSpread(offers);
  const photo = record.image_url ? safeHref(record.image_url) : null;
  const [all, setAll] = useState(false);
  const more = ranked.length - OFFERS_SHOWN;
  const shown = all || more <= 0 ? ranked : ranked.slice(0, OFFERS_SHOWN);
  const list = useRef<HTMLUListElement>(null);
  // "+N more" goes away: focus moves to the first offer it revealed (its link, else the list), so keyboard users stay put.
  useEffect(() => {
    if (!all) return;
    const first = list.current?.children[OFFERS_SHOWN] as HTMLElement | undefined;
    (first?.querySelector<HTMLElement>("a") ?? first)?.focus({ preventScroll: true });
  }, [all]);
  return (
    <article className="offer-group" aria-labelledby={titleId}>
      {/* The title is the button (its reach stretched over the photo and summary, sheet.css), so the heading stays one. */}
      <div className="og-head">
        <ProductPhoto url={photo} alt="" className="og-photo" />
        <div>
          <h3 id={titleId}>
            <button type="button" className="og-open" aria-haspopup="dialog" onClick={() => open({ kind: "partner", record })}>
              <span>{record.title}</span>
            </button>
          </h3>
          <p>{offersSummary(record.offers)}</p>
        </div>
      </div>
      {spread && (
        // The same prices as the offers below, drawn: hidden from screen readers, which read each offer's price.
        <div aria-hidden="true">
          <div className="range">
            {spread.at.map((t, i) => <i key={i} style={{ left: `${+(TRACK_FROM + t * TRACK_SPAN).toFixed(2)}%` }} />)}
          </div>
          <div className="range-ends">
            <span>{formatMoney(spread.min, spread.currency)}</span>
            <span>{formatMoney(spread.max, spread.currency)}</span>
          </div>
        </div>
      )}
      <ul className="offers" ref={list}>
        {shown.map(({ offer, index }) => (
          <Offer key={index} offer={offer} onOpen={() => open({ kind: "partner", record, offer: index })} />
        ))}
      </ul>
      {!all && more > 0 && (
        <button type="button" className="more-offers" aria-label={`+${more} more: show ${more} more offers`} onClick={() => setAll(true)}>
          <span className="more-plus">+</span>{more} more
        </button>
      )}
    </article>
  );
}

export function PartnerOffers({ report }: { report: SignedPartnerReport }) {
  const id = useId();
  const { query_understood, records } = report.report;
  const ended = /[.!?…]$/.test(query_understood.trim());
  return (
    <>
      <p className="sheet-lede">
        <span className="lede-lead">{LEAD_IN}</span> <span>{query_understood}</span>{ended ? "" : "."}
      </p>
      {records.length === 0 && <p className="offers-none">{NO_MATCH}</p>}
      {records.map((record, i) => <OfferGroup key={`${i}-${record.partner_id}`} record={record} titleId={`${id}-product-${i}`} />)}
    </>
  );
}
