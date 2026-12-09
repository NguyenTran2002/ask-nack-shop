import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { Cart, SignedPartnerReport } from "../api/types";
import { checkoutTurn, partnersTurn } from "../demo/scripted";
import type { SheetTab } from "../state/conversation";
import { Sheet, type SheetProps } from "./Sheet";

afterEach(cleanup);

function scriptedReport(): SignedPartnerReport {
  const row = partnersTurn().find(({ event }) => event.type === "partner_report");
  if (row?.event.type !== "partner_report") throw new Error("the scripted Partners turn has no report");
  return row.event.report;
}

function scriptedCart(): Cart {
  const row = checkoutTurn().filter(({ event }) => event.type === "cart").at(-1);
  if (row?.event.type !== "cart") throw new Error("the scripted Checkout turn has no cart");
  return row.event.cart;
}

const closed: SheetProps = {
  open: false, tab: "partners", report: scriptedReport(), cart: null, busy: false,
  onTab: () => {}, onClose: () => {}, onPlaceOrder: () => {},
};

/** The page around the sheet: the composer's message box (with an optional draft), a Partners pill, and the sheet. */
function Page({ draft = "", pill = true, ...props }: Partial<SheetProps> & { draft?: string; pill?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input ref={input} type="text" aria-label="Message NACK" defaultValue={draft} />
      {pill && <button type="button">Partners</button>}
      <Sheet {...closed} {...props} fallbackFocus={input} />
    </>
  );
}

const heading = (name: string) => screen.getByRole("heading", { level: 2, name });

describe("Sheet", () => {
  test("the sheet is inert and hidden while closed, and open with focus on its heading when opened", () => {
    const { rerender } = render(<Page />);
    const sheet = screen.getByRole("complementary", { hidden: true });
    expect(sheet.hasAttribute("inert")).toBe(true);
    expect(sheet.getAttribute("aria-hidden")).toBe("true");
    expect(sheet.hasAttribute("data-open")).toBe(false);
    expect(sheet.className).toBe("papered sheet");

    rerender(<Page open />);
    expect(screen.getByRole("complementary", { name: "Partner offers" })).toBe(sheet);
    expect(sheet.hasAttribute("inert")).toBe(false);
    expect(sheet.hasAttribute("aria-hidden")).toBe(false);
    expect(sheet.hasAttribute("data-open")).toBe(true);
    expect(document.activeElement).toBe(heading("Partner offers"));
    expect(heading("Partner offers").tabIndex).toBe(-1);
    expect(screen.getByText("Live today")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Close partner offers" })).toBeTruthy();
  });

  test("focus stays in the composer when the shopper is typing as the sheet opens", () => {
    const { rerender } = render(<Page draft="Do you have it in blue" />);
    const box = screen.getByRole("textbox", { name: "Message NACK" });
    act(() => box.focus());
    rerender(<Page draft="Do you have it in blue" open />);
    expect(document.activeElement).toBe(box);
    rerender(<Page draft="Do you have it in blue" />);
    expect(document.activeElement).toBe(box);

    // An empty message box is not a draft: focus moves into the sheet.
    cleanup();
    const again = render(<Page />);
    act(() => screen.getByRole("textbox", { name: "Message NACK" }).focus());
    again.rerender(<Page open />);
    expect(document.activeElement).toBe(heading("Partner offers"));
  });

  test("closing returns focus to where it was before the sheet opened", async () => {
    const { rerender } = render(<Page />);
    const pill = screen.getByRole("button", { name: "Partners" });
    act(() => pill.focus());
    rerender(<Page open />);
    expect(document.activeElement).toBe(heading("Partner offers"));
    rerender(<Page />);
    expect(document.activeElement).toBe(pill);

    // The control is gone by the time the sheet closes: focus goes to the message box.
    rerender(<Page open />);
    expect(document.activeElement).toBe(heading("Partner offers"));
    rerender(<Page pill={false} />);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));

    // Nothing had focus when it opened (a click that doesn't focus its button, as in Safari): the message box.
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    expect(document.activeElement).toBe(document.body);
    rerender(<Page open />);
    expect(document.activeElement).toBe(heading("Partner offers"));
    rerender(<Page />);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));

    // Closed while the shopper is somewhere else on the page (they went back to the message box): focus stays there.
    rerender(<Page />);
    act(() => screen.getByRole("button", { name: "Partners" }).focus());
    rerender(<Page open />);
    const box = screen.getByRole("textbox", { name: "Message NACK" });
    act(() => box.focus());
    rerender(<Page />);
    expect(document.activeElement).toBe(box);
  });

  test("closed by a stage that takes the page away (Place order), it puts focus nowhere: the next screen takes it", () => {
    const { rerender } = render(<Page />);
    const pill = screen.getByRole("button", { name: "Partners" });
    act(() => pill.focus());
    rerender(<Page open />);
    act(() => screen.getByRole("button", { name: "Close partner offers" }).focus());
    rerender(<Page returnFocus={false} />);
    // Not back to the pill, not to the message box, and not left on a control inside the closed sheet.
    expect(document.activeElement).toBe(document.body);
  });

  test("a sheet NACK opens takes no focus: the shopper keeps their place and can Tab into it", async () => {
    const { rerender } = render(<Page openedBy="nack" />);
    const pill = screen.getByRole("button", { name: "Partners" });
    act(() => pill.focus());
    rerender(<Page openedBy="nack" open />);
    expect(screen.getByRole("complementary", { name: "Partner offers" })).toBeTruthy();
    expect(document.activeElement).toBe(pill);
    await userEvent.setup().tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close partner offers" }));
    // Closed from inside, focus goes back to where the shopper was.
    rerender(<Page openedBy="nack" />);
    expect(document.activeElement).toBe(pill);
  });

  test("with both a report and a cart, tabs switch panels and arrow keys move between tabs", async () => {
    const user = userEvent.setup();
    const onTab = vi.fn();
    function Both() {
      const [tab, setTab] = useState<SheetTab>("partners");
      return <Page open tab={tab} cart={scriptedCart()} onTab={(t) => { onTab(t); setTab(t); }} />;
    }
    render(<Both />);

    const tablist = screen.getByRole("tablist");
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Partner offers", "Cart"]);
    const [offersTab, cartTab] = tabs;
    const selected = () => tabs.map((t) => t.getAttribute("aria-selected"));
    expect(selected()).toEqual(["true", "false"]);
    expect(tabs.map((t) => t.tabIndex)).toEqual([0, -1]);

    // Each tab controls its panel, and the panel is labelled by its tab.
    const panel = screen.getByRole("tabpanel");
    expect(offersTab.getAttribute("aria-controls")).toBe(panel.id);
    expect(panel.getAttribute("aria-labelledby")).toBe(offersTab.id);
    // The tab row is the title: each panel's heading is there for screen readers (and focus) only, and Close sits on the row.
    const offersHeading = within(panel).getByRole("heading", { level: 2, name: "Partner offers" });
    expect(offersHeading.className).toBe("visually-hidden");
    expect(screen.getAllByRole("button", { name: /^Close/ }).map((b) => b.getAttribute("aria-label"))).toEqual(["Close partner offers"]);
    expect(tablist.parentElement!.contains(screen.getByRole("button", { name: "Close partner offers" }))).toBe(true);
    const cartPanel = document.getElementById(cartTab.getAttribute("aria-controls")!)!;
    expect(cartPanel.hidden).toBe(true);

    await user.click(cartTab);
    expect(onTab).toHaveBeenLastCalledWith("cart");
    expect(selected()).toEqual(["false", "true"]);
    expect(cartPanel.hidden).toBe(false);
    expect(panel.hidden).toBe(true);
    expect(screen.getByRole("tabpanel")).toBe(cartPanel);
    expect(within(cartPanel).getByRole("heading", { level: 2, name: "Your cart" })).toBeTruthy();
    expect(screen.getByRole("complementary", { name: "Your cart" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /^Close/ }).map((b) => b.getAttribute("aria-label"))).toEqual(["Close the cart"]);

    // Arrow keys move focus and selection together, wrapping; Home and End go to the first and last tab.
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(offersTab);
    expect(selected()).toEqual(["true", "false"]);
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(cartTab);
    expect(selected()).toEqual(["false", "true"]);
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(offersTab);
    expect(selected()).toEqual(["true", "false"]);
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(cartTab);
    expect(selected()).toEqual(["false", "true"]);
  });

  test("one kind of content shows no tabs, and its close button is named for it and calls back", async () => {
    const onClose = vi.fn();
    const props = { tab: "cart", report: null, cart: scriptedCart(), onClose } as const;
    const { rerender } = render(<Page {...props} />);
    rerender(<Page {...props} open />);
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.queryByRole("tabpanel")).toBeNull();
    expect(document.activeElement).toBe(heading("Your cart"));
    expect(heading("Your cart").className).toBe("");
    await userEvent.setup().click(screen.getByRole("button", { name: "Close the cart" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  test("a panel shown by a tab while the sheet is open soaks in; the panel it opened on does not", async () => {
    const user = userEvent.setup();
    function Both() {
      const [tab, setTab] = useState<SheetTab>("partners");
      return <Page open tab={tab} cart={scriptedCart()} onTab={setTab} />;
    }
    render(<Both />);
    const [offersTab, cartTab] = screen.getAllByRole("tab");
    const panelOf = (tab: HTMLElement) => document.getElementById(tab.getAttribute("aria-controls")!)!;
    expect(panelOf(offersTab).hasAttribute("data-enter")).toBe(false);
    await user.click(cartTab);
    expect(panelOf(cartTab).hasAttribute("data-enter")).toBe(true);
    expect(panelOf(offersTab).hasAttribute("data-enter")).toBe(false);
  });

  test("a new report opens at its top, and so does a sheet reopened", () => {
    const { rerender } = render(<Page />);
    rerender(<Page open />);
    const body = () => document.querySelector(".sheet-panel:not([hidden]) .sheet-body") as HTMLElement;
    // The head row and the provenance foot stay put: only the body between them scrolls.
    expect(body().contains(heading("Partner offers"))).toBe(false);
    expect(body().contains(screen.getByText(/Found through Shopify/))).toBe(false);
    expect(body().contains(screen.getByText(/Searched partner merchants for/))).toBe(true);

    act(() => { body().scrollTop = 300; });
    rerender(<Page open report={structuredClone(scriptedReport())} />);
    expect(body().scrollTop).toBe(0);

    act(() => { body().scrollTop = 200; });
    rerender(<Page />);
    rerender(<Page open />);
    expect(body().scrollTop).toBe(0);

    // A render that changes nothing leaves the shopper where they scrolled to.
    act(() => { body().scrollTop = 120; });
    rerender(<Page open busy />);
    expect(body().scrollTop).toBe(120);
  });

  test("the cart's lines scroll in the body while its total and Place order stay under it; a changed cart starts at its top", async () => {
    const onPlaceOrder = vi.fn();
    const props = { tab: "cart", report: null, cart: scriptedCart(), onPlaceOrder } as const;
    const { rerender } = render(<Page {...props} open />);
    const body = () => document.querySelector(".sheet-panel:not([hidden]) .sheet-body") as HTMLElement;
    expect(body().contains(screen.getByText(/^NACK filled this from your conversation/))).toBe(true);
    expect(body().contains(screen.getByText("partner, today, from Ramp Life"))).toBe(true);
    expect(body().contains(screen.getByText("Simulated total"))).toBe(false);
    expect(body().contains(screen.getByRole("button", { name: "Place order" }))).toBe(false);

    act(() => { body().scrollTop = 180; });
    rerender(<Page {...props} open cart={scriptedCart()} />);
    expect(body().scrollTop).toBe(0);

    await userEvent.setup().click(screen.getByRole("button", { name: "Place order" }));
    expect(onPlaceOrder).toHaveBeenCalledOnce();
  });

  test("a cart tab with no cart says the cart is empty, and Place order waits", () => {
    render(<Page open tab="cart" report={null} cart={null} />);
    expect(screen.getByText("Your cart is empty. Ask NACK to add something.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Place order" }) as HTMLButtonElement).disabled).toBe(true);
  });

  test("a tab change starts the new panel at its top, and focus left in the old panel moves to the new heading", () => {
    const both = { open: true, cart: scriptedCart() } as const;
    const { rerender } = render(<Page {...both} tab="partners" />);
    const [offersTab, cartTab] = screen.getAllByRole("tab");
    const bodyOf = (tab: HTMLElement) => document.getElementById(tab.getAttribute("aria-controls")!)!.querySelector(".sheet-body") as HTMLElement;
    act(() => { bodyOf(cartTab).scrollTop = 250; });
    act(() => screen.getByRole("link", { name: "Ramp Life, opens in a new tab" }).focus());

    // NACK switches to the cart while the shopper is on an offer link: the link is hidden now.
    rerender(<Page {...both} tab="cart" />);
    expect(bodyOf(cartTab).scrollTop).toBe(0);
    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 2, name: "Your cart" }));

    // Focus somewhere else on the page stays there.
    act(() => screen.getByRole("textbox", { name: "Message NACK" }).focus());
    rerender(<Page {...both} tab="partners" />);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
    expect(offersTab.getAttribute("aria-selected")).toBe("true");
  });
});
