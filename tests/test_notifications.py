"""Email notification tests.

Every test uses an injected transport: no network call, no API key, no mail sent.
"""

from __future__ import annotations

import base64
import json
import urllib.error
from pathlib import Path

import pytest

from config import AppConfig, parse_recipients
from notifications.email_notifier import (
    EmailError,
    EmailResult,
    ResendNotifier,
    build_attachment,
    build_notifier,
    build_subject,
    render_email_html,
    render_email_text,
    resend_transport,
)
from pdf.pdf_generator import generate_pdf


class RecordingTransport:
    """Captures the payload instead of sending it."""

    def __init__(self, response: dict | None = None, error: Exception | None = None) -> None:
        self.response = response if response is not None else {"id": "msg_test_123"}
        self.error = error
        self.payloads: list[dict] = []
        self.keys: list[str] = []

    def __call__(self, payload: dict, api_key: str) -> dict:
        self.payloads.append(payload)
        self.keys.append(api_key)
        if self.error:
            raise self.error
        return self.response

    @property
    def payload(self) -> dict:
        assert self.payloads, "transport was never called"
        return self.payloads[-1]


@pytest.fixture(scope="module")
def report_pdf(sample_report, tmp_path_factory: pytest.TempPathFactory) -> Path:
    return generate_pdf(sample_report, tmp_path_factory.mktemp("email") / "report.pdf").path


@pytest.fixture
def notifier_factory(sample_outcome_module):
    def make(transport: RecordingTransport, **kwargs):
        params = dict(
            api_key="re_test_key",
            sender="BAN Analyzer <reports@tencapital.group>",
            recipients=["Info@tencapital.group"],
            transport=transport,
        )
        params.update(kwargs)
        return ResendNotifier(**params)

    return make


@pytest.fixture(scope="module")
def sample_outcome_module(sample_deck):
    from analysis.ban_analyzer import analyze_deck

    return analyze_deck(sample_deck)


class TestPayload:
    def test_sends_to_the_configured_recipients(
        self, notifier_factory, sample_outcome_module, report_pdf
    ) -> None:
        transport = RecordingTransport()
        result = notifier_factory(transport).send_report(sample_outcome_module, report_pdf)

        assert result.ok
        assert result.message_id == "msg_test_123"
        payload = transport.payload
        assert payload["to"] == ["Info@tencapital.group"]
        assert payload["from"] == "BAN Analyzer <reports@tencapital.group>"
        assert transport.keys == ["re_test_key"]

    def test_subject_carries_company_verdict_and_score(self, sample_outcome_module) -> None:
        report = sample_outcome_module.report
        subject = build_subject(report)
        assert report.company_name in subject
        assert report.recommendation.value in subject
        assert f"{report.overall_score:.0f}/100" in subject

    def test_multipart_body(self, notifier_factory, sample_outcome_module, report_pdf) -> None:
        transport = RecordingTransport()
        notifier_factory(transport).send_report(sample_outcome_module, report_pdf)
        payload = transport.payload
        assert payload["html"].lstrip().startswith("<!DOCTYPE html>")
        assert "INVESTMENT THESIS" in payload["text"].upper()

    def test_pdf_is_attached_as_base64(
        self, notifier_factory, sample_outcome_module, report_pdf
    ) -> None:
        transport = RecordingTransport()
        notifier_factory(transport).send_report(sample_outcome_module, report_pdf)
        attachment = transport.payload["attachments"][0]
        assert attachment["filename"] == report_pdf.name
        assert base64.b64decode(attachment["content"])[:5] == b"%PDF-"

    def test_attachment_can_be_disabled(
        self, notifier_factory, sample_outcome_module, report_pdf
    ) -> None:
        transport = RecordingTransport()
        notifier = notifier_factory(transport, attach_pdf=False)
        result = notifier.send_report(sample_outcome_module, report_pdf)
        assert "attachments" not in transport.payload
        assert result.attachment is None

    def test_sends_without_a_pdf(self, notifier_factory, sample_outcome_module) -> None:
        transport = RecordingTransport()
        result = notifier_factory(transport).send_report(sample_outcome_module, None)
        assert result.ok
        assert "attachments" not in transport.payload


class TestContent:
    def test_html_contains_every_report_section(self, sample_outcome_module) -> None:
        html = render_email_html(sample_outcome_module).upper()
        for section in (
            "INVESTMENT THESIS",
            "INVESTMENT SNAPSHOT",
            "KEY DEAL METRICS",
            "INVESTMENT STRENGTHS",
            "INVESTMENT CONCERNS",
            "DEAL KILLERS",
            "TOP RISKS",
            "INVESTOR QUESTIONS",
            "NEXT MILESTONE",
        ):
            assert section in html

    def test_html_preserves_not_stated(self, deck_factory) -> None:
        from analysis.ban_analyzer import analyze_deck

        outcome = analyze_deck(deck_factory([("Company", "We build software for dentists.")]))
        html = render_email_html(outcome)
        assert "Not stated" in html

    def test_html_shows_the_empty_deal_killer_state(self, sample_outcome_module) -> None:
        assert sample_outcome_module.report.deal_killers == []
        assert "No immediate deal killer identified" in render_email_html(sample_outcome_module)

    def test_html_carries_provenance_and_the_disclaimer(self, sample_outcome_module) -> None:
        html = render_email_html(sample_outcome_module)
        assert sample_outcome_module.report.source_filename in html
        assert "absent from the deck" in html

    def test_text_alternative_lists_risks_with_severity(self, sample_outcome_module) -> None:
        text = render_email_text(sample_outcome_module)
        for risk in sample_outcome_module.report.risks:
            assert f"[{risk.severity.value}/{risk.probability.value}]" in text

    def test_override_reasons_appear_when_the_score_was_capped(self, deck_factory) -> None:
        from analysis.ban_analyzer import analyze_deck

        outcome = analyze_deck(deck_factory([("Vision", "We will transform logistics.")]))
        assert outcome.report.score_overridden
        html = render_email_html(outcome)
        assert outcome.report.override_heading in html
        assert outcome.report.override_reasons[0].split(":")[0] in html


class TestFailureHandling:
    def test_transport_error_is_returned_not_raised(
        self, notifier_factory, sample_outcome_module
    ) -> None:
        transport = RecordingTransport(error=EmailError("Resend rejected the key."))
        result = notifier_factory(transport).send_report(sample_outcome_module, None)
        assert isinstance(result, EmailResult)
        assert not result.ok
        assert "rejected" in result.message

    def test_unexpected_transport_failure_is_contained(
        self, notifier_factory, sample_outcome_module
    ) -> None:
        transport = RecordingTransport(error=RuntimeError("socket exploded"))
        result = notifier_factory(transport).send_report(sample_outcome_module, None)
        assert not result.ok
        assert "RuntimeError" in result.message

    def test_missing_attachment_file_does_not_raise(
        self, notifier_factory, sample_outcome_module, tmp_path: Path
    ) -> None:
        transport = RecordingTransport()
        result = notifier_factory(transport).send_report(
            sample_outcome_module, tmp_path / "missing.pdf"
        )
        assert not result.ok
        assert not transport.payloads  # nothing was sent

    def test_oversized_attachment_is_refused(self, tmp_path: Path) -> None:
        from notifications import email_notifier

        big = tmp_path / "big.pdf"
        big.write_bytes(b"0" * (email_notifier.MAX_ATTACHMENT_BYTES + 1))
        with pytest.raises(EmailError, match="over the limit"):
            build_attachment(big)

    def test_notifier_requires_key_and_recipients(self) -> None:
        with pytest.raises(EmailError, match="API key"):
            ResendNotifier("", "a@b.com", ["c@d.com"])
        with pytest.raises(EmailError, match="recipient"):
            ResendNotifier("re_x", "a@b.com", [])

    def test_http_errors_are_explained_in_plain_language(self, monkeypatch) -> None:
        def raise_http(*args, **kwargs):
            raise urllib.error.HTTPError(
                "https://api.resend.com/emails",
                403,
                "Forbidden",
                {},
                _FakeBody(json.dumps({"message": "API key is invalid"})),
            )

        monkeypatch.setattr("urllib.request.urlopen", raise_http)
        with pytest.raises(EmailError, match="API key was rejected"):
            resend_transport({"from": "a@b.com"}, "re_bad")


class _FakeBody:
    """Minimal file-like stand-in for an HTTPError body."""

    def __init__(self, text: str) -> None:
        self._text = text.encode()

    def read(self) -> bytes:
        return self._text

    def close(self) -> None:  # HTTPError closes its fp on teardown
        return None


class TestConfiguration:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Info@tencapital.group", ("Info@tencapital.group",)),
            ("a@b.com, c@d.com", ("a@b.com", "c@d.com")),
            ("a@b.com; c@d.com", ("a@b.com", "c@d.com")),
            ("  a@b.com  ", ("a@b.com",)),
            ("not-an-address", ()),
            ("", ()),
            (None, ()),
        ],
    )
    def test_recipient_parsing(self, raw, expected) -> None:
        assert parse_recipients(raw) == expected

    def test_email_disabled_without_a_key(self) -> None:
        config = AppConfig(email_to=("Info@tencapital.group",))
        assert not config.email_enabled
        assert build_notifier(config) is None

    def test_email_disabled_without_a_recipient(self) -> None:
        config = AppConfig(resend_api_key="re_x", email_to=())
        assert not config.email_enabled
        assert build_notifier(config) is None

    def test_notifier_is_built_when_fully_configured(self) -> None:
        config = AppConfig(
            resend_api_key="re_x",
            email_to=("Info@tencapital.group",),
            email_from="BAN <reports@tencapital.group>",
        )
        notifier = build_notifier(config, transport=RecordingTransport())
        assert notifier is not None
        assert notifier.recipients == ("Info@tencapital.group",)


class TestPipelineIntegration:
    def test_email_report_is_a_noop_when_unconfigured(self, sample_outcome_module) -> None:
        from pipeline import email_report

        assert email_report(sample_outcome_module, None, config=AppConfig()) is None

    def test_email_report_sends_when_configured(
        self, sample_outcome_module, report_pdf
    ) -> None:
        from pipeline import email_report

        transport = RecordingTransport()
        config = AppConfig(resend_api_key="re_x", email_to=("Info@tencapital.group",))
        result = email_report(sample_outcome_module, report_pdf, config=config, transport=transport)
        assert result is not None and result.ok
        assert transport.payload["to"] == ["Info@tencapital.group"]

    @pytest.mark.parametrize(
        "send_email,autosend,enabled,expected",
        [
            (None, True, True, True),
            (None, False, True, False),
            (True, False, True, True),
            (False, True, True, False),
            (True, True, False, False),  # no key: never sends
        ],
    )
    def test_send_decision(self, send_email, autosend, enabled, expected) -> None:
        from pipeline import RunOptions, should_send_email

        config = AppConfig(
            resend_api_key="re_x" if enabled else None,
            email_to=("Info@tencapital.group",),
            email_autosend=autosend,
        )
        assert should_send_email(RunOptions(send_email=send_email), config) is expected
