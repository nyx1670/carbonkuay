"""
Generate placeholder product photos for Carbon Link.

Each file is a plain question mark on a soft background, named after the
product and supplier so the real photo can be dropped in later without
touching any code:

    assets/products/Nuts_Company_A.png
    assets/products/Copper_Mallets_Company_C.png

The page looks for that exact name, falls back to a shared "no photo" tile,
and never generates anything at runtime — so replacing a file is the whole
workflow.

Run:  python3 make_product_placeholders.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from auth import UserStore
from storage import Workspace

OUT_DIR = Path(__file__).parent / "assets" / "products"
SIZE = 600

# Soft, distinguishable tints so a wall of placeholders is still scannable.
PALETTE = [
    ("#E3F1EC", "#0F7C54"),
    ("#E3EAF3", "#3E5F86"),
    ("#F3EBE3", "#8A6A43"),
    ("#F0E3EC", "#80456F"),
    ("#E3F1EC", "#2F6E59"),
    ("#F1EEE0", "#7A7334"),
]


# Naming lives in product_photos so the page, the marketplace and this
# script cannot drift apart.
from product_photos import photo_name as placeholder_name  # noqa: E402


def _font(size: int):
    """A real TrueType font if the system has one, else Pillow's bitmap
    default. The default cannot be scaled, so the tile still renders -- just
    with a small question mark rather than a large one."""
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _tile(path: Path, label: str, index: int) -> None:
    background, ink = PALETTE[index % len(PALETTE)]
    image = Image.new("RGB", (SIZE, SIZE), background)
    draw = ImageDraw.Draw(image)

    mark = _font(260)
    draw.text((SIZE / 2, SIZE / 2 - 30), "?", font=mark, fill=ink, anchor="mm")

    # The filename on the tile, so it is obvious which file to replace.
    caption = _font(26)
    draw.text((SIZE / 2, SIZE - 56), label[:46], font=caption, fill=ink,
              anchor="mm")

    image.save(path, "PNG", optimize=True)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    workspace = Workspace()
    listings = workspace.marketplace_listings()

    # Name files after the COMPANY, not the login: "Nuts_Company_A.png" is
    # what someone searching for a photo will recognise.
    display = {u.username: u.display_name for u in UserStore().list_users()}

    wanted: list[tuple[str, str]] = []
    for row in listings:
        wanted.append((
            row["product_type"] or row["product_code"],
            display.get(row["owner"], row["owner"]),
        ))

    if not wanted:
        print("No listings yet. Run seed_demo_data.py first.")
        return 1

    written = 0
    for index, (product, supplier) in enumerate(sorted(set(wanted))):
        name = placeholder_name(product, supplier)
        path = OUT_DIR / name
        if path.exists():
            continue  # never overwrite a real photo someone dropped in
        _tile(path, name.replace(".png", ""), index)
        written += 1

    fallback = OUT_DIR / "_no_photo.png"
    if not fallback.exists():
        _tile(fallback, "no photo yet", 0)
        written += 1

    print(f"Wrote {written} placeholder(s) to {OUT_DIR}")
    print("Replace any file with a real photo of the same name — no code change.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
