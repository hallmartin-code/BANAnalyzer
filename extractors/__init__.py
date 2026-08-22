"""Deck extraction entry points."""

from __future__ import annotations

import logging
from pathlib import Path

from analysis.llm_provider import LLMProvider
from extractors.image_extractor import attach_pptx_images, enrich_with_vision
from extractors.pdf_extractor import ExtractionError, extract_pdf
from extractors.pptx_extractor import extract_pptx
from models.deck import DeckDocument
from utils.file_utils import detect_format

logger = logging.getLogger(__name__)

__all__ = [
    "ExtractionError",
    "extract_deck",
    "extract_pdf",
    "extract_pptx",
    "enrich_with_vision",
]


def extract_deck(
    path: str | Path,
    provider: LLMProvider | None = None,
    use_vision: bool = True,
) -> DeckDocument:
    """Extract any supported deck, optionally transcribing image-heavy slides.

    Args:
        path: Path to a ``.pdf``, ``.ppt`` or ``.pptx`` file.
        provider: Optional LLM provider used for the vision fallback.
        use_vision: Disable to keep extraction purely local/offline.

    Raises:
        ExtractionError: The deck cannot be read or contains no usable content.
    """
    source = Path(path)
    fmt = detect_format(source)

    deck = extract_pdf(source) if fmt == "pdf" else extract_pptx(source)

    if deck.is_effectively_empty and not any(s.needs_visual_review for s in deck.slides):
        raise ExtractionError(
            "No readable content was found in this deck."
        )

    if use_vision and provider is not None and provider.supports_vision:
        if fmt == "pptx":
            attach_pptx_images(deck, source)
        deck = enrich_with_vision(deck, provider)

    if deck.is_effectively_empty:
        raise ExtractionError(
            "This deck appears to be image-only and could not be transcribed. "
            "Provide a text-based PDF or configure a vision-capable model."
        )
    return deck
