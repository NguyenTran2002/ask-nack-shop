// The product detail view (ProductDetail.tsx in the Modal.tsx shell): a store product's full listing and its source, a
// partner product's offers and what Shopify inferred (said once), the shopper's photo at full size; and the dialog's
// manners (a label, focus in and back, Escape and the veil, Tab kept inside, leaving).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode, useState } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { DetailOutcome, DetailSource } from "../api/detail";
import type { ProductCard, ProductDetail, SignedPartnerReport } from "../api/types";
import { SCRIPTED_DETAILS } from "../demo/scripted";
import { SAMPLE_PARTNER_REPORT } from "../dev/partnerReport";
import type { DetailTarget } from "../state/detail";
import { setReducedMotion } from "../test/setup";
import { DETAIL_LEAVE_MS, DetailModal } from "./ProductDetail";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const ZEST = SCRIPTED_DETAILS.B01MYTOKV8;
const MOTH = SCRIPTED_DETAILS.B09X9XW42H;
const cardOf = (d: ProductDetail): ProductCard => ({
  product_id: d.product_id, source: d.catalog, title: d.title, price_low: d.price_low, price_high: d.price_high,
  listed_year: d.listed_year, image_url: d.main_image_url, color_primary: d.color_primary, color_secondary: d.color_secondary,
  inferred_fields: [],
});
const found = (detail: ProductDetail): DetailSource => vi.fn(async () => ({ ok: true, detail }) as DetailOutcome);
/** A 2023 product with everything the view can show, long enough to fold. */
const FULL: ProductDetail = {
  product_id: "B0C66LKVB9", catalog: "extended-2023", listed_year: 2023,
  title: "Dr. Brown’s Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple, 6 Count", price_low: 10.99, price_high: 10.99,
  main_image_url: "https://m.media-amazon.com/images/I/41qK5K9tfoL.jpg", rating: 4.8, rating_count: 90121, brand: "Dr. Brown's",
  category_path: ["Baby Products", "Feeding", "Bottle-Feeding", "Nipples"], age: "3 months and up",
  about: ["One.", "Two.", "Three.", "Four.", "Five.", "Six."],
  description: ["A long paragraph. ".repeat(30).trim()],
  specs: Array.from({ length: 11 }, (_, i) => ({ label: `Label ${i + 1}`, value: `Value ${i + 1}` })),
  color_primary: "clear", color_secondary: null,
};

function Harness({ initial, source, report = null }: { initial: DetailTarget | null; source?: DetailSource; report?: SignedPartnerReport | null }) {
  const [target, setTarget] = useState<DetailTarget | null>(initial);
  return (
    <>
      <button type="button" onClick={() => setTarget(initial)}>Open</button>
      <input aria-label="Message NACK" />
      <DetailModal target={target} report={report} source={source ?? found(ZEST)} onClose={() => setTarget(null)} />
    </>
  );
}

const dialog = () => screen.getByRole("dialog");

describe("a store product", () => {
  test("its card shows at once; the full listing arrives and the source is named with its listing year", async () => {
    let answer!: (o: DetailOutcome) => void;
    const source: DetailSource = vi.fn(() => new Promise<DetailOutcome>((resolve) => { answer = resolve; }));
    // The scripted card carries the fixture's (synthetic) green; its detail carries no colors.
    render(<Harness initial={{ kind: "card", card: { ...cardOf(ZEST), color_primary: "green" } }} source={source} />);
    expect(source).toHaveBeenCalledWith("project-2020", "B01MYTOKV8", expect.any(AbortSignal));
    // Before the listing: the card's photo, title and price, its source, and faint lines where the words will be. The
    // title is set as the product's name, its comma drawn, with the rest of the line under it: every character visible.
    const heading = within(dialog()).getByRole("heading", { level: 2 });
    expect(heading.textContent).toBe(ZEST.title);
    expect(heading.querySelector(".visually-hidden")).toBeNull();
    expect(heading.querySelector(".dv-name")!.textContent).toBe("Triple Eight Sweatsaver Liner Skateboarding Helmet,");
    expect(heading.querySelector(".dv-rest")!.textContent).toBe("Zest Rubber, Small");
    expect(within(dialog()).getByText("$33.81")).toBeTruthy();
    // The source, stamped under the price.
    expect(within(dialog()).getByText("2020 catalog").className).toBe("dv-stamp");
    expect(within(dialog()).getByText("Listed in 2020")).toBeTruthy();
    expect(within(dialog()).getByText("judged by a model from the photo")).toBeTruthy(); // the card's, for now
    expect(dialog().querySelector(".dv-pending")).not.toBeNull();
    await act(async () => answer({ ok: true, detail: ZEST }));
    expect(dialog().querySelector(".dv-pending")).toBeNull();
    expect(within(dialog()).getByRole("heading", { name: "About this item" })).toBeTruthy();
    expect(within(dialog()).getAllByRole("listitem")).toHaveLength(ZEST.about.length);
    expect(within(dialog()).getByRole("heading", { name: "Details" })).toBeTruthy();
    // The category as a trail of its last two levels; never a link (F1) and never the word Amazon. The scripted
    // products' details carry no colors (the fixture's are synthetic), so once the detail is in, no color caption: the
    // card's showed only until then.
    expect(within(dialog()).queryByText("judged by a model from the photo")).toBeNull();
    expect(within(dialog()).getByText(ZEST.category_path.slice(-2).join(" › ")).className).toBe("dv-trail");
    expect(within(dialog()).queryByRole("link")).toBeNull();
    expect(dialog().textContent).not.toMatch(/amazon|simulated|nothing is charged/i);
  });

  test("a 2023 product shows its rating as ratings, its brand, age and the 2023 range; long parts fold", async () => {
    render(<Harness initial={{ kind: "card", card: cardOf(FULL) }} source={found(FULL)} />);
    const view = dialog();
    await within(view).findByText("4.8 out of 5");
    expect(within(view).getByText("90,121 ratings")).toBeTruthy();
    expect(view.textContent).not.toMatch(/reviews/i);
    // The title already begins with the brand, so it isn't said again.
    expect(within(view).queryByText(/^by /)).toBeNull();
    expect(within(view).getByText("For ages 3 months and up")).toBeTruthy();
    expect(within(view).getByText("2023 range")).toBeTruthy();
    expect(within(view).getByText("Listed in 2023")).toBeTruthy();
    // The judged color is the print's caption, saying it was a model.
    const caption = view.querySelector(".dv-caption")!;
    expect(within(caption as HTMLElement).getByText("Clear")).toBeTruthy();
    expect(within(caption as HTMLElement).getByText("judged by a model from the photo")).toBeTruthy();
    const u = userEvent.setup();
    // Six bullets: four, then "Show all 6 points".
    const about = within(view).getByRole("region", { name: "About this item" });
    expect(within(about).getAllByRole("listitem")).toHaveLength(4);
    const more = within(about).getByRole("button", { name: "Show all 6 points" });
    expect(more.getAttribute("aria-expanded")).toBe("false");
    await u.click(more);
    expect(within(about).getAllByRole("listitem")).toHaveLength(6);
    expect(more.getAttribute("aria-expanded")).toBe("true");
    expect(more.textContent).toBe("Show fewer");
    // Eleven details: eight, then all.
    const details = within(view).getByRole("region", { name: "Details" });
    expect(details.querySelectorAll("dt")).toHaveLength(8);
    await u.click(within(details).getByRole("button", { name: "Show all 11 details" }));
    expect(details.querySelectorAll("dt")).toHaveLength(11);
    // A long description shows its first lines, then all of it.
    const description = within(view).getByRole("region", { name: "Description" });
    const body = description.querySelector(".dv-description")!;
    expect(body.hasAttribute("data-folded")).toBe(true);
    await u.click(within(description).getByRole("button", { name: "Read more" }));
    expect(body.hasAttribute("data-folded")).toBe(false);
  });

  test("a brand the title doesn't begin with is named; bullets' leads are set apart, shouting set quieter, never re-cased", async () => {
    const detail: ProductDetail = {
      ...FULL, title: "Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple, Medium Flow, 6 Count", brand: "Dr. Brown's",
      about: ["NIPPLE FOR GROWING BABY. The next step for growing babies.", "【Safe material】Food grade.", "Fits: A4 PAPER", "Plain point."],
    };
    render(<Harness initial={{ kind: "card", card: cardOf(detail) }} source={found(detail)} />);
    const view = dialog();
    expect(await within(view).findByText("by Dr. Brown's")).toBeTruthy();
    const about = within(view).getByRole("region", { name: "About this item" });
    const leads = [...about.querySelectorAll(".dv-lead")];
    expect(leads.map((l) => l.textContent)).toEqual(["NIPPLE FOR GROWING BABY.", "Safe material", "Fits:"]);
    expect(leads.map((l) => l.hasAttribute("data-shouted"))).toEqual([true, false, false]);
    expect(within(about).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "NIPPLE FOR GROWING BABY. The next step for growing babies.", "Safe material Food grade.", "Fits: A4 PAPER", "Plain point.",
    ]);
  });

  test("every bullet shows the listing's own characters, but the decoration before it", async () => {
    const about = [
      "-20°C to 60°C operating range", "$5 off your first order", "✅ +5V DC power", "🦋 ~3 hours of battery", "#1 best seller",
      "【Working Temperature】-10℃~50℃ safe", "HEPA FILTER WITH USDA PARTS: clean air", "JALAPEÑO FLAVOR: hot",
      "MODEL ABCD-1234. Replaces the old one.", "Tom &amp; Jerry <b>set</b>",
    ];
    const detail: ProductDetail = { ...FULL, about };
    render(<Harness initial={{ kind: "card", card: cardOf(detail) }} source={found(detail)} />);
    const region = await within(dialog()).findByRole("region", { name: "About this item" });
    await userEvent.setup().click(within(region).getByRole("button", { name: "Show all 10 points" }));
    const norm = (s: string) => s.replace(/\s+/g, "");
    expect(within(region).getAllByRole("listitem").map((li) => norm(li.textContent!))).toEqual([
      "-20°Cto60°Coperatingrange", "$5offyourfirstorder", "+5VDCpower", "~3hoursofbattery", "#1bestseller",
      // Four leads in ten: not set apart, so each bullet is its line as written, 【】 and all.
      "【WorkingTemperature】-10℃~50℃safe", "HEPAFILTERWITHUSDAPARTS:cleanair", "JALAPEÑOFLAVOR:hot",
      "MODELABCD-1234.Replacestheoldone.", "Tom&Jerryset",
    ]);
  });

  test("character references and stray markup in the title and details are drawn as what they stand for", async () => {
    const detail: ProductDetail = {
      ...ZEST, title: "Tom &amp; Jerry&#39;s Helmet", specs: [{ label: "Size &amp; fit", value: "<b>Small</b> &quot;S&quot;" }],
    };
    render(<Harness initial={{ kind: "card", card: cardOf(detail) }} source={found(detail)} />);
    const view = dialog();
    const details = await within(view).findByRole("region", { name: "Details" });
    expect(within(view).getByRole("heading", { level: 2 }).textContent).toBe("Tom & Jerry's Helmet");
    expect(details.querySelector("dt")!.textContent).toBe("Size & fit");
    expect(details.querySelector("dd")!.textContent).toBe("Small \"S\"");
  });

  test("a title with only dashes stays whole (a name line never ends in a dash); a comma split draws its comma", async () => {
    const dashed: ProductDetail = { ...ZEST, title: "Greenlight 1: 64 Running On Empty Series 4 - 1971 Datsun 240Z - Shell Oil Diecast Vehicle" };
    render(<Harness initial={{ kind: "card", card: cardOf(dashed) }} source={found(dashed)} />);
    let heading = within(dialog()).getByRole("heading", { level: 2 });
    expect(heading.querySelector(".dv-name")!.textContent).toBe(dashed.title);
    expect(heading.querySelector(".dv-rest")).toBeNull();
    cleanup();
    const comma: ProductDetail = { ...ZEST, title: "Razor E Prime Electric Scooter - Up to 15MPH, 8\" Airless Flat-free Tires, Rear Wheel Drive" };
    render(<Harness initial={{ kind: "card", card: cardOf(comma) }} source={found(comma)} />);
    heading = within(dialog()).getByRole("heading", { level: 2 });
    expect(heading.querySelector(".dv-name")!.textContent).toBe("Razor E Prime Electric Scooter - Up to 15MPH,");
    expect(heading.querySelector(".dv-rest")!.textContent).toBe("8\" Airless Flat-free Tires, Rear Wheel Drive");
    expect(heading.textContent).toBe(comma.title);
  });

  test("a listing with no bullets, details or description says so, under the head's rule", async () => {
    const bare: ProductDetail = { ...ZEST, about: [], specs: [], description: [] };
    render(<Harness initial={{ kind: "card", card: cardOf(bare) }} source={found(bare)} />);
    expect(await within(dialog()).findByText("This listing has no description or details.")).toBeTruthy();
    expect(within(dialog()).queryByRole("region")).toBeNull();
  });

  test("a listing that can't be loaded says so plainly, keeps the card, and can be tried again", async () => {
    const source = vi.fn<DetailSource>()
      .mockResolvedValueOnce({ ok: false, reason: "failed", message: "The full listing couldn't be loaded." })
      .mockResolvedValueOnce({ ok: true, detail: ZEST });
    render(<Harness initial={{ kind: "card", card: cardOf(ZEST) }} source={source} />);
    expect(await within(dialog()).findByText("The full listing couldn't be loaded.")).toBeTruthy();
    expect(within(dialog()).getByText("$33.81")).toBeTruthy();
    await userEvent.setup().click(within(dialog()).getByRole("button", { name: "Try again" }));
    expect(await within(dialog()).findByRole("heading", { name: "About this item" })).toBeTruthy();
    expect(source).toHaveBeenCalledTimes(2);
  });

  test("a product the store doesn't have offers no retry", async () => {
    const source: DetailSource = async () => ({ ok: false, reason: "missing", message: "That product isn't in the store." });
    render(<Harness initial={{ kind: "card", card: cardOf(MOTH) }} source={source} />);
    expect(await within(dialog()).findByText("That product isn't in the store.")).toBeTruthy();
    expect(within(dialog()).queryByRole("button", { name: "Try again" })).toBeNull();
  });
});

describe("a partner product", () => {
  const report = () => structuredClone(SAMPLE_PARTNER_REPORT);
  const sixPack = () => report().report.records[2];

  test("every offer, cheapest first, each linking to its merchant; what they share said once, as plain facts; Shopify's catalog", () => {
    render(<Harness initial={{ kind: "partner", record: sixPack(), offer: 4 }} />);
    const view = dialog();
    expect(within(view).getByRole("heading", { level: 2 }).textContent).toBe(sixPack().title);
    expect(within(view).getByText("7 offers from 7 merchants")).toBeTruthy();
    expect(within(view).getByText("Shopify catalog").className).toBe("dv-stamp");
    expect(within(view).getByText("Offers from partner merchants")).toBeTruthy();
    const offers = within(within(view).getByRole("region", { name: "Offers" })).getAllByRole("listitem");
    expect(offers.map((o) => o.querySelector(".dv-offer-price")!.textContent))
      .toEqual(["$13.99", "$26.96", "$26.99", "$26.99", "$26.99", "$29.64", "$42.65"]);
    const first = offers[0];
    const link = within(first).getByRole("link", { name: "Tiny Harbor, opens in a new tab" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    // Every offer is new, as Shopify inferred: said once, in the details, not on each offer.
    expect(offers.some((o) => /condition/i.test(o.textContent!))).toBe(false);
    const details = within(view).getByRole("region", { name: "Details" });
    expect([...details.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Condition"]);
    expect(details.querySelector("dd")!.textContent).toBe("Newall 7 offers, inferred by Shopify");
    expect(within(details).getByText("all 7 offers, inferred by Shopify").className).toBe("dv-note");
    // The offer clicked in the sheet (the record's fifth, Lullaby Lane) is marked, and says so to a reader.
    const picked = offers.filter((o) => o.hasAttribute("data-picked"));
    expect(picked.map((o) => o.textContent)).toEqual([expect.stringContaining("Lullaby Lane")]);
    expect(within(picked[0]).getByText(", the offer you chose").className).toBe("visually-hidden");
    expect(view.textContent).not.toMatch(/Inferred:|today|simulated|amazon/i);
  });

  test("an option Shopify inferred is a plain fact, labelled so; a single offer's facts are the product's", () => {
    const wide = report().report.records[3];
    render(<Harness initial={{ kind: "partner", record: wide }} />);
    const details = within(dialog()).getByRole("region", { name: "Details" });
    expect([...details.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Condition", "Age range"]);
    expect([...details.querySelectorAll("dd")].map((d) => d.textContent))
      .toEqual(["Newinferred by Shopify", "Level 2 (3m+, Medium Flow)inferred by Shopify"]);
    expect(dialog().querySelector(".dv-offer-facts")).toBeNull();
    // One offer: its price, not "from" it.
    expect(dialog().querySelector(".dv-price")!.textContent).toBe("$5.99");
  });

  test("an offer that differs from the rest says how, on its own row; what they all share is said once", () => {
    const record = sixPack();
    record.offers[1] = { ...record.offers[1], condition: "used" };
    render(<Harness initial={{ kind: "partner", record }} />);
    const view = dialog();
    expect(within(view).queryByRole("region", { name: "Details" })).toBeNull(); // nothing is shared by all seven now
    const lines = [...view.querySelectorAll(".dv-offer-facts")].map((f) => f.textContent);
    expect(lines).toHaveLength(7);
    expect(lines.filter((l) => l === "Condition: Used (inferred by Shopify)")).toHaveLength(1);
    expect(lines.filter((l) => l === "Condition: New (inferred by Shopify)")).toHaveLength(6);
  });

  test("'new from' when a dollar offer that isn't new is cheaper than the new one; no offers, no offer list", () => {
    const record = sixPack();
    record.offers.push({ merchant: "Second Hand", price: 9.5, currency: "USD", condition: "used", url: "https://second.example/a", inferred_fields: [] });
    render(<Harness initial={{ kind: "partner", record }} />);
    expect(dialog().querySelector(".dv-price")!.textContent).toBe("new from $13.99");
    cleanup();
    const empty = sixPack();
    empty.offers = [];
    render(<Harness initial={{ kind: "partner", record: empty }} />);
    expect(within(dialog()).queryByRole("region", { name: "Offers" })).toBeNull();
    expect(dialog().querySelector(".dv-meta")).toBeNull();
    expect(dialog().querySelector(".dv-price")).toBeNull();
    expect(within(dialog()).getByText("Shopify catalog")).toBeTruthy();
  });

  test("a partner tag opens its record from the report the page holds, or what its card carries when the report is gone", () => {
    const held = report();
    const record = held.report.records[0];
    const card: ProductCard = {
      product_id: record.partner_id, source: "partner", title: record.title, listed_year: null, image_url: record.image_url,
      price_low: 4.92, price_high: 4.92, merchant: "Little Sprout Supply", offer_count: 2, condition: "new", inferred_fields: ["condition"],
    };
    render(<Harness initial={{ kind: "card", card }} report={held} />);
    expect(within(dialog()).getAllByRole("link")).toHaveLength(2);
    cleanup();
    render(<Harness initial={{ kind: "card", card }} report={null} />);
    const view = dialog();
    expect(within(view).queryAllByRole("link")).toHaveLength(0);
    const details = within(view).getByRole("region", { name: "Details" });
    expect([...details.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Merchant", "Condition"]);
    expect([...details.querySelectorAll("dd")].map((d) => d.textContent)).toEqual(["Little Sprout Supply", "Newinferred by Shopify"]);
    expect(within(view).getByText("2 offers")).toBeTruthy();
    expect(view.querySelector(".dv-price")!.textContent).toBe("from $4.92");
    expect(within(view).getByText("Shopify catalog")).toBeTruthy();
  });

  test("an offer whose URL isn't http(s) is plain text, never a link", () => {
    const record = sixPack();
    record.offers = [{ ...record.offers[0], url: "javascript:alert(1)" }];
    render(<Harness initial={{ kind: "partner", record }} />);
    expect(within(dialog()).queryByRole("link")).toBeNull();
    expect(within(dialog()).getByText("Tiny Harbor")).toBeTruthy();
  });
});

describe("the shopper's photo", () => {
  test("full size, named by its caption", () => {
    render(<Harness initial={{ kind: "photo", src: "blob:horse" }} />);
    expect(screen.getByRole("dialog", { name: "Your photo" })).toBeTruthy();
    expect(screen.getByRole("img", { name: "Your photo, full size" }).getAttribute("src")).toBe("blob:horse");
    expect(screen.getByRole("button", { name: "Close your photo" })).toBeTruthy();
  });
});

describe("the dialog", () => {
  test("a modal dialog named by its heading, focus on the heading", async () => {
    render(<Harness initial={{ kind: "card", card: cardOf(ZEST) }} />);
    const view = screen.getByRole("dialog", { name: ZEST.title });
    expect(view.getAttribute("aria-modal")).toBe("true");
    expect(document.activeElement).toBe(within(view).getByRole("heading", { level: 2 }));
  });

  test("Escape closes it and is its own: a listener on the page (the side sheet's) never hears it", async () => {
    const page = vi.fn();
    document.addEventListener("keydown", page);
    render(<Harness initial={{ kind: "card", card: cardOf(ZEST) }} />);
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(page).not.toHaveBeenCalled();
    expect(document.querySelector(".detail-layer")!.hasAttribute("data-leaving")).toBe(true);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull(), { timeout: DETAIL_LEAVE_MS + 500 });
    document.removeEventListener("keydown", page);
  });

  test("the veil and the Close button close it; focus goes back to what had it", async () => {
    const u = userEvent.setup();
    // Opened from a control, it gives focus back to that control.
    function Opener() {
      const [target, setTarget] = useState<DetailTarget | null>(null);
      return (
        <>
          <button type="button" onClick={() => setTarget({ kind: "card", card: cardOf(ZEST) })}>Zest</button>
          <DetailModal target={target} report={null} source={found(ZEST)} onClose={() => setTarget(null)} />
        </>
      );
    }
    render(<Opener />);
    const opener = screen.getByRole("button", { name: "Zest" });
    await u.click(opener);
    expect(screen.getByRole("dialog")).toBeTruthy();
    await u.click(screen.getByRole("button", { name: "Close product details" }));
    expect(document.activeElement).toBe(opener);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull(), { timeout: DETAIL_LEAVE_MS + 500 });
    await u.click(opener);
    fireEvent.click(document.querySelector(".detail-veil")!);
    expect(document.activeElement).toBe(opener);
  });

  test("Tab and Shift+Tab stay inside it", async () => {
    render(<Harness initial={{ kind: "partner", record: structuredClone(SAMPLE_PARTNER_REPORT).report.records[0] }} />);
    const view = dialog();
    const close = within(view).getByRole("button", { name: "Close product details" });
    const links = within(view).getAllByRole("link");
    const last = links[links.length - 1];
    last.focus();
    fireEvent.keyDown(last, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  test("it lifts away before it goes; with reduced motion it goes at once", async () => {
    vi.useFakeTimers();
    const { rerender } = render(<DetailModal target={{ kind: "photo", src: "blob:x" }} report={null} source={found(ZEST)} onClose={() => {}} />);
    rerender(<DetailModal target={null} report={null} source={found(ZEST)} onClose={() => {}} />);
    expect(document.querySelector(".detail-layer")!.hasAttribute("data-leaving")).toBe(true);
    expect(document.querySelector(".detail-layer")!.hasAttribute("inert")).toBe(true);
    act(() => { vi.advanceTimersByTime(DETAIL_LEAVE_MS); });
    expect(document.querySelector(".detail-layer")).toBeNull();
    cleanup();
    setReducedMotion(true);
    const calm = render(<DetailModal target={{ kind: "photo", src: "blob:x" }} report={null} source={found(ZEST)} onClose={() => {}} />);
    calm.rerender(<DetailModal target={null} report={null} source={found(ZEST)} onClose={() => {}} />);
    expect(document.querySelector(".detail-layer")).toBeNull();
  });
});

describe("focus, the way back (fix round 1)", () => {
  /** The page as App lays it: everything but the view inert while it is open. */
  function Page({ source = found(ZEST) }: { source?: DetailSource }) {
    const [target, setTarget] = useState<DetailTarget | null>(null);
    return (
      <>
        <div className="stage-page" inert={target !== null || undefined}>
          <button type="button" onClick={() => setTarget({ kind: "card", card: cardOf(ZEST) })}>Zest</button>
          <button type="button" onClick={() => setTarget({ kind: "card", card: cardOf(MOTH) })}>Moth</button>
        </div>
        <DetailModal target={target} report={null} source={source} onClose={() => setTarget(null)} />
      </>
    );
  }

  test("under StrictMode (the dev server), closing gives focus back to the tag that opened it", async () => {
    const u = userEvent.setup();
    render(<StrictMode><Page /></StrictMode>);
    const opener = screen.getByRole("button", { name: "Zest" });
    opener.focus();
    await u.keyboard("{Enter}");
    expect(document.activeElement).toBe(within(dialog()).getByRole("heading", { level: 2 }));
    await u.keyboard("{Escape}");
    expect(document.activeElement).toBe(opener);
  });

  test("the same product opened again while it lifts away is a fresh view: focus in, and back again on close", async () => {
    const u = userEvent.setup();
    render(<Page />);
    const opener = screen.getByRole("button", { name: "Zest" });
    await u.click(opener);
    await u.keyboard("{Escape}");
    expect(document.querySelector(".detail-layer")!.hasAttribute("data-leaving")).toBe(true);
    await u.click(opener); // within the lift
    expect(document.querySelector(".detail-layer")!.hasAttribute("data-leaving")).toBe(false);
    expect(document.activeElement).toBe(within(dialog()).getByRole("heading", { level: 2 }));
    await u.keyboard("{Escape}");
    expect(document.activeElement).toBe(opener);
  });
});

describe("a partner product's 'from' price (fix round 1)", () => {
  test("is the price its tag shows, the cheapest new offer in dollars, whatever the report lists first", () => {
    const record = structuredClone(SAMPLE_PARTNER_REPORT).report.records[2];
    record.offers = [
      { merchant: "Maple Boards", price: 12, currency: "CAD", condition: "new", url: "https://maple.example/a", inferred_fields: [] },
      { merchant: "Second Hand", price: 9.99, currency: "USD", condition: "used", url: "https://second.example/a", inferred_fields: [] },
      ...record.offers,
    ];
    render(<Harness initial={{ kind: "partner", record }} />);
    // A used dollar offer is cheaper still, so it says the $13.99 is new (fix round D1).
    expect(dialog().querySelector(".dv-price")!.textContent).toBe("new from $13.99");
    // The dollar offers come first in the list too.
    const prices = [...dialog().querySelectorAll(".dv-offer-price")].map((p) => p.textContent);
    expect(prices[0]).toBe("$9.99");
    expect(prices.at(-1)).toBe("CA$12.00");
  });
});

describe("the view's styles", () => {
  test("never re-case the listing's text: no text-transform, no small-caps or other font-variant caps", () => {
    const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "../styles/detail.css"), "utf8");
    expect(css).not.toMatch(/text-transform|font-variant(?:-caps)?\s*:|small-caps|all-petite|petite-caps|unicase|titling-caps|"smcp"|"c2sc"/i);
  });
});
