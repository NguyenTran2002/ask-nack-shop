// The product detail view: the full listing of any product the shopper sees, in the modal shell (Modal.tsx), and the
// one place that says where a product comes from (F54) and what was inferred about it.
//
// One grid, two columns: the photo on its white mount at the left, pinned while the listing scrolls, with the colors a
// model judged from it as its caption (labelled so, F6); and at the right, in reading order, what the product is (a
// trail of its category, the title, the brand, rating and ages), its price, its source stamped under the price ("2020
// catalog", "2023 range" or "Shopify catalog", with the year it was listed or where its offers come from), then the rest:
// the listing's own words in sections, ruled off from the head; a rule across the sheet closes it.
// - A store product: what its card already says shows at once (photo, title, price, source); the rest arrives from
//   `GET /api/products/{catalog}/{id}` (api/detail.ts) and soaks in. A paragraph-long title is set as the product's
//   name with the rest of the line under it; bullets' run-in leads are set apart and shouting is set quieter, every
//   character as the listing wrote it (listing.ts). Bullets, details and description fold when long.
// - A partner product: from the partner report the page already holds: its photo and title, how many offers, "from" its
//   cheapest new dollar price, the source, the facts every offer shares said once (what Shopify inferred, labelled so),
//   then every offer cheapest first (merchant, a link to its own store in a new tab, price, and only what sets the offer
//   apart). A partner card whose report the page no longer holds shows what its card carries.
// - The shopper's photo, full size.
// Never a link to a catalog product's original listing, and never the store presented as Amazon (F1): the text is the
// API's, cleaned of that (src/nackshop/api/detail.py); merchant text is plain text and a URL is a link only if http(s).
import { useEffect, useId, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import type { DetailOutcome, DetailSource } from "../api/detail";
import type { CardSource, Catalog, Color, PartnerProduct, ProductCard, ProductDetail, SignedPartnerReport } from "../api/types";
import {
  COLOR_PROVENANCE, COLOR_SWATCH, colorNames, conditionLabel, formatMoney, priceOf, priceText, ratingText, safeHref,
  sourceText,
} from "../format";
import { useCalm } from "../hooks/useCalm";
import { plainText, readPoints, splitTitle, titleNamesBrand, trailOf } from "../listing";
import { byPrice, lowestNewUsd, sharedFacts, type OfferFact } from "../partner";
import type { DetailTarget } from "../state/detail";
import { ExternalIcon } from "./Icons";
import { Modal } from "./Modal";
import { ProductPhoto } from "./ProductPhoto";

/** How long the sheet takes to lift away (detail.css, `detail-out` and the veil's fade). */
export const DETAIL_LEAVE_MS = 340;
/** Bullets, details and description paragraphs shown before "Show all". */
const ABOUT_SHOWN = 4;
const SPECS_SHOWN = 8;
/** A description longer than this many characters is folded to its first lines. */
const DESCRIPTION_FOLD = 420;
const INFERRED = "inferred by Shopify";
/** A title longer than this that can't be split into a name and the rest is set a size smaller. */
const LONG_TITLE = 90;

export interface DetailModalProps {
  /** What to show; null closes it (it lifts away first). */
  target: DetailTarget | null;
  /** The partner report the page holds: a partner card's offers come from it. */
  report: SignedPartnerReport | null;
  source: DetailSource;
  onClose: () => void;
  fallbackFocus?: RefObject<HTMLElement | null>;
}

/** The open view, kept through its leaving so it lifts away with what it showed. */
export function DetailModal({ target, report, source, onClose, fallbackFocus }: DetailModalProps) {
  const calm = useCalm();
  const [shown, setShown] = useState<DetailTarget | null>(target);
  const [leaving, setLeaving] = useState(false);
  // Each opening is a fresh view (its own focus and folds), even the same product opened again while it lifts away.
  const [opening, setOpening] = useState(0);
  if (target !== null && (target !== shown || leaving)) {
    setShown(target);
    setLeaving(false);
    setOpening((n) => n + 1);
  } else if (target === null && shown !== null && !leaving) {
    if (calm) setShown(null);
    else setLeaving(true);
  }
  useEffect(() => {
    if (!leaving) return;
    const timer = window.setTimeout(() => { setShown(null); setLeaving(false); }, DETAIL_LEAVE_MS);
    return () => window.clearTimeout(timer);
  }, [leaving]);
  if (shown === null) return null;
  // A new product, or a new opening, replaces the view (keyed), so focus and folds start afresh.
  return <DetailView key={`${keyOf(shown)}#${opening}`} target={shown} report={report} source={source} onClose={onClose} leaving={leaving}
    fallbackFocus={fallbackFocus} />;
}

const keyOf = (t: DetailTarget) =>
  t.kind === "photo" ? `photo:${t.src}` : t.kind === "partner" ? `partner:${t.record.partner_id}:${t.offer ?? ""}` : `card:${t.card.source}:${t.card.product_id}`;

interface ViewProps {
  target: DetailTarget; report: SignedPartnerReport | null; source: DetailSource; onClose: () => void; leaving: boolean;
  fallbackFocus?: RefObject<HTMLElement | null>;
}

function DetailView({ target, report, source, onClose, leaving, fallbackFocus }: ViewProps) {
  const titleId = useId();
  const shell = (className: string, body: ReactNode, closeLabel = "Close product details") => (
    <Modal labelledBy={titleId} onClose={onClose} leaving={leaving} className={className} fallbackFocus={fallbackFocus}
      closeLabel={closeLabel}>
      {body}
    </Modal>
  );
  if (target.kind === "photo") return shell("photo-view", <PhotoView src={target.src} titleId={titleId} />, "Close your photo");
  if (target.kind === "partner") return shell("partner-view", <PartnerView record={target.record} offer={target.offer} titleId={titleId} />);
  const { card } = target;
  if (card.source === "partner") {
    const record = report?.report.records.find((r) => r.partner_id === card.product_id);
    return shell("partner-view", record
      ? <PartnerView record={record} titleId={titleId} />
      : <PartnerCardView card={card} titleId={titleId} />);
  }
  return shell("store-view", <StoreView card={card} catalog={card.source} source={source} titleId={titleId} />);
}

// --- the frame ---------------------------------------------------------------------------------------------------

/** The sheet's one grid: the print and its caption at the left (pinned while the words scroll), the words at the
 *  right, and a rule across both under them, where the sheet ends. The body is what scrolls. */
function Frame({ aside, busy, children }: { aside: ReactNode; busy?: boolean; children: ReactNode }) {
  return (
    <div className="dv-body" aria-busy={busy || undefined}>
      <div className="dv-grid">
        <div className="dv-aside">{aside}</div>
        <div className="dv-main">{children}</div>
        <div className="dv-end" aria-hidden="true" />
      </div>
    </div>
  );
}

/** The photo, large, on a white mount; a missing one is a blank slip of paper (detail.css). */
function Print({ url }: { url: string | null | undefined }) {
  return (
    <div className="dv-print">
      <ProductPhoto url={url} alt="" />
    </div>
  );
}

/** The title: a paragraph-long one is set as the product's name, its separator drawn at the end of it ("Name," or
 *  "Name |"; never at a dash), and the rest of the listing's line under it in quiet ink; every character of the title is drawn. */
function Title({ id, title: listed }: { id: string; title: string }) {
  const title = plainText(listed);
  const { name, sep, rest } = splitTitle(title);
  return (
    <h2 id={id} tabIndex={-1} data-autofocus data-long={(rest === null && title.length > LONG_TITLE) || undefined}>
      <span className="dv-name">{name}{sep}</span>
      {rest !== null && <>{" "}<span className="dv-rest">{rest}</span></>}
    </h2>
  );
}

/** Where the product comes from, stamped under its price: the catalog, and the year it was listed or where its offers
 *  come from. Pressed in as the sheet settles. */
function Source({ catalog }: { catalog: CardSource }) {
  const where = sourceText(catalog);
  return (
    <p className="dv-source">
      <span className="dv-stamp">{where.name}</span>
      <span className="dv-source-note">{where.note}</span>
    </p>
  );
}

function Swatches({ colors }: { colors: Color[] }) {
  return (
    <span className="swatches" aria-hidden="true">
      {colors.map((c) => <span key={c} className="swatch" style={{ "--sw": COLOR_SWATCH[c] } as CSSProperties} />)}
    </span>
  );
}

/** The colors a model judged from the photo: the print's caption, saying so. */
function ColorCaption({ colors }: { colors: Color[] }) {
  const named = colorNames(colors[0], colors[1]);
  if (!named) return null;
  return (
    <p className="dv-caption">
      <span className="visually-hidden">{colors.length > 1 ? "Colors: " : "Color: "}</span>
      <span className="dv-caption-main"><Swatches colors={colors} />{named}</span>
      <span className="dv-caption-note">{COLOR_PROVENANCE}</span>
    </p>
  );
}

/** A section of the listing, with its heading. */
function Section({ title, kind, children }: { title: string; kind: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className={`dv-section dv-${kind}-section`} aria-labelledby={id}>
      <h3 id={id}>{title}</h3>
      {children}
    </section>
  );
}

function FoldToggle({ open, onToggle, controls, more, less }: { open: boolean; onToggle: () => void; controls: string; more: string; less: string }) {
  return (
    <button type="button" className="dv-fold" aria-expanded={open} aria-controls={controls} onClick={onToggle}>
      {open ? less : more}
    </button>
  );
}

/** The listing's bullets, their run-in leads set apart where most have one, and shouting set quieter (never re-cased);
 *  folded to the first four when long. */
function About({ items }: { items: string[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const points = readPoints(items);
  const folds = points.length > ABOUT_SHOWN + 1;
  const shown = folds && !open ? points.slice(0, ABOUT_SHOWN) : points;
  return (
    <Section title="About this item" kind="about">
      <ul className="dv-about" id={id}>
        {shown.map(({ lead, leadShouted, body, bodyShouted }, i) => (
          <li key={i}>
            {lead && <><span className="dv-lead" data-shouted={leadShouted || undefined}>{lead}</span>{" "}</>}
            {bodyShouted ? <span className="dv-shouted">{body}</span> : body}
          </li>
        ))}
      </ul>
      {folds && <FoldToggle open={open} onToggle={() => setOpen((o) => !o)} controls={id} more={`Show all ${items.length} points`} less="Show fewer" />}
    </Section>
  );
}

/** Label and value rows; a value may carry a quiet note under it (what Shopify inferred). */
function Rows({ id, rows }: { id?: string; rows: { label: string; value: string; note?: string | null }[] }) {
  return (
    <dl className="dv-specs" id={id}>
      {rows.map((row, i) => (
        <div key={i}>
          <dt>{plainText(row.label)}</dt>
          <dd>{plainText(row.value)}{row.note && <span className="dv-note">{row.note}</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function Specs({ rows }: { rows: ProductDetail["specs"] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const folds = rows.length > SPECS_SHOWN + 1;
  const shown = folds && !open ? rows.slice(0, SPECS_SHOWN) : rows;
  return (
    <Section title="Details" kind="specs">
      <Rows id={id} rows={shown} />
      {folds && <FoldToggle open={open} onToggle={() => setOpen((o) => !o)} controls={id} more={`Show all ${rows.length} details`} less="Show fewer" />}
    </Section>
  );
}

function Description({ paragraphs }: { paragraphs: string[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const folds = paragraphs.join(" ").length > DESCRIPTION_FOLD;
  return (
    <Section title="Description" kind="description">
      <div className="dv-description" id={id} data-folded={(folds && !open) || undefined}>
        {paragraphs.map((p, i) => <p key={i}>{plainText(p)}</p>)}
      </div>
      {folds && <FoldToggle open={open} onToggle={() => setOpen((o) => !o)} controls={id} more="Read more" less="Read less" />}
    </Section>
  );
}

/** The listing under the head, ruled off from it. */
function Listing({ children }: { children: ReactNode }) {
  return <div className="dv-listing">{children}</div>;
}

// --- a store product ---------------------------------------------------------------------------------------------

type Loaded = { key: string; outcome: DetailOutcome | null };

function StoreView({ card, catalog, source, titleId }: { card: ProductCard; catalog: Catalog; source: DetailSource; titleId: string }) {
  const key = `${catalog}/${card.product_id}`;
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded>({ key, outcome: null });
  useEffect(() => {
    const controller = new AbortController();
    setLoaded((l) => (l.key === key && l.outcome?.ok ? l : { key, outcome: null }));
    void source(catalog, card.product_id, controller.signal).then((outcome) => {
      if (!controller.signal.aborted) setLoaded({ key, outcome });
    });
    return () => controller.abort();
  }, [key, catalog, card.product_id, source, attempt]);
  const outcome = loaded.key === key ? loaded.outcome : null;
  const detail = outcome?.ok ? outcome.detail : null;

  const title = detail?.title ?? card.title;
  const price = detail ? priceOf(detail.price_low, detail.price_high) : priceText(card);
  const photo = detail?.main_image_url ?? card.image_url;
  // The detail's colors once it is in (it has none where the colors aren't a real model's: the scripted demo's), the
  // card's until then.
  const colors = (detail ? [detail.color_primary, detail.color_secondary] : [card.color_primary, card.color_secondary])
    .filter((c, i, all): c is Color => c != null && all.indexOf(c) === i);
  const rating = detail?.rating != null ? ratingText(detail.rating, detail.rating_count) : null;
  // The brand, unless the title already begins with it.
  const brand = detail?.brand && !titleNamesBrand(plainText(title), plainText(detail.brand)) ? plainText(detail.brand) : null;
  const sections = detail && (detail.about.length > 0 || detail.specs.length > 0 || detail.description.length > 0);

  return (
    <Frame busy={outcome === null} aside={<><Print url={photo} /><ColorCaption colors={colors} /></>}>
      <header className="dv-head">
        {/* The trail's line is kept while the listing comes, so the title doesn't move when it arrives. */}
        <p className="dv-trail">{detail && detail.category_path.length > 0 ? plainText(trailOf(detail.category_path)) : ""}</p>
        <Title id={titleId} title={title} />
        {(brand || rating || detail?.age) && (
          <p className="dv-meta">
            {brand && <span className="dv-brand">by {brand}</span>}
            {rating && (
              <span className="dv-rating">
                <span className="dv-drop" aria-hidden="true" />
                <span>{rating.score}</span>
                {rating.count && <span className="dv-rating-count">{rating.count}</span>}
              </span>
            )}
            {detail?.age && <span className="dv-age">For ages {detail.age}</span>}
          </p>
        )}
        <p className="dv-price">{price ?? <span className="dv-no-price">No listed price</span>}</p>
        <Source catalog={catalog} />
      </header>
      {outcome === null && <Pending />}
      {outcome !== null && !outcome.ok && (
        <div className="dv-trouble" role="status">
          <p>{outcome.message}</p>
          {outcome.reason !== "missing" && (
            <button type="button" className="dv-retry" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
          )}
        </div>
      )}
      {sections && (
        <Listing>
          {detail.about.length > 0 && <About items={detail.about} />}
          {detail.specs.length > 0 && <Specs rows={detail.specs} />}
          {detail.description.length > 0 && <Description paragraphs={detail.description} />}
        </Listing>
      )}
      {detail && !sections && (
        <Listing><p className="dv-empty">This listing has no description or details.</p></Listing>
      )}
    </Frame>
  );
}

/** Where the listing's words will be: faint lines of ink, breathing, until they come. */
function Pending() {
  return (
    <div className="dv-pending" aria-hidden="true">
      {[92, 78, 85, 60].map((w, i) => <i key={i} style={{ width: `${w}%`, "--k": i } as CSSProperties} />)}
    </div>
  );
}

// --- a partner product -------------------------------------------------------------------------------------------

/** A fact every offer shares as a row: its value, and a quiet note saying it holds for every offer (when there are
 *  several) and that Shopify inferred it (when it did). */
const factRow = (offers: number) => (f: OfferFact) => ({
  label: f.name, value: f.value,
  note: [offers > 1 ? `all ${offers} offers` : null, f.inferred ? INFERRED : null].filter(Boolean).join(", ") || null,
});

/** What sets one offer apart from the rest, as a line: "Condition: Used (inferred by Shopify)". */
const factLine = (f: OfferFact) => `${f.name}: ${f.value}${f.inferred ? ` (${INFERRED})` : ""}`;

function MerchantLink({ merchant, url }: { merchant: string; url: string }) {
  const href = safeHref(url);
  if (!href) return <span className="dv-merchant">{merchant}</span>;
  return (
    <a className="dv-merchant" href={href} target="_blank" rel="noopener noreferrer">
      {merchant}
      <span className="visually-hidden">, opens in a new tab</span>
      <ExternalIcon className="m-out" />
    </a>
  );
}

function PartnerView({ record, offer, titleId }: { record: PartnerProduct; offer?: number; titleId: string }) {
  const offers = byPrice(record.offers);
  const merchants = new Set(record.offers.map((o) => o.merchant)).size;
  // "from" the price its tag shows (the cheapest new offer in dollars), else the cheapest offer listed; "new from" when a
  // dollar offer that isn't new is cheaper still (so "from" never reads above a price in the list); one offer's price is
  // simply its price.
  const newest = lowestNewUsd(record.offers);
  const cheapest = newest ?? offers[0]?.offer;
  const lower = newest !== null && record.offers.some((o) => o.currency === "USD" && o.price < newest.price);
  const photo = record.image_url ? safeHref(record.image_url) : null;
  const count = `${offers.length} ${offers.length === 1 ? "offer" : "offers"}${merchants > 1 ? ` from ${merchants} merchants` : ""}`;
  const { shared, own } = sharedFacts(record);
  return (
    <Frame aside={<Print url={photo} />}>
      <header className="dv-head">
        <Title id={titleId} title={record.title} />
        {offers.length > 0 && <p className="dv-meta"><span>{count}</span></p>}
        {cheapest && (
          <p className="dv-price">
            {offers.length > 1 && <><span className="dv-from">{lower ? "new from" : "from"}</span>{" "}</>}
            {formatMoney(cheapest.price, cheapest.currency)}
          </p>
        )}
        <Source catalog="partner" />
      </header>
      {offers.length > 0 && <Listing>
        <Section title="Offers" kind="offers">
          <ul className="dv-offers">
            {offers.map(({ offer: o, index }) => {
              const facts = own.get(index) ?? [];
              const picked = offer === index;
              return (
                <li key={index} className="dv-offer" data-picked={picked || undefined}>
                  <MerchantLink merchant={o.merchant} url={o.url} />
                  {picked && <span className="visually-hidden">, the offer you chose</span>}
                  <span className="dv-offer-price">{formatMoney(o.price, o.currency)}</span>
                  {facts.length > 0 && <span className="dv-offer-facts">{facts.map(factLine).join(" · ")}</span>}
                </li>
              );
            })}
          </ul>
        </Section>
        {shared.length > 0 && (
          <Section title="Details" kind="specs">
            <Rows rows={shared.map(factRow(offers.length))} />
          </Section>
        )}
      </Listing>}
    </Frame>
  );
}

/** A partner card whose report the page no longer holds: what the card carries (its best offer). */
function PartnerCardView({ card, titleId }: { card: ProductCard; titleId: string }) {
  const price = priceText(card);
  const condition = card.condition ? conditionLabel(card.condition) : null;
  const inferred = card.inferred_fields ?? [];
  const offers = card.offer_count ?? 0;
  const rows = [
    ...(card.merchant ? [{ label: "Merchant", value: card.merchant }] : []),
    ...(condition ? [{ label: "Condition", value: condition, note: inferred.includes("condition") ? INFERRED : null }] : []),
  ];
  return (
    <Frame aside={<Print url={card.image_url ? safeHref(card.image_url) : null} />}>
      <header className="dv-head">
        <Title id={titleId} title={card.title} />
        {offers > 1 && <p className="dv-meta"><span>{`${offers} offers`}</span></p>}
        {price && <p className="dv-price">{offers > 1 && <><span className="dv-from">from</span>{" "}</>}{price}</p>}
        <Source catalog="partner" />
      </header>
      {rows.length > 0 && (
        <Listing>
          <Section title="Details" kind="specs"><Rows rows={rows} /></Section>
        </Listing>
      )}
    </Frame>
  );
}

// --- the shopper's photo -----------------------------------------------------------------------------------------

function PhotoView({ src, titleId }: { src: string; titleId: string }) {
  return (
    <figure className="dv-photo">
      <div className="dv-photo-mount"><img src={src} alt="Your photo, full size" /></div>
      <figcaption id={titleId} tabIndex={-1} data-autofocus>Your photo</figcaption>
    </figure>
  );
}
