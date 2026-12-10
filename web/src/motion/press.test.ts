import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { rules } from "../test/cascade";
import { installPress, PRESSABLE, TAP_MS } from "./press";

const motion = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles/motion.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

let stop: () => void = () => {};
beforeEach(() => {
  vi.useFakeTimers();
  document.body.innerHTML = `
    <article class="tag"><h3><button class="tag-open">Zest</button></h3></article>
    <button class="pill pill-checkout">Checkout</button>
    <button class="pill pill-partners" aria-disabled="true">Partners</button>
    <button class="other">Other</button>`;
  stop = installPress(document);
});
afterEach(() => {
  stop();
  vi.useRealTimers();
  document.body.innerHTML = "";
});

const el = (sel: string) => document.querySelector<HTMLElement>(sel)!;
function pointerDown(target: Element, x: number, y: number) {
  target.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: x, clientY: y }));
}

describe("the tap", () => {
  test("a press rings the piece at the pointer, relative to it; a press inside a tag rings the tag; it clears after the ring", () => {
    const tag = el(".tag");
    tag.getBoundingClientRect = () => ({ left: 100, top: 50, width: 200, height: 260, right: 300, bottom: 310, x: 100, y: 50, toJSON: () => ({}) });
    pointerDown(el(".tag-open"), 160.4, 92);
    expect(tag.classList.contains("is-tapped")).toBe(true);
    expect([tag.style.getPropertyValue("--tap-x"), tag.style.getPropertyValue("--tap-y")]).toEqual(["60px", "42px"]);
    expect(el(".tag-open").classList.contains("is-tapped")).toBe(false);
    vi.advanceTimersByTime(TAP_MS);
    expect(tag.classList.contains("is-tapped")).toBe(false);
  });

  test("Enter or Space rings a focused piece from its centre (no point set)", () => {
    const checkout = el(".pill-checkout");
    checkout.style.setProperty("--tap-x", "3px");
    checkout.focus();
    checkout.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true }));
    expect(checkout.classList.contains("is-tapped")).toBe(true);
    expect(checkout.style.getPropertyValue("--tap-x")).toBe("");
  });

  test("a waiting control and anything that isn't a piece never ring", () => {
    for (const sel of [".pill-partners", ".other"]) {
      pointerDown(el(sel), 1, 1);
      expect(el(sel).classList.contains("is-tapped")).toBe(false);
    }
  });

  test("the sheets' product openers ring too: a cart line, a partner group's head and an offer row (not the offer's merchant link)", () => {
    document.body.insertAdjacentHTML("beforeend", `
      <ul><li class="line"><p><button class="line-open"><span>Zest helmet</span></button></p></li></ul>
      <article class="offer-group"><div class="og-head"><h3><button class="og-open"><span>Ramp helmet</span></button></h3></div>
        <ul><li class="offer"><a class="m" href="https://shop.example/">Skate Supply Co</a><span class="o-price">$42.00</span></li></ul></article>`);
    for (const [target, piece] of [[".line-open", "li.line"], [".og-open", ".og-head"], [".o-price", "li.offer"]]) {
      pointerDown(el(target), 5, 5);
      expect(el(piece).classList.contains("is-tapped")).toBe(true);
    }
    vi.advanceTimersByTime(TAP_MS);
    expect(el("li.offer").classList.contains("is-tapped")).toBe(false);
    pointerDown(el(".offer a.m"), 5, 5); // the link goes to the merchant: the row doesn't ring
    expect(el("li.offer").classList.contains("is-tapped")).toBe(false);
  });

  test("the tap never animates the piece itself: only its ::after rings, so a piece's own entry animation never replays", () => {
    // Every rule that names the pressables: none sets animation, translate, scale or transform on the piece; the one
    // animation is the ring's, on ::after.
    const tapRules = rules("motion.css").filter((r) => r.selector.includes(":is(.pill, .place"));
    expect(tapRules.length).toBeGreaterThan(0);
    for (const r of tapRules) {
      const animated = r.declarations.filter((d) => /^(animation|translate|scale|transform)\s*:/.test(d));
      if (r.selector.endsWith("::after")) expect(animated.every((d) => /^animation: tap-pulse /.test(d))).toBe(true);
      else expect(animated).toEqual([]);
    }
    expect(tapRules.some((r) => r.declarations.some((d) => d.startsWith("animation: tap-pulse ")))).toBe(true);
    expect(motion).not.toMatch(/press-(in|out)\b|is-pressing|is-released/);
  });

  test("motion.css: tap-pulse, its tokens, and the ring over the same pieces as press.ts", () => {
    expect(motion).toMatch(/@keyframes tap-pulse \{\s*0% \{ opacity: 0; transform: scale\(var\(--tap-from, \.8\)\); \}\s*12% \{ opacity: var\(--tap-opacity\); transform: scale\(1\); \}\s*45% \{[^}]*\}\s*100% \{ opacity: 0; transform: scale\(var\(--tap-grow\)\); \}\s*\}/);
    for (const token of ["--tap-size: 40px", "--tap-grow: 2.3", "--tap-ms: 520ms"]) expect(motion).toContain(token);
    const lists = [...motion.matchAll(/:root(?:\.rm)? :is\(([^)]*)\)/g)].map((m) => m[1]);
    expect(lists.length).toBe(4); // the pressed tone, the ring, and the ring again with reduced motion and with .rm
    for (const list of lists) expect(list).toBe(PRESSABLE);
    expect(motion).toMatch(/\.is-tapped::after \{[^}]*left: var\(--tap-x, 50%\); top: var\(--tap-y, 50%\);/);
    // With reduced motion the ring is a still dot that fades.
    expect(motion).toMatch(/@media \(prefers-reduced-motion: reduce\) \{\s*:root :is\([^)]*\)\.is-tapped::after \{ --tap-from: 1; --tap-grow: 1; --tap-ms: 420ms; --tap-size: 22px;/);
  });
});
