// What a partner product's offers share, said once in the detail view, and what sets one offer apart (partner.ts).
import { describe, expect, test } from "vitest";
import { SAMPLE_PARTNER_REPORT } from "./dev/partnerReport";
import { offerFacts, sharedFacts } from "./partner";

const records = () => structuredClone(SAMPLE_PARTNER_REPORT).report.records;

describe("offerFacts and sharedFacts", () => {
  test("an offer's facts: its condition (and whether Shopify inferred it), then the options Shopify inferred", () => {
    const wide = records()[3];
    expect(offerFacts(wide, 0)).toEqual([
      { name: "Condition", value: "New", inferred: true },
      { name: "Age range", value: "Level 2 (3m+, Medium Flow)", inferred: true },
    ]);
  });

  test("seven offers that are all new, as Shopify inferred, share it; none keeps a fact of its own", () => {
    const { shared, own } = sharedFacts(records()[2]);
    expect(shared).toEqual([{ name: "Condition", value: "New", inferred: true }]);
    expect([...own.values()].every((facts) => facts.length === 0)).toBe(true);
  });

  test("an offer that differs keeps its own facts, and nothing it differs on is shared", () => {
    const record = records()[2];
    record.offers[3] = { ...record.offers[3], condition: "refurbished", inferred_fields: [] };
    const { shared, own } = sharedFacts(record);
    expect(shared).toEqual([]);
    expect(own.get(3)).toEqual([{ name: "Condition", value: "Refurbished", inferred: false }]);
    expect(own.get(0)).toEqual([{ name: "Condition", value: "New", inferred: true }]);
  });

  test("an offer whose condition isn't known has no condition fact, so the others' condition isn't shared", () => {
    const record = records()[2];
    record.offers[5] = { ...record.offers[5], condition: "unknown", inferred_fields: [] };
    const { shared, own } = sharedFacts(record);
    expect(offerFacts(record, 5)).toEqual([]);
    expect(shared).toEqual([]);
    expect(own.get(5)).toEqual([]);
    expect(own.get(0)).toEqual([{ name: "Condition", value: "New", inferred: true }]);
  });

  test("a record with no offers shares nothing", () => {
    const record = records()[2];
    record.offers = [];
    expect(sharedFacts(record)).toEqual({ shared: [], own: new Map() });
  });
});
