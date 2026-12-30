"""Central configuration for the BAN pitch deck analyzer.

All runtime configuration is environment driven.  Nothing here may contain a
credential: API keys are read from the process environment (optionally seeded
from a local ``.env`` file which is git-ignored).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
BASE_DIR: Final[Path] = Path(__file__).resolve().parent
TEMPLATE_DIR: Final[Path] = BASE_DIR / "templates"
OUTPUT_DIR: Final[Path] = BASE_DIR / "output"
LOG_DIR: Final[Path] = BASE_DIR / "logs"

# PyMuPDF writes advisory notices straight to the console; route them to the log
# file instead so end users never see library chatter.  Must be set before
# PyMuPDF is imported anywhere in the process.
LOG_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("PYMUPDF_MESSAGE", f"path:{LOG_DIR / 'pymupdf.log'}")
os.environ.setdefault("PYMUPDF_SUGGEST_LAYOUT_ANALYZER", "0")

# --------------------------------------------------------------------------
# Upload / extraction limits
# --------------------------------------------------------------------------
#: Legacy binary .ppt is not offered: python-pptx cannot read it (save as .pptx first).
SUPPORTED_EXTENSIONS: Final[tuple[str, ...]] = (".pdf", ".pptx")
MAX_UPLOAD_MB: Final[int] = int(os.getenv("BAN_MAX_UPLOAD_MB", "40"))
MAX_SLIDES: Final[int] = int(os.getenv("BAN_MAX_SLIDES", "120"))

#: A slide with fewer characters than this is considered "image heavy" and is a
#: candidate for multimodal (vision) extraction.
MIN_CHARS_FOR_TEXT_SLIDE: Final[int] = int(os.getenv("BAN_MIN_SLIDE_CHARS", "60"))

#: Resolution used when rasterising a page/slide for the vision model.
RASTER_DPI: Final[int] = int(os.getenv("BAN_RASTER_DPI", "110"))

#: Hard cap on how many image-heavy slides get sent to the vision model.
MAX_VISION_SLIDES: Final[int] = int(os.getenv("BAN_MAX_VISION_SLIDES", "8"))

# --------------------------------------------------------------------------
# LLM configuration
# --------------------------------------------------------------------------
DEFAULT_ANTHROPIC_MODEL: Final[str] = os.getenv("BAN_ANTHROPIC_MODEL", "claude-opus-5-5")
DEFAULT_OPENAI_MODEL: Final[str] = os.getenv("BAN_OPENAI_MODEL", "gpt-4o")

#: Output ceiling per request. On current Claude models thinking is always on and
#: its tokens count against this limit, so it must leave room for the reasoning
#: *and* the full JSON report. 12,000 was too small: the answer was cut off and
#: the tail of the JSON (scores, risks, questions...) went missing. Requests are
#: streamed, so a large ceiling does not hit HTTP timeouts.
LLM_MAX_TOKENS: Final[int] = int(os.getenv("BAN_LLM_MAX_TOKENS", "64000"))

#: Reasoning effort for Claude (low | medium | high | xhigh | max). Claude Opus 5.5
#: defaults to "medium" when this is omitted; screening is judgement-heavy work.
LLM_EFFORT: Final[str] = os.getenv("BAN_LLM_EFFORT", "high")

#: Retry a Claude refusal on another model server-side ("default" routing).
#: Set to 0 to disable, e.g. on a platform that does not offer fallbacks.
LLM_REFUSAL_FALLBACK: Final[bool] = os.getenv("BAN_LLM_REFUSAL_FALLBACK", "1") == "1"

#: Sampling temperature. Applied to OpenAI only -- current Claude models reject
#: sampling parameters, so the Anthropic path sends none.
LLM_TEMPERATURE: Final[float] = float(os.getenv("BAN_LLM_TEMPERATURE", "0.0"))
LLM_TIMEOUT_SECONDS: Final[float] = float(os.getenv("BAN_LLM_TIMEOUT", "600"))

#: How many characters of deck text are handed to the model.
MAX_CONTEXT_CHARS: Final[int] = int(os.getenv("BAN_MAX_CONTEXT_CHARS", "120000"))

# --------------------------------------------------------------------------
# Product defaults
# --------------------------------------------------------------------------
DEFAULT_INVESTOR_NETWORK: Final[str] = "Baylor Angel Network"
NOT_STATED: Final[str] = "Not stated"

#: When true, uploaded decks are copied into ``OUTPUT_DIR``; otherwise they only
#: ever exist inside a temporary directory that is removed after processing.
PERSIST_UPLOADS: Final[bool] = os.getenv("BAN_PERSIST_UPLOADS", "0") == "1"

# --------------------------------------------------------------------------
# Email notifications (Resend)
# --------------------------------------------------------------------------
#: Sender address. The domain must be verified in the Resend account.
DEFAULT_EMAIL_FROM: Final[str] = os.getenv(
    "BAN_EMAIL_FROM", "BAN Analyzer <reports@tencapital.group>"
)

#: Comma-separated recipient list.
DEFAULT_EMAIL_TO: Final[str] = os.getenv("BAN_EMAIL_TO", "Info@tencapital.group")

#: Send automatically after every successful report generation.
EMAIL_AUTOSEND: Final[bool] = os.getenv("BAN_EMAIL_AUTOSEND", "1") == "1"

#: Attach the one-page PDF to the notification.
EMAIL_ATTACH_PDF: Final[bool] = os.getenv("BAN_EMAIL_ATTACH_PDF", "1") == "1"

EMAIL_SUBJECT_PREFIX: Final[str] = os.getenv("BAN_EMAIL_SUBJECT_PREFIX", "BAN Screening")
EMAIL_TIMEOUT_SECONDS: Final[float] = float(os.getenv("BAN_EMAIL_TIMEOUT", "30"))
RESEND_ENDPOINT: Final[str] = "https://api.resend.com/emails"

#: Resend sits behind Cloudflare, which rejects the default Python-urllib
#: User-Agent with a 403. Every request must send a real one.
HTTP_USER_AGENT: Final[str] = os.getenv(
    "BAN_HTTP_USER_AGENT", "BANAnalyzer/1.0 (+https://github.com/tencapital)"
)

#: Optional shared password gate. When set, the web UI asks for it before doing
#: anything -- a deployed instance spends the owner's API credit, so a public URL
#: should not be left open.
APP_PASSWORD_ENV: Final[str] = "BAN_APP_PASSWORD"

#: True when running on Railway (or any platform that sets PORT).
IS_HOSTED: Final[bool] = bool(os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("PORT"))


@dataclass(frozen=True)
class AppConfig:
    """Snapshot of the environment-derived configuration."""

    anthropic_api_key: str | None = field(default=None, repr=False)
    openai_api_key: str | None = field(default=None, repr=False)
    anthropic_model: str = DEFAULT_ANTHROPIC_MODEL
    openai_model: str = DEFAULT_OPENAI_MODEL
    investor_network: str = DEFAULT_INVESTOR_NETWORK
    persist_uploads: bool = PERSIST_UPLOADS
    app_password: str | None = field(default=None, repr=False)
    resend_api_key: str | None = field(default=None, repr=False)
    email_from: str = DEFAULT_EMAIL_FROM
    email_to: tuple[str, ...] = ()
    email_autosend: bool = EMAIL_AUTOSEND
    email_attach_pdf: bool = EMAIL_ATTACH_PDF

    @property
    def has_llm(self) -> bool:
        return bool(self.anthropic_api_key or self.openai_api_key)

    @property
    def email_enabled(self) -> bool:
        """True when a Resend key and at least one recipient are configured."""
        return bool(self.resend_api_key and self.email_to)

    @property
    def preferred_provider(self) -> str:
        """``anthropic`` > ``openai`` > ``heuristic`` (no API key present)."""
        if self.anthropic_api_key:
            return "anthropic"
        if self.openai_api_key:
            return "openai"
        return "heuristic"


def _load_dotenv(path: Path) -> None:
    """Minimal ``.env`` loader (avoids a hard dependency on python-dotenv)."""
    try:
        if not path.is_file():
            return
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)
    except OSError:  # pragma: no cover - unreadable .env is non-fatal
        logging.getLogger(__name__).debug("Could not read .env at %s", path)


def load_config(env_file: Path | None = None) -> AppConfig:
    """Build an :class:`AppConfig` from the environment (and optional .env)."""
    _load_dotenv(env_file or BASE_DIR / ".env")
    return AppConfig(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        anthropic_model=os.getenv("BAN_ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL),
        openai_model=os.getenv("BAN_OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
        investor_network=os.getenv("BAN_INVESTOR_NETWORK", DEFAULT_INVESTOR_NETWORK),
        persist_uploads=os.getenv("BAN_PERSIST_UPLOADS", "0") == "1",
        app_password=os.getenv(APP_PASSWORD_ENV) or None,
        resend_api_key=os.getenv("RESEND_API_KEY") or None,
        email_from=os.getenv("BAN_EMAIL_FROM", DEFAULT_EMAIL_FROM),
        email_to=parse_recipients(os.getenv("BAN_EMAIL_TO", DEFAULT_EMAIL_TO)),
        email_autosend=os.getenv("BAN_EMAIL_AUTOSEND", "1") == "1",
        email_attach_pdf=os.getenv("BAN_EMAIL_ATTACH_PDF", "1") == "1",
    )


def parse_recipients(raw: str | None) -> tuple[str, ...]:
    """Split a comma/semicolon separated recipient list into clean addresses."""
    if not raw:
        return ()
    parts = [p.strip() for chunk in raw.split(",") for p in chunk.split(";")]
    return tuple(p for p in parts if "@" in p)


class _ConsoleFormatter(logging.Formatter):
    """Console formatter that never prints a traceback.

    Stack traces are for ``logs/ban_analyzer.log``; end users see one line.
    """

    def format(self, record: logging.LogRecord) -> str:
        clone = logging.makeLogRecord(record.__dict__)
        clone.exc_info = None
        clone.exc_text = None
        clone.stack_info = None
        return super().format(clone)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure file + console logging.

    Detailed diagnostics go to ``logs/ban_analyzer.log``; the console carries one
    line per event and never a traceback, so end users never see a stack trace.
    On a hosted deployment the console is the platform log, so it defaults to
    INFO there; override with ``BAN_CONSOLE_LOG_LEVEL``.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(getattr(h, "_ban_handler", False) for h in root.handlers):
        return
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s")

    file_handler = logging.FileHandler(LOG_DIR / "ban_analyzer.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.DEBUG)
    file_handler._ban_handler = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)

    default_console = "INFO" if IS_HOSTED else "WARNING"
    console_level = getattr(
        logging, os.getenv("BAN_CONSOLE_LOG_LEVEL", default_console).upper(), logging.WARNING
    )
    console = logging.StreamHandler()
    console.setFormatter(_ConsoleFormatter("%(levelname)s: %(message)s"))
    console.setLevel(console_level)
    console._ban_handler = True  # type: ignore[attr-defined]
    root.addHandler(console)
