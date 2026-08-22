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
    LLM_MAX_TOKENS,
    LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS,
    AppConfig,
)  # LLM_TEMPERATURE is used by the OpenAI path only
from utils.validation import JSONExtractionError, extract_json

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when a provider call fails or returns unusable output."""


class LLMProvider(ABC):
    """Minimal interface every provider must implement."""

    name: str = "abstract"
    supports_vision: bool = False

    @abstractmethod
    def complete(self, prompt: str, system: str | None = None, images: list[bytes] | None = None) -> str:
        """Return the raw text completion for ``prompt``."""

    def analyze(self, prompt: str, context: str, system: str | None = None) -> dict[str, Any]:
        """Run a prompt over ``context`` and return parsed JSON.

        A single structured-correction retry is attempted when the first
        response is not valid JSON.
        """
        message = f"{prompt}\n\n=== PITCH DECK CONTENT ===\n{context}"
        raw = self.complete(message, system=system)
        try:
            return extract_json(raw)
        except JSONExtractionError:
            logger.warning("%s: invalid JSON, attempting one correction", self.name)
            correction = (
                "Your previous response was not valid JSON. Return the SAME analysis as a "
                "single valid JSON object and nothing else -- no prose, no markdown fence.\n\n"
                f"Previous response:\n{raw[:6000]}"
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
        self._model = model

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

        # No sampling parameters are sent: current Claude models (Opus 5, Sonnet 5
        # and the 4.6+ family) reject temperature/top_p with a 400.
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=LLM_MAX_TOKENS,
                system=system or "",
                messages=[{"role": "user", "content": content}],
            )
        except Exception as exc:
            logger.exception("Anthropic request failed")
            raise LLMError(f"Anthropic API call failed: {type(exc).__name__}") from exc

        return "".join(
            block.text for block in response.content if getattr(block, "type", "") == "text"
        )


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
        self._model = model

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
                model=self._model,
                max_tokens=LLM_MAX_TOKENS,
                temperature=LLM_TEMPERATURE,
                messages=messages,
            )
        except Exception as exc:
            logger.exception("OpenAI request failed")
            raise LLMError(f"OpenAI API call failed: {type(exc).__name__}") from exc

        return response.choices[0].message.content or ""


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
