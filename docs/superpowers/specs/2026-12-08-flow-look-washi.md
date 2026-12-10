# Flow: Look A, Washi (final spec, v2)

Nguyen picked Look A on 2026-12-08 and asked for three changes: a white or brighter background; a
confirmation moment that isn't a roll; and micro-animations on the return from the receipt to chatting.
This file is the spec for the build. The mockup is `flow-look-a-v2.html`, built from
`flow-look-a-v2.src.html` with `python3 build.py flow-look-a-v2`.

**Viewing the mockup.** The bar has Light/Dark; the states Start, Working, Answer, Cart open, Partners and
Receipt; **Play: Place order** (from any state: opens the cart, then runs the take-over and the confirmation);
**Play: Continue chatting** (shows the confirmation, then runs the return); a **Reduce motion** toggle; and
**Approve this look** (`data-choice="look-a-v2"`). URL parameters: `theme`, `state`, `steps=open`, `still=1`,
`rm=1`, `play=order|return`.

**Priority (Nguyen):** the light theme and the two new animations come first. **Dark mode is optional: built
last, only if time allows.** The dark theme in the mockup is v1's konshi, unchanged and not retuned for v2.

---

## Idea

The store is bright kozo paper: near white, with faint fibers. Every piece the shopper touches is a slip of
toned washi laid on it with a torn (deckled) edge and a soft shadow: the question, the product tags, the
composer, the cart and the confirmation. NACK's answer is set straight onto the page in a calm Mincho serif,
so it stays the focal point. Color is ink, plus one verdigris accent (steps, partner labels, the seal). Motion
follows one vocabulary: **ink soaks in, paper drifts and settles, paper lifts away, the seal is pressed.**

## Palette

| Role | Light (v2) | Dark (optional; v1, unchanged) |
|---|---|---|
| Page | `#FCFBF8` bright kozo | `#141A29` konshi indigo |
| Sheet (slips, tags, composer, sheets, confirmation) | `#F4F2EB` toned washi | `#1C2335` |
| Ink | `#1F1E1B` | `#E0DCD1` silver |
| Ink, secondary | `#56544D` | `#A4A8B5` |
| Ink, quiet labels (4.6:1 on the sheet) | `#706D65` | `#707689` |
| Hairlines | `rgba(31,30,27,.12)` | `rgba(224,220,209,.13)` |
| Accent | `#2F6A5B` verdigris (5.6:1 on the sheet) | `#CFAE69` gold |
| Accent tint (hover, chips) | `rgba(47,106,91,.10)` | `rgba(207,174,105,.14)` |
| Photo mount | `#FFFFFF` | `#E9E6DC` |
| Button (Checkout, Place order) | `#1F1E1B`, text `#F8F6F0` | `#E0DCD1`, text `#141A29` |
| Shadow color | `rgb(74,62,38)` at .07 / .11 | `rgb(0,2,10)` at .5 / .45 |
| Fibers on the page | `#D8D2C3` `#CFC8B6` `#E3DED2` `#B8AF9A` `#9B927C` | `#8D9CC4` `#A9B6DA` `#6F7FA8` `#C9C3B0`, gold leaf `#D6B46A` |
| Fibers on sheets | white plus `#D3CCBA` `#B3AA94` | `#9EABD2` `#BCC6E2` |

Product photos use `mix-blend-mode: multiply`, so their studio white takes on the sheet's tone. In dark mode
they sit on a pale deckled mount instead.

## Fonts (all OFL-1.1, on Google Fonts and Fontsource)

- **Shippori Mincho** (400 to 700): the answer (21 px / 1.75), the question, titles, prices, the wordmark
  (27 px; 78 px on the start screen). `@fontsource/shippori-mincho`.
- **Zen Kaku Gothic New** (400, 500, 700): labels, the UI and small notes. `@fontsource/zen-kaku-gothic-new`.
- Self-host only the `latin` subset files (for example `@fontsource/shippori-mincho/latin-500.css`). The
  Japanese subsets are large and unused.

**Font traps found:**
1. Japanese fonts draw "…" (U+2026) as centered dots, so placeholders and clamped titles read
   "product···". Fix: put a face first in the stack that covers only U+2026 and maps to a Latin serif or
   sans (`@font-face { unicode-range: U+2026 }`). With self-hosting, point it at a self-hosted Latin file
   rather than `local()`.
2. Doto (a dot-matrix font tried in look C) draws the period as a plus-shaped cluster, so $75.86 reads as
   "75+86". It is not used in A. Never use it for numbers.

## Paper technique

- **Fibers:** seamless SVG tiles generated in JS. The page tile is 620 px with 320 quadratic-curve strokes,
  stroke width 0.2 to 0.75 px and opacity up to about 0.46. Sheets use their own 520 px tile with 150
  strokes, mostly white. The tile repeats its contents at the eight offsets with `<use>`, so it has no
  seams. **Build:** pre-render the tiles to static `.svg` files.
- **Page depth:** low-frequency `feTurbulence` mottling (multiply, 10%) and fine grain (multiply, 16%).
- **Deckled edges:** a jittered `clip-path: polygon()` with 64 points per side. The jitter is 1.7 px, or
  2.6 px on large sheets. The element casts its shadow with
  `filter: drop-shadow(0 1px .5px) drop-shadow(0 8px 18px)`, while its `::before` is the clipped sheet. A
  clip-path would clip a box-shadow, which is why the shadow comes from the filter.
- **Seal ink:** the seal is masked with a noise SVG whose alpha follows the noise
  (`feColorMatrix … 0 0 0 -1.7 1.8`), so the impression prints patchy, like a real stamp.
- Pieces sit hand-placed: the question slip at -0.35°, the tags at -0.6°, 0.4° and -0.2°, the confirmation
  at -0.3°.

## Motion vocabulary

Easings: **soak** `cubic-bezier(.16,1,.3,1)` (expo out: ink and paper settling); **lift**
`cubic-bezier(.4,0,.7,.45)` (ease in, but moving from the first frame: paper leaving); **press**
`cubic-bezier(.3,1.5,.5,1)` (overshoot: a seal pressed down).

| Name | What moves | Duration, easing, delay |
|---|---|---|
| `soak` | opacity 0 to 1, blur 5 px to 0 | the answer 1.2 s soak; opened step rows 0.9 s soak, staggered 80 ms (a row that carries the bench's pieces fades by opacity alone, `appear`: December 9) |
| `ink-in` | a step's words (the working line's label, a bench row's caption) are legible from their first frame: a lighter ink (ink3) in a soft 5 px halo settles into the element's own ink, so they never come later than the piece they describe (December 9, F53) | 1.1 s soak, at each step change and as a row's caption arrives; no delay |
| `bleed` | the working line's ink drop: two rings scale 0.8 to 3.6 while fading 0.45 to 0 | 2.6 s soak, infinite, rings 1.3 s apart |
| tag lift (hover) | translateY -6 px, rotate -1°; the shadow deepens to `0 18px 26px` at .17 | 0.7 s soak (transition) |
| sheet drift | the cart or partners sheet enters from `translateX(100% + 60px) rotate(5deg)`, pivoting at its top right; the thread slides left by half the sheet width plus 10 px | 1.05 s soak; thread 0.8 s soak |
| steps open | the list's grid rows go from 0fr to 1fr; the chevron turns 90° | 0.6 s soak; 0.45 s soak |
| a step's product lands | a bench tag lands with its title inking in (`ink-in`, from the first frame) and an empty white window; the product's photo soaks into the window as it arrives, at once when cached (December 9) | the tag's `settle-rest`, `ink-in` (title), 0.7 s soak (photo) |
| detail view in | `drift-in`: the sheet from translateY 26 px, rotate 1.2°, scale .985, opacity 0, to rest at -0.2°; the veil (the page's paper at 76 %, a 2 px blur) appears | 0.75 s soak; veil 0.45 s soak |
| detail view out | `drift-out`: to translateY -18 px, rotate -1.4°, scale 1.01, opacity 0; the veil clears | 0.34 s lift |
| tap | `tap-pulse`: where a pressable piece is pressed (the pointer; the centre for Enter or Space), a 40 px ring of verdigris ink (1.5 px line, peak opacity .62) opens and spreads to 2.3x as it fades, unclipped; the piece never moves, only darkens a little while held (`:active`, its `--press-tone`). Drawn by the piece's `::after` while it carries `.is-tapped`, at `--tap-x` / `--tap-y` (px); `:root[data-tap="disc"]` draws a soft disc instead. Reduced motion: a still dot that fades. Tokens on `:root` in motion.css (December 9, replacing a sink-and-spring press that replayed pieces' own entry animations) | 500 ms `cubic-bezier(.16,1,.3,1)`; reduced motion 420 ms |

### Take-over after Place order (the conversation lifts off the page)

Total 0.68 s, then the confirmation lands. The cart sheet drifts back out (1.05 s soak) while:

| Element | Animation | Duration, easing, delay |
|---|---|---|
| tags 1, 2, 3 | `leave`: to translateY -22 px, rotate -1.6°, blur 2 px, opacity 0, with a widening shadow | 0.42 s lift; 0, 50, 100 ms |
| answer | `fade-ink`: to blur 6 px, translateY -8 px, opacity 0 | 0.45 s lift; 100 ms |
| steps line | `fade-ink` | 0.4 s lift; 160 ms |
| question slip | `leave` | 0.45 s lift; 200 ms |
| composer | `sink`: to translateY 28 px, opacity 0 | 0.5 s lift; 50 ms |
| header | opacity to 0 | 0.4 s |

### The confirmation: one sheet lands, its ink soaks in, the seal is pressed

No roll, no scroll, no slot. A single deckled washi sheet, 440 px wide, carries six blocks: Flow, "Order
placed", "Thank you for shopping with Flow." (in the accent), the order number and the date, the items (a
partner item names its merchant, "Sold by Ramp Life", in the accent; a store item names no source), and "Total
$75.86". A square verdigris seal reading "Flow / received" sits at the top right, knocked out in the sheet
color. **Continue chatting** sits below the sheet. (Until December 9 it said "A simulated order", labelled each
item "2020 listing", "2023 listing" or "partner, today", said "Simulated total" and "No payment taken. Nothing
was sent to any merchant.", and the seal read "Flow / simulated": Nguyen ruled the store should read as real.)

| Name | What moves | Duration, easing, delay (from the receipt state) |
|---|---|---|
| `land` | 0%: translateY -44 px, rotate -4°, scale 1.045, opacity 0, a wide faint shadow (`0 48px 46px`), as if the sheet is high above the page. 55%: translateY 3 px, rotate 0.3°, scale 0.997, opacity 1, shadow tight. 78%: translateY -1 px, rotate -0.7°. 100%: rest at -0.3°. | 1.15 s soak; 50 ms |
| content ink | each of the 7 blocks `soak`s in | 0.7 s soak; 400 ms, then 60 ms apart |
| `seal-press` | translateY -8 px, scale 1.4, opacity 0, then scale 0.95 at 70%, resting at scale 1, opacity 0.9 | 0.5 s press; 1.15 s |
| `dip` | the whole sheet gives under the seal: scale 1, then 0.993, then 1 | 0.45 s soak; 1.28 s |
| `seal-bloom` | an ink ring spreads from the seal: scale 1 to 1.32, opacity 0.55 to 0 (fill forwards only, so it doesn't show before the press) | 0.9 s soak; 1.3 s |
| Continue chatting | `soak` | 0.6 s soak; 1.6 s |

From the Place order click to everything settled takes about 2.9 s. The Continue button is readable after
about 2.3 s.

### Return after Continue chatting (the sheet lifts away, a fresh page inks in)

Phase 1 (0.7 s; state `returning`):

| Element | Animation | Duration, easing |
|---|---|---|
| confirmation sheet | `lift-away`: to translate(-18 px, -64 px), rotate -3.5°, scale 1.04, blur 1.5 px, opacity 0, with a widening shadow | 0.7 s lift |
| Continue chatting | `fade-ink` | 0.3 s lift |

Phase 2 (the start screen, a brand-new conversation):

| Element | Animation | Duration, easing, delay |
|---|---|---|
| "Flow" wordmark | `soak` | 1 s soak; 50 ms |
| tagline | `soak` | 1 s soak; 180 ms |
| "Ask NACK about anything…" | `soak` | 0.8 s soak; 320 ms |
| three example slips | `settle`: from translateY 16 px, rotate 2.2°, opacity 0 | 0.9 s soak; 420, 500, 580 ms |
| composer | `rise`: from translateY 26 px, opacity 0 | 0.8 s soak; 300 ms |

The whole return takes about 2.0 s.

**Reduced motion** (the system setting, or the bar's toggle): every animation and transition runs in 1 ms,
the state machine skips the `clearing` and `returning` phases, and the working line swaps text without
effects. All three were checked: after a click, the confirmation and the start screen appear complete
within 150 ms.

## Layout (unchanged from v1)

One column, 680 px wide. The composer at the bottom has the photo icon, the input, Partners and Checkout.
"4 steps" is folded and opens on click. The answer is the largest text, with three deckled tags under it.
Sheets are 440 px and come in from the right while the thread slides left. Below 1180 px the sheet overlays
the thread instead. Nothing in the UI shows cost, Amazon, or orange and navy.

The product detail view (December 9) is one large deckled sheet, 920 px wide (the window if narrower), hung from
a fixed top margin, centred over the veil. One grid: a 300 px photo on a white mount tipped -0.8° (pinned while
the words scroll; in a window under 600 px tall it scrolls with them), a 52 px gap, then the reading column: the
category trail (13 px ink3), the title (Mincho 600, 23 px; a long one split at a comma, spaced bar or parenthesis,
the rest under it in 14 px ink2), a meta line (brand, rating, ages; 13 px), the price (Mincho 600, 30 px), then the
source as a verdigris stamp tipped -1.5°. Below a hairline: About, Details and Description in one column, heads
Mincho 600 17 px; folds are verdigris underlined text. A listing's lead-ins are medium weight; shouted text is
smaller and tracked, never re-cased (no `text-transform` or small caps). A chosen offer gets a verdigris stroke in
the margin. Under 980 px the photo column narrows to 34%; on a phone the grid stacks and the sheet fills the window.
The
shopper's prints: in the question slip up to 184 px on the long side, tipped -1.6°; in the composer a 76 px print
rising above the strip, tipped -3°. Shadows on prints are filter drop-shadows, so a press's tone keeps them.

## How it was verified

- Still frames of every state in light and dark, using headless Chrome with `still=1`.
- Motion was recorded with `record.py`: headless Chrome driven over the DevTools protocol in **real time**
  (no virtual time), clicking Place order, Continue chatting and the Play buttons, with frames captured at
  timestamps. Both sequences play as specified; frames are in `shots/v2/rec/`.
- Gotcha: headless Chrome's `--virtual-time-budget` does not advance animations that JS starts after load,
  so use real-time recording to check motion.

---

