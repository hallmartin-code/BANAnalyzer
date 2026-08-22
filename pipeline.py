"""Application service layer: upload bytes in, analysed report and PDF out.

Keeping this separate from ``app.py`` means the Streamlit interface contains no
business logic, and the same pipeline can be driven from a script or a test.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from analysis.ban_analyzer import AnalysisOutcome, UserOverrides, analyze_deck
from analysis.llm_provider import LLMProvider, NullProvider, build_provider
from config import AppConfig, load_config
from extractors import ExtractionError, extract_deck
from models.investment_report import InvestmentReport
from notifications.email_notifier import EmailResult, build_notifier
from pdf.pdf_generator import PDFGenerationError, PDFResult, generate_pdf
from utils.file_utils import (
    UnsupportedFileError,
    ensure_output_dir,
    safe_filename,
    temporary_deck,
)

logger = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    """User-facing pipeline failure (message is safe to display)."""


@dataclass
class RunOptions:
    """Switches the UI exposes for a run."""

    use_llm: bool = True
    use_vision: bool = True
    provider_name: str | None = None
    send_email: bool | None = None  # None = follow the BAN_EMAIL_AUTOSEND setting


def make_provider(config: AppConfig, options: RunOptions) -> LLMProvider:
    """Build the provider for this run, honouring the 'offline' switch."""
    if not options.use_llm:
        return NullProvider()
    return build_provider(config, options.provider_name)


def analyze_upload(
    data: bytes,
    filename: str,
    overrides: UserOverrides | None = None,
    options: RunOptions | None = None,
    config: AppConfig | None = None,
) -> AnalysisOutcome:
    """Extract and analyse an uploaded deck.

    The deck is written to a temporary directory that is deleted before this
    function returns; nothing is persisted unless ``BAN_PERSIST_UPLOADS=1``.

    Raises:
        PipelineError: The upload is unsupported, unreadable, or empty.
    """
    options = options or RunOptions()
    config = config or load_config()
    provider = make_provider(config, options)

    try:
        with temporary_deck(data, filename) as deck_path:
            deck = extract_deck(deck_path, provider=provider, use_vision=options.use_vision)
            if config.persist_uploads:
                kept = ensure_output_dir() / safe_filename(filename)
                kept.write_bytes(data)
                logger.info("Persisted upload to %s (BAN_PERSIST_UPLOADS=1)", kept)
    except UnsupportedFileError as exc:
        raise PipelineError(str(exc)) from exc
    except ExtractionError as exc:
        raise PipelineError(str(exc)) from exc
    except Exception as exc:  # pragma: no cover - unexpected extraction failure
        logger.exception("Extraction failed for %s", filename)
        raise PipelineError(
            "The deck could not be read. Please check the file and try again."
        ) from exc

    outcome = analyze_deck(deck, provider=provider, overrides=overrides)
    outcome.report.investor_network = (
        overrides.investor_network
        if overrides and overrides.investor_network
        else config.investor_network
    )
    return outcome


def render_report(report: InvestmentReport, output_path: str | Path | None = None) -> PDFResult:
    """Render the one-page PDF.

    Raises:
        PipelineError: Rendering failed or produced more than one page.
    """
    try:
        return generate_pdf(report, output_path)
    except PDFGenerationError as exc:
        raise PipelineError(str(exc)) from exc
    except Exception as exc:  # pragma: no cover - unexpected renderer failure
        logger.exception("Unexpected PDF failure")
        raise PipelineError("The PDF could not be generated.") from exc


def email_report(
    outcome: AnalysisOutcome,
    pdf_path: str | Path | None = None,
    config: AppConfig | None = None,
    transport=None,
) -> EmailResult | None:
    """Email a completed report to the configured recipients.

    Returns ``None`` when email is not configured. Delivery failures come back as
    an :class:`EmailResult` with ``ok=False`` -- a notification problem must never
    cost the analyst the analysis or the PDF that were already produced.
    """
    notifier = build_notifier(config or load_config(), transport=transport)
    if notifier is None:
        return None
    return notifier.send_report(outcome, pdf_path)


def should_send_email(options: RunOptions, config: AppConfig | None = None) -> bool:
    """Whether this run should email its result."""
    config = config or load_config()
    if not config.email_enabled:
        return False
    if options.send_email is None:
        return config.email_autosend
    return options.send_email


def analyze_file(
    path: str | Path,
    overrides: UserOverrides | None = None,
    options: RunOptions | None = None,
) -> AnalysisOutcome:
    """Convenience wrapper for analysing a deck already on disk."""
    source = Path(path)
    try:
        data = source.read_bytes()
    except OSError as exc:
        raise PipelineError(f"Could not read {source.name}.") from exc
    return analyze_upload(data, source.name, overrides=overrides, options=options)
