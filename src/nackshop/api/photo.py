"""Shopper photos: decode, check and normalize an upload (ARCHITECTURE.md Section 9).

Whatever a client sends is either accepted, as one JPEG in an RGB color space, or refused with a
`PhotoError` (`bad_photo` or `photo_too_large`). Nothing here raises anything else. The photo is
never stored; the trace keeps `sha256` of the decoded upload.
"""

import base64
import binascii
import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps

from nackshop.config import Settings

# MPO is a JPEG with extra frames (some phones write it); its first frame is a plain JPEG.
_FORMATS = frozenset({"JPEG", "MPO", "PNG", "WEBP"})
_DATA_URL = re.compile(r"^data:image/[A-Za-z0-9.+-]+;base64,")
_JPEG_QUALITY = 90


class PhotoError(ValueError):
    def __init__(self, code: Literal["bad_photo", "photo_too_large"], message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ShopperPhoto:
    """`data` is the normalized JPEG, `width` and `height` are its size, `sha256` is of the
    decoded upload (not of `data`) and `upload_bytes` is that upload's size."""

    data: bytes = field(repr=False)  # never dump the photo into a log line
    sha256: str
    upload_bytes: int
    width: int
    height: int


def decode_photo(b64: str, settings: Settings) -> ShopperPhoto:
    """The normalized photo of a base64 upload, with or without a `data:image/...;base64,`
    prefix. Raises `PhotoError`."""
    encoded = _DATA_URL.sub("", b64.strip(), count=1)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise PhotoError("bad_photo", "The photo is not valid base64.") from error
    return _normalize(raw, settings)


def load_photo_file(path: Path, settings: Settings) -> ShopperPhoto:
    """The same normalization for a file on disk (the CLI). Raises `PhotoError`."""
    if path.stat().st_size > settings.max_photo_bytes:
        raise PhotoError("photo_too_large", "The photo is too large.")
    return _normalize(path.read_bytes(), settings)


def _normalize(raw: bytes, settings: Settings) -> ShopperPhoto:
    if len(raw) > settings.max_photo_bytes:
        raise PhotoError("photo_too_large", "The photo is too large.")
    try:
        return _normalized(raw, settings)
    except PhotoError:
        raise
    except Exception as error:  # truncated or corrupt data, a decompression bomb, odd metadata
        raise PhotoError("bad_photo", "The photo could not be read.") from error


def _normalized(raw: bytes, settings: Settings) -> ShopperPhoto:
    with Image.open(io.BytesIO(raw)) as image:
        if image.format not in _FORMATS:
            raise PhotoError("bad_photo", "The photo must be a JPEG, PNG or WebP image.")
        width, height = image.size
        if width * height > settings.max_photo_pixels:
            raise PhotoError("bad_photo", "The photo has too many pixels.")
        if max(width, height) > settings.max_photo_side_px:
            raise PhotoError("bad_photo", "The photo is too large on one side.")
        image.seek(0)  # an animated WebP or PNG: its first frame
        image.load()
        oriented = ImageOps.exif_transpose(image)
        rgb = _flatten(oriented)
    longest = max(rgb.size)
    if longest > settings.photo_max_side_px:
        scale = settings.photo_max_side_px / longest
        size = (max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale)))
        rgb = rgb.resize(size, Image.Resampling.LANCZOS)
    # A fresh image: nothing from the upload's metadata (GPS and other EXIF, XMP, comments, the
    # ICC profile) can reach the output, whatever Pillow's save defaults do (7.4: no location).
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)
    out = io.BytesIO()
    clean.save(out, format="JPEG", quality=_JPEG_QUALITY)
    return ShopperPhoto(
        data=out.getvalue(),
        sha256=hashlib.sha256(raw).hexdigest(),
        upload_bytes=len(raw),
        width=clean.width,
        height=clean.height,
    )


def _flatten(image: Image.Image) -> Image.Image:
    """RGB, with any transparency composited onto white."""
    if image.mode in ("I;16", "I;16L", "I;16B", "I"):
        image = image.point(lambda value: value / 256).convert("L")  # 16-bit gray to 8-bit
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(canvas, rgba).convert("RGB")
    return image.convert("RGB")
