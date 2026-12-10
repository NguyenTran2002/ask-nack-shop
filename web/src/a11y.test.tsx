// Narrow screens, keyboard and focus, the page's live announcements and reduced motion (Task 15), through the whole App
// on scripted streams, plus three replay fixes of the same kind (the Demo menu during the take-over, focus after a pill's
// request, NACK's partner suggestion when Partners is not next).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import App from "./App";
import type { StreamOutcome, Transport } from "./api/client";
import { HELMET_Q, makeScriptedTransport, SCRIPTED_TOUR } from "./demo/scripted";
import type { Recording } from "./demo/types";
import { setReducedMotion } from "./test/setup";

// jsdom has no canvas to downsize a photo on.
vi.mock("./photo", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./photo")>()),
  preparePhoto: vi.fn(async () => ({ preview: "blob:try", data: "TRY", width: 800, height: 600 })),
}));

const user = () => userEvent.setup();
const box = () => screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement;
const pill = (name: string) => screen.getByRole("button", { name });
const ready = (name: string) => waitFor(() => expect(pill(name).getAttribute("aria-disabled")).toBeNull(), { timeout: 4000 });
const stage = () => screen.getByRole("main").getAttribute("data-stage");
/** The page's own live region: polite, there on every stage, never the thread's status region. */
const announcer = () => document.querySelector<HTMLElement>(".announcer")!;

function mount(recordings: Recording[] = []) {
  return render(<App transport={makeScriptedTransport({ speed: 1000 })} recordings={recordings} />);
}

async function askHelmet() {
  const u = user();
  await u.type(box(), `${HELMET_Q}{Enter}`);
  await screen.findByRole("button", { name: "Checkout" }, { timeout: 4000 });
  await waitFor(() => expect((pill("Partners") as HTMLButtonElement).disabled).toBe(false));
  await ready("Checkout");
  return u;
}

/** NACK fills the cart (the scripted Checkout turn) and the cart sheet is open with Place order ready. */
async function fillCart(u: ReturnType<typeof user>) {
  await u.click(pill("Checkout"));
  const sheet = await screen.findByRole("complementary", { name: "Your cart" }, { timeout: 4000 });
  const place = within(sheet).getByRole("button", { name: "Place order" }) as HTMLButtonElement;
  await waitFor(() => expect(place.disabled).toBe(false), { timeout: 4000 });
  return { sheet, place };
}

/** Everything a region says, in order: each time its words change to something (a repeat after a pause counts again). */
function listen(region: HTMLElement): () => string[] {
  const said: string[] = [];
  let last = region.textContent ?? "";
  const note = () => {
    const now = region.textContent ?? "";
    if (now !== last && now !== "") said.push(now);
    last = now;
  };
  new MutationObserver(note).observe(region, { childList: true, characterData: true, subtree: true });
  return () => [...said];
}

/** The scripted tour, a thousand times faster, so a test can play it through. */
const fast = (rec: Recording): Recording => ({
  ...rec,
  requests: rec.requests.map((r) => ({ ...r, events: r.events.map((e) => ({ ...e, t: e.t / 1000 })) })),
});
const FAST_TOUR = fast(SCRIPTED_TOUR);
/** The helmet question, then Checkout: NACK suggests partners, but Partners is not what plays next. */
const HELMET_THEN_CHECKOUT: Recording = fast({
  id: "helmet-then-checkout", title: "A helmet, then checkout", requests: [SCRIPTED_TOUR.requests[0], SCRIPTED_TOUR.requests[2]],
});
/** A transport that must never be called: a replay plays from its recording alone. */
const noLive: Transport = () => Promise.resolve<StreamOutcome>("ended");

async function pickReplay(u: ReturnType<typeof user>, rec: Recording) {
  await u.click(pill("Demo"));
  await u.click(screen.getByRole("menuitem", { name: (name) => name.startsWith(rec.title) }));
}

/** A stylesheet's text, read from disk: Vitest hands CSS imports to tests empty, `?raw` included. */
const styles = join(dirname(fileURLToPath(import.meta.url)), "styles");
const sheet = (name: string) => readFileSync(join(styles, name), "utf8");
const motionCss = sheet("motion.css");
/** composer.css's focus ring: its selector list and its declarations. */
function composerRing() {
  const rule = /([^{}]*\.composer:has\([^{}]*)\{([^}]*)\}/.exec(sheet("composer.css"));
  if (!rule) throw new Error("composer.css has no .composer:has(…) focus ring");
  return { ring: rule[1].replace(/\/\*[\s\S]*?\*\//g, "").trim(), body: rule[2] };
}
const narrowCss = sheet("narrow.css");

beforeEach(() => setReducedMotion(false));
afterEach(() => {
  cleanup();
  setReducedMotion(false);
  document.documentElement.classList.remove("rm");
});

describe("keyboard, focus and announcements", () => {
  test("Escape closes the Demo menu first, then the sheet", async () => {
    mount([FAST_TOUR]);
    const u = await askHelmet();
    await fillCart(u);
    await u.click(pill("Demo"));
    expect(screen.getByRole("menu", { name: "Demo" })).toBeTruthy();
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("main").getAttribute("data-sheet")).toBe("cart");
    expect(document.activeElement).toBe(pill("Demo"));
    await u.keyboard("{Escape}");
    expect(screen.getByRole("main").hasAttribute("data-sheet")).toBe(false);
    expect(document.activeElement).toBe(box());
  });

  test("every composer control has an accessible name, also in the narrow layout", async () => {
    mount();
    await askHelmet();
    expect(screen.getByRole("button", { name: "Add a photo" })).toBeTruthy();
    expect(box()).toBeTruthy();
    // Below 760 px the pills are icons: each carries its icon, hidden from readers, and its word, which stays its name.
    for (const name of ["Partners", "Checkout"]) {
      const button = pill(name);
      const icon = button.querySelector("svg");
      expect(icon?.getAttribute("aria-hidden")).toBe("true");
      const word = within(button).getByText(name);
      expect(word.classList.contains("pill-label")).toBe(true);
      expect(word.closest("[aria-hidden]")).toBeNull();
    }
    // The narrow sheet hides the words the way .visually-hidden does (still read), never with display or visibility.
    const narrow = /@media \(max-width: 760px\)\s*\{([\s\S]*)\}\s*$/.exec(narrowCss)?.[1] ?? "";
    const label = /\.pill-label\s*\{([^}]*)\}/.exec(narrow)?.[1] ?? "";
    expect(label).toMatch(/clip-path:\s*inset\(50%\)/);
    expect(label).toMatch(/position:\s*absolute/);
    expect(label).not.toMatch(/display:\s*none|visibility:\s*hidden/);
  });

  test("the live region announces the answer, the sheet, the cart and the order", async () => {
    mount();
    // There from the start, empty: the first words are a change that readers announce.
    const region = announcer();
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.textContent).toBe("");
    const heard = listen(region);

    const u = await askHelmet();
    // The thread's status region speaks the working line; once NACK has answered it falls silent, so nothing is said twice.
    const status = screen.getByRole("status");
    const statusSaid = listen(status);
    await waitFor(() => expect(heard()).toEqual(["NACK answered."]));

    await u.click(pill("Partners"));
    await screen.findByRole("complementary", { name: "Partner offers" }, { timeout: 4000 });
    await ready("Checkout");
    await waitFor(() => expect(heard().join(" ")).toBe("NACK answered. Partner offers are open. NACK answered."));

    const { place } = await fillCart(u);
    await waitFor(() => expect(heard().join(" ")).toBe(
      "NACK answered. Partner offers are open. NACK answered. Cart updated. NACK answered.",
    ));
    await u.click(place);
    await screen.findByRole("heading", { name: "Order placed" }, { timeout: 2000 });
    await waitFor(() => expect(heard().join(" ")).toBe(
      "NACK answered. Partner offers are open. NACK answered. Cart updated. NACK answered. Order placed.",
    ));
    expect(statusSaid()).not.toContain("NACK answered");
    expect(statusSaid().some((s) => s.includes("answered"))).toBe(false);
  });

  test("the live region says a failed turn's words once, and the note is no second alert", async () => {
    mount();
    const heard = listen(announcer());
    const u = user();
    await u.type(box(), "!rate_limited{Enter}");
    await screen.findByText("Flow is resting for a bit; try again in a minute.", undefined, { timeout: 4000 });
    await waitFor(() => expect(heard()).toEqual(["Flow is resting for a bit; try again in a minute."]));
    expect(screen.queryAllByRole("alert")).toHaveLength(0);

    // Retry fails the same way: the words are news again.
    await u.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(heard()).toEqual([
      "Flow is resting for a bit; try again in a minute.", "Flow is resting for a bit; try again in a minute.",
    ]), { timeout: 4000 });
  });

  test("with reduced motion, Place order and Continue chatting skip the take-over and the return", async () => {
    for (const calm of [() => setReducedMotion(true), () => document.documentElement.classList.add("rm")]) {
      calm();
      mount();
      const u = await askHelmet();
      const { place } = await fillCart(u);
      const stages: string[] = [];
      const seen = new MutationObserver(() => stages.push(stage() ?? ""));
      seen.observe(screen.getByRole("main"), { attributes: true, attributeFilter: ["data-stage"] });
      await u.click(place);
      expect(stage()).toBe("receipt");
      expect(screen.getByRole("heading", { name: "Order placed" })).toBeTruthy();
      await u.click(screen.getByRole("button", { name: "Continue chatting" }));
      expect(stage()).toBe("start");
      expect(screen.getByRole("heading", { name: "Flow" })).toBeTruthy();
      seen.disconnect();
      expect(stages).not.toContain("clearing");
      expect(stages).not.toContain("returning");
      cleanup();
      setReducedMotion(false);
      document.documentElement.classList.remove("rm");
    }
  });

  test("the tab order runs photo, message, Partners, Checkout, then the sheet's controls", async () => {
    mount();
    const u = await askHelmet();
    const { sheet, place } = await fillCart(u);
    screen.getByRole("button", { name: "Add a photo" }).focus();
    await u.tab();
    expect(document.activeElement).toBe(box());
    await u.tab();
    expect(document.activeElement).toBe(pill("Partners"));
    await u.tab();
    expect(document.activeElement).toBe(pill("Checkout"));
    await u.tab();
    expect(document.activeElement).toBe(within(sheet).getByRole("button", { name: "Close the cart" }));
    // Each cart line opens its product's detail view: a stop each, in the cart's order, then Place order.
    for (const line of within(sheet).getAllByRole("listitem")) {
      await u.tab();
      expect(document.activeElement).toBe(within(line).getByRole("button"));
    }
    await u.tab();
    expect(document.activeElement).toBe(place);
    // A tag is one stop, its title's button (it opens the product), never the paper itself.
    const tags = [...document.querySelectorAll<HTMLElement>(".cards .tag")];
    expect(tags.length).toBeGreaterThan(0);
    for (const tag of tags) {
      expect(tag.tabIndex).toBe(-1);
      expect(within(tag).getAllByRole("button")).toHaveLength(1);
    }
  });

  test("the message box's ring: drawn on the composer, in a quieter ink, never moving anything", () => {
    // The strip wears the ring (2 px, 3 px out) as an outline, in ink3 (the lightest ink with 3:1 against the page); the
    // bare input inside keeps none.
    const { body } = composerRing();
    expect(body).toMatch(/outline:\s*2px solid var\(--ink3\)/);
    expect(body).toMatch(/outline-offset:\s*3px/);
    expect(body).not.toMatch(/border|padding|margin|width|height/);
  });

  test("the live box shows the ring only while the shopper moves by keyboard: not on load, not after a click, after Tab", async () => {
    render(<App transport={noLive} recordings={[FAST_TOUR]} />);
    const { ring } = composerRing();
    const composer = box().closest(".composer")!;
    // First load: the box has focus, and its caret is the only sign of it.
    expect(document.activeElement).toBe(box());
    expect(composer.matches(ring)).toBe(false);

    const u = user();
    await u.click(box());
    expect(composer.matches(ring)).toBe(false);

    // Tab from the photo button reaches the box: now the strip is ringed.
    screen.getByRole("button", { name: "Add a photo" }).focus();
    await u.tab();
    expect(document.activeElement).toBe(box());
    expect(composer.matches(ring)).toBe(true);
    // Another control in the strip keeps its own ring; the strip wears none.
    await u.tab();
    expect(composer.matches(ring)).toBe(false);
    // Shift+Tab back: ringed again; a click on the box puts the caret alone back.
    await u.tab({ shift: true });
    expect(composer.matches(ring)).toBe(true);
    await u.click(box());
    expect(document.activeElement).toBe(box());
    expect(composer.matches(ring)).toBe(false);
    // Arrow keys moving the caret in the box are typing, not moving around the page.
    await u.keyboard("{ArrowLeft}");
    expect(composer.matches(ring)).toBe(false);
  });

  test("in a replay the box shows the ring whenever it has focus, since its caret is hidden", async () => {
    render(<App transport={noLive} recordings={[FAST_TOUR]} />);
    const { ring } = composerRing();
    const composer = box().closest(".composer")!;
    // Picked with the pointer: no keyboard in sight, and still the ring.
    await pickReplay(user(), FAST_TOUR);
    expect(box().readOnly).toBe(true);
    expect(document.activeElement).toBe(box());
    expect(composer.matches(ring)).toBe(true);
  });

  test("between 761 and 900 px the Demo word stands above the composer, which reaches the page's left edge there", () => {
    const band = /@media \(min-width: 761px\) and \(max-width: 900px\)\s*\{([^}]*\})\s*\}/.exec(sheet("demo.css"))?.[1] ?? "";
    expect(band).toMatch(/^\s*\.demo\s*\{[^}]*translate:\s*0 -74px/);
  });

  test("reduced motion never transitions visibility, so a sheet that opens can take focus at once", () => {
    // The 1 ms rule (the system setting and the rm class) names what it transitions. Left at every element's default
    // `all`, it turned the sheet's inherited `visibility` into a 1 ms transition: its heading was still hidden when focus
    // moved to it, so focus went nowhere.
    const rules = [...motionCss.matchAll(/([^{}]*\.stage \*[^{}]*)\{([^}]*)\}/g)].filter(([, selector]) => !selector.includes(".still"));
    expect(rules).toHaveLength(2);
    for (const [, , body] of rules) {
      expect(body).toMatch(/transition-duration:\s*1ms/);
      const props = /transition-property:\s*([^;!]+)/.exec(body)?.[1] ?? "";
      expect(props).toMatch(/opacity/);
      expect(props).not.toMatch(/\b(all|visibility)\b/);
    }
  });
});

describe("replays and the Demo menu, from the keyboard", () => {
  test("during the take-over the Demo menu is inert and its shortcut waits, so the order goes through", async () => {
    mount([FAST_TOUR]);
    const u = await askHelmet();
    const { place } = await fillCart(u);
    await u.click(place);
    expect(stage()).toBe("clearing");
    expect(document.querySelector(".demo")!.hasAttribute("inert")).toBe(true);
    fireEvent.keyDown(document.body, { key: "Î", code: "KeyD", altKey: true, shiftKey: true });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(await screen.findByRole("heading", { name: "Order placed" }, { timeout: 2000 })).toBeTruthy();
    expect(stage()).toBe("receipt");
  });

  test("in a replay, a typed request after a pill's request takes focus back to the message box", async () => {
    render(<App transport={noLive} recordings={[FAST_TOUR]} />);
    const u = user();
    await pickReplay(u, FAST_TOUR);
    await u.keyboard("{Enter}");
    await waitFor(() => expect(box().value).toBe("Next: press Partners"), { timeout: 4000 });
    await ready("Partners");
    await u.click(pill("Partners"));
    await waitFor(() => expect(box().value).toBe("Next: press Checkout"), { timeout: 4000 });
    // Another pill comes next: focus stays where the presenter left it.
    expect(document.activeElement).toBe(pill("Partners"));
    await ready("Checkout");
    await u.click(pill("Checkout"));
    await waitFor(() => expect(box().value).toBe("Make it two of the Zest one"), { timeout: 4000 });
    expect(document.activeElement).toBe(box());
    await u.keyboard("{Enter}");
    await waitFor(() => expect(box().value).toBe("End of the replay. Place order, or open Demo for another."), { timeout: 4000 });
  });

  test("in a replay, NACK's partner suggestion and the Partners nudge show only when Partners plays next", async () => {
    render(<App transport={noLive} recordings={[HELMET_THEN_CHECKOUT, FAST_TOUR]} />);
    const u = user();
    await pickReplay(u, HELMET_THEN_CHECKOUT);
    await u.keyboard("{Enter}");
    await screen.findByText(/fit under \$40/, undefined, { timeout: 4000 });
    await waitFor(() => expect(box().value).toBe("Next: press Checkout"), { timeout: 4000 });
    expect(screen.queryByRole("button", { name: /Search partners/ })).toBeNull();
    expect(pill("Partners").hasAttribute("data-nudge")).toBe(false);

    await pickReplay(u, FAST_TOUR);
    await u.keyboard("{Enter}");
    await waitFor(() => expect(box().value).toBe("Next: press Partners"), { timeout: 4000 });
    expect(await screen.findByRole("button", { name: /Search partners/ })).toBeTruthy();
    expect(pill("Partners").hasAttribute("data-nudge")).toBe(true);
  });
});
