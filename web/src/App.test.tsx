import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import App from "./App";
import { HELMET_Q, makeScriptedTransport } from "./demo/scripted";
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

  test("the Checkout pill appears only after a product is cited", async () => {
    mount();
    expect(screen.queryByRole("button", { name: "Checkout" })).toBeNull();
    expect((screen.getByRole("button", { name: "Partners" }) as HTMLButtonElement).disabled).toBe(true);
    await ask(HELMET_Q);
    expect(await screen.findByRole("button", { name: "Checkout" }, { timeout: 4000 })).toBeTruthy();
  });

  test("Partners opens the partner offers sheet and Escape closes it", async () => {
    mount();
    const u = await askHelmet();
    // A hidden node has no accessible name, so the closed sheet is found by role alone.
    expect(screen.getByRole("complementary", { hidden: true }).getAttribute("aria-hidden")).toBe("true");
    await u.click(screen.getByRole("button", { name: "Partners" }));
    const sheet = await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    expect(sheet.hasAttribute("aria-hidden")).toBe(false);
    await screen.findByText(/Ramp Life: \$39\.95/, undefined, { timeout: 4000 });
    await u.keyboard("{Escape}");
    const closed = screen.getByRole("complementary", { hidden: true });
    expect(closed.getAttribute("aria-hidden")).toBe("true");
    expect(closed.hasAttribute("inert")).toBe(true);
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

  test("an example on the Start page asks its question", async () => {
    mount();
    expect(screen.getByRole("heading", { name: "Flow" })).toBeTruthy();
    await user().click(screen.getByRole("button", { name: /A wooden train set under \$40/ }));
    expect(await screen.findByText("A wooden train set under $40")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Flow" })).toBeNull();
  });
});
