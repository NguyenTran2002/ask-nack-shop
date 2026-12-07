"""Build the committed test data in fixtures/ (lead's builder; run once, output committed).

Usage, from the repo root:

    uv run fixtures/build_fixtures.py             # rebuild from the committed raw samples
    uv run fixtures/build_fixtures.py --resample  # pick the raw samples again first

`--resample` reads the pinned 2020 file (`make raw-2020`, sha256 checked) and streams a few
hundred lines of two 2023 item-metadata files from Hugging Face (pinned revision), stopping as soon
as it has what it needs; it never downloads a whole file. Without it, nothing leaves the machine.
Loaders and the facts tests rely on (quirks, the comparables group) are in
`nackshop.testing.fixtures`.

THESE RECORDS ARE TEST DATA, NOT THE CATALOGS SEAT'S CLEANING. They are built by the simple
mechanical rules below so the Retrieval and Prices & Partners seats have products to test with
before the real records exist. The real records come from `nackshop.catalogs`, whose rules may
differ; the Catalogs seat's own tests run on the raw samples, never on these records.

Mechanical rules for the fixture records:

- 2020 price: "$x.xx" (optional thousands commas) gives low = high; "$a - $b" gives a range;
  anything else (NaN, "Total price:", "$16.99 $ 16 . 99", ...) gives no price.
- 2020 age: the text after "Manufacturer recommended age:" (spaces optional, as most rows lost
  them) when it is "<n><unit>andup" or "<n>[<unit>]-<n><unit>" (unit month(s) or year(s)); a lower
  bound above the upper one, or anything else, gives no age.
- 2020: category path = `Category` split on "|"; about = `About Product` verbatim (boilerplate
  kept); specs = `Product Specification` verbatim; main photo = `nackshop.contracts.ids`'s rule;
  extras = {"source_row": the row in the pinned file}. The duplicate ID keeps its first row.
- 2023: ID = parent_asin; price = a positive number, or a string that is exactly one plain amount
  (as the selection script accepts); age = details["Manufacturer recommended age"] by the 2020
  patterns; rating = average_rating; rating count = rating_number; brand = store; category path =
  categories; about = features joined with " | "; description = its parts joined with a space;
  specs = details as JSON; main photo = the MAIN-variant image, else the first, `large`; extras =
  {"department", "main_category"}.

Colors and photos are synthetic: each product gets a fixture color (cycled through the color list
by product ID, every third one two-tone; the comparables helmets follow their titles), and its
photo is a 64 x 64 JPEG of that color with a shape keyed by its ID. No Amazon photo is fetched or
stored.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw

from nackshop.contracts.colors import COLORS, ColorRecord
from nackshop.contracts.ids import main_image_url, product_id_from_url, split_image_field
from nackshop.contracts.products import PRODUCT_ID_PATTERN, Age, Price, ProductRecord
from nackshop.testing.fixtures import (
    COLORS_FILE,
    COMPARABLE_GROUP,
    EDITED_2023,
    FIXTURE_COLOR_RGB,
    FIXTURES,
    MULTICOLOR_STRIPES,
    QUIRKS_2020,
    QUIRKS_2023,
    RAW_2020_SAMPLE,
    RAW_2023_SAMPLE,
    ROOT,
)

PINNED_2020 = ROOT / "data" / "raw" / "2020" / "0000.parquet"
PINNED_2020_SHA256 = "e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567"
PRODUCT_LIST_2020 = ROOT / "manifests" / "project-2020.csv"

HF_REVISION = "2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e"
HF_META_URL = (
    "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/"
    f"{HF_REVISION}/raw/meta_categories/meta_{{department}}.jsonl"
)
USER_AGENT = "nackshop-fixtures/1 (python-urllib)"

MAX_BYTES = 2 * 1024 * 1024
PHOTO_SIZE = 64

# --- the 2020 sample ------------------------------------------------------------------------
# Rows of the pinned file (0-based). 50 become fixture records; 10 are raw only.

RECORD_ROWS_2020: dict[int, str] = {
    # The comparables group: one helmet in five colors and sizes, five single prices.
    322: "comparables: Triple Eight helmet, Zest, Small",
    1397: "comparables: Triple Eight helmet, All Black, Small",
    1859: "comparables: Triple Eight helmet, Royal Blue, Small",
    5167: "comparables: Triple Eight helmet, All Black, X-Large",
    5281: "comparables: Triple Eight helmet, Black w/ Red, X-Large",
    # Other helmets, for the comparables judge to tell apart.
    935: "a different helmet; price range $29.44 - $49.99",
    1693: "a different helmet (kids' bike helmet)",
    4293: "a costume helmet (not comparable)",
    5105: "a different helmet; messy price '$16.99 $ 16 . 99'",
    # Skates and boards.
    0: "spec keys kept their spaces; boilerplate",
    9154: "price range $236.89 - $349.99",
    6341: "inline skate, $153.67",
    5166: "price range $5.99 - $24.71",
    2186: "missing price",
    3608: "missing price",
    5: "no category; age 36months-10years; spec keys lost their spaces",
    9: "no category",
    4218: "the duplicate ID's first row",
    # One age pattern each.
    63: "age 18monthsandup",
    122: "age 3-10months",
    49: "age 3month-2years",
    885: "age 1monthandup",
    84: "age 0monthsandup",
    330: "age 36-8months (lower bound above upper)",
    # Variety across departments, prices and ages.
    8935: "age 4-7years",
    5579: "all-digit ASIN; age 13yearsandup",
    6077: "jigsaw puzzle",
    4468: "travel game",
    5445: "pool float",
    565: "jigsaw puzzle",
    213: "3D crystal puzzle",
    1405: "die-cast vehicle",
    6068: "model rocket parts",
    5308: "Home & Kitchen, $427.46 (the most expensive)",
    3725: "advent calendar",
    9337: "storage cabinet",
    986: "costume mask, age 5yearsandup",
    6334: "costume robe",
    6050: "Sports & Outdoors die-cast",
    1931: "inflatable hockey stick",
    5149: "Baby Products teething necklace",
    1217: "wall decals",
    5995: "Arts, Crafts & Sewing paper",
    6757: "balloon ribbon",
    2544: "all-digit ASIN; Office Products",
    6899: "fountain pen, $98.00",
    4628: "pet costume",
    1830: "crawl tunnel",
    8669: "microscope kit",
    9965: "camcorder toy",
}

RAW_ONLY_ROWS_2020: dict[int, str] = {
    9421: "the duplicate ID's second row",
    6722: "no photo: only the 'No image available' picture",
    6860: "no photo: the 'No image available' picture and the pixel",
    225: "messy price 'Total price:'",
    3766: "messy price '$24.99 $24.99'",
    2639: "messy price 'Currently unavailable.'",
    2977: "messy price 'from 2 sellers'",
    136: "messy price with page CSS",
    2572: "messy price '& FREE Shipping. Details'",
    2548: "messy price '$ 12 63'; no category",
}

# --- the 2023 sample ------------------------------------------------------------------------
# (department, how many eligible records to take in file order, product IDs to take whatever
# they are). Eligible = the selection's rules: an ASIN, a title, a main photo, a positive price,
# not in the 2020 catalog.

PLAN_2023: tuple[tuple[str, int, tuple[str, ...]], ...] = (
    ("Toys_and_Games", 18, ()),
    ("Cell_Phones_and_Accessories", 1, ("B01GINVN1W",)),  # MAIN-variant image not first
)
MAX_LINES_2023 = 2_000  # per department: stop streaming here even if the plan is not met

# --- colors -----------------------------------------------------------------------------------

COLOR_OVERRIDES: dict[str, tuple[str, str | None]] = {
    "B01MYTOKV8": ("green", None),  # Zest
    "B00M553N6G": ("black", None),  # All Black
    "B0039TJYSS": ("blue", None),  # Royal Blue
    "B00M553S7U": ("black", None),  # All Black
    "B007CMDSFI": ("black", "red"),  # Black w/ Red
}
COLOR_MODEL = "fixture"
COLOR_PROMPT_VERSION = "fixture/1"
COLOR_CREATED_AT = datetime(2026, 12, 7, tzinfo=UTC)

# --- mechanical rules -------------------------------------------------------------------------

_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"  # digits, optional thousands commas
_SINGLE_2020 = re.compile(rf"\$({_NUMBER})")
_RANGE_2020 = re.compile(rf"\$({_NUMBER}) - \$({_NUMBER})")
_AGE_FIELD = re.compile(r"(?i)manufacturer\s*recommended\s*age\s*:\s*([^|]+)")
_AGE_AND_UP = re.compile(r"(\d+)\s*(months?|years?)\s*and\s*up", re.IGNORECASE)
_AGE_RANGE = re.compile(r"(\d+)\s*(months?|years?)?\s*-\s*(\d+)\s*(months?|years?)", re.IGNORECASE)
_PLAIN_AMOUNT_2023 = re.compile(rf"\$?\s*({_NUMBER})")
_PRODUCT_ID = re.compile(PRODUCT_ID_PATTERN)


def _amount(text: str) -> float:
    return float(text.replace(",", ""))


def price_2020(value: object) -> Price | None:
    if not isinstance(value, str):
        return None
    if match := _SINGLE_2020.fullmatch(value):
        low = high = _amount(match.group(1))
    elif match := _RANGE_2020.fullmatch(value):
        low, high = _amount(match.group(1)), _amount(match.group(2))
    else:
        return None
    if not (0 < low <= high):
        return None
    return Price(low=low, high=high, raw=value, listed_year=2020)


def _months(number: str, unit: str) -> int:
    return int(number) * (12 if unit.lower().startswith("year") else 1)


def age_2020(spec: object) -> Age | None:
    if not isinstance(spec, str):
        return None
    field = _AGE_FIELD.search(spec)
    return parse_age(field.group(1)) if field else None


def parse_age(text: object) -> Age | None:
    """An age from "<n><unit>andup" or "<n>[<unit>]-<n><unit>" (spaces optional), else None."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if match := _AGE_AND_UP.fullmatch(raw):
        return Age(min_months=_months(match.group(1), match.group(2)), max_months=None, raw=raw)
    if match := _AGE_RANGE.fullmatch(raw):
        low_n, low_unit, high_n, high_unit = match.groups()
        low, high = _months(low_n, low_unit or high_unit), _months(high_n, high_unit)
        return Age(min_months=low, max_months=high, raw=raw) if low <= high else None
    return None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def record_2020(source_row: int, row: pd.Series) -> ProductRecord:
    category = _text(row["Category"])
    return ProductRecord(
        id=product_id_from_url(row["Product Url"]),
        catalog="project-2020",
        title=row["Product Name"].strip(),
        category_path=[part.strip() for part in category.split("|")] if category else [],
        price=price_2020(row["Selling Price"]),
        age=age_2020(row["Product Specification"]),
        about=_text(row["About Product"]),
        specs=_text(row["Product Specification"]),
        main_image_url=main_image_url(split_image_field(row["Image"])),
        source_url=row["Product Url"],
        extras={"source_row": int(source_row)},
    )


def main_image_url_2023(images: object) -> str | None:
    if not isinstance(images, list) or not images:
        return None
    entry = next(
        (im for im in images if isinstance(im, dict) and im.get("variant") == "MAIN"), images[0]
    )
    url = entry.get("large") if isinstance(entry, dict) else None
    return url.strip() if isinstance(url, str) and url.strip() else None


def price_2023(value: object) -> Price | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number, raw = float(value), str(value)
    elif isinstance(value, str) and (match := _PLAIN_AMOUNT_2023.fullmatch(value.strip())):
        number, raw = _amount(match.group(1)), value
    else:
        return None
    if not (math.isfinite(number) and number > 0):
        return None
    return Price(low=number, high=number, raw=raw, listed_year=2023)


def _number(value: object) -> float | None:
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return float(value) if is_number else None


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def record_2023(raw: dict, department: str) -> ProductRecord:
    features = [f for f in raw.get("features") or [] if isinstance(f, str) and f.strip()]
    description = [d for d in raw.get("description") or [] if isinstance(d, str) and d.strip()]
    details = raw.get("details") or {}
    return ProductRecord(
        id=raw["parent_asin"],
        catalog="extended-2023",
        title=raw["title"].strip(),
        category_path=[c for c in raw.get("categories") or [] if isinstance(c, str) and c.strip()],
        price=price_2023(raw.get("price")),
        age=parse_age(details.get("Manufacturer recommended age")),
        brand=_text(raw.get("store")),
        rating=_number(raw.get("average_rating")),
        rating_count=_count(raw.get("rating_number")),
        about=" | ".join(features) or None,
        description=" ".join(description) or None,
        specs=json.dumps(details, ensure_ascii=False) if details else None,
        main_image_url=main_image_url_2023(raw.get("images")),
        extras={"department": department, "main_category": raw.get("main_category")},
    )


def eligible_2023(raw: dict, ids_2020: set[str]) -> bool:
    pid = raw.get("parent_asin")
    return (
        isinstance(pid, str)
        and bool(_PRODUCT_ID.fullmatch(pid))
        and pid not in ids_2020
        and bool(_text(raw.get("title")))
        and main_image_url_2023(raw.get("images")) is not None
        and price_2023(raw.get("price")) is not None
    )


# --- 2023 edits: quirks no streamed record showed (EDITED_2023 documents them) ---------------


def _missing_rating(raw: dict) -> dict:
    return raw | {"average_rating": None, "rating_number": None}


def _price_as_string(raw: dict) -> dict:
    return raw | {"price": f"${raw['price']:.2f}"}


EDITS_2023 = {"B0BGXFZDBH": _missing_rating, "B0771VXT74": _price_as_string}

# --- sampling ---------------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resample_2020() -> pd.DataFrame:
    if not PINNED_2020.exists():
        sys.exit(f"Missing {PINNED_2020}: run `make raw-2020` first.")
    if sha256_file(PINNED_2020) != PINNED_2020_SHA256:
        sys.exit(f"{PINNED_2020} does not match the pinned sha256.")
    full = pd.read_parquet(PINNED_2020)
    rows = sorted(RECORD_ROWS_2020.keys() | RAW_ONLY_ROWS_2020.keys())
    return full.loc[rows]


def stream_department(department: str, eligible: int, wanted: tuple[str, ...], ids_2020: set[str]):
    """(product ID, raw line) pairs in file order: the first `eligible` eligible records plus the
    `wanted` IDs. Stops reading as soon as both are found."""
    url = HF_META_URL.format(department=department)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    picked: list[tuple[str, str]] = []
    taken, missing, read = 0, set(wanted), 0
    with urllib.request.urlopen(request, timeout=60) as response:
        for line in response:
            if taken >= eligible and not missing:
                break
            if read >= MAX_LINES_2023:
                break
            read += 1
            text = line.decode("utf-8").rstrip("\n")
            raw = json.loads(text)
            pid = raw.get("parent_asin")
            if pid in missing:
                missing.discard(pid)
                picked.append((pid, text))
            elif taken < eligible and eligible_2023(raw, ids_2020):
                taken += 1
                picked.append((pid, text))
    if taken < eligible or missing:
        sys.exit(f"{department}: plan not met in {read} lines ({taken=}, {missing=})")
    print(f"  {department}: {len(picked)} records from the first {read} lines")
    return picked


def resample_2023(ids_2020: set[str]) -> tuple[list[str], dict[str, str]]:
    lines: list[str] = []
    departments: dict[str, str] = {}
    for department, eligible, wanted in PLAN_2023:
        for pid, text in stream_department(department, eligible, wanted, ids_2020):
            if pid in EDITS_2023:
                text = json.dumps(EDITS_2023[pid](json.loads(text)), ensure_ascii=False)
            lines.append(text)
            departments[pid] = department
    missing_edits = set(EDITS_2023) - set(departments)
    if missing_edits:
        sys.exit(f"edited records not in the sample: {sorted(missing_edits)}")
    return lines, departments


# --- colors and photos ------------------------------------------------------------------------


def assign_colors(product_ids: list[str]) -> list[ColorRecord]:
    rows = []
    others = [pid for pid in sorted(product_ids) if pid not in COLOR_OVERRIDES]
    for pid in sorted(product_ids):
        if pid in COLOR_OVERRIDES:
            primary, secondary = COLOR_OVERRIDES[pid]
        else:
            i = others.index(pid)
            primary = COLORS[i % len(COLORS)]
            secondary = COLORS[(i + 7) % len(COLORS)] if i % 3 == 0 else None
            if "multicolor" in (primary, secondary):  # multicolor stands alone
                secondary = None
        rows.append(
            ColorRecord(
                product_id=pid,
                color_primary=primary,
                color_secondary=secondary,
                model=COLOR_MODEL,
                prompt_version=COLOR_PROMPT_VERSION,
                created_at=COLOR_CREATED_AT,
            )
        )
    return rows


def _contrast(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    luminance = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    return (0, 0, 0) if luminance > 140 else (255, 255, 255)


def draw_photo(color: ColorRecord) -> bytes:
    """A 64 x 64 JPEG: the primary color's fill (multicolor: four vertical stripes), and a shape
    whose kind, place and size come from the product ID's hash, in the secondary color (or a
    contrasting black or white). The shape stays clear of the top 10 rows, where tests probe."""
    image = Image.new("RGB", (PHOTO_SIZE, PHOTO_SIZE))
    draw = ImageDraw.Draw(image)
    if color.color_primary == "multicolor":
        stripe = PHOTO_SIZE // len(MULTICOLOR_STRIPES)
        for i, name in enumerate(MULTICOLOR_STRIPES):
            box = (i * stripe, 0, (i + 1) * stripe - 1, PHOTO_SIZE - 1)
            draw.rectangle(box, fill=FIXTURE_COLOR_RGB[name])
        base = FIXTURE_COLOR_RGB[MULTICOLOR_STRIPES[0]]
    else:
        base = FIXTURE_COLOR_RGB[color.color_primary]
        draw.rectangle((0, 0, PHOTO_SIZE - 1, PHOTO_SIZE - 1), fill=base)
    if color.color_secondary is not None and color.color_secondary != "multicolor":
        ink = FIXTURE_COLOR_RGB[color.color_secondary]
    else:
        ink = _contrast(base)
    h = hashlib.sha256(color.product_id.encode("utf-8")).digest()
    x0, y0 = 12 + h[1] % 16, 12 + h[2] % 16
    x1, y1 = min(x0 + 16 + h[3] % 20, 60), min(y0 + 16 + h[4] % 20, 60)
    kind = h[0] % 4
    if kind == 0:
        draw.ellipse((x0, y0, x1, y1), fill=ink)
    elif kind == 1:
        draw.rectangle((x0, y0, x1, y1), fill=ink)
    elif kind == 2:
        draw.polygon([((x0 + x1) // 2, y0), (x1, y1), (x0, y1)], fill=ink)
    else:
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        draw.polygon([(cx, y0), (x1, cy), (cx, y1), (x0, cy)], fill=ink)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90, subsampling=0)
    return out.getvalue()


# --- writing ----------------------------------------------------------------------------------


def write_jsonl(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def write_csv(path: Path, header: tuple[str, ...], rows: list[tuple]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buffer.getvalue().encode("utf-8"))


def write_photos(folder: Path, photos: dict[str, bytes]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob("*.jpg"):
        if stale.stem not in photos:
            stale.unlink()
    for pid, data in photos.items():
        (folder / f"{pid}.jpg").write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--resample",
        action="store_true",
        help="pick the raw samples again (needs data/raw/2020/0000.parquet and the network)",
    )
    args = parser.parse_args()

    with PRODUCT_LIST_2020.open(encoding="utf-8", newline="") as handle:
        product_list = {row["product_id"]: row for row in csv.DictReader(handle)}

    # Raw samples.
    if args.resample:
        print("Resampling the raw 2020 rows and streaming the 2023 records...")
        sample_2020 = resample_2020()
        RAW_2020_SAMPLE.parent.mkdir(parents=True, exist_ok=True)
        sample_2020.to_parquet(RAW_2020_SAMPLE, compression="zstd")
        lines_2023, departments = resample_2023(set(product_list))
        write_jsonl(RAW_2023_SAMPLE, lines_2023)
    else:
        sample_2020 = pd.read_parquet(RAW_2020_SAMPLE)
        lines_2023 = RAW_2023_SAMPLE.read_text(encoding="utf-8").splitlines()
        manifest = pd.read_csv(FIXTURES / "manifests" / "extended-2023.csv", dtype=str)
        departments = dict(zip(manifest["product_id"], manifest["department"], strict=True))
    if set(sample_2020.index) != RECORD_ROWS_2020.keys() | RAW_ONLY_ROWS_2020.keys():
        sys.exit("the raw 2020 sample's rows differ from the plan: run with --resample")
    raw_2023 = [json.loads(line) for line in lines_2023]

    # Records.
    records_2020 = [
        record_2020(source_row, sample_2020.loc[source_row])
        for source_row in sorted(RECORD_ROWS_2020)
    ]
    records_2023 = [record_2023(raw, departments[raw["parent_asin"]]) for raw in raw_2023]
    records = records_2020 + records_2023
    ids = [record.id for record in records]
    assert len(set(ids)) == len(ids) == 70, "fixture product IDs must be unique (50 + 20)"
    assert all(record.main_image_url for record in records), "every fixture record has a photo"
    for record in records_2020:  # the committed product list agrees with these rules
        real = product_list[record.id]
        assert int(real["source_row"]) == record.extras["source_row"], record.id
        assert real["main_image_url"] == record.main_image_url, record.id
    group_prices = [r.price.low for r in records_2020 if r.id in COMPARABLE_GROUP]
    assert len(set(group_prices)) == len(COMPARABLE_GROUP), "comparables need distinct prices"
    sample_ids = {product_id_from_url(url) for url in sample_2020["Product Url"]}
    for quirk, quirk_ids in QUIRKS_2020.items():
        assert set(quirk_ids) <= sample_ids, f"QUIRKS_2020[{quirk!r}] names IDs not in the sample"
    for quirk, quirk_ids in QUIRKS_2023.items():
        assert set(quirk_ids) <= set(departments), f"QUIRKS_2023[{quirk!r}] names unknown IDs"
    assert set(EDITS_2023) == set(EDITED_2023), "EDITS_2023 and EDITED_2023 disagree"

    write_jsonl(
        FIXTURES / "records" / "project-2020.jsonl", [r.model_dump_json() for r in records_2020]
    )
    write_jsonl(
        FIXTURES / "records" / "extended-2023.jsonl", [r.model_dump_json() for r in records_2023]
    )

    # Manifests, in the real ones' columns.
    write_csv(
        FIXTURES / "manifests" / "project-2020.csv",
        ("product_id", "source_row", "main_image_url"),
        [(r.id, r.extras["source_row"], r.main_image_url) for r in records_2020],
    )
    write_csv(
        FIXTURES / "manifests" / "extended-2023.csv",
        ("product_id", "department", "rating_number", "main_image_url"),
        [
            (
                raw["parent_asin"],
                departments[raw["parent_asin"]],
                _count(raw.get("rating_number")) or 0,
                main_image_url_2023(raw.get("images")),
            )
            for raw in raw_2023
        ],
    )

    # Colors and photos.
    colors = assign_colors(ids)
    write_jsonl(COLORS_FILE, [color.model_dump_json() for color in colors])
    by_id = {color.product_id: color for color in colors}
    photos = {record.id: draw_photo(by_id[record.id]) for record in records}
    assert len(set(photos.values())) == len(photos), "fixture photos must differ byte for byte"
    write_photos(FIXTURES / "images" / "project", {r.id: photos[r.id] for r in records_2020})
    write_photos(FIXTURES / "images" / "extended", {r.id: photos[r.id] for r in records_2023})

    total = sum(path.stat().st_size for path in FIXTURES.rglob("*") if path.is_file())
    assert total < MAX_BYTES, f"fixtures/ is {total:,} bytes, over {MAX_BYTES:,}"
    print(
        f"Wrote {len(records_2020)} + {len(records_2023)} records, {len(colors)} colors, "
        f"{len(photos)} photos; raw samples {len(sample_2020)} rows + {len(raw_2023)} records; "
        f"fixtures/ is {total:,} bytes."
    )


if __name__ == "__main__":
    main()
