"""Filesystem helpers: safe temporary handling of uploaded decks."""

from __future__ import annotations

import contextlib
import logging
import re
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

from config import MAX_UPLOAD_MB, OUTPUT_DIR, SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class UnsupportedFileError(ValueError):
    """Raised when an upload is not a PDF/PPT/PPTX or is too large."""


def safe_filename(name: str, fallback: str = "deck") -> str:
    """Strip path separators and unusual characters from an uploaded name."""
    base = Path(name or "").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._") or fallback
    return cleaned[:120]


def detect_format(path: str | Path) -> str:
    """Return ``pdf`` or ``pptx`` for a supported file, else raise."""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".pptx":
        return "pptx"
    if suffix == ".ppt":
        raise UnsupportedFileError(
            "Legacy .ppt files cannot be read. Open the deck in PowerPoint and use "
            "File > Save As > PowerPoint Presentation (.pptx), or export it as PDF."
        )
    raise UnsupportedFileError(
        f"Unsupported file type '{suffix or 'unknown'}'. "
        f"Supported types: {', '.join(SUPPORTED_EXTENSIONS)}."
    )


def validate_upload(name: str, size_bytes: int) -> None:
    """Validate an upload before it is written to disk."""
    detect_format(name)
    if size_bytes <= 0:
        raise UnsupportedFileError("The uploaded file is empty.")
    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    if size_bytes > max_bytes:
        raise UnsupportedFileError(
            f"File is {size_bytes / 1_048_576:.1f} MB; the limit is {MAX_UPLOAD_MB} MB."
        )


@contextlib.contextmanager
def temporary_deck(data: bytes, filename: str) -> Iterator[Path]:
    """Write ``data`` to a private temp directory, yielding the path.

    The directory (and the deck inside it) is deleted when the block exits, so
    uploaded decks are never persisted unless the caller explicitly copies them.
    """
    validate_upload(filename, len(data))
    tmpdir = Path(tempfile.mkdtemp(prefix="ban_deck_"))
    target = tmpdir / safe_filename(filename)
    try:
        target.write_bytes(data)
        yield target
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
        logger.debug("Removed temporary deck directory %s", tmpdir)


def ensure_output_dir(path: Path | None = None) -> Path:
    directory = path or OUTPUT_DIR
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def output_path_for(company_name: str, suffix: str = ".pdf", stamp: str | None = None) -> Path:
    """Build a tidy output path such as ``output/Acme_Robotics_BAN_Screen.pdf``."""
    slug = _SAFE_NAME_RE.sub("_", company_name.strip()) or "company"
    slug = slug.strip("_")[:60]
    name = f"{slug}_BAN_Screen"
    if stamp:
        name = f"{name}_{stamp}"
    return ensure_output_dir() / f"{name}{suffix}"
