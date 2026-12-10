"""Product photos for the model (`nackshop.agent.photos`): which URLs may be fetched, the download
and its bounds, the downscale, the cache, what one step sends and the message that carries it.
Offline: the downloads are fakes or an `httpx.MockTransport`."""

import base64
import io
import threading
import time

import httpx
import pytest
from PIL import Image

from nackshop.agent.cards import card_from_record
from nackshop.agent.photos import (
    LISTING_HAS_NONE,
    NO_PHOTO_LABEL,
    NOT_LOADED,
    NOT_LOADED_LABEL,
    PHOTOS_INTRO,
    PhotoRequest,
    PhotoUnavailable,
    ProductPhotos,
    TurnPhotos,
    allowed_url,
    downscale,
    http_fetch,
    photo_message,
    refused_message,
)
from nackshop.agent.tools import ToolOutcome, error_outcome
from nackshop.testing import fixture_image, fixture_records
from nackshop.testing.services import make_settings

HOSTS = ("images-na.ssl-images-amazon.com", "m.media-amazon.com")
URL = "https://images-na.ssl-images-amazon.com/images/I/51j3fPQTQkL.jpg"
RECORDS = fixture_records("project-2020")


def jpeg(width: int = 800, height: int = 600, mode: str = "RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, (width, height), (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30)).save(
        out, format="PNG" if mode == "RGBA" else "JPEG"
    )
    return out.getvalue()


def size_of(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size


def photos(fetch, **kwargs) -> ProductPhotos:
    options = {
        "hosts": HOSTS,
        "sides": {"listing": 512, "thumb": 224},
        "max_bytes": 2_000_000,
        "cache_entries": 64,
    }
    return ProductPhotos(fetch, **{**options, **kwargs})


# --- which URLs ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        URL,
        "https://m.media-amazon.com/images/I/51TgjhgWjCS._AC_.jpg",
        "https://m.media-amazon.com:443/images/I/x.jpg",
    ],
)
def test_https_urls_on_the_catalogs_image_hosts_are_allowed(url):
    assert allowed_url(url, HOSTS)


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "http://images-na.ssl-images-amazon.com/images/I/x.jpg",  # not https
        "https://evil.example/images/I/x.jpg",
        "https://m.media-amazon.com.evil.example/x.jpg",
        "https://user:pw@m.media-amazon.com/x.jpg",
        "https://m.media-amazon.com:8443/x.jpg",
        "https://m.media-amazon.com:bad/x.jpg",
        "file:///etc/passwd",
        "data:image/jpeg;base64,AAAA",
    ],
)
def test_any_other_url_is_never_fetched(url):
    assert not allowed_url(url, HOSTS)
    fetched = []
    got = photos(lambda *a: fetched.append(a) or jpeg()).load(
        [PhotoRequest("B0000000A1", url, "thumb")], timeout_s=1
    )
    assert got == [LISTING_HAS_NONE] and fetched == []


# --- the download --------------------------------------------------------------------------------


def mock_fetch(handler):
    return http_fetch(httpx.Client(transport=httpx.MockTransport(handler)))


def test_a_200_image_is_read_whole():
    body = jpeg()
    fetch = mock_fetch(
        lambda r: httpx.Response(200, content=body, headers={"content-type": "image/jpeg"})
    )
    assert fetch(URL, 1.0, 2_000_000) == body


@pytest.mark.parametrize(
    ("response", "permanent"),
    [
        (httpx.Response(404), True),
        (httpx.Response(301, headers={"location": "https://evil.example/x.jpg"}), True),
        (httpx.Response(503), False),
        (httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}), True),
        (
            httpx.Response(200, content=b"x" * 50, headers={"content-type": "image/jpeg"}),
            True,
        ),  # past the byte cap below
    ],
)
def test_no_photo_for_a_failure_a_redirect_a_non_image_or_too_many_bytes(response, permanent):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return response

    with pytest.raises(PhotoUnavailable) as raised:
        mock_fetch(handler)(URL, 1.0, 40)
    assert raised.value.permanent is permanent
    assert seen == [URL]  # a redirect is never followed


def test_a_network_error_is_a_passing_failure_naming_no_url():
    def handler(request):
        raise httpx.ConnectError("boom at " + str(request.url), request=request)

    with pytest.raises(PhotoUnavailable) as raised:
        mock_fetch(handler)(URL, 1.0, 2_000_000)
    assert not raised.value.permanent and "amazon" not in str(raised.value)


# --- the downscale -------------------------------------------------------------------------------


def test_downscale_fits_the_long_side_and_never_enlarges():
    assert max(size_of(downscale(jpeg(800, 600), 512, 85))) == 512
    assert size_of(downscale(jpeg(800, 600), 224, 80)) == (224, 168)
    assert size_of(downscale(jpeg(100, 80), 512, 85)) == (100, 80)


def test_downscale_flattens_transparency_and_writes_a_jpeg():
    out = downscale(jpeg(300, 300, "RGBA"), 224, 80)
    with Image.open(io.BytesIO(out)) as image:
        assert image.format == "JPEG" and image.mode == "RGB"


def test_downscale_refuses_bytes_that_are_no_image():
    with pytest.raises(PhotoUnavailable) as raised:
        downscale(b"not an image", 224, 80)
    assert raised.value.permanent


def test_a_fixture_photo_downscales():
    photo = fixture_image("project-2020", RECORDS[0].id)
    assert max(size_of(downscale(photo, 224, 80))) <= 224


# --- loading: cache, failures, the step's one wait ----------------------------------------------


def test_photos_are_cached_by_url_and_size():
    calls = []

    def fetch(url, timeout_s, max_bytes):
        calls.append(url)
        return jpeg()

    loader = photos(fetch)
    first = loader.load([PhotoRequest("A", URL, "thumb")], timeout_s=1)
    again = loader.load(
        [PhotoRequest("A", URL, "thumb"), PhotoRequest("A", URL, "listing")], timeout_s=1
    )
    assert again[0] == first[0] and max(size_of(again[1])) == 512
    assert calls == [URL, URL]  # once per size


def test_one_url_asked_twice_in_a_step_is_fetched_once():
    calls = []
    loader = photos(lambda url, *a: calls.append(url) or jpeg())
    got = loader.load(
        [PhotoRequest("A", URL, "thumb"), PhotoRequest("B", URL, "thumb")], timeout_s=1
    )
    assert isinstance(got[0], bytes) and got[0] == got[1] and calls == [URL]


def test_a_permanent_failure_is_cached_and_a_passing_one_is_not():
    calls = []

    def fetch(url, timeout_s, max_bytes):
        calls.append(url)
        raise PhotoUnavailable("HTTP 404", permanent=url.endswith("gone.jpg"))

    loader = photos(fetch)
    gone = "https://m.media-amazon.com/images/I/gone.jpg"
    for _ in range(2):
        assert loader.load(
            [PhotoRequest("A", gone, "thumb"), PhotoRequest("B", URL, "thumb")], timeout_s=1
        ) == [LISTING_HAS_NONE, NOT_LOADED]  # the listing has none; the other one may next time
    assert calls.count(gone) == 1 and calls.count(URL) == 2


def test_an_unexpected_error_is_no_photo_and_never_raises():
    def fetch(*args):
        raise RuntimeError("bug")

    assert photos(fetch).load([PhotoRequest("A", URL, "thumb")], timeout_s=1) == [NOT_LOADED]


def test_one_wait_bounds_the_whole_step_and_a_late_photo_is_cached_for_the_next_step():
    release = threading.Event()
    calls = []

    def fetch(url, timeout_s, max_bytes):
        calls.append(url)
        if url == URL:
            release.wait(5)
        return jpeg()

    other = "https://m.media-amazon.com/images/I/fast.jpg"
    loader = photos(fetch)
    started = time.monotonic()
    got = loader.load(
        [PhotoRequest("A", URL, "thumb"), PhotoRequest("B", other, "thumb")], timeout_s=0.3
    )
    assert time.monotonic() - started < 2
    assert got[0] == NOT_LOADED and isinstance(got[1], bytes)
    release.set()
    deadline = time.monotonic() + 2
    while loader._cached((URL, 224)) is None and time.monotonic() < deadline:
        time.sleep(0.02)  # the abandoned fetch finishes in the background, then is stored
    assert isinstance(loader.load([PhotoRequest("A", URL, "thumb")], timeout_s=1)[0], bytes)
    assert calls.count(URL) == 1  # the late photo was cached: no second fetch


def test_the_cache_keeps_its_most_recent_entries():
    calls = []
    loader = photos(lambda url, *a: calls.append(url) or jpeg(), cache_entries=2)
    urls = [f"https://m.media-amazon.com/images/I/{i}.jpg" for i in range(3)]
    for url in urls:
        loader.load([PhotoRequest("A", url, "thumb")], timeout_s=1)
    loader.load([PhotoRequest("A", urls[0], "thumb")], timeout_s=1)
    assert calls == [*urls, urls[0]]


# --- what one step sends --------------------------------------------------------------------------


def outcome(name: str, records) -> tuple[str, ToolOutcome]:
    cards = {r.id: card_from_record(r, None) for r in records}
    ids = [r.id for r in records]
    return name, ToolOutcome(
        content="{}",
        is_error=False,
        summary="",
        product_ids=ids,
        citable={r.id: r.catalog for r in records},
        searched=[],
        cards=cards,
    )


def turn(**overrides) -> TurnPhotos:
    return TurnPhotos(make_settings(**overrides))


def test_listings_read_get_large_photos_and_search_hits_thumbnails():
    plan, unsent = turn().plan(
        [outcome("search", RECORDS[:4]), outcome("get_products", RECORDS[2:4])]
    )
    assert unsent == []
    assert [(r.product_id, r.size) for r in plan] == [
        (RECORDS[2].id, "listing"),
        (RECORDS[3].id, "listing"),
        (RECORDS[0].id, "thumb"),
        (RECORDS[1].id, "thumb"),
    ]
    assert all(
        r.url == next(x for x in RECORDS if x.id == r.product_id).main_image_url for r in plan
    )


def test_other_tools_and_errors_send_no_photos():
    _, priced = outcome("price_stats", RECORDS[:3])
    plan = turn().plan(
        [("price_stats", priced), ("cart_view", priced), ("search", error_outcome("failed"))]
    )
    assert plan == ([], [])


def test_the_step_caps_and_the_hits_per_search():
    photos_ = turn(photo_thumbs_per_search=3, photo_thumb_cap=4, photo_listing_cap=2)
    plan, unsent = photos_.plan(
        [
            outcome("search", RECORDS[:5]),
            outcome("search", RECORDS[10:15]),
            outcome("get_products", RECORDS[20:25]),
        ]
    )
    sizes = [r.size for r in plan]
    assert sizes == ["listing"] * 2 + ["thumb"] * 4
    assert [r.product_id for r in plan if r.size == "thumb"] == [
        r.id for r in [*RECORDS[:3], RECORDS[10]]
    ]
    # Every product shown with no photo is named, so the model never assumes one (I1).
    assert unsent == [r.id for r in [*RECORDS[3:5], *RECORDS[11:15], *RECORDS[22:25]]]


def test_a_photo_already_sent_is_not_sent_again_but_a_thumbnail_grows_into_a_listing():
    photos_ = turn()
    first, _ = photos_.plan([outcome("search", RECORDS[:3])])
    photos_.record(first, [b"x"] * len(first))
    second, _ = photos_.plan([outcome("search", RECORDS[:4]), outcome("get_products", RECORDS[:1])])
    assert [(r.product_id, r.size) for r in second] == [
        (RECORDS[0].id, "listing"),
        (RECORDS[3].id, "thumb"),
    ]
    photos_.record(second, [b"x", LISTING_HAS_NONE])  # a product with no photo counts as sent
    assert photos_.plan([outcome("search", RECORDS[:4]), outcome("get_products", RECORDS[:1])]) == (
        [],
        [],
    )


def test_the_turn_cap_bounds_every_step_together():
    photos_ = turn(photo_turn_cap=5)
    first, _ = photos_.plan([outcome("search", RECORDS[:4])])
    photos_.record(first, [b"x"] * 4)
    second, unsent = photos_.plan([outcome("search", RECORDS[10:14])])
    assert len(first) == 4 and len(second) == 1
    assert unsent == [r.id for r in RECORDS[11:14]]


def test_the_turn_cap_counts_images_so_upgrades_cannot_pass_it():
    # The review's M1 case: two searches, then reads of the products they thumbed. Counting
    # products let a thumbnail plus its listing photo count once: 46 images under a cap of 30.
    photos_ = turn()  # the defaults: 8 thumbs a search, 12 a step, 6 listings a step, 30 a turn
    sent = 0
    steps = [
        [outcome("search", RECORDS[0:8]), outcome("search", RECORDS[8:16])],
        [outcome("search", RECORDS[16:24]), outcome("search", RECORDS[24:32])],
        [outcome("get_products", RECORDS[0:6])],
        [outcome("get_products", RECORDS[6:12])],
        [outcome("get_products", RECORDS[16:22])],
        [outcome("get_products", RECORDS[24:30])],
    ]
    for results in steps:
        plan, _ = photos_.plan(results)
        photos_.record(plan, [b"x"] * len(plan))
        sent += len(plan)
    assert sent == photos_.images == 30


def test_photos_already_sent_are_skipped_before_the_listing_cap_cuts():
    # The review's M2 case: six listings already sent, then a read of those six and two more.
    photos_ = turn()
    first, _ = photos_.plan([outcome("get_products", RECORDS[:6])])
    photos_.record(first, [b"x"] * 6)
    second, unsent = photos_.plan([outcome("get_products", RECORDS[:8])])
    assert [(r.product_id, r.size) for r in second] == [
        (RECORDS[6].id, "listing"),
        (RECORDS[7].id, "listing"),
    ]
    assert unsent == []


def test_with_photos_refused_every_product_shown_is_named_once():
    photos_ = turn()
    photos_.enabled = False
    plan, unsent = photos_.plan(
        [outcome("search", RECORDS[:3]), outcome("get_products", RECORDS[:1])]
    )
    assert plan == [] and unsent == [r.id for r in RECORDS[:3]]
    photos_.record(plan, [], unsent)
    assert photos_.plan([outcome("search", RECORDS[:4])]) == ([], [RECORDS[3].id])


# --- the message ----------------------------------------------------------------------------------


def test_the_message_labels_each_photo_with_its_product_and_says_which_have_none():
    plan = [PhotoRequest("B0000000A1", URL, "listing"), PhotoRequest("B0000000B2", URL, "thumb")]
    plan.append(PhotoRequest("B0000000C3", None, "thumb"))
    plan.append(PhotoRequest("B0000000D4", URL, "thumb"))
    message = photo_message(plan, [b"one", b"two", LISTING_HAS_NONE, NOT_LOADED], ["B0000000E5"])
    assert message["role"] == "user"
    parts = message["content"]
    assert parts[0] == {"type": "text", "text": PHOTOS_INTRO}
    assert "not the shopper's photo" in PHOTOS_INTRO
    assert parts[1]["text"] == "B0000000A1 (listing photo):"
    assert (
        parts[2]["image_url"]["url"]
        == "data:image/jpeg;base64," + base64.b64encode(b"one").decode()
    )
    assert parts[3]["text"] == "B0000000B2 (search hit, small):"
    assert parts[5] == {"type": "text", "text": NO_PHOTO_LABEL.format(product_id="B0000000C3")}
    # A photo that couldn't be loaded isn't called absent (M5): the card may still show one.
    assert parts[6] == {"type": "text", "text": NOT_LOADED_LABEL.format(product_id="B0000000D4")}
    assert parts[7]["text"] == (
        "No photo this step for B0000000E5: past the store's photo limit for this turn."
    )
    assert sum(part["type"] == "image_url" for part in parts) == 2


def test_with_nothing_to_send_the_note_comes_alone_and_without_it_nothing():
    assert photo_message([], [], ["A1", "B2"]) == {
        "role": "user",
        "content": "No photo this step for A1, B2: past the store's photo limit for this turn.",
    }
    refused = photo_message([], [], ["A1"], refused=True)
    assert refused == refused_message(["A1"])
    assert "couldn't send photos this turn" in refused["content"]
    assert "only from their listing's text" in refused["content"]
    assert photo_message([], [], []) is None


def test_downscale_opens_only_photo_formats_and_turns_a_photo_upright():
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n"
    with pytest.raises(PhotoUnavailable):
        downscale(eps, 224, 80)
    # A 300 x 100 photo whose EXIF says "rotate 90": upright it is 100 wide and 300 tall.
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (300, 100), (0, 0, 0)).save(out, format="JPEG", exif=exif)
    assert size_of(downscale(out.getvalue(), 512, 85)) == (100, 300)
