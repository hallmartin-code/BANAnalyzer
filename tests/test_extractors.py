"""Extraction tests: PDF, PPTX, blank, image-heavy, and failure modes."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from config import MIN_CHARS_FOR_TEXT_SLIDE
from extractors import ExtractionError, extract_deck
from extractors.pdf_extractor import extract_pdf, render_page_png
from extractors.pptx_extractor import extract_pptx
from models.deck import ExtractionMethod
from utils.file_utils import UnsupportedFileError, detect_format, temporary_deck


class TestPdfExtraction:
    def test_extracts_every_page_with_numbers(self, sample_pdf: Path) -> None:
        deck = extract_pdf(sample_pdf)
        assert deck.slide_count == 11
        assert [s.number for s in deck.slides] == list(range(1, 12))
        assert deck.source_format == "pdf"

    def test_preserves_slide_provenance(self, sample_pdf: Path) -> None:
        deck = extract_pdf(sample_pdf)
        traction = deck.slide(4)
        assert traction is not None
        assert "1.4M ARR" in traction.text
        assert traction.label == "Slide 4"

    def test_context_is_slide_numbered(self, sample_pdf: Path) -> None:
        context = extract_pdf(sample_pdf).as_context()
        assert "--- Slide 1" in context and "--- Slide 11" in context

    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ExtractionError, match="File not found"):
            extract_pdf(tmp_path / "nope.pdf")

    def test_corrupt_pdf(self, tmp_path: Path) -> None:
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"%PDF-1.4 this is not really a pdf")
        with pytest.raises(ExtractionError):
            extract_pdf(broken)

    def test_password_protected_pdf(self, tmp_path: Path, sample_pdf: Path) -> None:
        locked = tmp_path / "locked.pdf"
        with pymupdf.open(str(sample_pdf)) as doc:
            doc.save(
                str(locked),
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                owner_pw="owner",
                user_pw="user",
            )
        with pytest.raises(ExtractionError, match="password"):
            extract_pdf(locked)

    def test_render_page_png(self, sample_pdf: Path) -> None:
        png = render_page_png(sample_pdf, 1)
        assert png is not None and png[:4] == b"\x89PNG"


class TestPptxExtraction:
    def test_extracts_titles_tables_and_notes(self, sample_pptx: Path) -> None:
        deck = extract_pptx(sample_pptx)
        assert deck.slide_count == 11
        assert deck.slide(1).title == "Helio Grid Systems"
        traction = deck.slide(4)
        methods = {block.method for block in traction.blocks}
        assert ExtractionMethod.PPTX_TABLE in methods
        assert ExtractionMethod.PPTX_NOTES in methods
        assert traction.notes and "Speaker notes" in traction.notes

    def test_blank_presentation_has_no_usable_text(self, blank_pptx: Path) -> None:
        deck = extract_pptx(blank_pptx)
        assert deck.is_effectively_empty
        assert all(s.needs_visual_review for s in deck.slides)

    def test_blank_presentation_raises_via_dispatcher(self, blank_pptx: Path) -> None:
        with pytest.raises(ExtractionError, match="image-only|readable"):
            extract_deck(blank_pptx, use_vision=False)

    def test_invalid_package(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.pptx"
        bad.write_bytes(b"not a zip package at all")
        with pytest.raises(ExtractionError):
            extract_pptx(bad)

    def test_legacy_ppt_message(self, tmp_path: Path) -> None:
        legacy = tmp_path / "legacy.ppt"
        legacy.write_bytes(b"\xd0\xcf\x11\xe0legacy binary powerpoint")
        with pytest.raises(ExtractionError, match=".pptx"):
            extract_pptx(legacy)


class TestImageHeavyDecks:
    def test_flags_pages_without_text(self, image_only_pdf: Path) -> None:
        deck = extract_pdf(image_only_pdf)
        assert all(s.needs_visual_review for s in deck.slides)
        assert all(s.char_count < MIN_CHARS_FOR_TEXT_SLIDE for s in deck.slides)
        assert any("machine-readable" in w for w in deck.warnings)

    def test_pages_are_rasterised_for_vision(self, image_only_pdf: Path) -> None:
        deck = extract_pdf(image_only_pdf, include_images=True)
        assert all(s.image_png for s in deck.slides)

    def test_dispatcher_refuses_without_vision(self, image_only_pdf: Path) -> None:
        with pytest.raises(ExtractionError, match="image-only"):
            extract_deck(image_only_pdf, use_vision=False)


class TestFileHandling:
    @pytest.mark.parametrize(
        "name,expected", [("a.pdf", "pdf"), ("b.pptx", "pptx"), ("c.PPTX", "pptx")]
    )
    def test_detect_format(self, name: str, expected: str) -> None:
        assert detect_format(name) == expected

    def test_legacy_ppt_is_refused_with_instructions(self) -> None:
        # The upload box no longer offers .ppt; a renamed file still gets told how to fix it.
        with pytest.raises(UnsupportedFileError, match="Save As"):
            detect_format("c.PPT")

    def test_rejects_unsupported_type(self) -> None:
        with pytest.raises(UnsupportedFileError):
            detect_format("notes.docx")

    def test_temporary_deck_is_deleted(self, sample_pdf: Path) -> None:
        data = sample_pdf.read_bytes()
        with temporary_deck(data, "deck.pdf") as path:
            assert path.is_file()
            parent = path.parent
        assert not parent.exists()

    def test_empty_upload_rejected(self) -> None:
        with pytest.raises(UnsupportedFileError, match="empty"):
            with temporary_deck(b"", "deck.pdf"):
                pass


def test_pdf_and_pptx_agree_on_key_facts(sample_pdf: Path, sample_pptx: Path) -> None:
    """The same deck in two formats must yield the same anchors."""
    from analysis.company_parser import parse_company

    pdf_fields = parse_company(extract_pdf(sample_pdf))
    pptx_fields = parse_company(extract_pptx(sample_pptx))
    for key in ("raise_amount", "valuation", "revenue", "customers", "tam"):
        assert pdf_fields[key].value == pptx_fields[key].value
