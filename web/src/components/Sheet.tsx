// The side sheet: one slot, a large washi sheet at the right, for the partner offers and the cart (styles/sheet.css).
// Always mounted: closed, it waits off the page, inert and hidden from assistive technology; opened, it drifts in and
// settles while the thread and composer slide left. Each panel is a head row that stays put (title, chip, Close), a
// body that scrolls, and a foot: the provenance line for partner offers, the total and Place order for the cart
// (CartView). With both a report and a cart, the tab row is the title (each panel's h2 stays for screen readers and
// focus), and a panel a tab brings in soaks in. A panel starts at its top whenever the sheet opens, its tab is chosen,
// or its content is replaced. When the shopper opens it (a pill), focus moves to the visible panel's heading, unless
// they are typing a message; when NACK opens it (a report or cart arriving in a turn), focus stays where it is (the
// thread's status region says so instead) and the sheet is the next stop for Tab after the composer. Closing from
// inside puts focus back where it was, or in the message box; closing because the page is going away (Place order)
// puts it nowhere, for the confirmation's heading to take.
import { useLayoutEffect, useId, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import type { Cart, SignedPartnerReport } from "../api/types";
import { Paper } from "../paper/Paper";
import type { SheetOpener, SheetTab } from "../state/conversation";
import "../styles/sheet.css";
import { CartView } from "./CartView";
import { CloseIcon } from "./Icons";
import { PartnerOffers, PartnerOffersFoot } from "./PartnerOffers";

export interface SheetProps {
  open: boolean; tab: SheetTab; report: SignedPartnerReport | null; cart: Cart | null; busy: boolean;
  onTab: (tab: SheetTab) => void; onClose: () => void; onPlaceOrder: () => void;
  /** Added by Task 11: where focus goes when the sheet closes and the control that opened it is gone (the message box). */
  fallbackFocus?: RefObject<HTMLElement | null>;
  /** Added by Task 11: who opened it. Only a sheet the shopper opened takes focus (default "shopper"). */
  openedBy?: SheetOpener;
  /** Added by the final fix wave: closing gives focus back (default). False while the stage takes the conversation away
   *  (Place order's take-over): focus then leaves the sheet for nowhere, and the confirmation's heading takes it. */
  returnFocus?: boolean;
}

/** The mockup's deckle seed for the partner sheet (its thirteenth torn piece, `17 + 12 * 37`). */
const SHEET_SEED = 461;
const TABS: readonly SheetTab[] = ["partners", "cart"];
const TITLE: Record<SheetTab, string> = { partners: "Partner offers", cart: "Your cart" };
const TAB_NAME: Record<SheetTab, string> = { partners: "Partner offers", cart: "Cart" };
const CLOSE_NAME: Record<SheetTab, string> = { partners: "Close partner offers", cart: "Close the cart" };

/** The shopper is typing: a text box with words in it has focus. The sheet opening must not take them away from it. */
function typingDraft(el: Element | null): boolean {
  if (el instanceof HTMLTextAreaElement) return el.value.trim() !== "";
  return el instanceof HTMLInputElement && (el.type === "text" || el.type === "search") && el.value.trim() !== "";
}

/** A cart tab with nothing in it yet (an error put back the cart from before) shows an empty cart. */
const NO_CART: Cart = { lines: [], subtotal: 0 };

export function Sheet({
  open, tab, report, cart, busy, onTab, onClose, onPlaceOrder, fallbackFocus, openedBy = "shopper", returnFocus = true,
}: SheetProps) {
  const id = useId();
  const sheetRef = useRef<HTMLElement>(null);
  const bodies = useRef<Partial<Record<SheetTab, HTMLDivElement | null>>>({});
  const headings = useRef<Partial<Record<SheetTab, HTMLHeadingElement | null>>>({});
  const tabButtons = useRef<Partial<Record<SheetTab, HTMLButtonElement | null>>>({});
  const both = report !== null && cart !== null;
  const panels = both ? TABS : [tab];
  const tabId = (t: SheetTab) => `${id}-${t}-tab`;
  const panelId = (t: SheetTab) => `${id}-${t}-panel`;

  // A panel a tab brought in while the sheet was open soaks in; the panel the sheet opens on arrives with the sheet.
  const [seen, setSeen] = useState({ open, tab });
  const [entering, setEntering] = useState<SheetTab | null>(null);
  if (seen.open !== open || seen.tab !== tab) {
    setSeen({ open, tab });
    setEntering(open && seen.open && seen.tab !== tab ? tab : null);
  }

  // Focus follows the sheet: in when the shopper opens it, back out when it closes. A sheet NACK opened, or one already
  // open at mount (a dev scene), takes nothing.
  const wasOpen = useRef(open);
  const before = useRef<Element | null>(null);
  useLayoutEffect(() => {
    if (open === wasOpen.current) return;
    wasOpen.current = open;
    const sheet = sheetRef.current;
    const active = document.activeElement;
    if (open) {
      before.current = active;
      // preventScroll: the sheet is still off the page when it opens, and the stage would scroll to bring it in.
      if (openedBy === "shopper" && !typingDraft(active)) headings.current[tab]?.focus({ preventScroll: true });
      return;
    }
    const back = before.current;
    before.current = null;
    // Only focus that would be lost moves (it was in the sheet, now inert); a shopper already elsewhere stays there.
    const lost = !active || active === document.body || (sheet?.contains(active) ?? false);
    if (!lost) return;
    // The page is going away: no control on it takes focus on the way (the browser drops it from the inert sheet too).
    if (!returnFocus) {
      if (active instanceof HTMLElement && active !== document.body) active.blur();
      return;
    }
    // Nothing had focus (the page itself), or that control is gone: the message box.
    const returnable = back instanceof HTMLElement && back !== document.body && back.isConnected && !sheet?.contains(back);
    const target = returnable ? back : fallbackFocus?.current;
    target?.focus({ preventScroll: true });
  }, [open, tab, fallbackFocus, openedBy, returnFocus]);

  // The panel shown starts at its top when the sheet opens, when its tab is chosen, and when its content is replaced
  // (a new report, a changed cart), so its lede is never left scrolled out of sight.
  const content = tab === "partners" ? report : cart;
  const shown = useRef({ open, tab, content });
  useLayoutEffect(() => {
    const prev = shown.current;
    shown.current = { open, tab, content };
    if (!open || (prev.open && prev.tab === tab && prev.content === content)) return;
    const body = bodies.current[tab];
    if (body) body.scrollTop = 0;
  }, [open, tab, content]);

  // If focus was in the panel a tab change just hid, it moves to the new panel's heading rather than being lost.
  const shownTab = useRef(tab);
  useLayoutEffect(() => {
    if (shownTab.current === tab) return;
    shownTab.current = tab;
    if (!open) return;
    const active = document.activeElement;
    const stranded = !active || active === document.body || (sheetRef.current?.contains(active) && active.closest("[hidden]"));
    if (stranded) headings.current[tab]?.focus({ preventScroll: true });
  }, [tab, open]);

  // ARIA tabs with automatic activation: the arrows move focus and selection together (wrapping), Home and End go to the ends.
  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = TABS.indexOf(tab);
    const moves: Record<string, number> = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: TABS.length - 1 };
    const to = moves[e.key];
    if (to === undefined) return;
    e.preventDefault();
    const next = TABS[(to + TABS.length) % TABS.length];
    onTab(next);
    tabButtons.current[next]?.focus();
  };

  const chip = (t: SheetTab) => (t === "partners" && report ? <span className="chip">Live today</span> : null);
  const close = (t: SheetTab) => (
    <button type="button" className="sheet-close" aria-label={CLOSE_NAME[t]} onClick={onClose}>
      <CloseIcon />
    </button>
  );

  return (
    <Paper
      as="aside"
      seed={SHEET_SEED}
      large
      ref={sheetRef}
      className="sheet"
      aria-label={TITLE[tab]}
      aria-hidden={open ? undefined : true}
      inert={!open}
      data-open={open || undefined}
    >
      <div className="sheet-inner">
        {both && (
          <div className="sheet-head">
            <div className="sheet-tabs" role="tablist" aria-label="Partner offers and cart" onKeyDown={onTabKey}>
              {TABS.map((t) => (
                <button
                  key={t}
                  ref={(el) => { tabButtons.current[t] = el; }}
                  type="button"
                  role="tab"
                  id={tabId(t)}
                  className="sheet-tab"
                  aria-selected={t === tab}
                  aria-controls={panelId(t)}
                  tabIndex={t === tab ? 0 : -1}
                  onClick={() => onTab(t)}
                >
                  {TAB_NAME[t]}
                </button>
              ))}
            </div>
            {chip(tab)}
            {close(tab)}
          </div>
        )}
        {panels.map((t) => {
          const title = (
            <h2 tabIndex={-1} className={both ? "visually-hidden" : undefined} ref={(el) => { headings.current[t] = el; }}>{TITLE[t]}</h2>
          );
          return (
            <div
              key={t}
              id={panelId(t)}
              className="sheet-panel"
              role={both ? "tabpanel" : undefined}
              aria-labelledby={both ? tabId(t) : undefined}
              hidden={t !== tab}
              data-enter={entering === t || undefined}
            >
              {both ? title : <header className="sheet-head">{title}{chip(t)}{close(t)}</header>}
              {t === "partners" ? (
                <>
                  <div className="sheet-body" ref={(el) => { bodies.current.partners = el; }}>
                    {report ? <PartnerOffers report={report} /> : <p className="sheet-lede">No partner offers yet.</p>}
                  </div>
                  {report && <PartnerOffersFoot />}
                </>
              ) : (
                // The cart draws its own scrolling body (lede and lines) and, under it, the total and Place order.
                <CartView cart={cart ?? NO_CART} busy={busy} onPlaceOrder={onPlaceOrder} bodyRef={(el) => { bodies.current.cart = el; }} />
              )}
            </div>
          );
        })}
      </div>
    </Paper>
  );
}
