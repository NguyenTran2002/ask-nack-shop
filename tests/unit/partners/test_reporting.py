"""The qualitative filter on the model's partner report text (`qualitative_text`): a model
identifier copied from an observed product title may stay; every other digit (a standalone number
included), counting word, currency sign, quantity, code and price word still replaces the text
(Principle 3: prices, quantities and counts are code-written)."""

import pytest

from nackshop.partners.reporting import FALLBACK_TEXT, qualitative_text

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
        "These AirPods Pro 2 listings name the 2nd generation.",  # never a standalone number
        "I found 2 AirPods listings.",
        "Only 3 listings matched the request.",
        "The WH-1000XM5 price varies.",  # price, cost and cheap words stay banned
        "The WH-1000XM5 is cheaper used.",
        "The WH-1000XM5 costs less when open-box.",
        "Both WH-1000XM5 listings are new.",  # counting words stay banned
        "Several merchants list the WH-1000XM5.",
        "A few merchants list the WH-1000XM5.",
        "A couple of merchants list the WH-1000XM5.",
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
        # A standalone number never passes, even inside a phrase copied from a title.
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
        ("Theragun Prime 199", "The Prime 199 is a steal."),
        # Name-number phrases that the earlier rule kept:
        ("Apple AirPods Pro 2 (USB-C)", "Check the AirPods Pro 2 listing before choosing."),
        ("ASICS Gel Resolution 9 Tennis Shoe", "The Gel Resolution 9 listings differ in width."),
        ("Theragun Prime 199 Edition", "The Prime 199 Edition is a separate listing."),
    ],
)
def test_a_standalone_number_always_replaces_the_text(title, text):
    assert qualitative_text(text, [title]) == FALLBACK_TEXT


def test_without_titles_any_digit_replaces_the_text_as_before():
    assert qualitative_text("The WH-1000XM5 listings differ only in colour.") == FALLBACK_TEXT
    assert qualitative_text("  The listings differ in colour. ") == "The listings differ in colour."
