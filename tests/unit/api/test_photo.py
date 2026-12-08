import base64
import hashlib
import io

import pytest
from PIL import Image

from nackshop.api.photo import PhotoError, ShopperPhoto, decode_photo, load_photo_file
from nackshop.testing import fixture_image
from nackshop.testing.services import make_settings


def _encode(image: Image.Image, fmt: str = "PNG", **save) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _opened(photo: ShopperPhoto) -> Image.Image:
    return Image.open(io.BytesIO(photo.data))


def _refused(b64: str, code: str, **settings) -> None:
    with pytest.raises(PhotoError) as caught:
        decode_photo(b64, make_settings(**settings))
    assert caught.value.code == code


def test_decode_photo_normalizes_a_fixture_jpeg():
    raw = fixture_image("project-2020", "B01MYTOKV8")
    photo = decode_photo(_b64(raw), make_settings())
    assert photo.sha256 == hashlib.sha256(raw).hexdigest()
    assert photo.upload_bytes == len(raw)
    assert (photo.width, photo.height) == (64, 64)
    assert _opened(photo).format == "JPEG"


def test_decode_photo_accepts_a_data_url_prefix():
    raw = fixture_image("project-2020", "B01MYTOKV8")
    photo = decode_photo("data:image/jpeg;base64," + _b64(raw), make_settings())
    assert photo.sha256 == hashlib.sha256(raw).hexdigest()


def test_decode_photo_flattens_transparency():
    clear = Image.new("RGBA", (40, 30), (255, 0, 0, 0))
    photo = decode_photo(_b64(_encode(clear)), make_settings())
    image = _opened(photo)
    assert image.format == "JPEG" and image.mode == "RGB"
    assert min(image.getpixel((20, 15))) >= 250  # white, not black


@pytest.mark.parametrize("mode", ["P", "LA", "L", "1", "CMYK", "I;16"])
def test_decode_photo_handles_other_color_modes(mode):
    base = Image.new("L", (20, 20), 128)
    image = base.convert(mode) if mode != "I;16" else Image.new("I;16", (20, 20), 40000)
    photo = decode_photo(_b64(_encode(image, "JPEG" if mode == "CMYK" else "PNG")), make_settings())
    assert _opened(photo).mode == "RGB"


def test_decode_photo_refuses_a_tiff():
    _refused(_b64(_encode(Image.new("RGB", (10, 10)), "TIFF")), "bad_photo")


def test_decode_photo_accepts_a_palette_png_with_transparency():
    image = Image.new("P", (20, 20), 0)
    image.info["transparency"] = 0
    photo = decode_photo(_b64(_encode(image, transparency=0)), make_settings())
    assert min(_opened(photo).getpixel((10, 10))) >= 250


def test_decode_photo_accepts_webp():
    photo = decode_photo(_b64(_encode(Image.new("RGB", (30, 20), "blue"), "WEBP")), make_settings())
    assert (photo.width, photo.height) == (30, 20)


def test_decode_photo_applies_exif_orientation():
    image = Image.new("RGB", (60, 20), "green")
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees to display
    photo = decode_photo(_b64(_encode(image, "JPEG", exif=exif)), make_settings())
    assert (photo.width, photo.height) == (20, 60)


def test_decode_photo_takes_the_first_frame_of_an_animated_webp():
    frames = [Image.new("RGB", (30, 20), color) for color in ("red", "blue")]
    raw = _encode(frames[0], "WEBP", save_all=True, append_images=frames[1:], duration=50)
    photo = decode_photo(_b64(raw), make_settings())
    assert (photo.width, photo.height) == (30, 20)


def test_decode_photo_downsizes_large_images():
    photo = decode_photo(_b64(_encode(Image.new("RGB", (2048, 1000), "red"))), make_settings())
    assert (photo.width, photo.height) == (1024, 500)
    assert _opened(photo).size == (1024, 500)


def test_decode_photo_keeps_a_one_pixel_edge_on_extreme_aspect_ratios():
    photo = decode_photo(_b64(_encode(Image.new("RGB", (4000, 1), "red"))), make_settings())
    assert (photo.width, photo.height) == (1024, 1)


def test_decode_photo_refuses_oversize_uploads():
    raw = fixture_image("project-2020", "B01MYTOKV8")
    assert len(raw) > 100
    _refused(_b64(raw), "photo_too_large", max_photo_bytes=100)


def test_decode_photo_refuses_oversize_before_pillow_sees_it(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("Pillow opened an oversize upload")

    monkeypatch.setattr(Image, "open", boom)
    _refused(_b64(b"x" * 200), "photo_too_large", max_photo_bytes=100)


def test_decode_photo_refuses_non_images_and_gifs():
    _refused(_b64(b"hello"), "bad_photo")
    _refused("not base64!", "bad_photo")
    _refused("", "bad_photo")
    _refused("data:image/png;base64,", "bad_photo")
    _refused("data:image/png,AAAA", "bad_photo")
    gif = _encode(Image.new("P", (10, 10)), "GIF")
    _refused(_b64(gif), "bad_photo")
    frames = [Image.new("P", (10, 10), i) for i in range(2)]
    animated = _encode(frames[0], "GIF", save_all=True, append_images=frames[1:])
    _refused(_b64(animated), "bad_photo")
    _refused(_b64(_encode(Image.new("RGB", (10, 10)), "BMP")), "bad_photo")


def test_decode_photo_refuses_truncated_and_lying_images():
    raw = _encode(Image.effect_noise((200, 200), 80).convert("RGB"), "PNG")
    _refused(_b64(raw[: len(raw) // 2]), "bad_photo")
    _refused(_b64(raw[:20]), "bad_photo")
    _refused(_b64(b"\xff\xd8\xff" + b"\x00" * 50), "bad_photo")


def test_decode_photo_refuses_too_many_pixels():
    _refused(_b64(_encode(Image.new("RGB", (11, 10)))), "bad_photo", max_photo_pixels=100)


def test_decode_photo_refuses_a_decompression_bomb_without_decoding_it():
    # 20,000 x 20,000 of one color is a tiny PNG but 400 million pixels
    raw = _encode(Image.new("1", (20_000, 20_000)), "PNG", optimize=True)
    assert len(raw) < 1_000_000
    _refused(_b64(raw), "bad_photo")


def test_decode_photo_refuses_a_side_over_the_limit():
    _refused(_b64(_encode(Image.new("RGB", (33, 4)))), "bad_photo", max_photo_side_px=32)


def test_load_photo_file_matches_decode_photo(tmp_path):
    raw = fixture_image("project-2020", "B01MYTOKV8")
    path = tmp_path / "p.jpg"
    path.write_bytes(raw)
    photo = load_photo_file(path, make_settings())
    assert photo == decode_photo(_b64(raw), make_settings())


def test_load_photo_file_refuses_oversize_and_non_images(tmp_path):
    path = tmp_path / "p.bin"
    path.write_bytes(b"x" * 200)
    with pytest.raises(PhotoError) as caught:
        load_photo_file(path, make_settings(max_photo_bytes=100))
    assert caught.value.code == "photo_too_large"
    with pytest.raises(PhotoError) as caught:
        load_photo_file(path, make_settings())
    assert caught.value.code == "bad_photo"


def _gps_exif() -> Image.Exif:
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # make
    exif.get_ifd(0x8825)[1] = "N"  # GPS latitude ref
    exif.get_ifd(0x8825)[2] = (41.0, 52.0, 0.0)
    return exif


def _assert_no_metadata(photo: ShopperPhoto) -> None:
    image = _opened(photo)
    assert not {"exif", "xmp", "comment", "icc_profile", "photoshop"} & set(image.info)
    assert len(image.getexif()) == 0
    assert b"Exif" not in photo.data and b"secret" not in photo.data.lower()
    assert b"ICC_PROFILE" not in photo.data and b"xpacket" not in photo.data


def test_decode_photo_strips_jpeg_metadata():
    from PIL import ImageCms

    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    raw = _encode(
        Image.new("RGB", (40, 30), "red"),
        "JPEG",
        exif=_gps_exif(),
        xmp=b"<?xpacket begin?><x:xmpmeta>secret</x:xmpmeta>",
        comment=b"secret comment",
        icc_profile=icc,
    )
    source = Image.open(io.BytesIO(raw))
    assert {"exif", "xmp", "comment", "icc_profile"} <= set(source.info)  # the test input is real
    assert source.getexif().get_ifd(0x8825)
    _assert_no_metadata(decode_photo(_b64(raw), make_settings()))


def test_decode_photo_strips_png_metadata():
    from PIL.PngImagePlugin import PngInfo

    text = PngInfo()
    text.add_text("comment", "secret comment")
    text.add_text("Location", "secret place")
    raw = _encode(Image.new("RGB", (40, 30), "red"), "PNG", pnginfo=text, exif=_gps_exif())
    assert "comment" in Image.open(io.BytesIO(raw)).info
    _assert_no_metadata(decode_photo(_b64(raw), make_settings()))


def test_a_photo_never_prints_its_bytes():
    photo = decode_photo(_b64(fixture_image("project-2020", "B01MYTOKV8")), make_settings())
    assert "data=" not in repr(photo) and "\\xff" not in repr(photo)
