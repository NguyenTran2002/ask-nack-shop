import { describe, expect, test } from "vitest";
import { buildScene, sceneFromSearch, type SceneName } from "./scenes";

const NAMES: SceneName[] = ["start", "working", "answer", "partners", "cart", "receipt", "error", "many", "extended"];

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
});
