"""Vision fallback for image-heavy slides.

When a slide carries almost no machine-readable text, we rasterise it and ask a
multimodal model to transcribe *only what is legibly printed on the slide*.  The
transcription is stored as a ``VISION`` block tagged with the slide number, so
anything derived from it stays traceable and is treated as lower confidence.

If no vision-capable provider is configured, slides are simply left flagged for
manual visual review -- nothing is invented.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from config import MAX_VISION_SLIDES, MIN_CHARS_FOR_TEXT_SLIDE, RASTER_DPI
from analysis.llm_provider import LLMError, LLMProvider
from models.deck import DeckDocument, ExtractionMethod, Slide

logger = logging.getLogger(__name__)

VISION_PROMPT = (
    "You are transcribing a single slide from a startup investor pitch deck.\n"
    "Transcribe ONLY text and figures that are actually legible in the image: headline, "
    "body copy, chart axis labels, data labels, and table values.\n"
    "Rules:\n"
    "- Do not infer, complete, or estimate any number you cannot read.\n"
    "- If a chart has no readable values, write 'CHART: values not legible' and describe only "
    "the axis labels you can read.\n"
    "- Do not add commentary, analysis, or context from outside the image.\n"
    "- If the slide is essentially decorative, reply exactly: NO READABLE CONTENT."
)

NO_CONTENT_MARKER = "NO READABLE CONTENT"


def _soffice_binary() -> str | None:
    """Locate LibreOffice, which is how we rasterise PPTX slides when present."""
    for candidate in ("soffice", "soffice.exe", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    for guess in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        Path("/usr/bin/soffice"),
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    ):
        if guess.is_file():
            return str(guess)
    return None


def render_pptx_slides(path: str | Path, dpi: int = RASTER_DPI) -> dict[int, bytes]:
    """Rasterise PPTX slides to PNG via LibreOffice, if it is installed.

    Returns an empty mapping when LibreOffice is unavailable or conversion fails;
    callers must treat that as "no images", not as an error.
    """
    binary = _soffice_binary()
    if not binary:
        logger.info("LibreOffice not found; PPTX slides will not be rasterised.")
        return {}

    source = Path(path)
    with tempfile.TemporaryDirectory(prefix="ban_render_") as tmp:
        try:
            subprocess.run(
                [binary, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(source)],
                check=True,
                capture_output=True,
                timeout=180,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            logger.warning("LibreOffice conversion failed: %s", exc)
            return {}

        pdfs = list(Path(tmp).glob("*.pdf"))
        if not pdfs:
            return {}
        try:
            import pymupdf

            images: dict[int, bytes] = {}
            with pymupdf.open(str(pdfs[0])) as doc:
                for index, page in enumerate(doc):
                    images[index + 1] = page.get_pixmap(dpi=dpi).tobytes("png")
            return images
        except Exception as exc:  # pragma: no cover - rendering is best effort
            logger.warning("Rasterising converted PPTX failed: %s", exc)
            return {}


def attach_pptx_images(deck: DeckDocument, path: str | Path) -> None:
    """Attach rendered PNGs to slides that need visual review (best effort)."""
    targets = [s for s in deck.slides if s.needs_visual_review]
    if not targets:
        return
    images = render_pptx_slides(path)
    if not images:
        return
    for slide in targets:
        png = images.get(slide.number)
        if png:
            slide.image_png = png


def _transcribe(provider: LLMProvider, slide: Slide) -> str | None:
    if not slide.image_png:
        return None
    try:
        text = provider.describe_images(
            f"{VISION_PROMPT}\n\nThis is slide {slide.number} of the deck.",
            [slide.image_png],
        )
    except LLMError as exc:
        logger.warning("Vision extraction failed on slide %s: %s", slide.number, exc)
        return None
    text = (text or "").strip()
    if not text or NO_CONTENT_MARKER in text.upper():
        return None
    return text


def enrich_with_vision(
    deck: DeckDocument,
    provider: LLMProvider,
    max_slides: int = MAX_VISION_SLIDES,
    min_chars: int = MIN_CHARS_FOR_TEXT_SLIDE,
) -> DeckDocument:
    """Transcribe image-heavy slides in place using a vision-capable provider.

    Slides that are successfully transcribed keep ``needs_visual_review = True``
    only if the transcription itself was thin, so the UI can still surface them.
    """
    if not provider.supports_vision:
        deck.warnings.append(
            "No vision-capable model configured: image-only slides were not transcribed."
        )
        return deck

    candidates = [s for s in deck.image_heavy_slides(min_chars) if s.image_png][:max_slides]
    if not candidates:
        return deck

    transcribed = 0
    for slide in candidates:
        text = _transcribe(provider, slide)
        if not text:
            continue
        slide.add(text, ExtractionMethod.VISION, kind="vision")
        transcribed += 1
        if slide.char_count >= min_chars:
            slide.needs_visual_review = False

    if transcribed:
        deck.warnings.append(
            f"{transcribed} image-heavy slide(s) were transcribed by the vision model; "
            "facts sourced from them are marked lower confidence."
        )
    logger.info("Vision transcription completed for %s slide(s)", transcribed)
    return deck
