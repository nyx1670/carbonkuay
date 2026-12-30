"""
Carbon Litmus — AI bill/receipt scanner.

A prototype of the SME data-collection idea from the team's planning
discussions: upload a photo of a utility bill or fuel receipt, and use
Claude's vision capability to extract the numbers a Scope 1/2 calculation
needs, instead of requiring the SME to type them in by hand.

Kept as its own module rather than folded into backend.py (the
adsorbent-screening calculator) or counterfactual_engine.py (the M&V
engine) — this is a distinct concern (AI-based extraction from an image),
and none of the other modules need to know it exists.

Requires the `anthropic` and `Pillow` packages:
    pip install anthropic Pillow

Needs an API key available either via Streamlit secrets
(.streamlit/secrets.toml -> ANTHROPIC_API_KEY = "sk-...") or the
ANTHROPIC_API_KEY environment variable.
"""

import base64
import io
import json
import os
from dataclasses import asdict, dataclass
from typing import Optional

from PIL import Image

# Sonnet reads messy phone photos (skew, glare, handwritten totals) more
# reliably than Haiku, which matters when a real number gets derived from
# the result. Worth revisiting for cost once accuracy on your actual bill
# formats (MEA/PEA electricity, diesel/LPG receipts) is validated -- swap
# in "claude-haiku-4-5-20251001" as the `model` argument to extract_bill_data.
DEFAULT_MODEL = "claude-sonnet-5"

# Claude downscales large images server-side anyway, but sending a
# reasonably sized image keeps upload time and input tokens down. 1568px on
# the long edge is comfortably past the point where extra resolution stops
# helping this kind of reading task.
MAX_DIMENSION_PX = 1568
MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8MB

EXTRACTION_PROMPT = """This image is a photo of a utility bill or fuel purchase receipt, most \
likely from a small business in Thailand (electricity bills are commonly from MEA or PEA; \
fuel receipts may be diesel, LPG, or similar).

Read the image carefully and extract the following fields. Respond with ONLY a single valid \
JSON object -- no markdown code fences, no commentary before or after -- matching exactly this \
schema:

{
  "bill_type": "electricity" | "fuel" | "other" | "unclear",
  "provider": string or null,
  "consumption_amount": number or null,
  "consumption_unit": string or null,
  "billing_period_start": "YYYY-MM-DD" or null,
  "billing_period_end": "YYYY-MM-DD" or null,
  "total_cost": number or null,
  "currency": string or null,
  "confidence": "high" | "medium" | "low",
  "notes": string
}

Guidance:
- For electricity bills, consumption_amount is the units actually consumed this billing period \
(kWh) -- not the meter reading, not the account number, not the amount due. If peak/off-peak \
(TOU) usage is billed as separate line items, sum them and note the breakdown in "notes".
- For fuel receipts, consumption_amount is the quantity purchased (liters for diesel/gasoline, \
kg for LPG).
- If a field genuinely isn't visible or legible, use null for that field rather than guessing.
- Set confidence to "low" if the image is blurry, cropped, or you had to infer any field.
- Use "notes" for anything a human reviewer should double-check (e.g. "billing period unclear", \
"two consumption line items summed", "handwritten total, may be inaccurate")."""


class BillScannerError(Exception):
    """Raised for any recoverable failure in the extraction pipeline --
    missing API key, oversized/corrupt image, an API error, or a response
    that couldn't be parsed as the expected structured fields. Callers
    (the Streamlit page) should catch this and show str(error) directly
    rather than a raw traceback -- the messages here are written for that.
    """


@dataclass
class BillExtraction:
    bill_type: str
    provider: Optional[str]
    consumption_amount: Optional[float]
    consumption_unit: Optional[str]
    billing_period_start: Optional[str]
    billing_period_end: Optional[str]
    total_cost: Optional[float]
    currency: Optional[str]
    confidence: str
    notes: str

    def to_dict(self) -> dict:
        return asdict(self)


def _get_api_key() -> str:
    # Streamlit secrets first (the normal deployed path), falling back to a
    # plain environment variable (handy for testing extract_bill_data
    # outside of Streamlit, e.g. from a notebook or a script).
    try:
        import streamlit as st

        if "ANTHROPIC_API_KEY" in st.secrets:
            return st.secrets["ANTHROPIC_API_KEY"]
    except Exception:
        pass

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise BillScannerError(
            "No Anthropic API key found. Add ANTHROPIC_API_KEY to "
            ".streamlit/secrets.toml, or set it as an environment variable, then restart the app."
        )
    return key


def _prepare_image(image_bytes: bytes) -> tuple:
    """Validate, downscale if needed, and base64-encode an uploaded image.
    Returns (base64_data, media_type). Raises BillScannerError on anything
    that isn't a readable image or is too large.
    """
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise BillScannerError(
            f"That image is {len(image_bytes) / 1e6:.1f}MB, over the "
            f"{MAX_UPLOAD_BYTES / 1e6:.0f}MB limit. Try a smaller photo or a lower camera resolution."
        )

    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
    except Exception as e:
        raise BillScannerError(f"Couldn't read that as an image: {e}") from e

    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    if max(img.size) > MAX_DIMENSION_PX:
        scale = MAX_DIMENSION_PX / max(img.size)
        new_size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        img = img.resize(new_size, Image.LANCZOS)

    buffer = io.BytesIO()
    img.convert("RGB").save(buffer, format="JPEG", quality=88)
    encoded = base64.standard_b64encode(buffer.getvalue()).decode("utf-8")
    return encoded, "image/jpeg"


def _parse_json_response(text: str) -> dict:
    """Claude is asked to return raw JSON, but strip a ```json fence
    defensively in case one shows up anyway (models do this fairly often
    even when told not to)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned[:4].lower() == "json":
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise BillScannerError(
            "The AI's response couldn't be read as structured data. Try a clearer, "
            "less cropped photo."
        ) from e


def extract_bill_data(image_bytes: bytes, model: str = DEFAULT_MODEL) -> BillExtraction:
    """Send an uploaded bill/receipt photo to Claude and return the
    extracted fields as a BillExtraction. Raises BillScannerError on any
    recoverable failure -- callers should catch that specifically.
    """
    try:
        import anthropic
    except ImportError as e:
        raise BillScannerError("The `anthropic` package isn't installed. Run: pip install anthropic") from e

    api_key = _get_api_key()
    encoded, media_type = _prepare_image(image_bytes)

    client = anthropic.Anthropic(api_key=api_key)
    try:
        response = client.messages.create(
            model=model,
            max_tokens=1024,
            messages=[
                {
                    "role": "user",
                    "content": [
                        # Image before text: Claude's own guidance is that
                        # image-then-text ordering performs best.
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": media_type, "data": encoded},
                        },
                        {"type": "text", "text": EXTRACTION_PROMPT},
                    ],
                }
            ],
        )
    except anthropic.APIError as e:
        raise BillScannerError(f"AI extraction failed: {e}") from e

    text_parts = [block.text for block in response.content if getattr(block, "type", None) == "text"]
    raw_text = "\n".join(text_parts).strip()
    if not raw_text:
        raise BillScannerError("The AI returned an empty response. Try again.")

    parsed = _parse_json_response(raw_text)

    return BillExtraction(
        bill_type=parsed.get("bill_type") or "unclear",
        provider=parsed.get("provider"),
        consumption_amount=parsed.get("consumption_amount"),
        consumption_unit=parsed.get("consumption_unit"),
        billing_period_start=parsed.get("billing_period_start"),
        billing_period_end=parsed.get("billing_period_end"),
        total_cost=parsed.get("total_cost"),
        currency=parsed.get("currency"),
        confidence=parsed.get("confidence") or "low",
        notes=parsed.get("notes") or "",
    )
