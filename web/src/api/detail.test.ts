import { afterEach, describe, expect, test, vi } from "vitest";
import { fetchDetail, forgetDetails, withDetails, type DetailSource } from "./detail";
import type { ProductDetail } from "./types";

afterEach(forgetDetails);

const DETAIL: ProductDetail = {
  product_id: "B01MYTOKV8", catalog: "project-2020", listed_year: 2020, title: "Triple Eight Sweatsaver", price_low: 33.81,
  price_high: 33.81, main_image_url: null, rating: null, rating_count: null, brand: null, category_path: [], age: null,
  about: [], description: [], specs: [], color_primary: null, color_secondary: null,
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const refusal = (status: number, code: string, message: string) =>
  new Response(`event: error\ndata: ${JSON.stringify({ type: "error", code, message })}\n\n`, {
    status, headers: { "content-type": "text/event-stream; charset=utf-8" },
  });

describe("fetchDetail", () => {
  test("GETs the product's detail and keeps it: a second open costs no request", async () => {
    const fetch = vi.fn(async () => json(DETAIL));
    expect(await fetchDetail("project-2020", "B01MYTOKV8", undefined, { fetch, apiUrl: "https://api.example" }))
      .toEqual({ ok: true, detail: DETAIL });
    expect(fetch).toHaveBeenCalledWith("https://api.example/api/products/project-2020/B01MYTOKV8", expect.objectContaining({
      headers: { accept: "application/json" },
    }));
    expect(await fetchDetail("project-2020", "B01MYTOKV8", undefined, { fetch })).toEqual({ ok: true, detail: DETAIL });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  test("a 404 says the API's own words; a 429 asks for a minute; anything else is a plain failure", async () => {
    const missing = await fetchDetail("project-2020", "B000000000", undefined, {
      fetch: async () => refusal(404, "bad_request", "That product isn't in the store."),
    });
    expect(missing).toEqual({ ok: false, reason: "missing", message: "That product isn't in the store." });
    const limited = await fetchDetail("project-2020", "B000000001", undefined, {
      fetch: async () => refusal(429, "rate_limited", "Too many questions in a short time. Please wait a few minutes."),
    });
    expect(limited).toMatchObject({ ok: false, reason: "limited" });
    expect(limited.ok === false && limited.message).toMatch(/wait a minute/);
    const failed = await fetchDetail("project-2020", "B000000002", undefined, { fetch: async () => refusal(503, "unavailable", "x") });
    expect(failed).toEqual({ ok: false, reason: "failed", message: "The full listing couldn't be loaded." });
  });

  test("a network failure, a body that isn't the product asked for, or a failure is never kept", async () => {
    const thrown = await fetchDetail("project-2020", "B01MYTOKV8", undefined, { fetch: async () => { throw new TypeError("offline"); } });
    expect(thrown).toMatchObject({ ok: false, reason: "failed" });
    const other = await fetchDetail("project-2020", "B01MYTOKV8", undefined, { fetch: async () => json({ ...DETAIL, product_id: "B00M553N6G" }) });
    expect(other).toMatchObject({ ok: false, reason: "failed" });
    const fetch = vi.fn(async () => json(DETAIL));
    expect(await fetchDetail("project-2020", "B01MYTOKV8", undefined, { fetch })).toMatchObject({ ok: true });
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("withDetails", () => {
  test("answers from its own details first, by catalog too, and asks the fallback for the rest", async () => {
    const fallback = vi.fn<DetailSource>(async () => ({ ok: false, reason: "missing", message: "no" }));
    const source = withDetails({ B01MYTOKV8: DETAIL }, fallback);
    expect(await source("project-2020", "B01MYTOKV8")).toEqual({ ok: true, detail: DETAIL });
    expect(fallback).not.toHaveBeenCalled();
    await source("extended-2023", "B01MYTOKV8");
    await source("project-2020", "B00M553N6G");
    expect(fallback.mock.calls.map(([catalog, id]) => `${catalog}/${id}`)).toEqual(["extended-2023/B01MYTOKV8", "project-2020/B00M553N6G"]);
  });
});
