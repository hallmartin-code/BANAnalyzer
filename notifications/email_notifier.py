"""Email delivery of completed screening reports via Resend.

Design notes
------------
* **Transport is injectable.** :class:`ResendNotifier` takes a ``transport``
  callable, so the tests exercise the whole payload-building path without a
  network call and without an API key.
* **Failure is never fatal.** A notification that cannot be sent returns an
  :class:`EmailResult` with ``ok=False`` and a human-readable message; the
  analysis and the PDF are already done by then and must not be lost.
* **Explicit User-Agent.** Resend sits behind Cloudflare, which answers the
  default ``Python-urllib`` agent with a 403 (error 1010).
"""

from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from analysis.ban_analyzer import AnalysisOutcome
from config import (
    EMAIL_SUBJECT_PREFIX,
    EMAIL_TIMEOUT_SECONDS,
    HTTP_USER_AGENT,
    RESEND_ENDPOINT,
    AppConfig,
    load_config,
)
from models.investment_report import InvestmentReport

logger = logging.getLogger(__name__)

#: Resend caps a request (body plus attachments) at 40 MB; one-page reports are
#: a few tens of kilobytes, so this only guards against a pathological input.
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024

Transport = Callable[[dict[str, Any], str], dict[str, Any]]


class EmailError(RuntimeError):
    """Raised for a configuration or delivery failure that the caller shows."""


@dataclass
class EmailResult:
    """Outcome of one notification attempt."""

    ok: bool
    message: str
    message_id: str | None = None
    recipients: tuple[str, ...] = ()
    attachment: str | None = None

    def __str__(self) -> str:  # pragma: no cover - convenience
        return self.message


@dataclass
class EmailContent:
    """The rendered email, before it is handed to a transport."""

    subject: str
    html: str
    text: str
    attachments: list[dict[str, str]] = field(default_factory=list)


# --------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------


def resend_transport(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    """POST one email to the Resend API and return the parsed response."""
    request = urllib.request.Request(
        RESEND_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": HTTP_USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=EMAIL_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        logger.error("Resend rejected the request (%s): %s", exc.code, detail)
        raise EmailError(_explain_http_error(exc.code, detail)) from exc
    except urllib.error.URLError as exc:
        logger.exception("Could not reach the Resend API")
        raise EmailError("The email service could not be reached.") from exc


def _explain_http_error(status: int, detail: str) -> str:
    """Turn a Resend error into something an analyst can act on."""
    try:
        message = json.loads(detail).get("message", "")
    except (ValueError, AttributeError):
        message = detail
    if status in (401, 403):
        if "1010" in detail:
            return "The email service blocked the request (Cloudflare). Check the User-Agent."
        return f"The Resend API key was rejected. {message}".strip()
    if status == 422:
        return f"Resend could not accept the message: {message}".strip()
    if status == 429:
        return "The email service is rate limiting; the report was not sent."
    return f"The email could not be sent (HTTP {status}). {message}".strip()


# --------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------


def build_subject(report: InvestmentReport, prefix: str = EMAIL_SUBJECT_PREFIX) -> str:
    return (
        f"{prefix} — {report.company_name} — {report.recommendation.value} "
        f"({report.overall_score:.0f}/100)"
    )


def render_email_html(outcome: AnalysisOutcome) -> str:
    """Render the HTML body from ``templates/email_report.html``."""
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    from analysis.scoring import SNAPSHOT_CATEGORIES
    from config import TEMPLATE_DIR

    report = outcome.report
    scores = report.scores.as_dict()
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)), autoescape=select_autoescape(["html"])
    )
    return env.get_template("email_report.html").render(
        r=report,
        outcome=outcome,
        snapshot=[(label, scores[key].score) for key, label in SNAPSHOT_CATEGORIES],
        metrics=[
            ("Revenue", report.revenue.display),
            ("Revenue growth", report.growth.display),
            ("Customers", report.customers.display),
            ("TAM", report.tam.display),
            ("Gross margin", report.gross_margin.display),
            ("Capital raised", report.capital_raised.display),
            ("Current raise", report.raise_amount.display),
            ("Valuation", report.valuation.display),
            ("Runway (round)", report.runway.display),
        ],
        color_for=_score_color,
    )


def _score_color(score: float) -> str:
    if score <= 0:
        return "#8A9099"
    if score >= 7.0:
        return "#1E6B3C"
    if score >= 5.0:
        return "#B0771B"
    return "#9B2C2C"


def render_email_text(outcome: AnalysisOutcome) -> str:
    """Plain-text alternative, for clients that do not render HTML."""
    r = outcome.report
    lines = [
        f"{r.company_name} — VERDICT: {r.recommendation.value}",
        r.recommendation.meaning,
        f"Investor readiness: {r.overall_score:.0f}/100 ({r.investor_readiness:.1f}/10)",
        r.verdict_explanation,
        "",
        "INVESTMENT THESIS",
        r.investment_thesis,
        "",
        "STRENGTHS",
        *[f"- {s}" for s in r.strengths],
        "",
        "CONCERNS",
        *[f"- {c}" for c in r.concerns],
        "",
        "DEAL KILLERS",
        *([f"- {k}" for k in r.deal_killers]
          or ["- No immediate deal killer identified from presentation."]),
        "",
        "TOP RISKS",
        *[f"- [{k.severity.value}/{k.probability.value}] {k.risk}" for k in r.risks],
        "",
        "INVESTOR QUESTIONS",
        *[f"- {q}" for q in r.investor_questions],
        "",
        "NEXT MILESTONE",
        r.next_milestone,
        f"Round sufficient to reach it? {r.round_sufficiency.value} — "
        f"{r.round_sufficiency_rationale}",
        "",
        f"Source: {r.source_filename or 'n/a'} ({r.slide_count} slides) | "
        f"Analysis: {r.analysis_engine_label} | {r.generated_at or ''}",
        outcome.validation.summary(),
        '"Not stated" means the fact is absent from the deck; nothing was inferred.',
    ]
    return "\n".join(lines)


def build_attachment(pdf_path: str | Path) -> dict[str, str]:
    """Base64-encode the one-page PDF for the Resend ``attachments`` field."""
    path = Path(pdf_path)
    data = path.read_bytes()
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise EmailError(
            f"The report attachment is {len(data) / 1_048_576:.1f} MB, over the limit."
        )
    return {"filename": path.name, "content": base64.b64encode(data).decode("ascii")}


# --------------------------------------------------------------------------
# Notifier
# --------------------------------------------------------------------------


class ResendNotifier:
    """Sends completed screening reports to a fixed recipient list."""

    def __init__(
        self,
        api_key: str,
        sender: str,
        recipients: Sequence[str],
        transport: Transport | None = None,
        attach_pdf: bool = True,
    ) -> None:
        if not api_key:
            raise EmailError("No Resend API key is configured.")
        if not recipients:
            raise EmailError("No recipient address is configured.")
        self._api_key = api_key
        self._sender = sender
        self._recipients = tuple(recipients)
        self._transport = transport or resend_transport
        self._attach_pdf = attach_pdf

    @property
    def recipients(self) -> tuple[str, ...]:
        return self._recipients

    def build(self, outcome: AnalysisOutcome, pdf_path: str | Path | None) -> EmailContent:
        """Render the message without sending it (used by the tests)."""
        content = EmailContent(
            subject=build_subject(outcome.report),
            html=render_email_html(outcome),
            text=render_email_text(outcome),
        )
        if pdf_path and self._attach_pdf:
            content.attachments.append(build_attachment(pdf_path))
        return content

    def send_report(
        self, outcome: AnalysisOutcome, pdf_path: str | Path | None = None
    ) -> EmailResult:
        """Send one screening report. Never raises; failures come back as data."""
        try:
            content = self.build(outcome, pdf_path)
        except EmailError as exc:
            return EmailResult(ok=False, message=str(exc), recipients=self._recipients)
        except Exception as exc:  # pragma: no cover - template/render failure
            logger.exception("Could not build the notification email")
            return EmailResult(
                ok=False,
                message=f"The notification could not be composed ({type(exc).__name__}).",
                recipients=self._recipients,
            )

        payload: dict[str, Any] = {
            "from": self._sender,
            "to": list(self._recipients),
            "subject": content.subject,
            "html": content.html,
            "text": content.text,
        }
        if content.attachments:
            payload["attachments"] = content.attachments

        try:
            response = self._transport(payload, self._api_key)
        except EmailError as exc:
            return EmailResult(ok=False, message=str(exc), recipients=self._recipients)
        except Exception as exc:  # pragma: no cover - unexpected transport failure
            logger.exception("Unexpected email transport failure")
            return EmailResult(
                ok=False,
                message=f"The email could not be sent ({type(exc).__name__}).",
                recipients=self._recipients,
            )

        message_id = str(response.get("id")) if isinstance(response, dict) else None
        attachment = content.attachments[0]["filename"] if content.attachments else None
        logger.info(
            "Emailed %s to %s (id=%s)",
            outcome.report.company_name,
            ", ".join(self._recipients),
            message_id,
        )
        return EmailResult(
            ok=True,
            message=f"Report emailed to {', '.join(self._recipients)}.",
            message_id=message_id,
            recipients=self._recipients,
            attachment=attachment,
        )


def build_notifier(
    config: AppConfig | None = None, transport: Transport | None = None
) -> ResendNotifier | None:
    """Construct a notifier from configuration, or ``None`` when email is off."""
    config = config or load_config()
    if not config.email_enabled:
        logger.debug("Email notifications are not configured; skipping.")
        return None
    try:
        return ResendNotifier(
            api_key=config.resend_api_key or "",
            sender=config.email_from,
            recipients=config.email_to,
            transport=transport,
            attach_pdf=config.email_attach_pdf,
        )
    except EmailError as exc:  # pragma: no cover - guarded by email_enabled
        logger.warning("Email notifications disabled: %s", exc)
        return None
