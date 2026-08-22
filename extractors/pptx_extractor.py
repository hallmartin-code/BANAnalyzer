"""PowerPoint pitch deck extraction built on python-pptx.

Captures slide titles, text frames, grouped shapes, tables, chart labels and
speaker notes.  Charts whose data cannot be read reliably are flagged for visual
review rather than guessed at.
"""

from __future__ import annotations

import logging
from pathlib import Path

from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pptx.enum.shapes import MSO_SHAPE_TYPE

from config import MAX_SLIDES, MIN_CHARS_FOR_TEXT_SLIDE
from extractors.pdf_extractor import ExtractionError
from models.deck import DeckDocument, ExtractionMethod, Slide
from utils.text_utils import normalize_whitespace

logger = logging.getLogger(__name__)


def _shape_text(shape) -> str:
    if not getattr(shape, "has_text_frame", False):
        return ""
    lines = []
    for para in shape.text_frame.paragraphs:
        text = "".join(run.text for run in para.runs) or para.text or ""
        if text.strip():
            lines.append(text.strip())
    return "\n".join(lines)


def _table_text(shape) -> str:
    rows: list[str] = []
    for row in shape.table.rows:
        cells = [normalize_whitespace(cell.text) for cell in row.cells]
        cells = [c for c in cells if c]
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _chart_text(shape) -> tuple[str, bool]:
    """Return readable chart labels and whether the chart needs a visual check."""
    try:
        chart = shape.chart
    except Exception:  # pragma: no cover - malformed chart part
        return "", True

    parts: list[str] = []
    reliable = False
    try:
        if chart.has_title and chart.chart_title.has_text_frame:
            title = normalize_whitespace(chart.chart_title.text_frame.text)
            if title:
                parts.append(f"Chart title: {title}")
    except Exception:
        pass

    try:
        categories = [str(c) for c in chart.plots[0].categories if c is not None]
        if categories:
            parts.append("Categories: " + ", ".join(categories[:24]))
            reliable = True
    except Exception:
        pass

    try:
        for series in chart.series:
            values = [v for v in series.values if v is not None]
            if values:
                rendered = ", ".join(
                    f"{v:g}" if isinstance(v, (int, float)) else str(v) for v in values[:24]
                )
                parts.append(f"Series {series.name or ''}: {rendered}".strip())
                reliable = True
    except Exception:
        pass

    return "\n".join(parts), not reliable


def _walk_shapes(shapes, slide: Slide) -> bool:
    """Add every shape's content to ``slide``; return True if a chart was unreadable."""
    chart_needs_review = False
    for shape in shapes:
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                chart_needs_review |= _walk_shapes(shape.shapes, slide)
                continue
            if getattr(shape, "has_table", False):
                slide.add(_table_text(shape), ExtractionMethod.PPTX_TABLE, kind="table")
                continue
            if getattr(shape, "has_chart", False):
                text, needs_review = _chart_text(shape)
                if text:
                    slide.add(text, ExtractionMethod.PPTX_CHART, kind="chart")
                chart_needs_review |= needs_review
                continue
            text = _shape_text(shape)
            if text and text != (slide.title or ""):
                slide.add(text, ExtractionMethod.PPTX_SHAPE)
        except Exception as exc:  # pragma: no cover - one bad shape must not stop us
            logger.debug("Skipping unreadable shape on slide %s: %s", slide.number, exc)
    return chart_needs_review


def extract_pptx(path: str | Path) -> DeckDocument:
    """Extract a ``.pptx`` deck into the normalized deck representation.

    Raises:
        ExtractionError: File missing, not a valid Open-XML package, or a legacy
            binary ``.ppt`` that python-pptx cannot read.
    """
    source = Path(path)
    if not source.is_file():
        raise ExtractionError(f"File not found: {source.name}")

    try:
        presentation = Presentation(str(source))
    except PackageNotFoundError as exc:
        hint = (
            "Legacy .ppt files must be saved as .pptx before analysis."
            if source.suffix.lower() == ".ppt"
            else "The file could not be read as a PowerPoint presentation."
        )
        raise ExtractionError(hint) from exc
    except Exception as exc:
        logger.exception("Failed to open presentation %s", source)
        raise ExtractionError(
            "This presentation could not be opened. It may be corrupted."
        ) from exc

    deck = DeckDocument(source_filename=source.name, source_format="pptx")
    core = presentation.core_properties
    deck.metadata = {
        key: value
        for key, value in {
            "title": core.title,
            "author": core.author,
            "subject": core.subject,
            "company": getattr(core, "company", None),
        }.items()
        if isinstance(value, str) and value.strip()
    }

    slides = list(presentation.slides)
    if not slides:
        raise ExtractionError("This presentation contains no slides.")
    if len(slides) > MAX_SLIDES:
        deck.warnings.append(
            f"Deck has {len(slides)} slides; only the first {MAX_SLIDES} were analysed."
        )

    for index, raw_slide in enumerate(slides[:MAX_SLIDES]):
        slide = Slide(number=index + 1)
        try:
            if raw_slide.shapes.title is not None:
                slide.title = normalize_whitespace(raw_slide.shapes.title.text) or None
        except Exception:  # pragma: no cover - layout without a title placeholder
            slide.title = None

        chart_needs_review = _walk_shapes(raw_slide.shapes, slide)

        try:
            if raw_slide.has_notes_slide:
                notes = normalize_whitespace(raw_slide.notes_slide.notes_text_frame.text)
                if notes:
                    slide.notes = notes
                    slide.add(notes, ExtractionMethod.PPTX_NOTES, kind="notes")
        except Exception as exc:  # pragma: no cover
            logger.debug("Notes unreadable on slide %s: %s", slide.number, exc)

        if chart_needs_review or slide.char_count < MIN_CHARS_FOR_TEXT_SLIDE:
            slide.needs_visual_review = True
        if chart_needs_review:
            deck.warnings.append(
                f"Slide {slide.number}: chart data could not be read; flagged for visual review."
            )

        deck.slides.append(slide)

    image_heavy = [s for s in deck.slides if s.needs_visual_review]
    if image_heavy:
        deck.warnings.append(
            f"{len(image_heavy)} of {deck.slide_count} slides contain little machine-readable "
            "text (slides "
            + ", ".join(str(s.number) for s in image_heavy[:12])
            + ")."
        )
    logger.info(
        "Extracted %s slides / %s characters from %s",
        deck.slide_count,
        deck.total_chars,
        source.name,
    )
    return deck
