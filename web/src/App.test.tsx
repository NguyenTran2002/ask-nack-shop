import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import App from "./App";
import type { StreamOutcome, Transport } from "./api/client";
import { playEvents, type TimedEvent } from "./api/player";
import { checkoutTurn, HELMET_Q, makeScriptedTransport, partnersTurn } from "./demo/scripted";
import { setReducedMotion } from "./test/setup";

const user = () => userEvent.setup();

function mount() {
  return render(<App transport={makeScriptedTransport({ speed: 1000 })} />);
}

async function ask(text: string) {
  const u = user();
  await u.type(screen.getByRole("textbox", { name: "Message NACK" }), `${text}{Enter}`);
  return u;
}

/** The helmet question, answered: the Checkout pill is there and the stream is done. */
async function askHelmet() {
  const u = await ask(HELMET_Q);
  await screen.findByRole("button", { name: "Checkout" }, { timeout: 4000 });
  await waitFor(() => expect((screen.getByRole("button", { name: "Partners" }) as HTMLButtonElement).disabled).toBe(false));
  return u;
}

beforeEach(() => setReducedMotion(false));
afterEach(() => {
  cleanup();
  setReducedMotion(false);
});

describe("App", () => {
  test("a typed question shows the slip, then NACK's answer and its products", async () => {
    mount();
    await ask(HELMET_Q);
    expect(screen.getByText(HELMET_Q)).toBeTruthy();
    const answer = await screen.findByText(/fit under \$40/, undefined, { timeout: 4000 });
    expect(answer.textContent).toMatch(/Zest Rubber/);
    expect(await screen.findByText(/Zest Rubber, Small/)).toBeTruthy();
    expect(screen.getByText(/All Black Rubber, Small/)).toBeTruthy();
    expect(screen.getByText(/Mongoose Kids Mountain Bike Helmet Zone Collection/)).toBeTruthy();
  });

  test("the page has no live region of its own: the thread's status region is the one that speaks", async () => {
    mount();
    expect(document.querySelectorAll("[aria-live]")).toHaveLength(0);
    await askHelmet();
    const regions = [...document.querySelectorAll("[aria-live]")];
    expect(regions).toEqual([screen.getByRole("status")]);
  });

  test("the Checkout pill appears only after a product is cited", async () => {
    mount();
    expect(screen.queryByRole("button", { name: "Checkout" })).toBeNull();
    expect((screen.getByRole("button", { name: "Partners" }) as HTMLButtonElement).disabled).toBe(true);
    await ask(HELMET_Q);
    expect(await screen.findByRole("button", { name: "Checkout" }, { timeout: 4000 })).toBeTruthy();
  });

  test("Partners opens the partner offers sheet without taking focus; Escape closes it and returns focus to the message box", async () => {
    mount();
    const u = await askHelmet();
    // A hidden node has no accessible name, so the closed sheet is found by role alone.
    expect(screen.getByRole("complementary", { hidden: true }).getAttribute("aria-hidden")).toBe("true");
    const pill = screen.getByRole("button", { name: "Partners" });
    await u.click(pill);
    const sheet = await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    expect(sheet.hasAttribute("aria-hidden")).toBe(false);
    expect(within(sheet).getByRole("link", { name: "Ramp Life, opens in a new tab" })).toBeTruthy();
    // The thread and composer make room for it. NACK opened it, so the shopper keeps their place, and Tab reaches it.
    expect(screen.getByRole("main").getAttribute("data-sheet")).toBe("partners");
    expect(document.activeElement).toBe(pill);
    await waitFor(() => expect((screen.getByRole("button", { name: "Checkout" }).getAttribute("aria-disabled"))).toBeNull(), { timeout: 4000 });
    await u.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Checkout" }));
    await u.tab();
    expect(document.activeElement).toBe(within(sheet).getByRole("button", { name: "Close partner offers" }));

    // An Escape that ends an IME composition belongs to the input method, not the sheet.
    fireEvent.keyDown(document.activeElement!, { key: "Escape", isComposing: true });
    expect(sheet.hasAttribute("aria-hidden")).toBe(false);
    await u.keyboard("{Escape}");
    const closed = screen.getByRole("complementary", { hidden: true });
    expect(closed.getAttribute("aria-hidden")).toBe("true");
    expect(closed.hasAttribute("inert")).toBe(true);
    expect(screen.getByRole("main").hasAttribute("data-sheet")).toBe(false);
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
  });

  test("a sheet the shopper reopens with a pill takes focus; Escape returns it to the message box", async () => {
    mount();
    const u = await askHelmet();
    await u.click(screen.getByRole("button", { name: "Partners" }));
    await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    await waitFor(() => expect(screen.getByRole("button", { name: "Partners" }).getAttribute("aria-disabled")).toBeNull(), { timeout: 4000 });
    await u.keyboard("{Escape}");

    // The report is still current, so Partners opens it again: the shopper's own click.
    await u.click(screen.getByRole("button", { name: "Partners" }));
    const sheet = screen.getByRole("complementary", { name: "Partner offers" });
    expect(document.activeElement).toBe(within(sheet).getByRole("heading", { level: 2, name: "Partner offers" }));
    await u.keyboard("{Escape}");
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
  });

  test("when NACK opens or changes a sheet, the status region says so", async () => {
    // Partners and Checkout turns that stop after their first sheet event, so the news is the last thing said.
    const scripted = makeScriptedTransport({ speed: 1000 });
    const holdAfter = (events: TimedEvent[], type: string) => events.slice(0, events.findIndex((e) => e.event.type === type) + 1);
    const transport: Transport = (req, onEvent, signal) => {
      const kind = req.body.messages.at(-1)?.kind;
      if (kind !== "partners" && kind !== "checkout") return scripted(req, onEvent, signal);
      const events = kind === "partners" ? holdAfter(partnersTurn(), "partner_report") : holdAfter(checkoutTurn(), "cart");
      return playEvents(events, onEvent, signal, { speed: 1000 })
        .then(() => new Promise<StreamOutcome>((resolve) => signal.addEventListener("abort", () => resolve("aborted"), { once: true })));
    };

    const first = render(<App transport={transport} />);
    let u = await askHelmet();
    await u.click(screen.getByRole("button", { name: "Partners" }));
    await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Partner offers are open"));
    first.unmount();

    render(<App transport={transport} />);
    u = await askHelmet();
    await u.click(screen.getByRole("button", { name: "Checkout" }));
    await screen.findByRole("complementary", { name: "Your cart" }, { timeout: 4000 });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Your cart was updated"));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Checkout" }));
    // The cart is there: the Checkout pill wears the cart's ring.
    expect(screen.getByRole("button", { name: "Checkout" }).hasAttribute("data-open")).toBe(true);
  });

  test("Checkout fills the cart; Place order shows the confirmation; Continue chatting starts fresh", async () => {
    setReducedMotion(true);
    mount();
    const u = await askHelmet();
    await u.click(screen.getByRole("button", { name: "Checkout" }));
    const sheet = await screen.findByRole("complementary", { name: "Your cart" }, { timeout: 4000 });
    expect(await within(sheet).findByText("Simulated total", undefined, { timeout: 4000 })).toBeTruthy();
    expect(await within(sheet).findByText("$73.76", undefined, { timeout: 4000 })).toBeTruthy();
    await waitFor(() => expect((within(sheet).getByRole("button", { name: "Place order" }) as HTMLButtonElement).disabled).toBe(false), { timeout: 4000 });
    await u.click(within(sheet).getByRole("button", { name: "Place order" }));
    expect(await screen.findByRole("heading", { name: "Order placed" })).toBeTruthy();
    expect(screen.getByText(/^FLOW-/)).toBeTruthy();
    await u.click(screen.getByRole("button", { name: "Continue chatting" }));
    expect(await screen.findByRole("heading", { name: "Flow" })).toBeTruthy();
    expect((screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement).value).toBe("");
    expect(screen.queryByRole("button", { name: "Checkout" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
  });

  test("an error shows a plain note with Retry", async () => {
    mount();
    await ask("!rate_limited");
    expect(await screen.findByText("Flow is resting for a bit; try again in a minute.", undefined, { timeout: 4000 })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  test("Retry and Edit message hand focus back to the message box, so the keyboard is never stranded", async () => {
    mount();
    const box = screen.getByRole("textbox", { name: "Message NACK" });
    const u = await askHelmet();
    await ask("!rate_limited");
    await u.click(await screen.findByRole("button", { name: "Retry" }, { timeout: 4000 }));
    expect(document.activeElement).toBe(box);

    await screen.findByRole("button", { name: "Retry" }, { timeout: 4000 }); // the scripted retry fails the same way
    await u.type(box, "!too_long{Enter}");
    await u.click(await screen.findByRole("button", { name: "Edit message" }, { timeout: 4000 }));
    expect(document.activeElement).toBe(box);
    expect((box as HTMLInputElement).value).toBe("!too_long");
  });

  test("a failed first question that the shopper edits away returns to the Start page", async () => {
    mount();
    const u = await ask("!too_long");
    await screen.findByText(/too long for NACK/, undefined, { timeout: 4000 });
    expect(screen.queryByRole("heading", { name: "Flow" })).toBeNull();
    await u.click(screen.getByRole("button", { name: "Edit message" }));
    expect(await screen.findByRole("heading", { name: "Flow" })).toBeTruthy();
    expect((screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement).value).toBe("!too_long");
    expect(screen.getByRole("main").getAttribute("data-stage")).toBe("start");
  });

  test("scripted turns wear a quiet 'Scripted demo' stamp on every stage; live ones never do", async () => {
    const { unmount } = mount();
    expect(screen.queryByText("Scripted demo")).toBeNull();
    unmount();
    render(<App transport={makeScriptedTransport({ speed: 1000 })} scripted />);
    expect(screen.getByText("Scripted demo").className).toBe("demo-stamp");
    await askHelmet();
    expect(screen.getByText("Scripted demo")).toBeTruthy();
  });

  test("an example on the Start page asks its question, and the shopper can type on at once", async () => {
    mount();
    expect(screen.getByRole("heading", { name: "Flow" })).toBeTruthy();
    const u = user();
    await u.click(screen.getByRole("button", { name: /A wooden train set under \$40/ }));
    expect(await screen.findByText("A wooden train set under $40")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Flow" })).toBeNull();
    // The example's slip is gone with the Start page: focus is in the message box, not lost.
    const box = screen.getByRole("textbox", { name: "Message NACK" });
    expect(document.activeElement).toBe(box);
    await u.keyboard("more");
    expect((box as HTMLInputElement).value).toBe("more");
  });

  test("on first load the message box has focus", () => {
    mount();
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
  });

  test("Place order takes focus to the confirmation's heading, through no other control on the way", async () => {
    mount();
    const u = await askHelmet();
    // The shopper opens the partner offers with the pill, then the cart: focus was on the Partners pill before the sheet.
    const partners = screen.getByRole("button", { name: "Partners" });
    await u.click(partners);
    await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    await waitFor(() => expect(screen.getByRole("button", { name: "Checkout" }).getAttribute("aria-disabled")).toBeNull(), { timeout: 4000 });
    await u.click(screen.getByRole("button", { name: "Checkout" }));
    const sheet = await screen.findByRole("complementary", { name: "Your cart" }, { timeout: 4000 });
    const place = within(sheet).getByRole("button", { name: "Place order" }) as HTMLButtonElement;
    await waitFor(() => expect(place.disabled).toBe(false), { timeout: 4000 });
    const seen: Element[] = [];
    const log = (e: FocusEvent) => seen.push(e.target as Element);
    document.addEventListener("focusin", log);
    await u.click(place);
    expect(screen.getByRole("main").getAttribute("data-stage")).toBe("clearing");
    expect(document.activeElement).not.toBe(partners);
    const heading = await screen.findByRole("heading", { name: "Order placed" }, { timeout: 2000 });
    expect(document.activeElement).toBe(heading);
    document.removeEventListener("focusin", log);
    expect(seen.filter((el) => el !== place && el !== heading)).toEqual([]);
  });
});
