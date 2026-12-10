"""The qualitative filter on the model's partner report text (`qualitative_text`): a model
identifier, a title phrase ("Level 2") or an age mark ("3m+") copied from an observed product
title may stay (F49, F88); vague quantifiers ("several", "both", "one of") and ordinary words
such as "double-check" pass (F92); every other digit (a standalone number included), exact number
word from "two" up, currency sign, quantity, code and price word still replaces the text
(Principle 3: prices, amounts and exact counts are code-written)."""

import pytest

from nackshop.partners.reporting import FALLBACK_TEXT, qualitative_text, refused_words

XM5 = "Sony WH-1000XM5 Wireless Noise Canceling Headphones, Black"
XM5_B = "Sony WH1000XM5/B Wireless Industry Leading Noise Canceling Headphones, Black"
AIRPODS = "Apple AirPods Pro 2 (2nd generation) with MagSafe Case (USB-C)"
TITLES = [XM5, XM5_B, AIRPODS]


@pytest.mark.parametrize(
    "text",
    [
        "The WH-1000XM5 listings differ only in colour.",
        "The wh-1000xm5 listing is open-box, so check its condition.",  # case-insensitive
        "The WH-1000XM5's ear pads are listed separately.",
        "Some listings say (2nd generation) in their names.",
        "These AirPods Pro 2 listings name the 2nd generation.",  # F88: a title phrase
    ],
)
def test_model_identifiers_copied_from_an_observed_title_are_kept(text):
    assert qualitative_text(text, TITLES) == text


@pytest.mark.parametrize(
    "title,text",
    [
        ("Shure SC-130 Sound Isolating Earphones", "The SC-130 earphones differ in colour."),
        ("Sony XM5 Over-Ear Headphones", "Check the colour of the XM5 listing."),
        ("Logitech G502 HERO Gaming Mouse", "The G502 listings differ in colour."),
        # Unit letters before digits name a model, not a quantity ("M2", "V8").
        ("Apple MacBook Air M2 Laptop", "The M2 listings differ in colour."),
        ("Dyson V8 Cordless Vacuum", "The V8 listings differ in condition."),
    ],
)
def test_identifiers_from_a_title_are_kept(title, text):
    assert qualitative_text(text, [title]) == text


@pytest.mark.parametrize(
    "text",
    [
        "The WH-1000XM6 is listed too.",  # no title holds it
        "The XM5 is listed by many merchants.",  # a piece of a title's token is not the token
        "Check that the WH1000XM5 listing is the black model.",  # "WH1000XM5/B" holds a "/"
        "I found 2 AirPods listings.",
        "Only 3 listings matched the request.",
        "The WH-1000XM5 price varies.",  # price, cost and cheap words stay banned
        "The WH-1000XM5 is cheaper used.",
        "The WH-1000XM5 costs less when open-box.",
        "Two WH-1000XM5 listings are new.",  # F92: exact number words from "two" up stay banned
        "Nearly a dozen merchants list the WH-1000XM5.",
        "Half the WH-1000XM5 listings are black, about ½ of them.",
        "See https://merchant.example for the WH-1000XM5.",
        "See www.merchant.example for the WH-1000XM5.",
    ],
)
def test_other_digits_counting_words_and_price_words_still_replace_the_text(text):
    assert qualitative_text(text, TITLES) == FALLBACK_TEXT


@pytest.mark.parametrize(
    "title,text",
    [
        # Review C1: merchant text controls titles, so a title holding a price, a percentage, a
        # phone number, a code, a web address, an ID or a quantity is no source for the model.
        ("Sony WH-1000XM5 Headphones - Only $199!", "The WH-1000XM5 sells for $199."),
        ("Kids Headphones €29.99 Deal", "A merchant asks €29.99 here."),
        ("Wireless Earbuds SAVE 50% Today", "These earbuds save 50% today."),
        ("Theragun Prime 1,299.00", "The Prime 1,299.00 listing is separate."),
        ("Theragun Prime 29.99", "The Prime 29.99 listing is separate."),
        ("Massager - Text 555-123-4567 for deals", "Text 555-123-4567 about this listing."),
        ("Earbuds - use code SAVE20", "Use code SAVE20 with this listing."),
        ("Earbuds - extra OFF15 today", "The OFF15 listing is separate."),
        ("Earbuds at www.prime-deals24.com", "See prime-deals24.com for this listing."),
        ("Theragun Prime gid://shopify/p/override-0001", "The override-0001 listing is separate."),
        ("Audio Cable 3.5mm Jack", "The 3.5mm cable is a separate listing."),
        ("Fish Oil 1000mg Softgels 180ct", "The 1000mg softgels are a separate listing."),
        ("Fish Oil 1000mg Softgels 180ct", "The 180ct bottle is a separate listing."),
        ("Samsung T7 1TB Portable SSD", "The 1TB model is a separate listing."),
        ("Anker 100W USB-C Charger", "The 100W charger is a separate listing."),
        ("Lexar 64GB Card x2 Pack", "The x2 pack is a separate listing."),
        # Review N1: words glued to digits.
        ("Headphones USD199 Today", "The USD199 listing is separate."),
        ("Headphones 199bucks Today", "The 199bucks listing is separate."),
        ("Earbuds 20percent Today", "The 20percent listing is separate."),
        ("Roses - call 1-800-FLOWERS", "Call 1-800-FLOWERS about this listing."),
        ("Paper Towels 6-count", "The 6-count listing is separate."),
        ("Laptop 128GB-SSD Silver", "The 128GB-SSD listing is separate."),
        ("Earbuds Only199 Today", "The Only199 listing is separate."),
    ],
)
def test_prices_percentages_phones_codes_addresses_and_quantities_in_titles_still_fail(title, text):
    assert qualitative_text(text, [title]) == FALLBACK_TEXT


@pytest.mark.parametrize(
    "title,text",
    [
        # A standalone number never passes: one beside a word other than its title word, after
        # punctuation, before the word it counts, or after a count, price or promotion word.
        # Review I1:
        ("Nintendo Switch 2 Console Bundle", "I found 2 console listings with different sellers."),
        ("Apple AirPods Pro 2 (USB-C)", "Check the AirPods Pro. 2 merchants sell it."),
        ("Apple AirPods Pro 2 (USB-C)", "Check the AirPods Pro; 2 merchants sell it."),
        ("Pack of 3 Tennis Balls", "I see 3 tennis ball listings."),
        ("Pack of 3 Tennis Balls", "These come as a pack of 3 here."),
        ("USB Charger - Only 3 left in stock", "Only 3 left at that merchant."),
        # Review N2:
        ("Theragun Prime - Sale 199", "The Prime is on Sale 199 here."),
        ("Theragun Prime - Now 199", "The Prime is Now 199 here."),
        ("Theragun Prime - Left 2", "The Prime has Left 2 here."),
    ],
)
def test_a_standalone_number_still_replaces_the_text(title, text):
    assert qualitative_text(text, [title]) == FALLBACK_TEXT


# Synthetic titles in the shapes partner listings use (a level, a count, an age mark); never a
# real merchant listing (review I2).
L2 = "Synthetic Brand Narrow Nipple, Level 2, 2-Pack"
L2_COUNT = "Synthetic Brand Level 2 Narrow Nipple - Medium Flow, 2 count"
L3 = "Synthetic Brand 6Pk Level 3 Narrow Nipple, Medium-Fast Flow, 6M+"
GLASS = "Synthetic Brand Narrow Glass Bottle 8 oz, with Level 1 Nipple, 0m+"
BOTTLES = [L2, L2_COUNT, L3, GLASS]


@pytest.mark.parametrize(
    "titles,text",
    [
        # F88: a number right after the same word as in an observed title, only spaces between.
        (
            BOTTLES,
            "These Synthetic Brand Level 2 narrow-neck nipples fit the bottles in the photo.",
        ),
        (BOTTLES, "The level 2 and Level 3 listings fit narrow-neck bottles."),  # any case
        (BOTTLES, "Synthetic Brand narrow-neck Level 2 nipples, new"),  # a query_understood phrase
        (BOTTLES, "Level 2 is the next flow after Level 1."),
        # F88: an age mark copied from a title, in any case.
        (BOTTLES, "The Level 3 nipples are marked 6m+ and flow faster."),
        (BOTTLES, "The 0m+ glass bottle comes with a Level 1 nipple."),
        # Phrases the F49 rule refused:
        (["Apple AirPods Pro 2 (USB-C)"], "Check the AirPods Pro 2 listing before choosing."),
        (["ASICS Gel Resolution 9 Tennis Shoe"], "The Gel Resolution 9 listings differ in width."),
        (["Theragun Prime 199 Edition"], "The Prime 199 Edition is a separate listing."),
        # A bare number after a title word stays even when a merchant meant a price: no money
        # mark makes it one, and the records show the real price beside the title.
        (["Theragun Prime 199"], "The Prime 199 is listed separately."),
        (["Synthetic Bricks Gingerbread House 10267 Building Kit"], "The House 10267 kit."),
    ],
)
def test_a_title_phrase_or_age_mark_from_an_observed_title_is_kept(titles, text):
    assert qualitative_text(text, titles) == text


@pytest.mark.parametrize(
    "titles,text",
    [
        # F88: a price next to a title number.
        (BOTTLES, "The Level 2 nipples are $5.99 here."),
        (BOTTLES, "Level 2 for 5.99 at that merchant."),
        (BOTTLES, "The Level 2 nipples cost less here."),
        (["Synthetic Brand Level 2 Nipple USD 7"], "The Level 2 nipple is USD 7."),
        # F88: a count next to a title number, even one the title holds.
        (BOTTLES, "The Level 2 nipples come in a 2 count."),  # "2 count" is in a title
        (BOTTLES, "Level 2, 2-Pack listings fit."),  # so is "2-Pack"
        (BOTTLES, "The Level 2 pack is a separate listing."),  # a count word after the number
        (BOTTLES, "Two Level 2 listings fit."),
        # F88: standalone numbers and the model's own ages.
        (BOTTLES, "At 3 months, Level 2 is the next step."),
        (BOTTLES, "For a three-month-old, Level 2 is the next step."),
        (BOTTLES, "Level 2 suits Stage 3 months."),
        (BOTTLES, "Level 4 nipples flow fastest."),  # no observed title holds Level 4
        (BOTTLES, "Stage 2 nipples flow faster."),  # the number after another word
        (BOTTLES, "Level 2. 2 merchants sell it."),
        (BOTTLES, "Level 2.5 is a faster flow."),  # not a whole number
        (BOTTLES, "The 3m+ nipples flow faster."),  # no observed title holds 3m+
        (["Synthetic USB-C Cable 3m Braided"], "The 3m cable is a separate listing."),  # metres
        (["Top 10 Board Games Bundle"], "The Top 10 bundle is a separate listing."),  # a rank
        ([], "These Level 2 nipples fit the bottles."),  # no titles: any digit
    ],
)
def test_prices_counts_and_other_numbers_beside_a_title_phrase_still_fail(titles, text):
    assert qualitative_text(text, titles) == FALLBACK_TEXT


@pytest.mark.parametrize(
    "text",
    [
        # F92 (the lead): vague quantifiers and pronoun uses state no exact number, so they pass.
        "Both WH-1000XM5 listings are new.",
        "Several merchants list the WH-1000XM5.",
        "A few merchants list the WH-1000XM5, and one of them sells it used.",
        "A couple of merchants list it; all of them say new.",
        "Each listing is new, and every merchant names the colour.",
        "Dozens of merchants list it, and many say new.",
        # Ordinary words that merely contain a refused fragment.
        "Double-check the size before choosing the double-wall bottle.",
        "The double-sided, double-insulated lid is listed as new.",
        "The nipples are BPA-free and the rack is space-saving.",
        "A faster flow rate may mean less frustration at feeds.",
        "The costume listing is a separate one.",
    ],
)
def test_vague_quantifiers_and_ordinary_words_are_kept(text):
    assert qualitative_text(text, TITLES) == text
    assert refused_words(text, TITLES) == []


@pytest.mark.parametrize(
    "text,words",
    [
        # F92: exact number words from "two" up, a lone "double", "twice" and "half" stay refused,
        # and so do price, cost, cheap and money words and "free" on its own.
        ("Two listings match, and three more are close.", ["Two", "three"]),
        ("A dozen merchants list it; half are used.", ["dozen", "half"]),
        ("This is twice as fast as a double pack.", ["twice", "double"]),
        ("The cheaper one costs less with free shipping.", ["cheaper", "costs", "free"]),
        ("The lowest offer is the cheapest overall.", ["lowest", "cheapest"]),
        (
            "It is about $5.99, or 6 USD, see https://shop.example.",
            ["$5.99", "6", "USD", "https://shop.example"],
        ),
        ("Both are same_new.", ["same_new"]),
    ],
)
def test_exact_numbers_prices_and_money_words_stay_refused_and_are_named(text, words):
    assert qualitative_text(text) == FALLBACK_TEXT
    assert refused_words(text) == words  # in order, as written, each once (F91)


def test_refused_words_name_the_digits_left_after_the_title_allowances():
    titles = [L2, "Sony WH1000XM5/B Wireless Headphones"]
    text = "The Level 2 nipples suit 3 months, and the WH1000XM5/B is black."
    assert refused_words(text, titles) == ["3", "WH1000XM5/B"]
    assert refused_words("The Level 2 nipples fit narrow-neck bottles.", titles) == []
    assert refused_words("") == [] and refused_words("x " * 800) == []  # no rewrite fixes these


# Review I1: with "one" and "few" lifted, money units and slang must refuse on their own, and a
# hyphenated "double" passes only in the innocent compounds.
MONEY_AND_COUNT_EXAMPLES = [
    ("The Level 2 nipples are one cent more here.", "cent"),
    ("One merchant sells the Level 2 for one buck.", "buck"),
    ("The Level 2 nipples are a few bucks less here.", "bucks"),
    ("A double-pack of Level 2 nipples.", "double"),
    ("Both listings are new; one merchant charges one buck more for the Level 2 nipples.", "buck"),
    ("A few pennies separate the Level 2 listings.", "pennies"),
    ("One seller wants a few quid more for Level 2.", "quid"),
    ("The Level 2 nipples are a few rupees less there.", "rupees"),
    ("Several merchants ask a few euros more.", "euros"),
]


@pytest.mark.parametrize("text,word", MONEY_AND_COUNT_EXAMPLES)
def test_money_units_slang_and_a_double_pack_stay_refused(text, word):
    assert qualitative_text(text, BOTTLES) == FALLBACK_TEXT
    assert word in refused_words(text, BOTTLES)


@pytest.mark.parametrize(
    "text,word",
    [
        # Numeric signs and glued counts (review M9), and F88's edges (review M1, M2).
        ("It is 5¢ more at that merchant.", "5¢"),
        ("A ₹ listing and a ₩ listing.", "₹"),
        ("A twopack with a twofold seal.", "twopack"),
        ("About ⅜ of the listings are used.", "⅜"),
        ("Ⅴ merchants list it.", "Ⅴ"),
        ("A billion fans love it.", "billion"),
        ("Stage 3+ months babies suit it.", "3+"),  # "+" no longer skips the word check
        ("The Prime was 399 at another store.", "399"),  # "was" never starts a title phrase
        ("The bottle 8 merchants carry is new.", "8"),  # a count of who carries it
    ],
)
def test_numeric_signs_glued_counts_and_title_phrase_edges_are_refused(text, word):
    titles = [*BOTTLES, "Synthetic Brand Stage 3 Bottle", "Theragun Prime Was 399 Now 189"]
    titles.append("Synthetic Glass Baby Bottle 8 oz")
    assert qualitative_text(text, titles) == FALLBACK_TEXT
    assert word in refused_words(text, titles)


def test_a_money_word_inside_a_copied_identifier_is_named():
    # Review M6: the filter refuses it on the raw text, so the repair must be told the word.
    text = "The Price2Go listing is a separate one."
    assert qualitative_text(text, ["Synthetic Price2Go Speaker"]) == FALLBACK_TEXT
    assert refused_words(text, ["Synthetic Price2Go Speaker"]) == ["Price2Go"]


def test_without_titles_any_digit_replaces_the_text_as_before():
    assert qualitative_text("The WH-1000XM5 listings differ only in colour.") == FALLBACK_TEXT
    assert qualitative_text("  The listings differ in colour. ") == "The listings differ in colour."
