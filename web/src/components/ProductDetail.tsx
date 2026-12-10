// The product detail view: the full listing of any product the shopper sees, in the modal shell (Modal.tsx), and the
// one place that says where a product comes from (F54) and what was inferred about it.
//
// - A store product: what its card already says shows at once (photo, title, price); the rest arrives from
//   `GET /api/products/{catalog}/{id}` (api/detail.ts) and soaks in: the rating and count, brand, category path, age
//   range, the colors a model judged from the photo (labelled so, F6), the source ("2020 catalog" or "2023 range", with
//   the year it was listed), then the bullets, the details and the description, each folded when long.
// - A partner product: from the partner report the page already holds: its photo and title, every offer cheapest first
//   (merchant, a link to its own store in a new tab, price, condition), the source ("Shopify catalog"), and what Shopify
//   inferred, written as plain facts ("Condition: new (inferred by Shopify)"). A partner card whose report the page no
//   longer holds shows what its card carries.
// - The shopper's photo, full size.
// Never a link to a catalog product's original listing, and never the store presented as Amazon (F1): the text is the
// API's, cleaned of that (src/nackshop/api/detail.py); merchant text is plain text and a URL is a link only if http(s).
import { useEffect, useId, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import type { DetailOutcome, DetailSource } from "../api/detail";
import type { Catalog, Color, PartnerOffer, PartnerProduct, ProductCard, ProductDetail, SignedPartnerReport } from "../api/types";
import {
  COLOR_PROVENANCE, COLOR_SWATCH, colorNames, conditionLabel, formatMoney, priceOf, priceText, ratingText, safeHref,
  sourceText,
} from "../format";
import { useCalm } from "../hooks/useCalm";
import { byPrice, fieldWords, inferredOptions, lowestNewUsd } from "../partner";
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
/** A title longer than this is set a size smaller, so a paragraph of a listing title doesn't tower over its price. */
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

// --- pieces ------------------------------------------------------------------------------------------------------

/** The photo, large, on a white mount. */
function Print({ url, className = "" }: { url: string | null | undefined; className?: string }) {
  return (
    <div className={className ? `dv-print ${className}` : "dv-print"}>
      <ProductPhoto url={url} alt="" />
    </div>
  );
}

/** One fact: a quiet label and its words. */
function Fact({ label, children, note }: { label: string; children: ReactNode; note?: ReactNode }) {
  return (
    <div className="dv-fact">
      <dt>{label}</dt>
      <dd>{children}{note && <span className="dv-fact-note">{note}</span>}</dd>
    </div>
  );
}

function Swatches({ colors }: { colors: Color[] }) {
  return (
    <span className="swatches" aria-hidden="true">
      {colors.map((c) => <span key={c} className="swatch" style={{ "--sw": COLOR_SWATCH[c] } as CSSProperties} />)}
    </span>
  );
}

/** A section with a heading; folded to its first part when long, with a toggle that says how much more there is. */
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

function About({ items }: { items: string[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const folds = items.length > ABOUT_SHOWN + 1;
  const shown = folds && !open ? items.slice(0, ABOUT_SHOWN) : items;
  return (
    <Section title="About this item" kind="about">
      <ul className="dv-about" id={id}>{shown.map((item, i) => <li key={i}>{item}</li>)}</ul>
      {folds && <FoldToggle open={open} onToggle={() => setOpen((o) => !o)} controls={id} more={`Show all ${items.length} points`} less="Show fewer" />}
    </Section>
  );
}

function Specs({ rows }: { rows: ProductDetail["specs"] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const folds = rows.length > SPECS_SHOWN + 1;
  const shown = folds && !open ? rows.slice(0, SPECS_SHOWN) : rows;
  return (
    <Section title="Details" kind="specs">
      <dl className="dv-specs" id={id}>
        {shown.map((row, i) => <div key={i}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}
      </dl>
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
        {paragraphs.map((p, i) => <p key={i}>{p}</p>)}
      </div>
      {folds && <FoldToggle open={open} onToggle={() => setOpen((o) => !o)} controls={id} more="Read more" less="Read less" />}
    </Section>
  );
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
  const named = colorNames(colors[0], colors[1]);
  const where = sourceText(catalog);
  const rating = detail?.rating != null ? ratingText(detail.rating, detail.rating_count) : null;

  return (
    <div className="dv-body" aria-busy={outcome === null || undefined}>
      <div className="dv-top">
        <Print url={photo} />
        <div className="dv-head">
          {detail?.brand && <p className="dv-eyebrow">{detail.brand}</p>}
          <h2 id={titleId} tabIndex={-1} data-autofocus data-long={title.length > LONG_TITLE || undefined}>{title}</h2>
          {rating && (
            <p className="dv-rating">
              <span className="dv-drop" aria-hidden="true" />
              <span>{rating.score}</span>
              {rating.count && <span className="dv-rating-count">{rating.count}</span>}
            </p>
          )}
          <p className="dv-price">{price ?? <span className="dv-no-price">No listed price</span>}</p>
          <dl className="dv-facts">
            {detail && detail.category_path.length > 0 && (
              <Fact label="Category">{detail.category_path.join(" › ")}</Fact>
            )}
            {detail?.age && <Fact label="Ages">{detail.age}</Fact>}
            {named && (
              <Fact label={colors.length > 1 ? "Colors" : "Color"} note={COLOR_PROVENANCE}>
                <Swatches colors={colors} />{named}
              </Fact>
            )}
            <Fact label="Source" note={where.note}>{where.name}</Fact>
          </dl>
        </div>
      </div>
      {outcome === null && <Pending />}
      {outcome !== null && !outcome.ok && (
        <div className="dv-trouble" role="status">
          <p>{outcome.message}</p>
          {outcome.reason !== "missing" && (
            <button type="button" className="dv-retry" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
          )}
        </div>
      )}
      {detail && (
        <div className="dv-sections">
          {detail.about.length > 0 && <About items={detail.about} />}
          {detail.specs.length > 0 && <Specs rows={detail.specs} />}
          {detail.description.length > 0 && <Description paragraphs={detail.description} />}
        </div>
      )}
    </div>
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

/** An offer's condition as a plain fact, saying so when Shopify inferred it. */
function conditionFact(offer: PartnerOffer): string | null {
  const label = conditionLabel(offer.condition);
  if (!label) return null;
  return offer.inferred_fields.includes("condition") ? `Condition: ${label.toLowerCase()} (${INFERRED})` : `Condition: ${label.toLowerCase()}`;
}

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
  // "from" the price its tag shows (the cheapest new offer in dollars), else the cheapest offer listed.
  const cheapest = lowestNewUsd(record.offers) ?? offers[0]?.offer;
  const photo = record.image_url ? safeHref(record.image_url) : null;
  const where = sourceText("partner");
  const count = `${offers.length} ${offers.length === 1 ? "offer" : "offers"}${merchants > 1 ? ` from ${merchants} merchants` : ""}`;
  return (
    <div className="dv-body">
      <div className="dv-top">
        <Print url={photo} />
        <div className="dv-head">
          <p className="dv-eyebrow">Partner merchants</p>
          <h2 id={titleId} tabIndex={-1} data-autofocus data-long={record.title.length > LONG_TITLE || undefined}>{record.title}</h2>
          {cheapest && (
            <p className="dv-price">
              <span className="dv-from">from</span> {formatMoney(cheapest.price, cheapest.currency)}
            </p>
          )}
          <dl className="dv-facts">
            <Fact label="Offers">{count}</Fact>
            <Fact label="Source" note={where.note}>{where.name}</Fact>
          </dl>
        </div>
      </div>
      <div className="dv-sections">
        <Section title="Offers" kind="offers">
          <ul className="dv-offers">
            {offers.map(({ offer: o, index }) => {
              const facts = [conditionFact(o), ...inferredOptions(record, index).map((opt) => `${capital(fieldWords(opt.name))}: ${opt.value} (${INFERRED})`)]
                .filter((f): f is string => f !== null);
              return (
                <li key={index} className="dv-offer" data-picked={offer === index || undefined}>
                  <MerchantLink merchant={o.merchant} url={o.url} />
                  <span className="dv-offer-price">{formatMoney(o.price, o.currency)}</span>
                  {facts.length > 0 && <span className="dv-offer-facts">{facts.join(" · ")}</span>}
                </li>
              );
            })}
          </ul>
        </Section>
      </div>
    </div>
  );
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** A partner card whose report the page no longer holds: what the card carries (its best offer). */
function PartnerCardView({ card, titleId }: { card: ProductCard; titleId: string }) {
  const price = priceText(card);
  const where = sourceText("partner");
  const condition = card.condition ? conditionLabel(card.condition) : null;
  const inferred = card.inferred_fields ?? [];
  const offers = card.offer_count ?? 0;
  return (
    <div className="dv-body">
      <div className="dv-top">
        <Print url={card.image_url ? safeHref(card.image_url) : null} />
        <div className="dv-head">
          <p className="dv-eyebrow">Partner merchants</p>
          <h2 id={titleId} tabIndex={-1} data-autofocus data-long={card.title.length > LONG_TITLE || undefined}>{card.title}</h2>
          {price && <p className="dv-price">{price}</p>}
          <dl className="dv-facts">
            {card.merchant && <Fact label="Merchant">{card.merchant}</Fact>}
            {condition && (
              <Fact label="Condition">{condition.toLowerCase()}{inferred.includes("condition") ? ` (${INFERRED})` : ""}</Fact>
            )}
            {offers > 1 && <Fact label="Offers">{`${offers} offers`}</Fact>}
            <Fact label="Source" note={where.note}>{where.name}</Fact>
          </dl>
        </div>
      </div>
    </div>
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
