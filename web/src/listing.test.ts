// Reading a listing's words for the detail view (listing.ts): titles split into a name and the rest, bullets' run-in
// leads, the category trail, a brand the title already names. The view never changes a listing's characters, only how
// they look: what goes is decoration (marks before a bullet, a lead's 【】) and markup drawn as what it stands for.
import { describe, expect, test } from "vitest";
import { plainText, readPoint, readPoints, splitTitle, titleNamesBrand, trailOf } from "./listing";

const whole = (p: { name: string; sep: string; rest: string | null }) => (p.rest === null ? p.name : `${p.name}${p.sep} ${p.rest}`);

describe("splitTitle", () => {
  test.each([
    ["Dr. Brown’s Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple, Medium Flow, 3m+, 100% Silicone Bottle Nipple, 6 Count (Pack of 1)",
      "Dr. Brown’s Natural Flow Level 2 Narrow Baby Bottle Silicone Nipple", ",", "Medium Flow, 3m+, 100% Silicone Bottle Nipple, 6 Count (Pack of 1)"],
    // Before a parenthesis: nothing is hidden, the rest opens with it.
    ["Melissa & Doug Kids Furniture, Wooden Table & 4 Chairs (White Table, Pastel Pink, Yellow, Green, Blue Chairs, Best for 3 to 8)",
      "Melissa & Doug Kids Furniture, Wooden Table & 4 Chairs", "", "(White Table, Pastel Pink, Yellow, Green, Blue Chairs, Best for 3 to 8)"],
    ["Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small", "Triple Eight Sweatsaver Liner Skateboarding Helmet", ",", "Zest Rubber, Small"],
    ["Hornit Mini Lids Multi-Sport Helmet with Rear Light | CPSC Certified for Biking, Scooting and Skating",
      "Hornit Mini Lids Multi-Sport Helmet with Rear Light", " |", "CPSC Certified for Biking, Scooting and Skating"],
    // No separator from the 40th character: the first from the 28th.
    ["Razor E Prime Electric Scooter - Up to 15MPH, 8\" Airless Flat-free Tires, Rear Wheel Drive",
      "Razor E Prime Electric Scooter - Up to 15MPH", ",", "8\" Airless Flat-free Tires, Rear Wheel Drive"],
  ])("%s", (title, name, sep, rest) => {
    const parts = splitTitle(title);
    expect(parts).toEqual({ name, sep, rest });
    expect(whole(parts)).toBe(title);
  });

  test("a short title, or one with nowhere to split, is one name", () => {
    expect(splitTitle("School Specialty Math Blank Spinners, Grades K-6 (Set of 10)").rest).toBeNull(); // 60 characters
    const run = "Gothic Mothman Plushie Doll with Bright Red Eyes Medieval Style Attractive Evil Moth Stuffed Toy";
    expect(splitTitle(run)).toEqual({ name: run, sep: "", rest: null });
  });

  test("never at a dash: a title with only dashes stays whole, and a range is never split", () => {
    const bike = "Wooden Balance Bike for Toddlers and Kids Ages 3 - 5 Years Old Sturdy Frame Blue";
    expect(splitTitle(bike)).toEqual({ name: bike, sep: "", rest: null });
    const car = "Greenlight 1: 64 Running On Empty Series 4 - 1971 Datsun 240Z - Shell Oil Diecast Vehicle";
    expect(splitTitle(car)).toEqual({ name: car, sep: "", rest: null });
    expect(splitTitle("NECA Nightmare on Elm Street Part 3 – 8 Inch Clothed Action Figure — Tuxedo Freddy").rest).toBeNull();
  });

  test("never at a comma between digits: that is a number the 2020 data spaced", () => {
    const jug = "Hydro Flask Wide Mouth Insulated Water Bottle Jug 1, 000 ml Stainless Steel Lid Black";
    expect(splitTitle(jug)).toEqual({ name: jug, sep: "", rest: null });
    expect(splitTitle("Hydro Flask Wide Mouth Insulated Water Bottle Jug 1, 000 ml, Stainless Steel Lid, Black")).toEqual({
      name: "Hydro Flask Wide Mouth Insulated Water Bottle Jug 1, 000 ml", sep: ",", rest: "Stainless Steel Lid, Black" });
  });

  test("never inside parentheses, and never leaving a scrap", () => {
    expect(whole(splitTitle("Bright Starts Carry Teethe Purse (Pink, Purple, Pack of 2) Water Filled Teether Toy"))).toBe(
      "Bright Starts Carry Teethe Purse (Pink, Purple, Pack of 2) Water Filled Teether Toy");
    expect(splitTitle("Bright Starts Carry Teethe Purse (Pink, Purple, Pack of 2) Water Filled Teether Toy").name).not.toMatch(/\([^)]*$/);
    expect(splitTitle("Level 2 Narrow Baby Bottle Silicone Nipple Medium Flow Two Count, 2pk").rest).toBeNull();
  });
});

/** The decorative marks these samples put before a bullet, written out by hand (not the code's ranges): the only
 *  characters the view may take off, and only from a bullet's start, with the spaces after them. A √ or → goes only
 *  when a space follows it. */
const HAND_MARKS = ["✅", "🦋", "★", "•", "▶", "❤", "⚡", "👍", "\u{1F3FD}", "\uFE0F"];
const SPACED_SIGNS = ["√", "→"];

/** What a bullet should show, ignoring whitespace: its characters less only the decorative marks at its start and, for
 *  `shown`, the brackets of a 【label】 at its start (the lead's label stays). Anything dropped mid-bullet (a "•", a sign)
 *  makes it differ. */
function expectedChars(item: string, dropLeadBrackets: boolean): string {
  let s = item;
  for (;;) {
    s = s.replace(/^\s+/u, "");
    const mark = HAND_MARKS.find((m) => s.startsWith(m));
    if (mark) { s = s.slice(mark.length); continue; }
    const sign = SPACED_SIGNS.find((m) => s.startsWith(m) && /^\s/u.test(s.slice(m.length)));
    if (sign) { s = s.slice(sign.length); continue; }
    break;
  }
  if (dropLeadBrackets) s = s.replace(/^【([^【】]*)】/u, "$1");
  return s.replace(/\s+/gu, "");
}
const nospace = (s: string) => s.replace(/\s+/gu, "");
const shown = (p: { lead: string | null; body: string }) => (p.lead === null ? p.body : `${p.lead} ${p.body}`);
/** Every character that can carry a value: digits, signs, currency, units. */
const values = (s: string) => (s.match(/[\p{N}\p{Sc}\p{Sm}~#%°℃℉*+\-–➕➖➗✕✖]/gu) ?? []).join("");

/** Bullets as listings write them, the reviewers' cases among them: signs, currency and approximations before a number,
 *  a 【label】 then a minus, initialisms, model numbers, paper sizes, accented capitals, sign-like dingbats and emoji,
 *  decorative marks, and marks in the middle of a bullet. */
const SAMPLES = [
  "-20°C to 60°C operating range", "$5 off your first order", "+5V DC power", "~3 hours of battery", "#1 best seller",
  "<5 minutes to assemble", "*Batteries not included", "±0.5 mm accuracy", "€20 voucher inside", "100% cotton",
  "【Working Temperature】-10℃~50℃ safe", "【Size】-5 to 5", "【Temp】-10℃~50℃", "【SAFE MATERIAL】Made of silicone.",
  "【Easy to Clean】: rinse and dry", "[2 pack] soft wipes", "[Easy to Clean] - Rinse and dry.",
  "FITS A4 PAPER: and letter size too", "VITAMIN A AND C: for daily use", "HEPA FILTER WITH USDA CERTIFIED PARTS: clean air",
  "MODEL ABCD-1234. Replaces the old one.", "PET BOTTLE SAFE: recyclable", "JALAPEÑO FLAVOR: hot", "OLED, RFID AND CPSIA: all here",
  "I'M READY. DRY QUICKLY. NO MESS AT ALL", "1ST CLASS QUALITY: guaranteed", "UPVC AND PETG: both",
  "➖10℃ to 50℃", "✖2 pack", "🄀5 pcs", "➕ Extra pad", "✕ No BPA", "❶ Easy setup",
  "✅ Safe and soft for babies", "🦋 Mothman’s bright red eyes", "★★★ Best seller", "• Machine washable", "▶ Next level comfort",
  "❤️ Made with love", "√ Checked by hand", "√2 ratio blade", "👍🏽 Thumbs up", "✅【SAFE】Food grade",
  "⚡ 65W fast charging", "→ 2x faster", "Soft • warm • light", "Mix ★ match: 3 ➖ 1 sets", "Size: 10 ➗ 2 cm",
  "Frame/Fork: The lightweight magnesium frame.", "Ideal for skateboarding",
];

describe("readPoint never changes a listing's characters", () => {
  test.each(SAMPLES)("%s", (item) => {
    const p = readPoint(item);
    // Every character shown is the listing's, in its order, less only the marks at its start (and a lead's 【】); every
    // value-bearing character is kept; the folded line is the same, its 【】 kept.
    expect(nospace(shown(p))).toBe(expectedChars(item, true));
    expect(values(shown(p))).toBe(values(item.replace(/^[√→](?=\s)/u, "")));
    expect(nospace(p.line)).toBe(expectedChars(item, false));
  });

  test("the check itself fails when a mid-bullet mark or a sign is dropped", () => {
    expect(nospace("Soft warm light")).not.toBe(expectedChars("Soft • warm • light", true));
    expect(nospace("10℃ to 50℃")).not.toBe(expectedChars("➖10℃ to 50℃", true));
    expect(nospace("2 pack")).not.toBe(expectedChars("✖2 pack", true));
  });

  test("the reviewer's cases, exactly", () => {
    expect(shown(readPoint("-20°C to 60°C operating range"))).toBe("-20°C to 60°C operating range");
    expect(shown(readPoint("$5 off your first order"))).toBe("$5 off your first order");
    expect(shown(readPoint("+5V DC power"))).toBe("+5V DC power");
    expect(shown(readPoint("~3 hours of battery"))).toBe("~3 hours of battery");
    expect(shown(readPoint("#1 best seller"))).toBe("#1 best seller");
    expect(shown(readPoint("<5 minutes to assemble"))).toBe("<5 minutes to assemble");
    expect(readPoint("【Working Temperature】-10℃~50℃ safe")).toMatchObject({ lead: "Working Temperature", body: "-10℃~50℃ safe" });
    expect(readPoint("【Size】-5 to 5")).toMatchObject({ lead: "Size", body: "-5 to 5" });
    expect(readPoint("【Temp】-10℃~50℃")).toMatchObject({ lead: "Temp", body: "-10℃~50℃" });
  });
});

describe("readPoint", () => {
  test("a lead shouted in capitals keeps its case, flagged so the view can set it quieter", () => {
    expect(readPoint("NIPPLE FOR GROWING BABY. Dr. Brown’s Medium Flow Nipple is the next step.")).toMatchObject({
      lead: "NIPPLE FOR GROWING BABY.", leadShouted: true, body: "Dr. Brown’s Medium Flow Nipple is the next step.", bodyShouted: false });
    expect(readPoint("FITS A4 PAPER: and letter size too").lead).toBe("FITS A4 PAPER:");
    expect(readPoint("VITAMIN A AND C: for daily use").lead).toBe("VITAMIN A AND C:");
    expect(readPoint("HEPA FILTER WITH USDA CERTIFIED PARTS: clean air").lead).toBe("HEPA FILTER WITH USDA CERTIFIED PARTS:");
    expect(readPoint("MODEL ABCD-1234. Replaces the old one.").lead).toBe("MODEL ABCD-1234.");
    expect(readPoint("JALAPEÑO FLAVOR: hot")).toMatchObject({ lead: "JALAPEÑO FLAVOR:", leadShouted: true });
    expect(readPoint("PET BOTTLE SAFE: recyclable").lead).toBe("PET BOTTLE SAFE:");
  });

  test("a mixed-case lead before a colon stays as written", () => {
    expect(readPoint("Frame/Fork: The lightweight magnesium frame.")).toMatchObject({ lead: "Frame/Fork:", leadShouted: false,
      body: "The lightweight magnesium frame." });
    expect(readPoint("Easy-to-assemble kids furniture set: the table and 4 chairs.").lead).toBe("Easy-to-assemble kids furniture set:");
  });

  test("a sentence is not a lead", () => {
    expect(readPoint("Dr. Brown’s Medium Flow Nipple is the next step.").lead).toBeNull();
    expect(readPoint("Ideal for skateboarding, roller skating, and roller derby").lead).toBeNull();
    expect(readPoint("This set is great for kids who love to build big things: towers, bridges and more.").lead).toBeNull();
  });

  test("a 【label】 is a lead without its brackets, and without an invented stop; a colon after it joins it", () => {
    expect(readPoint("【SAFE MATERIAL】Made of food-grade silicone.")).toMatchObject({
      lead: "SAFE MATERIAL", leadShouted: true, body: "Made of food-grade silicone.", line: "【SAFE MATERIAL】Made of food-grade silicone." });
    expect(readPoint("【Easy to Clean】: rinse and dry")).toMatchObject({ lead: "Easy to Clean:", body: "rinse and dry" });
    // Square brackets are the listing's own characters: not a lead, the line as written.
    expect(readPoint("[2 pack] soft wipes")).toMatchObject({ lead: null, body: "[2 pack] soft wipes" });
  });

  test("decorative marks before a bullet go; signs, digits and dingbat numerals stay", () => {
    expect(readPoint("✅ Safe and soft for babies").body).toBe("Safe and soft for babies");
    expect(readPoint("🦋 Mothman’s bright red eyes").body).toBe("Mothman’s bright red eyes");
    expect(readPoint("❤️ Made with love").body).toBe("Made with love");
    expect(readPoint("👍🏽 Thumbs up").body).toBe("Thumbs up");
    expect(readPoint("★★★ Best seller").body).toBe("Best seller");
    expect(readPoint("√ Checked by hand").body).toBe("Checked by hand");
    expect(readPoint("√2 ratio blade").body).toBe("√2 ratio blade");
    expect(readPoint("❶ Easy setup").body).toBe("❶ Easy setup");
    expect(readPoint("➖10℃ to 50℃").body).toBe("➖10℃ to 50℃");
    expect(readPoint("✖2 pack").body).toBe("✖2 pack");
    expect(readPoint("🄀5 pcs").body).toBe("🄀5 pcs");
    expect(readPoint("➕ Extra pad").body).toBe("➕ Extra pad");
    expect(readPoint("✅【SAFE】Food grade")).toMatchObject({ lead: "SAFE", body: "Food grade" });
    expect(readPoint("✅").body).toBe("✅"); // nothing but a mark: left whole
  });

  test("a bullet shouted whole keeps its case, flagged", () => {
    expect(readPoint("GREAT GIFT FOR BOYS AND GIRLS OF ALL AGES")).toMatchObject({
      lead: null, body: "GREAT GIFT FOR BOYS AND GIRLS OF ALL AGES", bodyShouted: true });
    expect(readPoint("I'M READY. DRY QUICKLY. NO MESS AT ALL")).toMatchObject({ lead: "I'M READY.", body: "DRY QUICKLY. NO MESS AT ALL", bodyShouted: true });
  });
});

describe("plainText", () => {
  test("markup left in the text is drawn as what it stands for; text that only looks like a tag stays", () => {
    expect(plainText("<b>Protecting You and Your Device:</b> Anker's safety system.")).toBe("Protecting You and Your Device: Anker's safety system.");
    expect(plainText("Soft.<br>Warm.<br/>Light <span style=\"color:red\">now</span>")).toBe("Soft. Warm. Light now");
    // An inline tag draws as nothing, so a number or word it splits stays whole; a block tag is a break, a space.
    expect(plainText("5<b>0</b> pcs, <i>X</i>L")).toBe("50 pcs, XL");
    expect(plainText("Soft<br>Warm<p>Light</p>")).toBe("Soft Warm Light");
    expect(plainText("If x <i love you> ok")).toBe("If x <i love you> ok");
    expect(plainText("Size <b 5> fits")).toBe("Size <b 5> fits");
    expect(plainText("<5 minutes, ages 3 < 8 and > 2")).toBe("<5 minutes, ages 3 < 8 and > 2");
  });

  test("character references are their characters", () => {
    expect(plainText("Tom &amp; Jerry&#39;s &nbsp; set &quot;XL&quot; &#x2122; &lt;b&gt;")).toBe("Tom & Jerry's set \"XL\" ™ <b>");
    expect(plainText("AT&T and R&D &copy;")).toBe("AT&T and R&D &copy;");
  });

  test("a bullet's markup goes before its lead is read", () => {
    expect(readPoint("<b>Protecting You and Your Device:</b> Anker's safety system.")).toMatchObject({
      lead: "Protecting You and Your Device:", body: "Anker's safety system." });
  });
});

describe("readPoints", () => {
  test("leads are set apart only where at least half the bullets have one; otherwise each is its line as written", () => {
    const most = readPoints(["Frame: Light.", "Wheels: Round.", "Ideal for kids"]);
    expect(most.map((p) => p.lead)).toEqual(["Frame:", "Wheels:", null]);
    const few = readPoints(["Classic skate helmet", "Ideal for skating", "Sizes: XS to XXL", "【Note】Measure first", "Fits most"]);
    expect(few.every((p) => p.lead === null)).toBe(true);
    expect(few.map((p) => p.body)).toEqual(["Classic skate helmet", "Ideal for skating", "Sizes: XS to XXL", "【Note】Measure first", "Fits most"]);
  });
});

describe("trailOf and titleNamesBrand", () => {
  test("a trail is the path's last two levels", () => {
    expect(trailOf(["Baby Products", "Feeding", "Bottle-Feeding", "Nipples"])).toBe("Bottle-Feeding › Nipples");
    expect(trailOf(["Toys & Games"])).toBe("Toys & Games");
    expect(trailOf([])).toBe("");
  });

  test("a title that begins with the brand, as whole words, names it, whatever its apostrophe or case", () => {
    expect(titleNamesBrand("Dr. Brown’s Natural Flow Nipple", "Dr. Brown's")).toBe(true);
    expect(titleNamesBrand("LEGO City Fire Station", "Lego")).toBe(true);
    expect(titleNamesBrand("Gothic Mothman Plushie", "Felicy")).toBe(false);
    expect(titleNamesBrand("Legoland Discovery Pass", "LEGO")).toBe(false);
    expect(titleNamesBrand("Mrs. Meyer's Clean Day Soap", "Mr")).toBe(false);
    expect(titleNamesBrand("Felicy", "Felicy")).toBe(true);
  });
});
