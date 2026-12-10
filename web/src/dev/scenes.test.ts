import { describe, expect, test } from "vitest";
import { buildScene, detailFromSearch, sceneFromSearch, type SceneName } from "./scenes";

const NAMES: SceneName[] = ["start", "working", "answer", "partners", "cart", "receipt", "error", "many", "extended", "unverified", "tools", "tools-figures", "tools-colors", "tools-cart", "tools-partners", "photo", "photo-working", "partners-real"];

describe("dev scenes", () => {
  test("each scene builds its screen", () => {
    const start = buildScene("start");
    expect(start.stage).toBe("start");
    expect(start.conv.turns).toHaveLength(0);

    const working = buildScene("working");
    expect(working.conv.turns).toHaveLength(1);
    expect(working.conv.turns[0].status).toBe("working");
    expect(working.conv.turns[0].steps).toHaveLength(2);

    const answer = buildScene("answer");
    expect(answer.stage).toBe("chat");
    expect(answer.conv.turns).toHaveLength(1);
    expect(answer.conv.turns[0].status).toBe("done");
    expect(answer.conv.turns[0].cards).toHaveLength(3);
    expect(answer.conv.sheet.open).toBe(false);

    const partners = buildScene("partners");
    expect(partners.conv.turns).toHaveLength(2);
    expect(partners.conv.sheet).toEqual({ open: true, tab: "partners" });
    expect(partners.conv.report).not.toBeNull();

    const cart = buildScene("cart");
    expect(cart.conv.sheet).toEqual({ open: true, tab: "cart" });
    expect(cart.conv.cart?.subtotal).toBe(73.76);

    const receipt = buildScene("receipt");
    expect(receipt.stage).toBe("receipt");
    expect(receipt.order?.number).toMatch(/^FLOW-/);
    expect(receipt.order?.subtotal).toBe(73.76);
    expect(receipt.order?.placedAt).toEqual(new Date(2026, 11, 8, 14, 16));

    const error = buildScene("error");
    expect(error.conv.turns.at(-1)?.status).toBe("error");
    expect(error.conv.turns.at(-1)?.error?.code).toBe("rate_limited");
    expect(error.conv.turns[0].status).toBe("done");

    expect(buildScene("many").conv.turns[0].cards).toHaveLength(8);
    const extended = buildScene("extended");
    expect(extended.conv.turns[0].cards[0].source).toBe("extended-2023");

    // One figure the checks couldn't verify, kept and flagged in the answer (F51), with its citation.
    const unverified = buildScene("unverified").conv.turns[0];
    expect(unverified.status).toBe("done");
    expect(unverified.answer.match(/<unverified>[^<]+<\/unverified>/g)).toEqual(["<unverified>$35.99</unverified>"]);
    expect(unverified.cards.map((c) => c.product_id)).toEqual(["B01MYTOKV8"]);
  });

  test("the tools scenes stop mid-work, with tool calls done and one still running", () => {
    const last = (name: SceneName) => buildScene(name).conv.turns.at(-1)!;
    const tools = last("tools");
    expect(tools.status).toBe("working");
    expect(tools.answer).toBe("");
    expect(tools.steps.map((s) => [s.tool, s.done])).toEqual([["search", true], ["get_products", true], ["price_stats", false]]);
    expect(last("tools-figures").steps.map((s) => [s.tool, s.done])).toEqual([["convert_units", true], ["calculate", false]]);
    expect(last("tools-colors").steps.map((s) => [s.tool, s.done])).toEqual([["facets", true], ["search", false]]);
    const cart = buildScene("tools-cart");
    expect(cart.conv.turns.at(-1)!.kind).toBe("checkout");
    expect(cart.conv.turns.at(-1)!.steps.map((s) => [s.tool, s.done, s.line?.card.product_id])).toEqual([["cart_add", true, "B01MYTOKV8"], ["cart_add", false, undefined]]);
    const partners = last("tools-partners");
    expect([partners.kind, partners.status, partners.steps.length]).toEqual(["partners", "working", 1]);
  });

  test("every scene is deterministic", () => {
    for (const name of NAMES) expect(buildScene(name)).toEqual(buildScene(name));
  });

  test("stepsOpen is carried into the scene", () => {
    expect(buildScene("answer").stepsOpen).toBe(false);
    expect(buildScene("answer", { stepsOpen: true }).stepsOpen).toBe(true);
  });

  test("sceneFromSearch reads scene and steps=open, and ignores unknown names", () => {
    expect(sceneFromSearch("?scene=cart")?.conv.cart?.subtotal).toBe(73.76);
    expect(sceneFromSearch("?scene=answer&still=1&steps=open")?.stepsOpen).toBe(true);
    expect(sceneFromSearch("?scene=answer&steps=closed")?.stepsOpen).toBe(false);
    expect(sceneFromSearch("?scene=nope")).toBeNull();
    expect(sceneFromSearch("?api=scripted")).toBeNull();
    expect(sceneFromSearch("")).toBeNull();
  });

  test("the photo scenes carry the shopper's photo; the sample partner scene its seven-offer record", () => {
    const photo = buildScene("photo").conv.turns[0];
    expect([photo.photo?.preview, photo.status]).toEqual(["examples/helmet.jpg", "done"]);
    expect(buildScene("photo-working").conv.turns[0].status).toBe("working");
    const real = buildScene("partners-real").conv;
    expect(real.sheet).toEqual({ open: true, tab: "partners" });
    expect(real.report?.report.records.map((r) => r.offers.length)).toEqual([2, 3, 7, 1, 1, 1]);
  });

  test("&detail= opens the detail view on the scene: a store product, a partner record (and offer), or the photo", () => {
    const answer = buildScene("answer");
    const store = detailFromSearch("?scene=answer&detail=project-2020/B01MYTOKV8", answer);
    expect(store).toMatchObject({ kind: "card", card: { product_id: "B01MYTOKV8", title: expect.stringContaining("Zest Rubber") } });
    // A product the scene doesn't have opens from its ID alone (its detail brings the rest).
    expect(detailFromSearch("?detail=extended-2023/B0C66LKVB9", answer)).toEqual({
      kind: "card", card: { product_id: "B0C66LKVB9", source: "extended-2023", title: "", listed_year: 2023 },
    });
    const real = buildScene("partners-real");
    const partner = detailFromSearch("?detail=partner/SampleSixPack&offer=4", real);
    expect(partner).toMatchObject({ kind: "partner", offer: 4, record: { partner_id: "gid://shopify/p/SampleSixPack" } });
    expect(detailFromSearch("?detail=photo", buildScene("photo"))).toEqual({ kind: "photo", src: "examples/helmet.jpg" });
    expect(detailFromSearch("?detail=photo", answer)).toBeNull();
    expect(detailFromSearch("?detail=partner-2020/B01MYTOKV8", answer)).toBeNull();
    expect(detailFromSearch("?scene=answer", answer)).toBeNull();
  });
});
