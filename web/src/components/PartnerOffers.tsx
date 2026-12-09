// Partner offers, the body of the sheet's partner panel (styles/sheet.css; mockup markup 441–465, CSS 179–193): what
// NACK's partner search understood it was looking for, then each partner product with its photo, its title, how many
// merchants offer it, the spread of their prices on a short rule (three offers or more), and the offers themselves,
// cheapest first. Each offer is a link to its merchant (new tab), its price "today", its condition and the fields
// Shopify marks as inferred. The provenance line (`PartnerOffersFoot`) sits under the scrolling body, at the sheet's
// foot. Everything here came from merchants: it is shown as plain text, and an offer's URL becomes a link only if it is
// http or https.
import { useId } from "react";
import type { PartnerOffer, PartnerProduct, SignedPartnerReport } from "../api/types";
import { conditionLabel, formatMoney, safeHref } from "../format";
import "../styles/tag.css"; // .year and .inferred, shared with the tags
import "../styles/sheet.css";
import { ExternalIcon } from "./Icons";
import { ProductPhoto } from "./ProductPhoto";

const FOOT = "Found through Shopify’s catalog. Prices are today’s; nothing is bought here.";
const NO_MATCH = "No partner merchant had a match today.";
const LEAD_IN = "Searched partner merchants for";
/** Two offers read well enough as two lines; the rule earns its place from three. */
const RANGE_FROM = 3;
/** The range's dots run from 4% to 96% of the rule, as the mockup's sit, so the end dots stay clear of its ends. */
const TRACK_FROM = 4;
const TRACK_SPAN = 92;

/** "2 merchants" or "1 merchant", plus ", new" when every offer is new. */
function offersSummary(offers: PartnerOffer[]): string {
  if (offers.length === 0) return "No offers today";
  const merchants = new Set(offers.map((o) => o.merchant)).size;
  const count = merchants === 1 ? "1 merchant" : `${merchants} merchants`;
  return offers.every((o) => o.condition === "new") ? `${count}, new` : count;
}

/** The offers cheapest first within each currency, currencies in the order they first appear, ties in the report's
 *  order. Presentation only: the report itself is untouched. */
function byPrice(offers: PartnerOffer[]): PartnerOffer[] {
  const currencies = [...new Set(offers.map((o) => o.currency))];
  return offers
    .map((offer, i) => ({ offer, i }))
    .sort((a, b) => currencies.indexOf(a.offer.currency) - currencies.indexOf(b.offer.currency) || a.offer.price - b.offer.price || a.i - b.i)
    .map(({ offer }) => offer);
}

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

const fieldNames = (fields: string[]) => fields.map((f) => f.replace(/_/g, " ")).join(", ");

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

function Offer({ offer }: { offer: PartnerOffer }) {
  const condition = conditionLabel(offer.condition);
  const inferred = offer.inferred_fields.length > 0;
  return (
    <li className="offer">
      <Merchant offer={offer} />
      <span className="o-cost">
        <span className="o-price">{formatMoney(offer.price, offer.currency)}</span>
        <span className="year">today</span>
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
  const offers = byPrice(record.offers);
  const spread = priceSpread(offers);
  const photo = record.image_url ? safeHref(record.image_url) : null;
  return (
    <article className="offer-group" aria-labelledby={titleId}>
      <div className="og-head">
        <ProductPhoto url={photo} alt="" className="og-photo" />
        <div>
          <h3 id={titleId}>{record.title}</h3>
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
      <ul className="offers">
        {offers.map((offer, i) => <Offer key={i} offer={offer} />)}
      </ul>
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

/** Where the offers came from: the partner panel's foot, under its scrolling body. */
export function PartnerOffersFoot() {
  return <p className="sheet-foot">{FOOT}</p>;
}
