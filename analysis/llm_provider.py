"""LLM provider abstraction.

The rest of the application only knows about :class:`LLMProvider`; concrete
implementations wrap the Anthropic and OpenAI SDKs.  Keys are read from the
environment -- never from source, never logged.
"""

from __future__ import annotations

import base64
import logging
from abc import ABC, abstractmethod
from typing import Any

from config import (
    LLM_EFFORT,
    LLM_MAX_TOKENS,
    LLM_REFUSAL_FALLBACK,
    LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS,
    AppConfig,
)  # LLM_TEMPERATURE is used by the OpenAI path only
from utils.validation import JSONExtractionError, extract_json

logger = logging.getLogger(__name__)

#: Beta that lets the API re-run a refused request on a fallback model.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    """Raised when a provider call fails or returns unusable output."""


class LLMTruncatedError(LLMError):
    """The model hit its output-token ceiling, so the answer is incomplete."""


class LLMRefusalError(LLMError):
    """The model declined the request."""


class LLMIncompleteError(LLMError):
    """The model's JSON is missing required sections, even after a retry."""


class LLMProvider(ABC):
    """Minimal interface every provider must implement."""

    name: str = "abstract"
    supports_vision: bool = False
    #: Model identifier actually used, shown on the report ("" when not applicable).
    model: str = ""

    @abstractmethod
    def complete(self, prompt: str, system: str | None = None, images: list[bytes] | None = None) -> str:
        """Return the raw text completion for ``prompt``."""

    def analyze(self, prompt: str, context: str, system: str | None = None) -> dict[str, Any]:
        """Run a prompt over ``context`` and return parsed JSON.

        A single structured-correction retry is attempted when the first
        response is not valid JSON. A response cut off at the output ceiling is
        never "corrected": :class:`LLMTruncatedError` propagates so the caller
        can report it instead of working from half an answer.
        """
        message = f"{prompt}\n\n=== PITCH DECK CONTENT ===\n{context}"
        raw = self.complete(message, system=system)
        try:
            return extract_json(raw)
        except JSONExtractionError:
            logger.warning("%s: invalid JSON, attempting one correction", self.name)
            # The whole previous answer is passed back: clipping it (it used to be
            # cut at 6,000 characters) made the "corrected" JSON lose every section
            # after the cut.
            correction = (
                "Your previous response was not valid JSON. Return the SAME analysis as a "
                "single valid JSON object and nothing else -- no prose, no markdown fence.\n\n"
                f"Previous response:\n{raw}"
            )
            retry = self.complete(correction, system=system)
            try:
                return extract_json(retry)
            except JSONExtractionError as exc:
                raise LLMError(
                    "The analysis model did not return valid structured output."
                ) from exc

    def describe_images(self, prompt: str, images: list[bytes]) -> str:
        """Vision helper; providers without vision raise :class:`LLMError`."""
        if not self.supports_vision:
            raise LLMError(f"{self.name} does not support image input.")
        return self.complete(prompt, images=images)


class AnthropicProvider(LLMProvider):
    """Claude via the official ``anthropic`` SDK."""

    name = "anthropic"
    supports_vision = True

    def __init__(self, api_key: str, model: str) -> None:
        try:
            from anthropic import Anthropic
        except ImportError as exc:  # pragma: no cover - dependency documented
            raise LLMError("The 'anthropic' package is not installed.") from exc
        self._client = Anthropic(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)
        self.model = model
        #: Model that actually answered the last request (differs after a fallback).
        self.served_model: str | None = None

    def _request_kwargs(self, content: list[dict[str, Any]], system: str | None) -> dict[str, Any]:
        # No sampling parameters: current Claude models reject temperature/top_p.
        # Thinking is always on for Claude Opus 5.5, so it is requested explicitly
        # and the effort level is pinned (the model's own default is "medium").
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": LLM_MAX_TOKENS,
            "system": system or "",
            "messages": [{"role": "user", "content": content}],
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": LLM_EFFORT},
        }
        if LLM_REFUSAL_FALLBACK:
            kwargs["betas"] = [_FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    def complete(self, prompt: str, system: str | None = None, images: list[bytes] | None = None) -> str:
        content: list[dict[str, Any]] = []
        for image in images or []:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(image).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": prompt})

        kwargs = self._request_kwargs(content, system)
        # Streamed so the large output ceiling never trips an HTTP timeout.
        try:
            if "betas" in kwargs:
                stream_ctx = self._client.beta.messages.stream(**kwargs)
            else:
                stream_ctx = self._client.messages.stream(**kwargs)
            with stream_ctx as stream:
                response = stream.get_final_message()
        except Exception as exc:
            logger.exception("Anthropic request failed")
            raise LLMError(f"Anthropic API call failed: {type(exc).__name__}") from exc

        self.served_model = getattr(response, "model", None) or self.model
        stop_reason = getattr(response, "stop_reason", None)
        usage = getattr(response, "usage", None)
        logger.info(
            "Anthropic %s: stop_reason=%s output_tokens=%s",
            self.served_model,
            stop_reason,
            getattr(usage, "output_tokens", "?"),
        )
        if stop_reason == "max_tokens":
            raise LLMTruncatedError(
                f"Claude's answer was cut off at the {LLM_MAX_TOKENS:,}-token output limit, "
                "so the analysis was incomplete. Raise BAN_LLM_MAX_TOKENS or lower "
                "BAN_LLM_EFFORT."
            )
        if stop_reason == "refusal":
            raise LLMRefusalError("Claude declined to analyse this deck.")

        return "".join(
            block.text for block in response.content if getattr(block, "type", "") == "text"
        )


#: gpt-4o-class models cap output near 16K tokens; the Claude ceiling is larger.
_OPENAI_MAX_TOKENS = min(LLM_MAX_TOKENS, 16_000)


class OpenAIProvider(LLMProvider):
    """GPT models via the official ``openai`` SDK."""

    name = "openai"
    supports_vision = True

    def __init__(self, api_key: str, model: str) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise LLMError("The 'openai' package is not installed.") from exc
        self._client = OpenAI(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)
        self.model = model

    def complete(self, prompt: str, system: str | None = None, images: list[bytes] | None = None) -> str:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image in images or []:
            encoded = base64.b64encode(image).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{encoded}"},
                }
            )
        messages: list[dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": content})

        try:
            response = self._client.chat.completions.create(
                model=self.model,
                max_tokens=_OPENAI_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
                messages=messages,
            )
        except Exception as exc:
            logger.exception("OpenAI request failed")
            raise LLMError(f"OpenAI API call failed: {type(exc).__name__}") from exc

        choice = response.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise LLMTruncatedError(
                f"The model's answer was cut off at the {_OPENAI_MAX_TOKENS:,}-token output "
                "limit, so the analysis was incomplete. Raise BAN_LLM_MAX_TOKENS."
            )
        return choice.message.content or ""


class NullProvider(LLMProvider):
    """Used when no API key is configured; forces the heuristic analyser."""

    name = "heuristic"
    supports_vision = False

    def complete(self, prompt: str, system: str | None = None, images: list[bytes] | None = None) -> str:
        raise LLMError("No LLM API key is configured.")


def build_provider(config: AppConfig, preferred: str | None = None) -> LLMProvider:
    """Instantiate the best available provider for ``config``.

    Falls back to :class:`NullProvider` (heuristic-only analysis) when no key is
    present or the SDK cannot be constructed.
    """
    choice = (preferred or config.preferred_provider).lower()
    try:
        if choice == "anthropic" and config.anthropic_api_key:
            return AnthropicProvider(config.anthropic_api_key, config.anthropic_model)
        if choice == "openai" and config.openai_api_key:
            return OpenAIProvider(config.openai_api_key, config.openai_model)
    except LLMError as exc:
        logger.warning("Falling back to heuristic analysis: %s", exc)
    return NullProvider()
