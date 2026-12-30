"""Centralised layout configuration and drawing primitives for the one-pager.

Every geometric constant lives in :class:`LayoutConfig`.  The page-fit loop in
``pdf_generator`` works by producing progressively tighter configs, so nothing
here may hard-code a font size or a gap.

All primitives accept ``draw=False``.  In that mode they compute and return the
exact height they *would* consume without emitting anything, which makes the
measure pass and the draw pass share one code path.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

# --------------------------------------------------------------------------
# Page geometry
# --------------------------------------------------------------------------
PAGE_WIDTH, PAGE_HEIGHT = landscape(letter)  # 792 x 612 pt = 11 x 8.5 in

FONT_REGULAR = "Helvetica"
FONT_BOLD = "Helvetica-Bold"
FONT_OBLIQUE = "Helvetica-Oblique"

# --------------------------------------------------------------------------
# Restrained institutional palette
# --------------------------------------------------------------------------
INK = HexColor("#1A1F2B")
INK_SOFT = HexColor("#454C5A")
MUTED = HexColor("#6B7280")
RULE = HexColor("#D2D7DF")
BAND = HexColor("#F1F3F7")
BAND_DARK = HexColor("#E4E8EF")
WHITE = HexColor("#FFFFFF")

POSITIVE = HexColor("#1E6B3C")  # strong / positive
WATCH = HexColor("#B0771B")  # moderate / watch
CONCERN = HexColor("#9B2C2C")  # weak / concern
UNKNOWN = HexColor("#8A9099")  # not stated

STATUS_COLORS: dict[str, Color] = {
    "positive": POSITIVE,
    "watch": WATCH,
    "concern": CONCERN,
    "unknown": UNKNOWN,
}


def score_color(score: float) -> Color:
    """Green >= 7, amber >= 5, red > 0, grey when there is no evidence at all."""
    if score <= 0:
        return UNKNOWN
    if score >= 7.0:
        return POSITIVE
    if score >= 5.0:
        return WATCH
    return CONCERN


def fit_color(label: str) -> Color:
    key = (label or "").upper()
    if "STRONG" in key or key in {"YES", "ADVANCE TO SCREENING"}:
        return POSITIVE
    if "MODERATE" in key or "CONDITION" in key or key == "UNCLEAR":
        return WATCH
    if "WEAK" in key or "PASS" in key or "DECLINE" in key or key == "NO" or "REVISIT" in key:
        return CONCERN
    return UNKNOWN


def value_color(value: str) -> Color:
    """Grey out 'Not stated' so absent data is visually distinct from data."""
    return UNKNOWN if (value or "").strip().lower() == "not stated" else INK


@dataclass(frozen=True)
class LayoutConfig:
    """All tunable geometry for the one-page report."""

    page_width: float = PAGE_WIDTH
    page_height: float = PAGE_HEIGHT
    margin_x: float = 24.0
    margin_top: float = 22.0
    margin_bottom: float = 20.0

    font_micro: float = 5.6
    font_small: float = 6.6
    font_body: float = 7.6
    font_label: float = 6.4
    font_section: float = 8.2
    font_header: float = 21.0
    font_metric: float = 10.5

    line_gap: float = 1.25  # multiplied by font size
    section_padding: float = 5.0
    section_gap: float = 7.0
    column_gap: float = 12.0
    bullet_gap: float = 2.6

    #: Content-condensation level (0 = full text, higher = terser).
    condense: int = 0

    #: Blank-template mode: render fixed-vocabulary slots (badges, scores, the
    #: readiness numbers) as bracketed placeholders instead of real values, so the
    #: structure template can be produced by the same renderer as a real report.
    template_mode: bool = False

    @property
    def content_width(self) -> float:
        return self.page_width - 2 * self.margin_x

    @property
    def content_top(self) -> float:
        return self.page_height - self.margin_top

    @property
    def content_bottom(self) -> float:
        return self.margin_bottom

    @property
    def content_height(self) -> float:
        return self.content_top - self.content_bottom

    def scaled(self, factor: float, condense: int | None = None) -> "LayoutConfig":
        """A tighter copy of this config used by the page-fit loop."""
        return replace(
            self,
            font_micro=self.font_micro * factor,
            font_small=self.font_small * factor,
            font_body=self.font_body * factor,
            font_label=self.font_label * factor,
            font_section=self.font_section * factor,
            font_header=self.font_header * max(factor, 0.8),
            font_metric=self.font_metric * factor,
            line_gap=max(1.05, self.line_gap * (0.985 if factor < 1 else 1.0)),
            section_padding=self.section_padding * factor,
            section_gap=self.section_gap * factor,
            bullet_gap=self.bullet_gap * factor,
            condense=self.condense if condense is None else condense,
        )


DEFAULT_LAYOUT = LayoutConfig()


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------


def text_width(text: str, font: str, size: float) -> float:
    return stringWidth(text or "", font, size)


def wrap_text(text: str, font: str, size: float, max_width: float) -> list[str]:
    """Greedy word wrap; long unbreakable tokens are hard-split."""
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if text_width(candidate, font, size) <= max_width or not current:
            if text_width(candidate, font, size) > max_width and not current:
                # Single word wider than the column: hard split it.
                chunk = ""
                for char in word:
                    if text_width(chunk + char, font, size) > max_width and chunk:
                        lines.append(chunk)
                        chunk = char
                    else:
                        chunk += char
                current = chunk
                continue
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def truncate_to_width(text: str, font: str, size: float, max_width: float) -> str:
    """Clip a single line to ``max_width``, adding an ellipsis when clipped."""
    text = (text or "").strip()
    if text_width(text, font, size) <= max_width:
        return text
    ellipsis = "…"
    while text and text_width(text + ellipsis, font, size) > max_width:
        text = text[:-1]
    return text.rstrip() + ellipsis


def line_height(size: float, cfg: LayoutConfig) -> float:
    return size * cfg.line_gap


# --------------------------------------------------------------------------
# Drawing primitives -- each returns the height it consumed
# --------------------------------------------------------------------------


def draw_paragraph(
    canvas: Canvas | None,
    text: str,
    x: float,
    y: float,
    width: float,
    cfg: LayoutConfig,
    size: float | None = None,
    font: str = FONT_REGULAR,
    color: Color = INK,
    max_lines: int | None = None,
) -> float:
    """Draw wrapped text with ``y`` as the top edge; returns the height used."""
    size = size or cfg.font_body
    lines = wrap_text(text, font, size, width)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = truncate_to_width(lines[-1] + " …", font, size, width)
    lh = line_height(size, cfg)
    if canvas is not None:
        canvas.setFont(font, size)
        canvas.setFillColor(color)
        for index, line in enumerate(lines):
            canvas.drawString(x, y - size - index * lh, line)
    return len(lines) * lh


def draw_section_header(
    canvas: Canvas | None,
    title: str,
    x: float,
    y: float,
    width: float,
    cfg: LayoutConfig,
    accent: Color | None = None,
) -> float:
    """A ruled small-caps style section header."""
    size = cfg.font_section
    if canvas is not None:
        canvas.setFont(FONT_BOLD, size)
        canvas.setFillColor(INK)
        canvas.drawString(x, y - size, title.upper())
        canvas.setStrokeColor(accent or RULE)
        canvas.setLineWidth(0.7)
        rule_y = y - size - 2.6
        canvas.line(x, rule_y, x + width, rule_y)
    return size + 6.0


def draw_bullets(
    canvas: Canvas | None,
    items: Sequence[str],
    x: float,
    y: float,
    width: float,
    cfg: LayoutConfig,
    size: float | None = None,
    color: Color = INK_SOFT,
    marker: str = "▪",
    max_lines_per_item: int | None = None,
) -> float:
    """A tight bulleted list."""
    size = size or cfg.font_body
    indent = size + 1.5
    used = 0.0
    for item in items:
        if canvas is not None:
            canvas.setFont(FONT_REGULAR, size)
            canvas.setFillColor(MUTED)
            canvas.drawString(x, y - used - size, marker)
        used += draw_paragraph(
            canvas,
            item,
            x + indent,
            y - used,
            width - indent,
            cfg,
            size=size,
            color=color,
            max_lines=max_lines_per_item,
        )
        used += cfg.bullet_gap
    return used


def draw_kv_row(
    canvas: Canvas | None,
    label: str,
    value: str,
    x: float,
    y: float,
    width: float,
    cfg: LayoutConfig,
    label_ratio: float = 0.46,
) -> float:
    """One ``LABEL .... value`` row with a hairline separator."""
    label_size = cfg.font_label
    value_size = cfg.font_body
    row_height = max(label_size, value_size) * cfg.line_gap + 1.6
    if canvas is not None:
        baseline = y - value_size - 0.5
        canvas.setFont(FONT_BOLD, label_size)
        canvas.setFillColor(MUTED)
        canvas.drawString(x, baseline, label.upper())
        canvas.setFont(FONT_REGULAR, value_size)
        canvas.setFillColor(value_color(value))
        value_x = x + width * label_ratio
        canvas.drawString(
            value_x,
            baseline,
            truncate_to_width(value, FONT_REGULAR, value_size, width * (1 - label_ratio)),
        )
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.3)
        canvas.line(x, y - row_height + 1.0, x + width, y - row_height + 1.0)
    return row_height


def draw_score_cell(
    canvas: Canvas | None,
    label: str,
    score: float,
    x: float,
    y: float,
    width: float,
    cfg: LayoutConfig,
) -> float:
    """A compact score tile: label, numeric value, and a 0-10 bar."""
    label_size = cfg.font_label
    value_size = cfg.font_metric
    bar_height = max(2.4, 3.0 * (cfg.font_body / DEFAULT_LAYOUT.font_body))
    height = label_size + value_size + bar_height + 6.0
    if canvas is not None:
        color = UNKNOWN if cfg.template_mode else score_color(score)
        canvas.setFont(FONT_BOLD, label_size)
        canvas.setFillColor(MUTED)
        canvas.drawString(x, y - label_size, label.upper())
        value_text = "[0–10]" if cfg.template_mode else f"{score:.1f}"
        canvas.setFont(FONT_BOLD, value_size if not cfg.template_mode else value_size * 0.72)
        canvas.setFillColor(color)
        canvas.drawString(x, y - label_size - value_size - 1.0, value_text)
        bar_y = y - height + 2.0
        canvas.setFillColor(BAND_DARK)
        canvas.rect(x, bar_y, width, bar_height, stroke=0, fill=1)
        if not cfg.template_mode:
            canvas.setFillColor(color)
            canvas.rect(
                x, bar_y, width * max(0.0, min(1.0, score / 10.0)), bar_height, stroke=0, fill=1
            )
    return height


def draw_badge(
    canvas: Canvas | None,
    text: str,
    x: float,
    y: float,
    cfg: LayoutConfig,
    color: Color,
    size: float | None = None,
    padding: float = 4.0,
) -> tuple[float, float]:
    """A filled status pill; returns ``(width, height)``."""
    size = size or cfg.font_small
    width = text_width(text.upper(), FONT_BOLD, size) + padding * 2
    height = size + padding
    if canvas is not None:
        canvas.setFillColor(color)
        canvas.roundRect(x, y - height, width, height, 1.8, stroke=0, fill=1)
        canvas.setFillColor(WHITE)
        canvas.setFont(FONT_BOLD, size)
        canvas.drawString(x + padding, y - height + padding * 0.62, text.upper())
    return width, height


def draw_panel(
    canvas: Canvas | None,
    x: float,
    y: float,
    width: float,
    height: float,
    fill: Color = BAND,
    stroke: Color | None = None,
) -> None:
    """Background panel behind a section (drawn before its content)."""
    if canvas is None:
        return
    canvas.setFillColor(fill)
    if stroke is not None:
        canvas.setStrokeColor(stroke)
        canvas.setLineWidth(0.6)
    canvas.rect(x, y - height, width, height, stroke=1 if stroke else 0, fill=1)


def draw_rule(
    canvas: Canvas | None, x: float, y: float, width: float, color: Color = RULE, weight: float = 0.6
) -> float:
    if canvas is not None:
        canvas.setStrokeColor(color)
        canvas.setLineWidth(weight)
        canvas.line(x, y, x + width, y)
    return weight


def columns(cfg: LayoutConfig, ratio: float = 0.5) -> tuple[float, float, float, float]:
    """Return ``(left_x, left_width, right_x, right_width)``."""
    usable = cfg.content_width - cfg.column_gap
    left_width = usable * ratio
    right_width = usable - left_width
    left_x = cfg.margin_x
    right_x = left_x + left_width + cfg.column_gap
    return left_x, left_width, right_x, right_width


def condense_items(items: Iterable[str], cfg: LayoutConfig, limit: int) -> list[str]:
    """Apply the current condensation level to a list of bullet strings."""
    result = list(items)[:limit]
    if cfg.condense >= 1:
        result = [_shorten(item, 165) for item in result]
    if cfg.condense >= 2:
        result = [_shorten(item, 125) for item in result]
    if cfg.condense >= 3:
        result = [_shorten(item, 95) for item in result[: max(3, limit - 1)]]
    return result


def _shorten(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:.") + "…"
