import { describe, expect, test } from "vitest";
import type { Step } from "./state/conversation";
import {
  benchSteps, calcFigures, calcResult, convertFigures, convertResult, drawn, drawnIndex, facetSlip, merchantsOf, resultWords, searchSlip,
  summaryCount, toolKind,
} from "./tools";

const tool = (name: string, over: Partial<Step> = {}): Step => ({ label: name, callId: name, tool: name, args: {}, done: false, ...over });

describe("toolKind", () => {
  test("each tool has its visual, an unknown tool the generic one, a step without a tool none", () => {
    const kinds = ["search", "facets", "get_products", "price_stats", "calculate", "convert_units", "ask_partners", "cart_add", "cart_remove", "cart_view", "lookup_weather"]
      .map((name) => toolKind(tool(name)));
    expect(kinds).toEqual(["search", "facets", "read", "prices", "calculate", "convert", "partners", "cart", "cart", "cart", "other"]);
    expect(toolKind({ label: "Double-checking the numbers and sources", done: false })).toBeNull();
  });

  test("the Partners button's step, which has no tool call, is a partner search", () => {
    expect(toolKind({ label: "Searching partner merchants", done: false })).toBe("partners");
    expect(toolKind({ label: "Searching partner merchants…", done: false })).toBe("partners");
  });

  test("benchSteps keeps the steps that draw something, in order", () => {
    const steps: Step[] = [
      { label: "Searching partner merchants", done: true },
      { label: "Double-checking the numbers and sources", done: true },
      tool("search"), tool("calculate"),
    ];
    expect(benchSteps(steps).map((s) => s.tool ?? s.label)).toEqual(["Searching partner merchants", "search", "calculate"]);
  });

  test("one rule for which steps get a row: drawnIndex gives each drawn step its place in benchSteps, the rest null", () => {
    const steps: Step[] = [
      { label: "Double-checking the numbers and sources", done: true },
      tool("search"), { label: "Searching partner merchants", done: true }, { label: "Repair", done: true }, tool("lookup_weather"),
    ];
    const index = drawnIndex(steps);
    expect(index).toEqual([null, 0, 1, null, 2]);
    expect(steps.filter(drawn)).toEqual(benchSteps(steps));
    expect(steps.map((s, i) => (index[i] === null ? null : benchSteps(steps)[index[i]!]))).toEqual(steps.map((s) => (drawn(s) ? s : null)));
  });
});

describe("figures come only from the call and its summary", () => {
  test("summaryCount reads the count a summary starts with", () => {
    expect(summaryCount("6 products found")).toBe(6);
    expect(summaryCount("1 product found")).toBe(1);
    expect(summaryCount("No products found")).toBe(0);
    expect(summaryCount("3 listings read, 1 not found")).toBe(3);
    expect(summaryCount("No price comparison: the listings differ")).toBe(0);
    expect(summaryCount("Result: 8.11")).toBeNull();
    expect(summaryCount("search took too long and was stopped. Try again, or answer without it.")).toBeNull();
    expect(summaryCount(undefined)).toBeNull();
  });

  test("calcFigures writes the call's values with the op's sign, or names the op", () => {
    expect(calcFigures({ op: "difference", values: [41.92, 33.81] })).toEqual([
      { kind: "n", text: "41.92" }, { kind: "o", text: "−" }, { kind: "n", text: "33.81" },
    ]);
    expect(calcFigures({ op: "sum", values: [1, 2.5, 3] })?.map((f) => f.text).join(" ")).toBe("1 + 2.5 + 3");
    expect(calcFigures({ op: "product", values: [2, 4] })?.map((f) => f.text).join(" ")).toBe("2 × 4");
    expect(calcFigures({ op: "ratio", values: [9, 3] })?.map((f) => f.text).join(" ")).toBe("9 ÷ 3");
    expect(calcFigures({ op: "mean", values: [12, 15, 18] })?.map((f) => f.text).join(" ")).toBe("mean of 12 , 15 , 18");
    // The comma is a separator that hugs the number before it, not an operator with space on both sides.
    expect(calcFigures({ op: "mean", values: [12, 15] })?.map((f) => f.kind)).toEqual(["o", "n", "s", "n"]);
    expect(calcFigures({ op: "percent_of", values: [6, 40] })?.map((f) => f.text).join(" ")).toBe("percent of 6 , 40");
    // Long lists stop at five values.
    expect(calcFigures({ op: "sum", values: [1, 2, 3, 4, 5, 6, 7] })?.map((f) => f.text).join(" ")).toBe("1 + 2 + 3 + 4 + 5 + …");
    // A value is the call's own: the shortest text that is exactly that number, never rounded by the page.
    expect(calcFigures({ op: "difference", values: [33.810000000000002, 1] })?.[0].text).toBe("33.81"); // the same double as 33.81
    expect(calcFigures({ op: "sum", values: [0.30000000000000004, 1] })?.[0].text).toBe("0.30000000000000004");
    // Anything that isn't an op and numbers draws nothing.
    expect(calcFigures({ op: "difference", values: ["a", 2] })).toBeNull();
    expect(calcFigures({ raw: "{op: sum" })).toBeNull();
    expect(calcFigures({ op: "difference", values: [] })).toBeNull();
  });

  test("calcResult and convertResult take the result from the summary, never compute it", () => {
    expect(calcResult("Result: 8.11")).toBe("8.11");
    expect(calcResult("Result: -0.5")).toBe("-0.5");
    expect(calcResult("difference takes exactly 2 values")).toBeNull();
    expect(calcResult(undefined)).toBeNull();
    expect(convertResult("22 in = 55.88 cm")).toBe("55.88 cm");
    expect(convertResult("Unknown unit: furlong")).toBeNull();
  });

  test("convertFigures writes the call's value and units", () => {
    expect(convertFigures({ value: 22, from_unit: "in", to_unit: "cm" })).toEqual({ from: "22 in", to: "cm" });
    expect(convertFigures({ value: "22", from_unit: "in", to_unit: "cm" })).toBeNull();
    expect(convertFigures({ value: 22 })).toBeNull();
  });
});

describe("slips", () => {
  test("searchSlip reads the query, the photo and the 2023 range from the call", () => {
    expect(searchSlip({ text: "  skateboard   helmet ", filters: {} })).toEqual({ text: "skateboard helmet", photo: false, range: false });
    expect(searchSlip({ use_shopper_photo: true, filters: {} })).toEqual({ text: null, photo: true, range: false });
    expect(searchSlip({ text: "mothman plush", filters: { catalogs: ["extended-2023"] } })).toEqual({ text: "mothman plush", photo: false, range: true });
    expect(searchSlip({ text: 42 })).toEqual({ text: null, photo: false, range: false });
  });

  test("facetSlip shows the call's text, or what it counts", () => {
    expect(facetSlip({ field: "color", filters: {}, text: "helmet" })).toBe("helmet");
    expect(facetSlip({ field: "price_band", filters: {} })).toBe("price ranges");
    expect(facetSlip({ field: "category" })).toBe("categories");
    expect(facetSlip({ field: "brand" })).toBe("brands");
    expect(facetSlip({ field: "colour" })).toBeNull();
  });

  test("merchantsOf lists a report's merchants once each, in order", () => {
    const offer = (merchant: string) => ({ merchant, price: 1, currency: "USD", condition: "new" as const, url: "https://x.example", inferred_fields: [] });
    const record = (merchants: string[]) => ({ partner_id: "p", title: "t", image_url: null, offers: merchants.map(offer), attributes: {}, source: "shopify" as const });
    const report = { query_understood: "", text: "", created_at: "", catalog_calls: 0, records: [record(["A", "B"]), record(["B", "C"]), record([])] };
    expect(merchantsOf(report)).toEqual(["A", "B", "C"]);
  });
});

describe("resultWords", () => {
  test("a calculation reads as its figures and result; anything else, a refused calculation too, as its summary", () => {
    expect(resultWords(tool("calculate", { args: { op: "difference", values: [41.92, 33.81] }, summary: "Result: 8.11" }))).toBe("41.92 − 33.81 = 8.11");
    expect(resultWords(tool("calculate", { args: { op: "mean", values: [12, 15, 18] }, summary: "Result: 15" }))).toBe("mean of 12, 15, 18 = 15");
    expect(resultWords(tool("calculate", { args: { op: "ratio", values: [3, 0] }, summary: "ratio cannot divide by zero" }))).toBe("ratio cannot divide by zero");
    expect(resultWords(tool("convert_units", { summary: "22 in = 55.88 cm" }))).toBe("22 in = 55.88 cm");
    expect(resultWords(tool("search", { summary: "6 products found" }))).toBe("6 products found");
    expect(resultWords({ label: "Double-checking the numbers and sources", done: true })).toBeUndefined();
  });
});
