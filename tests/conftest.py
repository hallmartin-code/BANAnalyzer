"""Shared fixtures: synthetic decks and pre-built reports."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis.ban_analyzer import analyze_deck  # noqa: E402
from extractors import extract_deck  # noqa: E402
from models.deck import DeckDocument, ExtractionMethod, Slide  # noqa: E402
from samples.make_sample_decks import (  # noqa: E402
    build_blank_pptx,
    build_image_only_pdf,
    build_sample_pdf,
    build_sample_pptx,
)


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_sample_pdf(tmp_path_factory.mktemp("decks") / "sample_deck.pdf")


@pytest.fixture(scope="session")
def sample_pptx(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_sample_pptx(tmp_path_factory.mktemp("decks") / "sample_deck.pptx")


@pytest.fixture(scope="session")
def blank_pptx(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_blank_pptx(tmp_path_factory.mktemp("decks") / "blank.pptx")


@pytest.fixture(scope="session")
def image_only_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_image_only_pdf(tmp_path_factory.mktemp("decks") / "images.pdf")


@pytest.fixture(scope="session")
def sample_deck(sample_pdf: Path) -> DeckDocument:
    return extract_deck(sample_pdf, use_vision=False)


@pytest.fixture(scope="session")
def sample_report(sample_deck: DeckDocument):
    """Rule-based report for the rich sample deck (no API call)."""
    return analyze_deck(sample_deck).report


def make_deck(slides: list[tuple[str, str]], name: str = "test.pdf") -> DeckDocument:
    """Build a deck in memory from ``(title, body)`` pairs."""
    deck = DeckDocument(source_filename=name, source_format="pdf")
    for index, (title, body) in enumerate(slides, start=1):
        slide = Slide(number=index, title=title)
        slide.add(body, ExtractionMethod.PDF_TEXT)
        deck.slides.append(slide)
    return deck


@pytest.fixture
def deck_factory():
    return make_deck
