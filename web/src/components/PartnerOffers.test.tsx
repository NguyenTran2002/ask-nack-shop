import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { PartnerOffer, PartnerProduct, SignedPartnerReport } from "../api/types";
import { partnersTurn } from "../demo/scripted";
import { SAMPLE_PARTNER_REPORT } from "../dev/partnerReport";
import { DetailContext, type DetailTarget } from "../state/detail";
import { installPress } from "../motion/press";
import { PartnerOffers } from "./PartnerOffers";

afterEach(cleanup);

/** The scripted Partners turn's report: three partner products, the first two with a new and a used offer. */
function scriptedReport(): SignedPartnerReport {
  const row = partnersTurn().find(({ event }) => event.type === "partner_report");
  if (row?.event.type !== "partner_report") throw new Error("the scripted Partners turn has no report");
  return structuredClone(row.event.report);
}

function withRecords(records: PartnerProduct[]): SignedPartnerReport {
  const report = scriptedReport();
  return { ...report, report: { ...report.report, records } };
}

const offer = (merchant: string, price: number, url: string, extra: Partial<PartnerOffer> = {}): PartnerOffer =>
  ({ merchant, price, currency: "USD", condition: "new", url, inferred_fields: [], ...extra });

const product = (title: string, offers: PartnerOffer[]): PartnerProduct =>
  ({ partner_id: title, title, image_url: null, offers, attributes: {}, source: "shopify" });

/** The offer's row: the list item that names its merchant. */
function offerRow(merchant: string): HTMLElement {
  const row = screen.getAllByRole("listitem").find((li) => li.textContent?.includes(merchant));
  if (!row) throw new Error(`no offer from ${merchant}`);
  return row;
}

describe("PartnerOffers", () => {
  test("partner offers show what NACK searched for, each product with its offers, prices and Inferred labels", () => {
    const report = scriptedReport();
    report.report.records[0].offers[1].inferred_fields = ["condition"];
    render(<PartnerOffers report={report} />);

    // The lede frames what NACK searched for: a quiet lead-in, the search itself, a closing period.
    const lede = screen.getByText(report.report.query_understood).closest("p")!;
    expect(lede.textContent).toBe(`Searched partner merchants for ${report.report.query_understood}.`);
    expect(within(lede).getByText("Searched partner merchants for").className).toBe("lede-lead");

    const black = screen.getByRole("article", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black, Small" });
    expect(within(black).getByText("2 merchants")).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black, Small",
      "Triple Eight Sweatsaver Helmet - Black Rubber (Small)",
      "Kids Multi-Sport Helmet with Rear Light, Blue",
    ]);
    // Every offer of the third product is new, so its summary says so.
    expect(within(screen.getByRole("article", { name: "Kids Multi-Sport Helmet with Rear Light, Blue" })).getByText("1 merchant, new")).toBeTruthy();

    const skate = offerRow("Skate Supply Co");
    expect(within(skate).getByText("$42.00")).toBeTruthy();
    expect(within(skate).queryByText("today")).toBeNull(); // a price is the merchant's price: no "today" beside it
    expect(within(skate).getByText("New")).toBeTruthy();
    expect(within(skate).queryByText(/Inferred/)).toBeNull();

    const lap = offerRow("Second Lap Sports");
    expect(within(lap).getByText("$24.50")).toBeTruthy();
    expect(within(lap).getByText("Used")).toBeTruthy();
    expect(within(lap).getByText("Inferred: condition")).toBeTruthy();
  });

  test("a press on a group's title or an offer's row rings it (the tap); the merchant link's press doesn't ring the row", () => {
    const stop = installPress(document);
    const down = (el: Element) => el.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: 4, clientY: 4 }));
    try {
      render(<PartnerOffers report={scriptedReport()} />);
      const head = document.querySelector(".og-head")!;
      down(head.querySelector(".og-open")!);
      expect(head.classList.contains("is-tapped")).toBe(true);
      const row = offerRow("Skate Supply Co");
      down(within(row).getByText("$42.00"));
      expect(row.classList.contains("is-tapped")).toBe(true);
      const other = offerRow("Second Lap Sports");
      down(within(other).getByRole("link"));
      expect(other.classList.contains("is-tapped")).toBe(false);
    } finally {
      stop();
    }
  });

  test("the offers carry no source label or hedging: where they came from is the product detail view's to say", () => {
    const { container } = render(<PartnerOffers report={scriptedReport()} />);
    expect(container.textContent).not.toMatch(/Shopify|today|nothing is bought/i);
  });

  test("a lede that already ends a sentence gets no second period", () => {
    const report = scriptedReport();
    report.report.query_understood = "A skateboard helmet under $40?";
    render(<PartnerOffers report={report} />);
    expect(screen.getByText("A skateboard helmet under $40?").closest("p")!.textContent).toBe("Searched partner merchants for A skateboard helmet under $40?");
  });

  test("offers are listed cheapest first within a currency, US dollars first (the tags' currency), the report's order otherwise", () => {
    render(
      <PartnerOffers
        report={withRecords([
          product("Mixed", [
            offer("Maple Boards", 50, "https://maple.example/a", { currency: "CAD" }),
            offer("Oak Boards", 40, "https://oak.example/a"),
            offer("Birch Boards", 45, "https://birch.example/a", { currency: "CAD" }),
            offer("Pine Boards", 40, "https://pine.example/a"),
          ]),
        ])}
      />,
    );
    // The three shown are the dollar offers first, though a Canadian one came first in the report.
    const shown = () => [...document.querySelectorAll(".offer .m")].map((m) => m.firstChild?.textContent);
    expect(shown()).toEqual(["Oak Boards", "Pine Boards", "Birch Boards"]);
    fireEvent.click(screen.getByRole("button", { name: "+1 more: show 1 more offers" }));
    expect(shown()).toEqual(["Oak Boards", "Pine Boards", "Birch Boards", "Maple Boards"]);
    // The scripted product's used offer is the cheaper one, so it comes first.
    cleanup();
    render(<PartnerOffers report={scriptedReport()} />);
    const black = screen.getByRole("article", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black, Small" });
    expect([...black.querySelectorAll(".offer .m")].map((m) => m.firstChild?.textContent)).toEqual(["Second Lap Sports", "Skate Supply Co"]);
  });

  test("an offer links to its merchant in a new tab", () => {
    render(<PartnerOffers report={scriptedReport()} />);
    const link = screen.getByRole("link", { name: "Skate Supply Co, opens in a new tab" });
    expect(link.getAttribute("href")).toBe("https://skate-supply.example/products/triple-eight-sweatsaver-black-s");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getAllByRole("link")).toHaveLength(5); // every offer of the three products
  });

  test("an unsafe offer URL is never a link", () => {
    const { container } = render(
      <PartnerOffers
        report={withRecords([
          product("Odd listings", [
            offer("Script Shop", 10, "javascript:alert(1)"),
            offer("Data Shop", 11, "data:text/html,<script>alert(1)</script>"),
            offer("Protocol Shop", 12, "//evil.example/helmet"),
            offer("Relative Shop", 13, "/products/helmet"),
          ]),
        ])}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /more offers$/ }));
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(container.querySelector("a")).toBeNull();
    for (const merchant of ["Script Shop", "Data Shop", "Protocol Shop", "Relative Shop"]) expect(screen.getByText(merchant)).toBeTruthy();
  });

  test("merchant text is plain text: markup in a merchant name or title never becomes an element", () => {
    const { container } = render(
      <PartnerOffers
        report={withRecords([product("<b>Bold</b> helmet", [offer("<img src=x onerror=alert(1)>", 20, "https://shop.example/a")])])}
      />,
    );
    expect(container.querySelector("img, b")).toBeNull();
    expect(screen.getByRole("link", { name: "<img src=x onerror=alert(1)>, opens in a new tab" })).toBeTruthy();
    expect(screen.getByRole("heading", { level: 3, name: "<b>Bold</b> helmet" })).toBeTruthy();
  });

  test("three or more offers in one currency show the price range, each dot placed by its price", () => {
    render(
      <PartnerOffers
        report={withRecords([
          product("Three offers", [
            offer("Little Hands Supply", 58.49, "https://little-hands.example/a"),
            offer("Oak & Acorn Classroom", 54, "https://oak-acorn.example/a"),
            offer("Brightroom Kids", 61.2, "https://brightroom.example/a"),
          ]),
          product("Two offers", [offer("Elm Boards", 30, "https://elm.example/a"), offer("Ash Boards", 35, "https://ash.example/a")]),
        ])}
      />,
    );
    const three = screen.getByRole("article", { name: "Three offers" });
    const range = three.querySelector(".range") as HTMLElement;
    // Cheapest first; the track runs from 4% to 96%, as the mockup's dots sit.
    expect([...range.querySelectorAll("i")].map((dot) => (dot as HTMLElement).style.left)).toEqual(["4%", "61.37%", "96%"]);
    const ends = three.querySelector(".range-ends") as HTMLElement;
    expect([...ends.children].map((end) => end.textContent)).toEqual(["$54.00", "$61.20"]);
    // Two offers read well enough as two lines: no range.
    expect(screen.getByRole("article", { name: "Two offers" }).querySelector(".range")).toBeNull();
  });

  test("offers in two currencies, or all at one price, show no range; each price keeps its own currency", () => {
    render(
      <PartnerOffers
        report={withRecords([
          product("Mixed", [
            offer("Maple Boards", 50, "https://maple.example/a", { currency: "CAD" }), offer("Oak Boards", 40, "https://oak.example/a"),
            offer("Fir Boards", 44, "https://fir.example/a"),
          ]),
          product("Level", [
            offer("Elm Boards", 30, "https://elm.example/a"), offer("Ash Boards", 30, "https://ash.example/a"),
            offer("Yew Boards", 30, "https://yew.example/a"),
          ]),
        ])}
      />,
    );
    expect(document.querySelector(".range")).toBeNull();
    expect(within(offerRow("Maple Boards")).getByText("CA$50.00")).toBeTruthy();
    expect(within(offerRow("Oak Boards")).getByText("$40.00")).toBeTruthy();
  });

  test("a report with no products says so", () => {
    render(<PartnerOffers report={withRecords([])} />);
    expect(screen.getByText("No partner merchant had a match.")).toBeTruthy();
    expect(screen.queryAllByRole("article")).toHaveLength(0);
  });

  test("a group with many offers shows its three cheapest, then '+N more' reveals the rest, focus on the first revealed", async () => {
    render(<PartnerOffers report={structuredClone(SAMPLE_PARTNER_REPORT)} />);
    const group = screen.getByRole("article", { name: /Level 2 Narrow Baby Bottle Silicone Nipple, Medium Flow, 3m\+, 6 Count/ });
    const prices = () => within(group).getAllByRole("listitem").map((li) => li.querySelector(".o-price")!.textContent);
    expect(prices()).toEqual(["$13.99", "$26.96", "$26.99"]);
    const more = within(group).getByRole("button", { name: "+4 more: show 4 more offers" });
    expect(more.textContent).toBe("+4 more");
    // The summary still counts every merchant.
    expect(within(group).getByText("7 merchants, new")).toBeTruthy();
    await userEvent.setup().click(more);
    expect(prices()).toEqual(["$13.99", "$26.96", "$26.99", "$26.99", "$26.99", "$29.64", "$42.65"]);
    expect(within(group).queryByRole("button", { name: /more offers$/ })).toBeNull();
    expect(document.activeElement).toBe(within(within(group).getAllByRole("listitem")[3]).getByRole("link"));
    // A group of three or fewer has no "+N more".
    const small = screen.getByRole("article", { name: /Natural Flow Narrow Baby Bottle Silicone Nipple, Level 2, 2-Pack/ });
    expect(within(small).queryByRole("button", { name: /more offers$/ })).toBeNull();
  });

  test("a product's title opens the detail view; so does a click on an offer's row, but not on its merchant link", async () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    const report = structuredClone(SAMPLE_PARTNER_REPORT);
    render(<DetailContext value={open}><PartnerOffers report={report} /></DetailContext>);
    const record = report.report.records[2];
    const group = screen.getByRole("article", { name: record.title });
    const title = within(group).getByRole("button", { name: record.title });
    expect(title.closest("h3")).not.toBeNull(); // the heading stays a heading
    expect(title.getAttribute("aria-haspopup")).toBe("dialog");
    await userEvent.setup().click(title);
    expect(open).toHaveBeenLastCalledWith({ kind: "partner", record });
    // The second cheapest offer is the record's fifth (Lullaby Lane, $26.96): the view is told which one.
    const row = within(group).getAllByRole("listitem")[1];
    fireEvent.click(row.querySelector(".o-price")!);
    expect(open).toHaveBeenLastCalledWith({ kind: "partner", record, offer: 4 });
    open.mockClear();
    fireEvent.click(within(row).getByRole("link"));
    expect(open).not.toHaveBeenCalled();
  });
});
