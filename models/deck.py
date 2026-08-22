"""Normalized representation of an extracted pitch deck.

Extractors for PDF and PowerPoint both produce a :class:`DeckDocument` so that
everything downstream (analysis, evidence tracking, the UI) is format agnostic.
Every unit of text keeps the slide/page number it came from -- that number is
what makes source traceability possible.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ExtractionMethod(str, Enum):
    """How a piece of text made it into the deck representation."""

    PDF_TEXT = "pdf_text"
    PDF_TABLE = "pdf_table"
    PPTX_SHAPE = "pptx_shape"
    PPTX_TABLE = "pptx_table"
    PPTX_NOTES = "pptx_notes"
    PPTX_CHART = "pptx_chart"
    VISION = "vision"


class SlideBlock(BaseModel):
    """A single text block on a slide, tagged with its extraction method."""

    text: str
    method: ExtractionMethod = ExtractionMethod.PDF_TEXT
    kind: str = "body"  # body | title | table | notes | chart | vision

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return self.text


class Slide(BaseModel):
    """One page (PDF) or one slide (PowerPoint)."""

    number: int = Field(..., ge=1, description="1-based slide/page number")
    title: str | None = None
    blocks: list[SlideBlock] = Field(default_factory=list)
    notes: str | None = None
    needs_visual_review: bool = False
    image_png: bytes | None = Field(default=None, exclude=True, repr=False)

    model_config = {"arbitrary_types_allowed": True}

    @property
    def label(self) -> str:
        """Human readable citation label, e.g. ``Slide 14``."""
        return f"Slide {self.number}"

    @property
    def text(self) -> str:
        """All blocks joined with newlines."""
        parts: list[str] = []
        if self.title:
            parts.append(self.title)
        parts.extend(b.text for b in self.blocks if b.text.strip())
        return "\n".join(parts).strip()

    @property
    def char_count(self) -> int:
        return len(self.text)

    def add(self, text: str, method: ExtractionMethod, kind: str = "body") -> None:
        cleaned = (text or "").strip()
        if cleaned:
            self.blocks.append(SlideBlock(text=cleaned, method=method, kind=kind))


class DeckDocument(BaseModel):
    """A whole deck: ordered slides plus file-level metadata."""

    source_filename: str
    source_format: str  # pdf | pptx
    slides: list[Slide] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    @property
    def slide_count(self) -> int:
        return len(self.slides)

    @property
    def total_chars(self) -> int:
        return sum(s.char_count for s in self.slides)

    @property
    def is_effectively_empty(self) -> bool:
        """True when there is not enough text to analyse anything meaningfully."""
        return self.total_chars < 120

    def image_heavy_slides(self, min_chars: int) -> list[Slide]:
        """Slides whose machine readable text falls below ``min_chars``."""
        return [s for s in self.slides if s.char_count < min_chars]

    def slide(self, number: int) -> Slide | None:
        for s in self.slides:
            if s.number == number:
                return s
        return None

    def as_context(self, max_chars: int | None = None) -> str:
        """Flatten the deck into a slide-numbered transcript for the LLM."""
        chunks: list[str] = []
        for s in self.slides:
            header = f"--- {s.label}"
            if s.title:
                header += f": {s.title}"
            header += " ---"
            body = "\n".join(b.text for b in s.blocks if b.text.strip())
            if s.notes:
                body += f"\n[Speaker notes] {s.notes}"
            if not body.strip():
                body = "[no machine-readable text on this slide]"
            chunks.append(f"{header}\n{body}")
        text = "\n\n".join(chunks)
        if max_chars is not None and len(text) > max_chars:
            text = text[:max_chars] + "\n\n[context truncated]"
        return text
