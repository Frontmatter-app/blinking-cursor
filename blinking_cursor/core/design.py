"""Serializable book design schema: covers, shapes, ornaments, foil, ribbon, and novel interior."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from blinking_cursor.core.models import Book, SpineStyle, look_of

PatternKey = Literal[
    "none",
    "linen",
    "stripes",
    "dots",
    "diamonds",
    "waves",
    "frame",
]
MaterialKey = Literal["cloth", "linen", "leather", "kraft", "matte"]
FinishKey = Literal["ink", "foil_gold", "foil_silver", "deboss", "emboss"]
ShapeKind = Literal["line", "double_line", "rect", "outline_rect", "circle"]
ImageFitKey = Literal["cover", "framed", "top"]
AlignKey = Literal["left", "center", "right"]
HeaderAlignKey = Literal["left", "center", "right", "mirror"]
HeaderModeKey = Literal["alternating", "custom"]
PageNumPosKey = Literal["bottom_outer", "bottom_center", "top_outer", "top_center", "none"]
ParagraphStyleKey = Literal["novel", "modern"]
MarginPresetKey = Literal["narrow", "classic", "generous"]

PATTERNS: tuple[PatternKey, ...] = (
    "none",
    "linen",
    "stripes",
    "dots",
    "diamonds",
    "waves",
    "frame",
)
MATERIALS: tuple[MaterialKey, ...] = ("cloth", "linen", "leather", "kraft", "matte")
FINISHES: tuple[FinishKey, ...] = ("ink", "foil_gold", "foil_silver", "deboss", "emboss")
SHAPE_KINDS: tuple[ShapeKind, ...] = ("line", "double_line", "rect", "outline_rect", "circle")
ORNAMENTS: tuple[str, ...] = ("❦", "✦", "◆", "§", "❖", "❀", "✶", "❧", "— ◆ —")

DEFAULT_WRITING_FONT_SIZE = 12

FONT_CHOICES: tuple[str, ...] = (
    "Georgia",
    "Palatino",
    "Baskerville",
    "Garamond",
    "Times New Roman",
    "Charter",
    "Iowan Old Style",
    "Hoefler Text",
    "Book Antiqua",
    "Cambria",
    "Liberation Serif",
    "Noto Serif",
    "DejaVu Serif",
    "Helvetica Neue",
    "Avenir Next",
    "Gill Sans",
    "Optima",
    "Segoe UI",
    "Inter",
    "Noto Sans",
    "DejaVu Sans",
    "Courier New",
    "Menlo",
    "Consolas",
)

RIBBON_PRESETS: tuple[tuple[str, str], ...] = (
    ("Crimson", "#b83a2d"),
    ("Burgundy", "#73202a"),
    ("Forest", "#2d5a3c"),
    ("Navy", "#233c6e"),
    ("Old Gold", "#b8902a"),
    ("Charcoal", "#33302c"),
    ("Ivory", "#dfd5c2"),
)

PAGE_EDGE_PRESETS: tuple[tuple[str, str], ...] = (
    ("Cream", "#f1eadc"),
    ("Gilt Gold", "#d4af37"),
    ("Crimson", "#8f2a22"),
    ("Obsidian", "#2a2622"),
    ("Sage", "#7c947e"),
)


@dataclass
class TextBoxItem:
    """A freeform draggable, resizable, rotatable, inline-editable text or ornament item."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    text: str = "Text"
    x: float = 0.14
    y: float = 0.24
    w: float = 0.72
    h: float = 0.18
    font_family: str = "Georgia"
    font_size: int = 20
    color: str = "#faf4ea"
    align: AlignKey = "center"
    bold: bool = False
    italic: bool = False
    finish: FinishKey = "ink"
    rotation: float = 0.0
    opacity: float = 1.0
    z_index: int = 10
    role: str = ""  # "title" | "ornament" | ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, default_color: str = "#faf4ea") -> TextBoxItem:
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:8]),
            text=str(raw.get("text", "")),
            x=max(0.0, min(0.95, float(raw.get("x", 0.14)))),
            y=max(0.0, min(0.95, float(raw.get("y", 0.24)))),
            w=max(0.06, min(1.0, float(raw.get("w", 0.72)))),
            h=max(0.05, min(1.0, float(raw.get("h", 0.18)))),
            font_family=str(raw.get("font_family") or "Georgia"),
            font_size=max(8, min(72, int(raw.get("font_size", 20)))),
            color=str(raw.get("color") or default_color),
            align=raw.get("align", "center"),
            bold=bool(raw.get("bold", False)),
            italic=bool(raw.get("italic", False)),
            finish=raw.get("finish", "ink"),
            rotation=max(-180.0, min(180.0, float(raw.get("rotation", 0.0)))),
            opacity=max(0.05, min(1.0, float(raw.get("opacity", 1.0)))),
            z_index=int(raw.get("z_index", 10)),
            role=str(raw.get("role") or ""),
        )


@dataclass
class CanvasShapeItem:
    """A freeform draggable, resizable shape or rule placed on Front, Back, or Spine."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    kind: ShapeKind = "line"
    x: float = 0.16
    y: float = 0.48
    w: float = 0.68
    h: float = 0.04
    color: str = "#ecd391"
    stroke_width: float = 1.8
    opacity: float = 0.85
    rotation: float = 0.0
    z_index: int = 5

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, default_color: str = "#ecd391") -> CanvasShapeItem:
        return cls(
            id=str(raw.get("id") or uuid.uuid4().hex[:8]),
            kind=raw.get("kind", "line"),
            x=max(0.0, min(0.96, float(raw.get("x", 0.16)))),
            y=max(0.0, min(0.96, float(raw.get("y", 0.48)))),
            w=max(0.04, min(1.0, float(raw.get("w", 0.68)))),
            h=max(0.02, min(1.0, float(raw.get("h", 0.04)))),
            color=str(raw.get("color") or default_color),
            stroke_width=max(0.8, min(12.0, float(raw.get("stroke_width", 1.8)))),
            opacity=max(0.05, min(1.0, float(raw.get("opacity", 0.85)))),
            rotation=max(-180.0, min(180.0, float(raw.get("rotation", 0.0)))),
            z_index=int(raw.get("z_index", 5)),
        )


@dataclass
class CoverSideDesign:
    """Design settings for either the front or back cover of a book."""

    bg_color: str = ""
    text_color: str = ""
    accent_color: str = ""
    material: MaterialKey = "cloth"
    pattern: PatternKey = "none"
    image_path: str = ""
    image_fit: ImageFitKey = "framed"
    image_opacity: float = 1.0
    title_text: str = ""
    subtitle_text: str = ""
    font_family: str = "Georgia"
    title_size: int = 20
    title_align: AlignKey = "center"
    show_frame: bool = True
    text_items: list[TextBoxItem] = field(default_factory=list)
    shape_items: list[CanvasShapeItem] = field(default_factory=list)

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any] | None,
        *,
        default_bg: str,
        default_fg: str,
        book_title: str = "",
        is_back: bool = False,
    ) -> CoverSideDesign:
        data = raw or {}
        bg = str(data.get("bg_color") or default_bg)
        fg = str(data.get("text_color") or default_fg)
        accent = str(data.get("accent_color") or fg)
        font = str(data.get("font_family") or "Georgia")
        title_size = int(data.get("title_size", 22))
        align: AlignKey = data.get("title_align", "center")
        title_text = str(data.get("title_text") or "")
        subtitle_text = str(data.get("subtitle_text") or "")

        items: list[TextBoxItem] = []
        if "text_items" in data and isinstance(data["text_items"], list):
            for entry in data["text_items"]:
                if isinstance(entry, dict):
                    items.append(TextBoxItem.from_dict(entry, default_color=fg))
        else:
            if not is_back:
                items.append(
                    TextBoxItem(
                        id="front-title",
                        text=title_text or book_title or "Untitled",
                        x=0.14,
                        y=0.22,
                        w=0.72,
                        h=0.24,
                        font_family=font,
                        font_size=title_size,
                        color=fg,
                        align=align,
                        bold=True,
                        italic=False,
                        role="title",
                    )
                )
                if subtitle_text:
                    items.append(
                        TextBoxItem(
                            id="front-sub",
                            text=subtitle_text,
                            x=0.16,
                            y=0.48,
                            w=0.68,
                            h=0.12,
                            font_family=font,
                            font_size=max(11, int(title_size * 0.62)),
                            color=fg,
                            align=align,
                            bold=False,
                            italic=True,
                        )
                    )
            elif subtitle_text or title_text:
                items.append(
                    TextBoxItem(
                        id="back-blurb",
                        text=subtitle_text or title_text,
                        x=0.14,
                        y=0.20,
                        w=0.72,
                        h=0.44,
                        font_family=font,
                        font_size=13,
                        color=fg,
                        align=align,
                    )
                )

        shapes: list[CanvasShapeItem] = []
        if "shape_items" in data and isinstance(data["shape_items"], list):
            for entry in data["shape_items"]:
                if isinstance(entry, dict):
                    shapes.append(CanvasShapeItem.from_dict(entry, default_color=accent))

        return cls(
            bg_color=bg,
            text_color=fg,
            accent_color=accent,
            material=data.get("material", "cloth"),
            pattern=data.get("pattern", "none"),
            image_path=str(data.get("image_path") or ""),
            image_fit=data.get("image_fit", "framed"),
            image_opacity=max(0.1, min(1.0, float(data.get("image_opacity", 1.0)))),
            title_text=title_text,
            subtitle_text=subtitle_text,
            font_family=font,
            title_size=title_size,
            title_align=align,
            show_frame=bool(data.get("show_frame", True)),
            text_items=items,
            shape_items=shapes,
        )


@dataclass
class SpineDesign:
    """Design settings for the spine (back edge) where the title sits on the shelf."""

    bg_color: str = ""
    text_color: str = ""
    accent_color: str = ""
    material: MaterialKey = "cloth"
    style: SpineStyle = "serif"
    pattern: PatternKey = "none"
    font_family: str = "Georgia"
    title_override: str = ""
    author_text: str = ""
    raised_bands: bool = False
    headband_color: str = "#d6c7ae"
    ribbon_color: str = "#b83a2d"
    text_items: list[TextBoxItem] = field(default_factory=list)
    shape_items: list[CanvasShapeItem] = field(default_factory=list)

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any] | None,
        *,
        default_bg: str,
        default_fg: str,
        default_style: SpineStyle,
        book_title: str = "",
    ) -> SpineDesign:
        data = raw or {}
        bg = str(data.get("bg_color") or default_bg)
        fg = str(data.get("text_color") or default_fg)
        accent = str(data.get("accent_color") or fg)
        style: SpineStyle = data.get("style", default_style)
        font = str(data.get("font_family") or ("Helvetica Neue" if style == "sans" else "Georgia"))
        title_override = str(data.get("title_override") or "")
        author_text = str(data.get("author_text") or "")

        items: list[TextBoxItem] = []
        if "text_items" in data and isinstance(data["text_items"], list):
            for entry in data["text_items"]:
                if isinstance(entry, dict):
                    items.append(TextBoxItem.from_dict(entry, default_color=fg))
        else:
            items.append(
                TextBoxItem(
                    id="spine-title",
                    text=title_override or book_title or "Untitled",
                    x=0.12,
                    y=0.14,
                    w=0.76,
                    h=0.66,
                    font_family=font,
                    font_size=14,
                    color="#ecd391" if style == "foil" else fg,
                    align="center",
                    finish="foil_gold" if style == "foil" else "ink",
                    role="title",
                )
            )
            if author_text:
                items.append(
                    TextBoxItem(
                        id="spine-author",
                        text=author_text,
                        x=0.08,
                        y=0.84,
                        w=0.84,
                        h=0.11,
                        font_family=font,
                        font_size=10,
                        color=fg,
                        align="center",
                        role="author",
                    )
                )

        shapes: list[CanvasShapeItem] = []
        if "shape_items" in data and isinstance(data["shape_items"], list):
            for entry in data["shape_items"]:
                if isinstance(entry, dict):
                    shapes.append(CanvasShapeItem.from_dict(entry, default_color=accent))

        return cls(
            bg_color=bg,
            text_color=fg,
            accent_color=accent,
            material=data.get("material", "cloth"),
            style=style,
            pattern=data.get("pattern", "none"),
            font_family=font,
            title_override=title_override,
            author_text=author_text,
            raised_bands=bool(data.get("raised_bands", False)),
            headband_color=str(data.get("headband_color") or "#d6c7ae"),
            ribbon_color=str(data.get("ribbon_color") or "#b83a2d"),
            text_items=items,
            shape_items=shapes,
        )


@dataclass
class InteriorDesign:
    """Design settings for inside pages: Novel typography, margins, leading, headers, numbers."""

    paper_color: str = "#fcf9f2"
    text_color: str = "#2a2520"
    page_edge_color: str = "#f1eadc"
    paper_texture: bool = True
    font_family: str = "Georgia"
    font_size: int = DEFAULT_WRITING_FONT_SIZE
    line_height: float = 1.55
    margin_preset: MarginPresetKey = "classic"
    paragraph_style: ParagraphStyleKey = "novel"
    chapter_drop_space: bool = True

    # Running page headers (alternating verso Book Title / recto Chapter Title, or custom)
    show_header: bool = True
    header_mode: HeaderModeKey = "alternating"
    header_text: str = ""
    header_align: HeaderAlignKey = "mirror"
    header_font_family: str = "Georgia"
    header_size: int = 10
    header_color: str = "#8d8274"
    header_skip_first_page: bool = True

    # Page numbers (Roman for front matter, Arabic starting at 1 for body)
    show_page_numbers: bool = True
    front_matter_roman: bool = True
    page_number_position: PageNumPosKey = "bottom_outer"
    page_number_color: str = "#8d8274"
    page_number_size: int = 10
    page_number_skip_first_page: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> InteriorDesign:
        data = raw or {}
        return cls(
            paper_color=str(data.get("paper_color") or "#fcf9f2"),
            text_color=str(data.get("text_color") or "#2a2520"),
            page_edge_color=str(data.get("page_edge_color") or "#f1eadc"),
            paper_texture=bool(data.get("paper_texture", True)),
            font_family=str(data.get("font_family") or "Georgia"),
            font_size=max(8, min(36, int(data.get("font_size", DEFAULT_WRITING_FONT_SIZE)))),
            line_height=max(1.15, min(2.2, float(data.get("line_height", 1.55)))),
            margin_preset=data.get("margin_preset", "classic"),
            paragraph_style=data.get("paragraph_style", "novel"),
            chapter_drop_space=bool(data.get("chapter_drop_space", True)),
            show_header=bool(data.get("show_header", True)),
            header_mode=data.get("header_mode", "alternating"),
            header_text=str(data.get("header_text") or ""),
            header_align=data.get("header_align", "mirror"),
            header_font_family=str(data.get("header_font_family") or "Georgia"),
            header_size=max(8, min(18, int(data.get("header_size", 10)))),
            header_color=str(data.get("header_color") or "#8d8274"),
            header_skip_first_page=bool(data.get("header_skip_first_page", True)),
            show_page_numbers=bool(data.get("show_page_numbers", True)),
            front_matter_roman=bool(data.get("front_matter_roman", True)),
            page_number_position=data.get("page_number_position", "bottom_outer"),
            page_number_color=str(data.get("page_number_color") or "#8d8274"),
            page_number_size=max(8, min(16, int(data.get("page_number_size", 10)))),
            page_number_skip_first_page=bool(data.get("page_number_skip_first_page", False)),
        )


@dataclass
class BookDesign:
    """Complete physical design of a book: front, back, spine, and inside pages."""

    front: CoverSideDesign = field(default_factory=CoverSideDesign)
    back: CoverSideDesign = field(default_factory=CoverSideDesign)
    spine: SpineDesign = field(default_factory=SpineDesign)
    interior: InteriorDesign = field(default_factory=InteriorDesign)

    def to_dict(self) -> dict[str, Any]:
        return {
            "front": asdict(self.front),
            "back": asdict(self.back),
            "spine": asdict(self.spine),
            "interior": asdict(self.interior),
        }


def apply_cover_preset(design: BookDesign, preset_name: str, book_title: str) -> None:
    """Apply a tasteful one-click cover preset while preserving the current title."""
    current_front_title = next(
        (
            it.text.strip()
            for it in design.front.text_items
            if it.role == "title" and it.text.strip()
        ),
        "",
    )
    current_spine_title = next(
        (
            it.text.strip()
            for it in design.spine.text_items
            if it.role == "title" and it.text.strip()
        ),
        "",
    )
    title = current_front_title or current_spine_title or book_title or "Untitled"
    if preset_name == "Classic Band":
        design.front.bg_color = "#c85a32"
        design.front.text_color = "#1f1a15"
        design.front.accent_color = "#f6efe2"
        design.front.material = "cloth"
        design.front.pattern = "none"
        design.front.show_frame = False
        design.front.shape_items = [
            CanvasShapeItem(
                id="preset-band",
                kind="rect",
                x=0.06,
                y=0.30,
                w=0.94,
                h=0.34,
                color="#f6efe2",
                opacity=1.0,
                z_index=2,
            ),
            CanvasShapeItem(
                id="preset-rule",
                kind="double_line",
                x=0.18,
                y=0.72,
                w=0.64,
                h=0.03,
                color="#f6efe2",
                opacity=0.85,
                z_index=3,
            ),
        ]
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.14,
                y=0.34,
                w=0.74,
                h=0.26,
                font_family="Helvetica Neue",
                font_size=22,
                color="#1f1a15",
                align="center",
                bold=True,
                role="title",
            )
        ]
        design.back.bg_color = "#c85a32"
        design.spine.bg_color = "#c85a32"
        design.spine.text_color = "#f6efe2"
    elif preset_name == "Gold Foil":
        design.front.bg_color = "#1c2d42"
        design.front.text_color = "#ecd391"
        design.front.accent_color = "#d4b468"
        design.front.material = "leather"
        design.front.pattern = "frame"
        design.front.show_frame = True
        design.front.shape_items = [
            CanvasShapeItem(
                id="preset-line",
                kind="line",
                x=0.28,
                y=0.52,
                w=0.44,
                h=0.02,
                color="#d4b468",
                opacity=0.9,
                z_index=3,
            )
        ]
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.14,
                y=0.22,
                w=0.72,
                h=0.26,
                font_family="Baskerville",
                font_size=24,
                color="#ecd391",
                align="center",
                bold=True,
                finish="foil_gold",
                role="title",
            ),
            TextBoxItem(
                id="front-orn",
                text="❦",
                x=0.38,
                y=0.58,
                w=0.24,
                h=0.10,
                font_family="Georgia",
                font_size=22,
                color="#ecd391",
                align="center",
                finish="foil_gold",
                role="ornament",
            ),
        ]
        design.back.bg_color = "#1c2d42"
        design.spine.bg_color = "#1c2d42"
        design.spine.style = "foil"
        design.spine.raised_bands = True
        design.spine.ribbon_color = "#b8902a"
        design.interior.page_edge_color = "#d4af37"
    elif preset_name == "Vintage Label":
        design.front.bg_color = "#3b5944"
        design.front.text_color = "#2a2520"
        design.front.accent_color = "#e9dec9"
        design.front.material = "linen"
        design.front.pattern = "linen"
        design.front.show_frame = True
        design.front.shape_items = [
            CanvasShapeItem(
                id="preset-plate",
                kind="rect",
                x=0.16,
                y=0.18,
                w=0.68,
                h=0.34,
                color="#f4ecda",
                opacity=1.0,
                z_index=2,
            ),
            CanvasShapeItem(
                id="preset-plate-border",
                kind="outline_rect",
                x=0.19,
                y=0.20,
                w=0.62,
                h=0.30,
                color="#7c6f5b",
                stroke_width=1.2,
                opacity=0.8,
                z_index=3,
            ),
        ]
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.22,
                y=0.23,
                w=0.56,
                h=0.24,
                font_family="Palatino",
                font_size=20,
                color="#2a2520",
                align="center",
                bold=True,
                role="title",
            )
        ]
        design.back.bg_color = "#3b5944"
        design.spine.bg_color = "#3b5944"
        design.spine.style = "label"
    elif preset_name == "Noir Leather":
        design.front.bg_color = "#22201e"
        design.front.text_color = "#e8e0d2"
        design.front.accent_color = "#c5a45c"
        design.front.material = "leather"
        design.front.pattern = "none"
        design.front.show_frame = True
        design.front.shape_items = []
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.14,
                y=0.26,
                w=0.72,
                h=0.24,
                font_family="Georgia",
                font_size=24,
                color="#e8e0d2",
                align="center",
                bold=True,
                finish="deboss",
                role="title",
            )
        ]
        design.back.bg_color = "#22201e"
        design.spine.bg_color = "#22201e"
        design.spine.raised_bands = True
        design.spine.ribbon_color = "#8f2a22"
        design.interior.page_edge_color = "#2a2622"
    elif preset_name == "Kraft Paper":
        design.front.bg_color = "#c4a782"
        design.front.text_color = "#2a2016"
        design.front.accent_color = "#6b543b"
        design.front.material = "kraft"
        design.front.pattern = "dots"
        design.front.show_frame = True
        design.front.shape_items = []
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.14,
                y=0.24,
                w=0.72,
                h=0.24,
                font_family="Courier New",
                font_size=20,
                color="#2a2016",
                align="center",
                bold=True,
                role="title",
            )
        ]
        design.back.bg_color = "#c4a782"
        design.spine.bg_color = "#c4a782"
        design.spine.text_color = "#2a2016"
    else:  # Minimal Cloth
        design.front.bg_color = "#2c7a76"
        design.front.text_color = "#faf4ea"
        design.front.accent_color = "#faf4ea"
        design.front.material = "cloth"
        design.front.pattern = "none"
        design.front.show_frame = True
        design.front.shape_items = []
        design.front.text_items = [
            TextBoxItem(
                id="front-title",
                text=title,
                x=0.14,
                y=0.24,
                w=0.72,
                h=0.24,
                font_family="Georgia",
                font_size=22,
                color="#faf4ea",
                align="center",
                bold=True,
                role="title",
            )
        ]
        design.back.bg_color = "#2c7a76"
        design.spine.bg_color = "#2c7a76"
        design.spine.text_color = "#faf4ea"
        design.spine.raised_bands = False


COVER_PRESETS: tuple[str, ...] = (
    "Minimal Cloth",
    "Classic Band",
    "Gold Foil",
    "Vintage Label",
    "Noir Leather",
    "Kraft Paper",
)


def design_of(book: Book) -> BookDesign:
    """Resolve effective BookDesign for a book, merging saved design over deterministic defaults."""
    look = look_of(book.id, book.page_count, book.size)
    raw = book.metadata.get("design")
    raw_dict = raw if isinstance(raw, dict) else {}

    front = CoverSideDesign.from_dict(
        raw_dict.get("front"),
        default_bg=look.color,
        default_fg=look.fg,
        book_title=book.title,
        is_back=False,
    )
    back = CoverSideDesign.from_dict(
        raw_dict.get("back"),
        default_bg=front.bg_color,
        default_fg=front.text_color,
        book_title=book.title,
        is_back=True,
    )
    spine = SpineDesign.from_dict(
        raw_dict.get("spine"),
        default_bg=front.bg_color,
        default_fg=front.text_color,
        default_style=look.style,
        book_title=book.title,
    )
    interior = InteriorDesign.from_dict(raw_dict.get("interior"))
    return BookDesign(front=front, back=back, spine=spine, interior=interior)


def save_design_to_book(book: Book, design: BookDesign) -> None:
    """Store serialized BookDesign inside book.metadata['design']."""
    book.metadata["design"] = design.to_dict()
