"""
Tests for product_photos.

The privacy one matters most: a factory photo straight off a phone can
carry GPS coordinates, and these images end up on a public marketplace
listing. The re-encode must remove that.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

# piexif is only needed to BUILD a fixture that carries GPS data. The app
# itself never imports it, so it stays out of requirements.txt and this one
# test skips where it is absent.
piexif = pytest.importorskip("piexif", reason="pip install piexif to run the GPS test")

import product_photos
from product_photos import (
    MAX_UPLOAD_BYTES,
    OUTPUT_SIZE,
    PhotoError,
    delete_photo,
    has_custom_photo,
    photo_name,
    resolve_photo,
    save_photo,
    slug,
)


@pytest.fixture(autouse=True)
def photo_dir(tmp_path, monkeypatch):
    """Keep every test away from the real assets folder."""
    target = tmp_path / "products"
    target.mkdir()
    monkeypatch.setattr(product_photos, "PHOTO_DIR", target)
    monkeypatch.setattr(product_photos, "FALLBACK_PHOTO", target / "_no_photo.png")
    return target


def _png(size=(400, 300), color=(10, 120, 60)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def _jpeg_with_gps() -> bytes:
    """A JPEG carrying GPS EXIF, like a phone photo of a shop floor."""
    exif = {
        "0th": {piexif.ImageIFD.Make: b"ACME Phone"},
        "Exif": {},
        "GPS": {
            piexif.GPSIFD.GPSLatitudeRef: b"N",
            piexif.GPSIFD.GPSLatitude: ((13, 1), (45, 1), (0, 1)),
            piexif.GPSIFD.GPSLongitudeRef: b"E",
            piexif.GPSIFD.GPSLongitude: ((100, 1), (31, 1), (0, 1)),
        },
        "1st": {}, "thumbnail": None,
    }
    buffer = io.BytesIO()
    Image.new("RGB", (500, 400), (200, 80, 40)).save(
        buffer, "JPEG", exif=piexif.dump(exif))
    return buffer.getvalue()


# ===========================================================================
# Naming
# ===========================================================================

def test_name_matches_the_documented_convention():
    assert photo_name("Nuts", "Company A") == "Nuts_Company_A.png"
    assert photo_name("Copper Mallets", "Company C") == "Copper_Mallets_Company_C.png"


def test_slug_is_filename_safe():
    assert slug("Drink Cans / 330ml") == "Drink_Cans___330ml"
    assert not any(ch in slug("a b/c:d") for ch in " /:")


# ===========================================================================
# Saving
# ===========================================================================

def test_upload_is_saved_under_the_expected_name(photo_dir):
    save_photo(_png(), "Frying Pans", "Company C")
    assert (photo_dir / "Frying_Pans_Company_C.png").exists()
    assert has_custom_photo("Frying Pans", "Company C")


def test_output_is_a_square_png(photo_dir):
    path = save_photo(_png(size=(1200, 400)), "Wires", "Company B")
    with Image.open(path) as image:
        assert image.format == "PNG"
        assert image.size == (OUTPUT_SIZE, OUTPUT_SIZE)


def test_portrait_photo_is_cropped_not_squashed(photo_dir):
    path = save_photo(_png(size=(400, 1600)), "Pipes", "Company A")
    with Image.open(path) as image:
        assert image.size == (OUTPUT_SIZE, OUTPUT_SIZE)


def test_transparent_png_gets_a_solid_background(photo_dir):
    buffer = io.BytesIO()
    Image.new("RGBA", (300, 300), (0, 0, 0, 0)).save(buffer, "PNG")
    path = save_photo(buffer.getvalue(), "Hinges", "Company A")
    with Image.open(path) as image:
        assert image.mode == "RGB"


def test_uploading_again_replaces_the_file(photo_dir):
    save_photo(_png(color=(10, 120, 60)), "Nuts", "Company A")
    first = (photo_dir / "Nuts_Company_A.png").read_bytes()
    save_photo(_png(color=(200, 10, 10)), "Nuts", "Company A")
    assert (photo_dir / "Nuts_Company_A.png").read_bytes() != first


def test_no_temp_file_is_left_behind(photo_dir):
    save_photo(_png(), "Nuts", "Company A")
    assert not list(photo_dir.glob("*.tmp"))


# ===========================================================================
# PRIVACY: metadata must not survive
# ===========================================================================

def test_gps_metadata_is_stripped(photo_dir):
    """A listing is public. The shop floor's coordinates must not ride along."""
    original = _jpeg_with_gps()
    assert piexif.load(original)["GPS"], "fixture must actually carry GPS"

    path = save_photo(original, "Brackets", "Company A")
    with Image.open(path) as image:
        assert not image.getexif()
    assert b"ACME Phone" not in path.read_bytes()


# ===========================================================================
# Refusals
# ===========================================================================

def test_a_non_image_is_refused(photo_dir):
    with pytest.raises(PhotoError) as exc:
        save_photo(b"this is not an image, it just ends in .png", "Nuts", "Company A")
    assert "could not be read as an image" in str(exc.value)


def test_an_empty_file_is_refused(photo_dir):
    with pytest.raises(PhotoError):
        save_photo(b"", "Nuts", "Company A")


def test_an_oversized_file_is_refused(photo_dir):
    with pytest.raises(PhotoError) as exc:
        save_photo(b"\x89PNG" + b"0" * (MAX_UPLOAD_BYTES + 1), "Nuts", "Company A")
    assert "MB" in str(exc.value)


def test_a_refused_upload_leaves_no_file(photo_dir):
    with pytest.raises(PhotoError):
        save_photo(b"nope", "Nuts", "Company A")
    assert not has_custom_photo("Nuts", "Company A")


# ===========================================================================
# Resolution and removal
# ===========================================================================

def test_falls_back_when_there_is_no_photo(photo_dir):
    fallback = photo_dir / "_no_photo.png"
    fallback.write_bytes(_png())
    assert resolve_photo("Saucepans", "Company B") == fallback


def test_returns_none_when_even_the_fallback_is_missing(photo_dir):
    assert resolve_photo("Saucepans", "Company B") is None


def test_own_photo_beats_the_fallback(photo_dir):
    (photo_dir / "_no_photo.png").write_bytes(_png())
    own = save_photo(_png(), "Saucepans", "Company B")
    assert resolve_photo("Saucepans", "Company B") == own


def test_delete_reverts_to_the_placeholder(photo_dir):
    (photo_dir / "_no_photo.png").write_bytes(_png())
    save_photo(_png(), "Wrenches", "Company C")
    assert delete_photo("Wrenches", "Company C") is True
    assert not has_custom_photo("Wrenches", "Company C")
    assert resolve_photo("Wrenches", "Company C") == photo_dir / "_no_photo.png"


def test_deleting_a_missing_photo_is_harmless(photo_dir):
    assert delete_photo("Springs", "Company A") is False


def test_two_suppliers_keep_separate_photos(photo_dir):
    save_photo(_png(color=(10, 120, 60)), "Nuts", "Company A")
    save_photo(_png(color=(200, 10, 10)), "Nuts", "Company B")
    a = resolve_photo("Nuts", "Company A").read_bytes()
    b = resolve_photo("Nuts", "Company B").read_bytes()
    assert a != b
