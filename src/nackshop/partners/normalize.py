"""Map catalog evidence to existing partner contracts without inventing missing fields."""

import math
from decimal import Decimal
from urllib.parse import urlsplit

from nackshop.contracts.partners import PartnerOffer, PartnerProduct

# ISO 4217 List One, SIX (publication 2026-09-17), checked 2026-12-08 Chicago.
# https://www.six-group.com/dam/download/financial-information/data-center/
# iso-currrency/lists/list-one.xml
# An explicit table avoids silently treating unknown or N.A. codes as two-decimal money.
MINOR_EXPONENTS = {
    **dict.fromkeys(
        "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX UYI VND VUV XAF XOF XPF".split(), 0
    ),
    **dict.fromkeys(
        (
            "AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BMD BND BOB BOV BRL BSD BTN BWP BYN "
            "BZD CAD CDF CHE CHF CHW CNY COP COU CRC CUP CVE CZK DKK DOP DZD EGP ERN ETB EUR FJD "
            "FKP GBP GEL GHS GIP GMD GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR JMD KES KGS KHR KPW "
            "KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MXV "
            "MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN QAR RON RSD RUB SAR SBD SCR "
            "SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY TTD TWD TZS UAH "
            "USD USN UYU UZS VED VES WST XAD XCD XCG YER ZAR ZMW ZWG"
        ).split(),
        2,
    ),
    **dict.fromkeys("BHD IQD JOD KWD LYD OMR TND".split(), 3),
    **dict.fromkeys("CLF UYW".split(), 4),
}


def text_value(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def web_url(value: object, *, https_only: bool = False) -> str | None:
    """Validate a link but return it verbatim, retaining merchant attribution parameters."""
    if not text_value(value) or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ({"https"} if https_only else {"http", "https"})
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        _ = parsed.port
    except ValueError:
        return None
    return value


def _money(raw: object) -> tuple[Decimal, str] | None:
    if not isinstance(raw, dict):
        return None
    amount, currency = raw.get("amount"), raw.get("currency")
    if (
        type(amount) is not int
        or amount <= 0
        or not isinstance(currency, str)
        or currency not in MINOR_EXPONENTS
    ):
        return None
    major = Decimal(f"{amount}e-{MINOR_EXPONENTS[currency]}")
    if not math.isfinite(float(major)) or float(major) <= 0:
        return None
    return major, currency


def _options(raw: object) -> dict[str, str]:
    """Only actual selected labels, never product-level lists of possible option values."""
    result = {}
    if isinstance(raw, list):
        for option in raw:
            if isinstance(option, dict):
                name, label = text_value(option.get("name")), text_value(option.get("label"))
                if name and label:
                    # Retain contradictory repeated labels as evidence, not an arbitrary winner.
                    if name in result and result[name] != label:
                        result[name] += f" / {label} (conflicting labels)"
                    else:
                        result[name] = label
    return result


def _image(raw: object) -> str | None:
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("type") == "image":
                url = web_url(item.get("url"))
                if url:
                    return url
    return None


def normalize_product(raw: object, *, price_max: Decimal | None = None) -> PartnerProduct | None:
    """Preserve one catalog group, with evidence indexed to its returned offers in attributes.

    `price_max` is a native-USD ceiling, not a mixed-currency comparison or an FX request.
    Unknown units, unusable offers and products without usable offers are omitted. This is
    not identity matching: different groups are never merged merely because titles match.
    """
    if not isinstance(raw, dict):
        return None
    product_id, title = text_value(raw.get("id")), text_value(raw.get("title"))
    variants = raw.get("variants")
    if not product_id or len(product_id) > 200 or not title or not isinstance(variants, list):
        return None
    attributes = {"universal_product_id": product_id}
    offers, kept_variants, signatures = [], [], set()
    excluded, duplicates = 0, 0
    for variant in variants:
        if not isinstance(variant, dict):
            excluded += 1
            continue
        seller = variant.get("seller")
        merchant = text_value(seller.get("name")) if isinstance(seller, dict) else None
        money, url = _money(variant.get("price")), web_url(variant.get("url"))
        source = variant.get("source", "shopify")
        availability = variant.get("availability")
        unavailable = isinstance(availability, dict) and availability.get("available") is False
        if (
            not merchant
            or not money
            or not url
            or source not in ("shopify", "external")
            or unavailable
        ):
            excluded += 1
            continue
        amount, currency = money
        if price_max is not None and (currency != "USD" or amount > price_max):
            excluded += 1
            continue
        raw_condition = variant.get("condition")
        condition = (
            "new"
            if raw_condition == ["new"]
            else ("used" if raw_condition == ["secondhand"] else "unknown")
        )
        options = _options(variant.get("options"))
        inferred = (["condition"] if "condition" in variant else []) + (
            ["options"] if options else []
        )
        offer = PartnerOffer(
            merchant=merchant,
            price=float(amount),
            currency=currency,
            condition=condition,
            url=url,
            inferred_fields=inferred,
        )
        variant_title = text_value(variant.get("title"))
        # Deduplicate exact normalized repeats only. Conflicting prices/evidence stay distinct
        # so the comparison layer can refuse them rather than manufacture independent sellers.
        signature = (offer.model_dump_json(), variant_title, tuple(sorted(options.items())), source)
        if signature in signatures:
            duplicates += 1
            continue
        signatures.add(signature)
        index = len(offers)
        offers.append(offer)
        kept_variants.append(variant)
        if variant_title:
            attributes[f"offer:{index}:title"] = variant_title
        attributes[f"offer:{index}:source"] = source
        for name, label in options.items():
            attributes[f"inferred:offer:{index}:{name}"] = label
    if not offers:
        return None
    if excluded:
        attributes["excluded_offer_count"] = str(excluded)
    if duplicates:
        attributes["duplicate_offer_count"] = str(duplicates)
    return PartnerProduct(
        partner_id=product_id,
        title=title,
        image_url=_image(raw.get("media"))
        or next((url for variant in kept_variants if (url := _image(variant.get("media")))), None),
        offers=offers,
        attributes=attributes,
        source="external"
        if any(v.get("source") == "external" for v in kept_variants)
        else "shopify",
    )


def comparison_title(product: PartnerProduct, offer_index: int) -> str:
    """Use existing Listing.title to carry observed per-offer identity/configuration evidence.

    The attribute keys are an internal normalization convention, not new shared model fields.
    Products supplied by other PartnerCatalog implementations work without these keys.
    """
    parts = [product.title]
    title = product.attributes.get(f"offer:{offer_index}:title")
    if title and title != product.title:
        parts.append(f"Merchant listing title: {title}")
    prefix = f"inferred:offer:{offer_index}:"
    for key, value in product.attributes.items():
        if key.startswith(prefix):
            parts.append(f"Shopify-inferred selected {key[len(prefix) :]}: {value}")
    return "; ".join(parts)
