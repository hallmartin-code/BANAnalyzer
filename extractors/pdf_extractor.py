"""PDF pitch deck extraction built on PyMuPDF.

Produces a :class:`~models.deck.DeckDocument` in which every block of text keeps
the page number it came from, which is what makes the report's ``Slide N``
citations trustworthy.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pymupdf  # PyMuPDF

from config import MAX_SLIDES, MIN_CHARS_FOR_TEXT_SLIDE, RASTER_DPI
from models.deck import DeckDocument, ExtractionMethod, Slide
from utils.text_utils import clean_lines, normalize_whitespace

logger = logging.getLogger(__name__)


class ExtractionError(RuntimeError):
    """Raised for unreadable, encrypted, or corrupt source documents."""


def _page_title(text: str) -> str | None:
    """First short line of a page, used as a slide title."""
    for line in clean_lines(text)[:3]:
        if 2 <= len(line) <= 90:
            return line
    return None


def _extract_tables(page: "pymupdf.Page") -> list[str]:
    """Render detected tables as pipe-delimited text (best effort)."""
    rendered: list[str] = []
    try:
        finder = page.find_tables()
    except Exception as exc:  # pragma: no cover - depends on MuPDF build
        logger.debug("Table detection unavailable on page %s: %s", page.number, exc)
        return rendered

    for table in getattr(finder, "tables", []) or []:
        try:
            rows = table.extract()
        except Exception:  # pragma: no cover - malformed table
            continue
        lines = []
        for row in rows:
            cells = [normalize_whitespace(str(c)) for c in row if c is not None]
            cells = [c for c in cells if c]
            if cells:
                lines.append(" | ".join(cells))
        if lines:
            rendered.append("\n".join(lines))
    return rendered


def render_page_png(path: str | Path, page_number: int, dpi: int = RASTER_DPI) -> bytes | None:
    """Rasterise a single 1-based page to PNG bytes (for vision fallback)."""
    try:
        with pymupdf.open(str(path)) as doc:
            page = doc[page_number - 1]
            pix = page.get_pixmap(dpi=dpi)
            return pix.tobytes("png")
    except Exception as exc:  # pragma: no cover - rendering is best effort
        logger.warning("Could not rasterise page %s: %s", page_number, exc)
        return None


def extract_pdf(path: str | Path, include_images: bool = True) -> DeckDocument:
    """Extract a PDF deck into the normalized deck representation.

    Args:
        path: Location of the PDF file.
        include_images: Rasterise text-poor pages so the vision extractor can
            look at them later.

    Raises:
        ExtractionError: The file is missing, encrypted, or not a valid PDF.
    """
    source = Path(path)
    if not source.is_file():
        raise ExtractionError(f"File not found: {source.name}")

    try:
        doc = pymupdf.open(str(source))
    except Exception as exc:
        logger.exception("Failed to open PDF %s", source)
        raise ExtractionError(
            "This PDF could not be opened. It may be corrupted or not a real PDF."
        ) from exc

    deck = DeckDocument(source_filename=source.name, source_format="pdf")
    try:
        if doc.needs_pass:
            raise ExtractionError(
                "This PDF is password protected. Please supply an unlocked copy."
            )

        deck.metadata = {
            k: v for k, v in (doc.metadata or {}).items() if isinstance(v, str) and v.strip()
        }
        deck.metadata["page_count"] = doc.page_count

        if doc.page_count == 0:
            raise ExtractionError("This PDF has no pages.")
        if doc.page_count > MAX_SLIDES:
            deck.warnings.append(
                f"Deck has {doc.page_count} pages; only the first {MAX_SLIDES} were analysed."
            )

        for index, page in enumerate(doc):
            if index >= MAX_SLIDES:
                break
            number = index + 1
            slide = Slide(number=number)

            raw_text = ""
            try:
                raw_text = page.get_text("text") or ""
            except Exception as exc:  # pragma: no cover - damaged page
                logger.warning("Text extraction failed on page %s: %s", number, exc)
                deck.warnings.append(f"Page {number}: text extraction failed.")

            text = normalize_whitespace(raw_text)
            if text:
                slide.title = _page_title(text)
                body = text
                if slide.title and body.startswith(slide.title):
                    body = body[len(slide.title) :].strip()
                if body:
                    slide.add(body, ExtractionMethod.PDF_TEXT)

            for table in _extract_tables(page):
                slide.add(table, ExtractionMethod.PDF_TABLE, kind="table")

            if slide.char_count < MIN_CHARS_FOR_TEXT_SLIDE:
                slide.needs_visual_review = True
                if include_images:
                    try:
                        slide.image_png = page.get_pixmap(dpi=RASTER_DPI).tobytes("png")
                    except Exception as exc:  # pragma: no cover
                        logger.debug("Could not rasterise page %s: %s", number, exc)

            deck.slides.append(slide)
    finally:
        doc.close()

    image_heavy = [s for s in deck.slides if s.needs_visual_review]
    if image_heavy:
        deck.warnings.append(
            f"{len(image_heavy)} of {deck.slide_count} pages contain little machine-readable "
            "text (pages "
            + ", ".join(str(s.number) for s in image_heavy[:12])
            + ")."
        )
    logger.info(
        "Extracted %s pages / %s characters from %s",
        deck.slide_count,
        deck.total_chars,
        source.name,
    )
    return deck
