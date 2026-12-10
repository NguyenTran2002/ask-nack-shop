// A sample partner report, synthetic: fictional merchants and `.example` links, shaped like a real Shopify catalog run
// (December 9, a bottle-nipple question) so the partner sheet's "+N more" and the product detail view's offers are
// exercised as the live data shapes them. Six product groups; one carries seven offers, $13.99 to $42.65, three of them
// from sellers whose listing is another product (a kitchen mat) at a junk $26.99; one has an option Shopify inferred.
// Every offer's condition is inferred, as Shopify marks it. No real merchant listing is copied. Dev scenes and tests
// only (never built).
import type { PartnerOffer, SignedPartnerReport } from "../api/types";

const offer = (merchant: string, price: number, url: string, inferred: string[] = ["condition"]): PartnerOffer =>
  ({ merchant, price, currency: "USD", condition: "new", url, inferred_fields: inferred });
const MAT = "products/anti-fatigue-kitchen-mat-17x28-black";

export const SAMPLE_PARTNER_REPORT: SignedPartnerReport = {
  report: {
    query_understood: "He's 3 months and gets frustrated with these bottles. The flow feels too slow. What should I get?",
    records: [
      {
        partner_id: "gid://shopify/p/SampleNarrowL2Two",
        title: "Level 2 Narrow Baby Bottle Silicone Nipple - Medium Flow, 2 count",
        image_url: "https://cdn.partner.example/sample/narrow-l2-two.jpg",
        offers: [
          offer("Little Sprout Supply", 4.92, "https://little-sprout.example/products/narrow-nipple-level-2-2pk"),
          offer("Moonbeam Baby Co", 5.99, "https://moonbeam-baby.example/products/level-2-narrow-nipple-2-pack"),
        ],
        attributes: {
          universal_product_id: "gid://shopify/p/SampleNarrowL2Two",
          "offer:0:title": "Level 2 Narrow Baby Bottle Silicone Nipple - Medium Flow, 2 count", "offer:0:source": "shopify",
          "offer:1:title": "Level 2 Silicone Narrow Nipple - 2 Pack", "offer:1:source": "shopify",
        },
        source: "shopify",
      },
      {
        partner_id: "gid://shopify/p/SampleNaturalL2Pair",
        title: "Natural Flow Narrow Baby Bottle Silicone Nipple, Level 2, 2-Pack",
        image_url: "https://cdn.partner.example/sample/natural-l2-pair.jpg",
        offers: [
          offer("Brightnest Baby", 5.99, "https://brightnest-baby.example/products/natural-flow-nipple-level-2-2-pack"),
          offer("Greenleaf Home Goods", 10.99, "https://greenleaf-home.example/products/level-2-flow-narrow-nipples"),
          offer("Cradle & Co", 5.99, "https://cradle-and-co.example/products/natural-flow-level-2-standard-nipple"),
        ],
        attributes: {
          universal_product_id: "gid://shopify/p/SampleNaturalL2Pair",
          "offer:0:source": "shopify", "offer:1:source": "shopify", "offer:2:source": "shopify",
        },
        source: "shopify",
      },
      {
        partner_id: "gid://shopify/p/SampleSixPack",
        title: "Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple, Medium Flow, 3m+, 6 Count",
        image_url: "https://cdn.partner.example/sample/natural-l2-six-pack.jpg",
        offers: [
          offer("Tiny Harbor", 13.99, "https://tiny-harbor.example/products/natural-flow-level-2-narrow-nipple-6pk"),
          offer("Deskmat Depot", 26.99, `https://deskmat-depot.example/${MAT}`),
          offer("Pure Nest Baby", 29.64, "https://pure-nest-baby.example/products/level-2-narrow-nipple-6-count"),
          offer("Joyful Cradle", 42.65, "https://joyful-cradle.example/products/level-2-narrow-nipple-6-count"),
          offer("Lullaby Lane", 26.96, "https://lullaby-lane.example/products/level-2-narrow-nipple-6-count"),
          offer("Sixty Carts", 26.99, `https://sixty-carts.example/${MAT}`),
          offer("Topmart 13", 26.99, `https://topmart-13.example/${MAT}`),
        ],
        attributes: {
          universal_product_id: "gid://shopify/p/SampleSixPack",
          ...Object.fromEntries(Array.from({ length: 7 }, (_, i) => [`offer:${i}:source`, "shopify"])),
        },
        source: "shopify",
      },
      {
        partner_id: "gid://shopify/p/SampleWideNeck",
        title: "Natural Flow Wide-Neck Baby Bottle Silicone Nipple",
        image_url: "https://cdn.partner.example/sample/wide-neck.jpg",
        offers: [offer("Brightnest Baby", 5.99, "https://brightnest-baby.example/products/wide-neck-nipple-level-2-2-pack", ["condition", "options"])],
        attributes: {
          universal_product_id: "gid://shopify/p/SampleWideNeck",
          "offer:0:source": "shopify",
          "inferred:offer:0:Age range": "Level 2 (3m+, Medium Flow)",
        },
        source: "shopify",
      },
      {
        partner_id: "gid://shopify/p/SampleNaturalL3Pair",
        title: "Natural Flow Narrow Baby Bottle Silicone Nipple, Level 3, 2-Pack",
        image_url: "https://cdn.partner.example/sample/natural-l3-pair.jpg",
        offers: [offer("Brightnest Baby", 5.99, "https://brightnest-baby.example/products/natural-flow-nipple-level-3-2-pack")],
        attributes: { universal_product_id: "gid://shopify/p/SampleNaturalL3Pair", "offer:0:source": "shopify" },
        source: "shopify",
      },
      {
        partner_id: "gid://shopify/p/SampleNarrowL3Two",
        title: "Level 3 Narrow Baby Bottle Silicone Nipple - Medium-Fast Flow, 2 count",
        image_url: "https://cdn.partner.example/sample/narrow-l3-two.jpg",
        offers: [offer("Little Sprout Supply", 4.92, "https://little-sprout.example/products/narrow-nipple-level-3-2pk")],
        attributes: { universal_product_id: "gid://shopify/p/SampleNarrowL3Two", "offer:0:source": "shopify" },
        source: "shopify",
      },
    ],
    text: "Six partner product groups for level 2 and level 3 narrow nipples, with offers in US dollars.",
    created_at: "2026-12-09T18:05:46Z",
    catalog_calls: 3,
  },
  signature: "sample",
};
