"""Validation helpers shared by the analysis and rendering layers."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


class JSONExtractionError(ValueError):
    """Raised when a model response contains no parseable JSON object."""


def extract_json(raw: str) -> dict[str, Any]:
    """Pull a JSON object out of an LLM response.

    Handles the three shapes seen in practice: a bare object, a fenced code
    block, and an object embedded in prose.
    """
    if not raw or not raw.strip():
        raise JSONExtractionError("Model returned an empty response.")

    candidates: list[str] = []
    stripped = raw.strip()
    candidates.append(stripped)
    fence = _FENCE_RE.search(stripped)
    if fence:
        candidates.append(fence.group(1).strip())
    start, end = stripped.find("{"), stripped.rfind("}")
    if start != -1 and end > start:
        candidates.append(stripped[start : end + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
        logger.debug("Parsed JSON was %s, not an object", type(parsed).__name__)
    raise JSONExtractionError("Model response did not contain a JSON object.")


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def coerce_str_list(value: Any, limit: int | None = None) -> list[str]:
    """Normalise an LLM list field into a list of clean, non-empty strings."""
    if value is None:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return []

    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            # Tolerate [{"text": "..."}] or [{"strength": "..."}] shapes.
            text = next(
                (str(v) for v in item.values() if isinstance(v, str) and v.strip()), ""
            )
        else:
            text = str(item)
        text = " ".join(text.split()).strip()
        if text and text.lower() not in {"none", "n/a"}:
            out.append(text)
    if limit is not None:
        out = out[:limit]
    return out


def weights_sum_to_one(weights: dict[str, float], tolerance: float = 1e-6) -> bool:
    return abs(sum(weights.values()) - 1.0) <= tolerance
