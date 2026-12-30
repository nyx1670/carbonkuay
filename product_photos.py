"""
Product photos for Carbon Link.

ONE PLACE THAT KNOWS THE FILENAME
---------------------------------
My listings writes a photo, Carbon Link reads it, and
make_product_placeholders.py fills the gaps. All three ask this module for
the path, so the naming convention cannot drift between them — which it
would, silently, the first time someone changed a slug rule.

    assets/products/Nuts_Company_A.png

UPLOADS ARE RE-ENCODED, NOT STORED AS SENT
------------------------------------------
Every upload is opened with Pillow, flattened, centre-cropped square and
written out as a fresh PNG. Three reasons:

  1. It strips EXIF. Factory photos routinely carry GPS coordinates, and
     this is a product whose whole premise is protecting a supplier's
     commercial information. Publishing the location of the shop floor on
     a public marketplace listing is not something to leave to chance.
  2. It proves the file is actually an image. Bytes that merely end in
     .png are not.
  3. The card is a 1:1 tile, so a portrait phone photo would otherwise be
     cropped unpredictably by the browser.
"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

__all__ = [
    "PHOTO_DIR",
    "FALLBACK_PHOTO",
    "MAX_UPLOAD_BYTES",
    "OUTPUT_SIZE",
    "ACCEPTED_TYPES",
    "PhotoError",
    "slug",
    "photo_name",
    "photo_path",
    "resolve_photo",
    "has_custom_photo",
    "save_photo",
    "delete_photo",
]

PHOTO_DIR = Path(__file__).parent / "assets" / "products"
FALLBACK_PHOTO = PHOTO_DIR / "_no_photo.png"

# Streamlit's own default is 200 MB, which is far more than a product photo
# ever needs and more than the browser should be asked to inline.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
OUTPUT_SIZE = 600
ACCEPTED_TYPES = ["png", "jpg", "jpeg", "webp"]


class PhotoError(Exception):
    """An upload was rejected."""


def slug(text: str) -> str:
    """Filename-safe and stable, so lookups match what was written."""
    return "".join(
        ch if ch.isalnum() else "_" for ch in str(text).strip()
    ).strip("_")


def photo_name(product: str, supplier: str) -> str:
    return f"{slug(product)}_{slug(supplier)}.png"


def photo_path(product: str, supplier: str) -> Path:
    return PHOTO_DIR / photo_name(product, supplier)


def has_custom_photo(product: str, supplier: str) -> bool:
    return photo_path(product, supplier).exists()


def resolve_photo(product: str, supplier: str) -> Path | None:
    """The file a card should show: the product's own, else the fallback."""
    own = photo_path(product, supplier)
    if own.exists():
        return own
    if FALLBACK_PHOTO.exists():
        return FALLBACK_PHOTO
    return None


def save_photo(data: bytes, product: str, supplier: str) -> Path:
    """Validate, re-encode and store one product photo.

    Raises PhotoError with a message meant for the person who uploaded it,
    not a stack trace.
    """
    if not data:
        raise PhotoError("That file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PhotoError(
            f"That file is {len(data) / 1024 / 1024:.1f} MB. Please keep "
            f"photos under {MAX_UPLOAD_BYTES // 1024 // 1024} MB — a product "
            "tile is only shown at 600 px."
        )

    try:
        image = Image.open(BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise PhotoError(
            "That file could not be read as an image. PNG, JPG and WEBP work."
        ) from exc

    # Honour the camera's rotation flag, THEN drop the metadata with it.
    image = ImageOps.exif_transpose(image)

    if image.mode in ("RGBA", "LA", "P"):
        backdrop = Image.new("RGB", image.size, (22, 27, 38))
        converted = image.convert("RGBA")
        backdrop.paste(converted, mask=converted.split()[-1])
        image = backdrop
    else:
        image = image.convert("RGB")

    # Centre-crop to a square so the 1:1 card tile is predictable.
    image = ImageOps.fit(
        image, (OUTPUT_SIZE, OUTPUT_SIZE), method=Image.LANCZOS,
        centering=(0.5, 0.5),
    )

    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    target = photo_path(product, supplier)

    # Write beside the target and rename, so a failure part-way through
    # cannot leave a half-written image where a good one used to be.
    temporary = target.with_suffix(".png.tmp")
    try:
        # No exif= argument: the re-encode is what removes the original's
        # metadata, GPS included.
        image.save(temporary, "PNG", optimize=True)
        temporary.replace(target)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise PhotoError(f"Could not save the photo: {exc}") from exc

    return target


def delete_photo(product: str, supplier: str) -> bool:
    """Remove a product's own photo so it falls back to the placeholder."""
    target = photo_path(product, supplier)
    if target.exists():
        target.unlink()
        return True
    return False
