"""Text normalisation and money/number parsing helpers."""

from __future__ import annotations

import re
from typing import Iterable

_WS_RE = re.compile(r"[ \t\x0b\f\r]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_BULLET_RE = re.compile(r"^[\s•●▪‣⁃\-\*·]+")

#: ``$3.2M`` / ``$3,200,000`` / ``USD 3.2 million`` / ``€2M``
MONEY_RE = re.compile(
    r"(?:US\$|USD|\$|€|£)\s?\d[\d,]*(?:\.\d+)?\s?(?:k|K|m|M|bn|B|billion|million|thousand)?"
    r"|\d[\d,]*(?:\.\d+)?\s?(?:million|billion|thousand)\s?(?:USD|dollars)?",
)

PERCENT_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s?%")

_MULTIPLIERS = {
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mm": 1e6,
    "million": 1e6,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
}


def normalize_whitespace(text: str) -> str:
    """Collapse runs of spaces/tabs and cap consecutive newlines at two."""
    if not text:
        return ""
    text = text.replace(" ", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = _WS_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _MULTI_NL_RE.sub("\n\n", text).strip()


def strip_bullet(line: str) -> str:
    """Remove a leading bullet glyph or dash from a line."""
    return _BULLET_RE.sub("", line).strip()


def clean_lines(text: str) -> list[str]:
    """Split into de-bulleted, non-empty lines."""
    return [s for s in (strip_bullet(l) for l in normalize_whitespace(text).split("\n")) if s]


def truncate(text: str, limit: int, ellipsis: str = "…") -> str:
    """Truncate on a word boundary when possible."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    if limit <= len(ellipsis):
        return text[:limit]
    cut = text[: limit - len(ellipsis)]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.") + ellipsis


def first_sentence(text: str, limit: int = 240) -> str:
    """Return the first sentence, trimmed to ``limit`` characters."""
    text = normalize_whitespace(text).replace("\n", " ")
    match = re.search(r"(.+?[.!?])(\s|$)", text)
    sentence = match.group(1) if match else text
    return truncate(sentence, limit)


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def parse_money(token: str) -> float | None:
    """Convert a money-ish token such as ``$3.2M`` into a float (3200000.0)."""
    if not token:
        return None
    raw = token.strip().lower().replace(",", "")
    raw = re.sub(r"(us\$|usd|dollars|\$|€|£)", "", raw).strip()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z]*)", raw)
    if not match:
        return None
    number = float(match.group(1))
    suffix = match.group(2)
    return number * _MULTIPLIERS.get(suffix, 1.0)


def find_money(text: str) -> list[str]:
    """All money-looking tokens in ``text`` in order of appearance."""
    return [m.group(0).strip() for m in MONEY_RE.finditer(text or "")]


def find_percentages(text: str) -> list[str]:
    return [m.group(0).strip() for m in PERCENT_RE.finditer(text or "")]


#: Characters Streamlit markdown would treat as formatting: ``$`` opens LaTeX,
#: backticks open code, ``*``/``_``/``~`` emphasis, brackets links and colour tags.
_MD_SPECIAL = re.compile(r"([\\`*_~\[\]$])")
_MD_LINE_START = re.compile(r"^(\s*)([#>+|])", re.M)


def md_escape(text: str, html: bool = False) -> str:
    """Make report text safe to pass to Streamlit markdown.

    Streamlit renders text between two ``$`` signs as LaTeX, so a passage with
    two dollar amounts ("$4.25 per acre ... $640K ARR") lost both signs and the
    words between them were drawn as maths, which also overflowed its column.
    Every markdown control character is escaped, so model text always renders
    as the plain words it is. Text already escaped (``\\$``) is not doubled.
    Inside raw HTML the HTML characters are escaped and ``$`` becomes an entity.
    """
    text = str(text or "")
    if html:
        import html as _html

        return _html.escape(text.replace("\\$", "$")).replace("$", "&#36;")
    text = text.replace("\\$", "$")  # undo any escaping the model did itself
    text = _MD_SPECIAL.sub(r"\\\1", text)
    return _MD_LINE_START.sub(r"\1\\\2", text)


def contains_any(text: str, needles: Iterable[str]) -> bool:
    lowered = (text or "").lower()
    return any(n.lower() in lowered for n in needles)


def sentence_containing(text: str, needles: Iterable[str]) -> str | None:
    """Return the first sentence/line mentioning any of ``needles``."""
    for line in clean_lines(text):
        if contains_any(line, needles):
            return line
    return None


def title_case_company(name: str) -> str:
    """Tidy a company name pulled from a title slide (drops trailing noise)."""
    name = normalize_whitespace(name)
    name = re.sub(r"\s*[|–—-]\s*(investor|pitch|deck|presentation).*$", "", name, flags=re.I)
    name = re.sub(r"\s*(confidential|proprietary)\s*$", "", name, flags=re.I)
    return name.strip(" .,-|")
