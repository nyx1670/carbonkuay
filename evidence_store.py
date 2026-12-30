"""
Bills and receipts kept with a month.

Files live under the workspace's data folder, per user and month. They are
stored and listed, not read or checked: attaching one supports a figure, it
does not verify it.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import time
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
# Extension -> how such a file really begins.
KINDS = {".pdf": (b"%PDF",), ".png": (b"\x89PNG",),
         ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",)}


class EvidenceError(ValueError):
    pass


def _part(text: str) -> str:
    """A safe single folder name."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(text))
    if not cleaned.strip("_"):
        raise EvidenceError("That name cannot be used.")
    return cleaned


def _owner(user: str) -> str:
    """One folder per user: 'a.b' and 'a_b' must not share, and a name in
    Thai or Japanese letters must still work."""
    if re.fullmatch(r"[A-Za-z0-9_-]+", user):
        return user
    digest = hashlib.sha256(user.encode("utf-8")).hexdigest()[:12]
    return re.sub(r"[^A-Za-z0-9_-]", "_", user) + "~" + digest


def folder(workspace, user: str, period: str) -> Path:
    return workspace.data_dir / "evidence" / _owner(str(user)) / _part(period)


def safe_name(name: str) -> str:
    base = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    # \w keeps Thai and Japanese letters; separators and dots up front go.
    base = re.sub(r"[^\w .()-]", "_", base).lstrip(". ")
    if not base:
        raise EvidenceError("That file name cannot be used.")
    stem, dot, ext = base.rpartition(".")
    return (stem[:80] + dot + ext) if dot else base[:80]


def save(workspace, user: str, period: str, name: str, data: bytes) -> str:
    name = safe_name(name)
    starts = KINDS.get(Path(name).suffix.lower())
    if not starts:
        raise EvidenceError("Attach a PDF, PNG or JPG file.")
    if len(data) > MAX_BYTES:
        raise EvidenceError(f"The file is over {MAX_BYTES // 1024 // 1024} MB.")
    if not data.startswith(starts):
        raise EvidenceError(f"{name} is not really a {Path(name).suffix[1:]} file.")
    target = folder(workspace, user, period)
    target.mkdir(parents=True, exist_ok=True)
    # Phones call every photo image.jpg: never write over a different file.
    stem, suffix, number = Path(name).stem, Path(name).suffix, 1
    while (target / name).exists() and (target / name).read_bytes() != data:
        number += 1
        name = f"{stem} ({number}){suffix}"
    (target / name).write_bytes(data)
    return name


def listing(workspace, user: str, period: str) -> list[dict]:
    target = folder(workspace, user, period)
    if not target.exists():
        return []
    return [{"name": p.name, "size": p.stat().st_size,
             "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in sorted(target.iterdir()) if p.is_file()]


def read(workspace, user: str, period: str, name: str) -> bytes:
    return (folder(workspace, user, period) / safe_name(name)).read_bytes()


def delete(workspace, user: str, period: str, name: str) -> None:
    (folder(workspace, user, period) / safe_name(name)).unlink(missing_ok=True)


def delete_month(workspace, user: str, period: str) -> None:
    target = folder(workspace, user, period)
    if target.exists():
        # Moved aside first: a file open elsewhere then stops the whole delete,
        # instead of half of it, and nothing is left for a re-entered month.
        aside = target.with_name(f"{target.name}.deleted-{time.time_ns()}")
        target.rename(aside)
        shutil.rmtree(aside, ignore_errors=True)
