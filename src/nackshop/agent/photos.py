"""Product photos for the model: NACK sees the main photo of the store products it reads, so it can
compare them by eye, state visible traits from them and match a shopper's photo against real
listings (the lead's decision, December 9).

**When.** After a tool step whose results showed store products, the loop adds one `user` message
holding their photos after the step's tool messages (a tool message can't carry an image on the
agent's route), each image after a text part naming its product ID (`photo_message`). Two sizes:
a listing `get_products` read comes at `photo_listing_px` on its long side (512 by default); a
search hit as a thumbnail at `photo_thumb_px` (224 by default), the first `photo_thumbs_per_search`
hits of each search. The other tools send none: `price_stats` returns only IDs, which the model
can't map to a title, and the cart is not about how a product looks.

**Bounds.** Per step at most `photo_listing_cap` listing photos and `photo_thumb_cap` thumbnails,
and per turn at most `photo_turn_cap` images in all (a thumbnail that grows into a listing photo
counts twice: it is two images); a product whose photo the turn already sent at that size or
larger is skipped before a cap cuts (`TurnPhotos.plan`). The API is stateless and only text returns
in the history, so a later turn never re-sends an earlier turn's photos: only the current turn's
tool steps attach them. So a request carries at most `photo_turn_cap` product photos, plus the
shopper's own (about 6 KB of JPEG per thumbnail and 17 KB per listing photo, so well under 0.5 MB).

**Never a photo the model doesn't have.** The system prompt describes listing photos only when
the service is on (`prompts.static_prompt(photos=...)`). Within a turn, every store product a
step's results showed either gets its photo, had one earlier in the turn, or is named in a note:
a label for a photo that couldn't be had (`NO_PHOTO_LABEL` when the listing has none we can send,
`NOT_LOADED_LABEL` when it couldn't be loaded this time), `UNSENT_LIMIT` past a cap, and
`UNSENT_REFUSED` once the route refused photos (the loop then also replaces the photo messages
it takes back out with `refused_message`, and later steps get the note alone).

**Why these sizes** (measured December 9 on PrimeIntellect flex, the first provider): a 224 px
thumbnail costs about 78 prompt tokens, which is the provider's floor (a 160 px one costs the same,
so smaller saves nothing), and a 512 px listing photo about 240; prefill time barely moved with
the image count (0.5 to 0.9 s for 0 to 12 thumbnails in one request). So a step costs at most
about 2,400 photo tokens (6 listings and 12 thumbnails), about $0.0001 at list price.

**Fetching** (`ProductPhotos`): server-side, only from a record's own `main_image_url` (a search
hit's or a listing's card), never a URL from the model or the shopper; https on the catalog's
image hosts only (`photo_hosts`; any other URL is never fetched), no redirects, at most
`photo_max_bytes` of body. The step's fetches run in parallel with one hard wait for them all
(`photo_fetch_timeout_s`, 3 s); each is opened only as JPEG, PNG, WebP or GIF, turned upright,
downscaled and re-encoded as JPEG with Pillow, and cached in process by URL and size (a permanent
failure, such as a 404, is cached as no photo; a timeout is not, and a fetch that finishes after
the wait is cached for the next step). Nothing here ever fails the turn: the loop also drops the
photos and asks again without them when a request carrying them is refused (`loop.py`).

The trace records which products got photos, which had none, and how long the fetch took; never
the images.
"""

import base64
import io
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from nackshop.config import Settings

if TYPE_CHECKING:
    from nackshop.agent.tools import ToolOutcome

log = logging.getLogger(__name__)

PhotoSize = Literal["listing", "thumb"]

# The text part that opens the photo message. The model must never take these for the shopper's
# photo (the photo rules in the system prompt are about that one), and must know they come from
# the store, after its tool results.
PHOTOS_INTRO = (
    "Listing photos the store added for the products in the tool results above (not the "
    "shopper's photo). Each photo follows its product ID."
)
# A photo the step couldn't send gets one of these labels in its place (`NoPhoto`).
NO_PHOTO_LABEL = "{product_id}: this listing has no photo."
NOT_LOADED_LABEL = "{product_id}: its photo couldn't be loaded this time."
# The store products a step's results showed that get no photo and had none this turn, named in
# the step's message (or alone in one, when nothing else is sent), so the model never assumes a
# photo it doesn't have: past the step's or the turn's photo limits, or after the route refused
# photos (`UNSENT_REFUSED`, also what replaces the photos the loop took back out).
UNSENT_LIMIT = "No photo this step for {ids}: past the store's photo limit for this turn."
UNSENT_REFUSED = (
    "No listing photos for {ids}: the store couldn't send photos this turn, so describe how these "
    "products look only from their listing's text."
)
_LABELS: dict[PhotoSize, str] = {
    "listing": "{product_id} (listing photo):",
    "thumb": "{product_id} (search hit, small):",
}

# A source photo larger than this many pixels is refused before it is decoded.
_MAX_SOURCE_PIXELS = 40_000_000
_JPEG_QUALITY: dict[PhotoSize, int] = {"listing": 85, "thumb": 80}
_RANK: dict[PhotoSize, int] = {"thumb": 0, "listing": 1}

Fetch = Callable[[str, float, int], bytes]


@dataclass(frozen=True)
class NoPhoto:
    """A photo the step couldn't send. `permanent`: the listing has none we can send (no URL, a
    host off the list, a 404, a file that isn't an image); else it couldn't be loaded this time
    (a timeout or a server error), and its label says so."""

    permanent: bool


LISTING_HAS_NONE = NoPhoto(permanent=True)
NOT_LOADED = NoPhoto(permanent=False)
Loaded = bytes | NoPhoto


class PhotoUnavailable(Exception):
    """A photo that can't be had. `permanent`: asking again won't help (cached as no photo)."""

    def __init__(self, reason: str, *, permanent: bool) -> None:
        super().__init__(reason)
        self.permanent = permanent


def allowed_url(url: str | None, hosts: Sequence[str]) -> bool:
    """Whether `url` is an https URL on one of `hosts`, with no user info and the default
    port."""
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.hostname in set(hosts)
        and parts.username is None
        and parts.password is None
        and port in (None, 443)
    )


def http_fetch(client: httpx.Client) -> Fetch:
    """A fetch over `client`: the body of a 200 image response, read in chunks. Each httpx
    operation waits at most the timeout, a body still arriving after it is abandoned, and one
    past `max_bytes` is refused. Redirects are not followed (a 3xx is no photo)."""

    def fetch(url: str, timeout_s: float, max_bytes: int) -> bytes:
        started = time.monotonic()
        try:
            with client.stream("GET", url, timeout=timeout_s, follow_redirects=False) as response:
                if response.status_code != 200:
                    permanent = (
                        400 <= response.status_code < 500 or 300 <= response.status_code < 400
                    )
                    raise PhotoUnavailable(f"HTTP {response.status_code}", permanent=permanent)
                kind = response.headers.get("content-type", "")
                if not kind.startswith("image/"):
                    raise PhotoUnavailable(f"not an image ({kind[:40]})", permanent=True)
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise PhotoUnavailable("too large", permanent=True)
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise PhotoUnavailable("too large", permanent=True)
                    if time.monotonic() - started > timeout_s:
                        raise PhotoUnavailable("still arriving at the timeout", permanent=False)
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as error:  # the type only: httpx's messages name the URL
            raise PhotoUnavailable(type(error).__name__, permanent=False) from None

    return fetch


# The formats a listing photo may come in. Pillow opens only these, never one that hands work to
# an outside program (EPS goes to Ghostscript).
PHOTO_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")


def downscale(data: bytes, side_px: int, quality: int) -> bytes:
    """`data` (one of `PHOTO_FORMATS`) as an RGB JPEG at most `side_px` on its long side, never
    enlarged, turned upright by its EXIF orientation; transparency goes onto white. Raises
    `PhotoUnavailable` (permanent) for bytes that aren't a usable image."""
    try:
        with Image.open(io.BytesIO(data), formats=PHOTO_FORMATS) as source:
            if source.width * source.height > _MAX_SOURCE_PIXELS:
                raise PhotoUnavailable("too many pixels", permanent=True)
            source.draft("RGB", (side_px, side_px))  # a fast JPEG decode at about the size
            source.load()
            image = ImageOps.exif_transpose(source)  # upright, as the photo is meant to be seen
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.getchannel("A"))
            else:
                flat = image.convert("RGB")
        flat.thumbnail((side_px, side_px), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        flat.save(out, format="JPEG", quality=quality, optimize=True)
        return out.getvalue()
    except PhotoUnavailable:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise PhotoUnavailable("not a readable image", permanent=True) from None


@dataclass(frozen=True)
class PhotoRequest:
    """One photo to send: a product's ID, its record's photo URL (None when it has none) and the
    size."""

    product_id: str
    url: str | None
    size: PhotoSize


class ProductPhotos:
    """Fetches, downscales and caches product photos (module docstring). `fetch` is the
    download (`http_fetch` in production; tests pass a fake); `sides` the long side per size."""

    def __init__(
        self,
        fetch: Fetch,
        *,
        hosts: Sequence[str],
        sides: dict[PhotoSize, int],
        max_bytes: int,
        cache_entries: int,
        max_workers: int = 8,
    ) -> None:
        self._fetch = fetch
        self._hosts = tuple(hosts)
        self._sides = dict(sides)
        self._max_bytes = max_bytes
        self._cache_entries = cache_entries
        self._max_workers = max_workers
        self._cache: OrderedDict[tuple[str, int], bytes | None] = OrderedDict()
        self._lock = threading.Lock()

    @classmethod
    def from_settings(
        cls, settings: Settings, client: httpx.Client | None = None
    ) -> "ProductPhotos":
        """The production fetcher: one shared httpx client (thread-safe), the settings' hosts,
        sizes, byte cap and cache size."""
        http = client or httpx.Client(headers={"User-Agent": "FlowStore/1.0 (product photos)"})
        return cls(
            http_fetch(http),
            hosts=settings.photo_hosts,
            sides={"listing": settings.photo_listing_px, "thumb": settings.photo_thumb_px},
            max_bytes=settings.photo_max_bytes,
            cache_entries=settings.photo_cache_entries,
        )

    def _cached(self, key: tuple[str, int]) -> Loaded | None:
        """The cached photo (a permanent failure reads as `LISTING_HAS_NONE`), or None."""
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                value = self._cache[key]
                return LISTING_HAS_NONE if value is None else value
        return None

    def _store(self, key: tuple[str, int], value: bytes | None) -> None:
        with self._lock:
            self._cache[key] = value
            self._cache.move_to_end(key)
            while len(self._cache) > self._cache_entries:
                self._cache.popitem(last=False)

    def _one(self, url: str, size: PhotoSize, timeout_s: float) -> Loaded:
        side = self._sides[size]
        key = (url, side)
        try:
            data = self._fetch(url, timeout_s, self._max_bytes)
            photo = downscale(data, side, _JPEG_QUALITY[size])
        except PhotoUnavailable as error:
            log.info("product photo unavailable (%s)", error)
            if error.permanent:
                self._store(key, None)
                return LISTING_HAS_NONE
            return NOT_LOADED
        except Exception:  # never fails the turn
            log.exception("product photo fetch failed")
            return NOT_LOADED
        # Stored even when the step's wait already gave up on it: the next step gets it at once.
        self._store(key, photo)
        return photo

    def load(self, requests: Sequence[PhotoRequest], *, timeout_s: float) -> list[Loaded]:
        """Each request's JPEG, or a `NoPhoto`: `LISTING_HAS_NONE` for a URL off the list (never
        fetched) or a permanent failure, `NOT_LOADED` for one not had within `timeout_s` for them
        all (cached ones first, the rest fetched in parallel). Never raises."""
        results: list[Loaded] = [NOT_LOADED] * len(requests)
        pending: dict[int, tuple[str, PhotoSize]] = {}
        for index, request in enumerate(requests):
            if request.url is None or not allowed_url(request.url, self._hosts):
                results[index] = LISTING_HAS_NONE
                continue
            cached = self._cached((request.url, self._sides[request.size]))
            if cached is not None:
                results[index] = cached
            else:
                pending[index] = (request.url, request.size)
        if not pending:
            return results
        unique = list(dict.fromkeys(pending.values()))
        pool = ThreadPoolExecutor(
            max_workers=min(self._max_workers, len(unique)), thread_name_prefix="nack-photo"
        )
        try:
            futures = {item: pool.submit(self._one, *item, timeout_s) for item in unique}
            wait(futures.values(), timeout=timeout_s)
            for index, item in pending.items():
                future = futures[item]
                if future.done() and not future.cancelled() and future.exception() is None:
                    results[index] = future.result()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return results


@dataclass
class TurnPhotos:
    """One turn's product photos: what it sent (`sent`: the largest size per product), how many
    images that was (`images`, which `photo_turn_cap` bounds), the products a note already named
    as having no photo (`noted`), and the photo messages it added with every product each one
    covers, photo or note (so the loop can replace them with a note naming them all). `enabled`
    turns off for the rest of the turn when a request carrying photos was refused."""

    settings: Settings
    enabled: bool = True
    sent: dict[str, PhotoSize] = field(default_factory=dict)
    images: int = 0
    noted: set[str] = field(default_factory=set)
    messages: list[tuple[dict, list[str]]] = field(default_factory=list)

    def plan(
        self, results: Sequence[tuple[str, "ToolOutcome"]]
    ) -> tuple[list[PhotoRequest], list[str]]:
        """What one tool step's results call for, in call order (module docstring): the photos to
        send (listing photos of the products `get_products` read, thumbnails of each search's
        first hits; never one the turn already sent at that size or larger, which is skipped
        before the step's caps cut; at most what is left of the turn's images), and the store
        products shown that get none and had none this turn (named in the step's message).
        With photos off for the turn, every store product shown is in the second list (once)."""
        settings = self.settings
        listing: dict[str, str | None] = {}
        thumbs: dict[str, str | None] = {}
        shown: dict[str, None] = {}
        for name, outcome in results:
            if outcome.is_error or name not in ("get_products", "search"):
                continue
            for index, product_id in enumerate(outcome.product_ids):
                card = outcome.cards.get(product_id)
                if card is None or card.source == "partner":
                    continue
                shown.setdefault(product_id)
                if name == "get_products":
                    listing.setdefault(product_id, card.image_url)
                elif index < settings.photo_thumbs_per_search:
                    thumbs.setdefault(product_id, card.image_url)
        if not self.enabled:
            return [], [pid for pid in shown if pid not in self.noted]
        new_listings = [
            PhotoRequest(product_id, url, "listing")
            for product_id, url in listing.items()
            if self.sent.get(product_id) != "listing"
        ][: settings.photo_listing_cap]
        new_thumbs = [
            PhotoRequest(product_id, url, "thumb")
            for product_id, url in thumbs.items()
            if product_id not in listing and product_id not in self.sent
        ][: settings.photo_thumb_cap]
        room = max(0, settings.photo_turn_cap - self.images)
        plan = (new_listings + new_thumbs)[:room]
        planned = {request.product_id for request in plan}
        unsent = [
            product_id
            for product_id in shown
            if product_id not in planned
            and product_id not in self.sent
            and product_id not in self.noted
        ]
        return plan, unsent

    def record(
        self,
        plan: Sequence[PhotoRequest],
        photos: Sequence[Loaded],
        unsent: Sequence[str] = (),
    ) -> None:
        """Remember what a step sent: each product's size (one with no photo counts as sent: its
        label said so), the images it added, and the products its note named."""
        for request, photo in zip(plan, photos, strict=True):
            current = self.sent.get(request.product_id)
            if current is None or _RANK[request.size] > _RANK[current]:
                self.sent[request.product_id] = request.size
            self.images += isinstance(photo, bytes)
        self.noted.update(unsent)


def _ids(product_ids: Sequence[str]) -> str:
    return ", ".join(product_ids)


def unsent_note(product_ids: Sequence[str], *, refused: bool) -> str:
    """The note naming products the model gets no photo of: past the photo limits, or after the
    route refused photos."""
    return (UNSENT_REFUSED if refused else UNSENT_LIMIT).format(ids=_ids(product_ids))


def photo_message(
    plan: Sequence[PhotoRequest],
    photos: Sequence[Loaded],
    unsent: Sequence[str] = (),
    *,
    refused: bool = False,
) -> dict | None:
    """The `user` message for one step's product photos: `PHOTOS_INTRO`, then for each product
    its label and its photo, or a label saying it has none or couldn't be loaded; then the note
    naming the products shown that get no photo (`unsent`). With no photo to send, the note alone
    as text; with neither, None."""
    if not plan:
        return {"role": "user", "content": unsent_note(unsent, refused=refused)} if unsent else None
    parts: list[dict] = [{"type": "text", "text": PHOTOS_INTRO}]
    for request, photo in zip(plan, photos, strict=True):
        if isinstance(photo, NoPhoto):
            label = NO_PHOTO_LABEL if photo.permanent else NOT_LOADED_LABEL
            parts.append({"type": "text", "text": label.format(product_id=request.product_id)})
            continue
        data = base64.b64encode(photo).decode("ascii")
        parts.append(
            {"type": "text", "text": _LABELS[request.size].format(product_id=request.product_id)}
        )
        parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
    if unsent:
        parts.append({"type": "text", "text": unsent_note(unsent, refused=refused)})
    return {"role": "user", "content": parts}


def refused_message(product_ids: Sequence[str]) -> dict:
    """What replaces a photo message the loop took back out after the route refused photos: the
    same products, named as having no photo the model can see."""
    return {"role": "user", "content": unsent_note(product_ids, refused=True)}
