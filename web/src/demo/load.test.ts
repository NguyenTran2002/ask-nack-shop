import { describe, expect, test, vi } from "vitest";
import { scriptedTour, scriptedTransport, wantsScripted } from "./load";

// Counts each time the scripted module is actually loaded (the mock's factory runs on its first import only).
const loads = vi.hoisted(() => ({ count: 0 }));
vi.mock("./scripted", async (importOriginal) => {
  loads.count++;
  return importOriginal();
});

describe("loading the scripted demo", () => {
  test("a normal load never requests the scripted module", async () => {
    for (const search of ["", "?scene=answer", "?api=live", "?api=Scripted", "?apis=scripted", "?x=1&api="]) {
      expect(wantsScripted(search)).toBe(false);
      expect(await scriptedTransport(search)).toBeUndefined();
    }
    expect(loads.count).toBe(0);
  });

  test("?api=scripted loads it and gives its transport", async () => {
    expect(wantsScripted("?scene=cart&api=scripted")).toBe(true);
    const transport = await scriptedTransport("?scene=cart&api=scripted");
    expect(typeof transport).toBe("function");
    expect(loads.count).toBe(1);
  });

  test("a production load lists the scripted tour only with ?api=scripted; dev always lists it", async () => {
    const before = loads.count;
    expect(await scriptedTour("", false)).toBeUndefined();
    expect(await scriptedTour("?scene=answer", false)).toBeUndefined();
    expect(loads.count).toBe(before);
    expect((await scriptedTour("?api=scripted", false))?.id).toBe("scripted-tour");
    expect((await scriptedTour("", true))?.id).toBe("scripted-tour");
  });
});
