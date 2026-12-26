"""Manuscript exporters: Markdown, HTML, EPUB 3, DOCX, print PDF, and wraparound cover."""

from __future__ import annotations

import html
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PyQt6.QtCore import QBuffer, QIODevice, QMarginsF, QRectF, QSizeF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QTextDocument,
)

from blinking_cursor.core.design import design_of
from blinking_cursor.core.i18n import current_language, current_locale
from blinking_cursor.core.models import BOOK_SIZES, Book, normalize_book_size
from blinking_cursor.core.storage import BookRepository
from blinking_cursor.ui.book_renderer import draw_back_cover, draw_front_cover, draw_spine

RX_BOLD = re.compile(r"\*\*(.+?)\*\*")
RX_ITALIC = re.compile(r"(?<!\w)_(.+?)_(?!\w)")
RX_STRIKE = re.compile(r"~~(.+?)~~")
RX_MARK = re.compile(r"==(.+?)==")
RX_LINK = re.compile(r"\[([^\]]+)\]\(([^\s)]+)\)")
RX_VSPACE = re.compile(r"^\[vspace:(\d+)\]$", re.IGNORECASE)
RX_OL_ITEM = re.compile(r"^\d+\.\s+(.*)$")
RX_UL_ITEM = re.compile(r"^[-*]\s+(.*)$")

# Inline token pattern for DOCX rich-run parsing
RX_INLINE_TOKEN = re.compile(
    r"(\*\*[^*]+?\*\*|(?<!\w)_[^_]+?_(?!\w)|~~[^~]+?~~|==[^=]+?==|"
    r"\[b\].*?\[/b\]|\[i\].*?\[/i\]|\[u\].*?\[/u\]|\[s\].*?\[/s\]|\[m\].*?\[/m\]|"
    r"\[sup\].*?\[/sup\]|\[sub\].*?\[/sub\]|\[br\])",
    re.IGNORECASE,
)


def _book_language_and_rtl(book: Book) -> tuple[str, bool]:
    """Resolve language code and RTL flag for exported HTML/EPUB/DOCX documents."""
    raw = book.metadata.get("language")
    if isinstance(raw, str) and raw.strip():
        lang = raw.strip().lower()
        return lang, lang.startswith(("ar", "he", "fa", "ur"))
    return current_language(), current_locale().rtl


def _book_stats(book: Book) -> tuple[int, int]:
    """Compute (word_count, char_count) across body + non-comment text for [field:...] expansion."""
    words = 0
    chars = 0
    for pg in book.pages:
        for line in pg.content.splitlines():
            s = line.strip()
            if not s or s.startswith(("%", "@")):
                continue
            cleaned = re.sub(r"\[[^\]]+\]", "", s)
            words += len(cleaned.split())
            chars += len(cleaned)
    return words, chars


def _expand_fields(text: str, words: int, chars: int) -> str:
    return text.replace("[field:textWords]", f"{words:,}").replace(
        "[field:textChars]", f"{chars:,}"
    )


def _inline_to_html(text: str) -> str:
    """Convert inline markdown & shortcodes into clean XHTML."""
    s = html.escape(text, quote=False)
    s = RX_LINK.sub(r'<a href="\2">\1</a>', s)
    s = RX_BOLD.sub(r"<strong>\1</strong>", s)
    s = RX_ITALIC.sub(r"<em>\1</em>", s)
    s = RX_STRIKE.sub(r"<del>\1</del>", s)
    s = RX_MARK.sub(r"<mark>\1</mark>", s)

    replacements = (
        ("[b]", "<strong>"),
        ("[/b]", "</strong>"),
        ("[i]", "<em>"),
        ("[/i]", "</em>"),
        ("[s]", "<del>"),
        ("[/s]", "</del>"),
        ("[u]", "<u>"),
        ("[/u]", "</u>"),
        ("[m]", "<mark>"),
        ("[/m]", "</mark>"),
        ("[sup]", "<sup>"),
        ("[/sup]", "</sup>"),
        ("[sub]", "<sub>"),
        ("[/sub]", "</sub>"),
        ("[br]", "<br />"),
    )
    for src, dst in replacements:
        s = re.sub(re.escape(src), dst, s, flags=re.IGNORECASE)
    return s


def _page_to_xhtml_blocks(content: str, words: int, chars: int) -> str:
    """Convert one plain-markdown page into semantic XHTML paragraphs, headings, and lists."""
    expanded = _expand_fields(content, words, chars)
    out: list[str] = []
    first_para_after_heading = True
    open_list: str | None = None  # "ul" or "ol"

    def _close_list() -> None:
        nonlocal open_list
        if open_list is not None:
            out.append(f"</{open_list}>")
            open_list = None

    for raw_line in expanded.splitlines():
        s = raw_line.strip()
        if not s:
            _close_list()
            continue
        if s.startswith(("%", "@")):
            continue

        ul_m = RX_UL_ITEM.match(s)
        ol_m = RX_OL_ITEM.match(s)
        if ul_m:
            if open_list != "ul":
                _close_list()
                out.append("<ul>")
                open_list = "ul"
            out.append(f"<li>{_inline_to_html(ul_m.group(1).strip())}</li>")
            first_para_after_heading = True
            continue
        if ol_m:
            if open_list != "ol":
                _close_list()
                out.append("<ol>")
                open_list = "ol"
            out.append(f"<li>{_inline_to_html(ol_m.group(1).strip())}</li>")
            first_para_after_heading = True
            continue

        _close_list()

        vm = RX_VSPACE.match(s)
        if vm:
            em = max(1, min(12, int(vm.group(1))))
            out.append(f'<div class="vspace" style="height:{em}em"></div>')
            continue

        if s.startswith(("#! ", "# ")):
            out.append(f"<h1>{_inline_to_html(s.lstrip('#!').strip())}</h1>")
            first_para_after_heading = True
        elif s.startswith(("##! ", "## ")):
            out.append(f"<h2>{_inline_to_html(s.lstrip('#!').strip())}</h2>")
            first_para_after_heading = True
        elif s.startswith(("###! ", "### ")):
            out.append(f"<h3>{_inline_to_html(s.lstrip('#!').strip())}</h3>")
            first_para_after_heading = True
        elif s.startswith("#### "):
            out.append(f"<h4>{_inline_to_html(s[5:].strip())}</h4>")
            first_para_after_heading = True
        elif s.startswith(">>") and s.endswith("<<"):
            inner = s[2:-2].strip()
            out.append(f'<p class="center">{_inline_to_html(inner)}</p>')
            first_para_after_heading = True
        elif s.startswith(">>"):
            out.append(f'<p class="right">{_inline_to_html(s[2:].strip())}</p>')
            first_para_after_heading = True
        elif s.endswith("<<"):
            out.append(f'<p class="left">{_inline_to_html(s[:-2].strip())}</p>')
            first_para_after_heading = True
        elif s.startswith("> "):
            out.append(f"<blockquote><p>{_inline_to_html(s[2:].strip())}</p></blockquote>")
            first_para_after_heading = True
        else:
            cls = "first" if first_para_after_heading else "body"
            out.append(f'<p class="{cls}">{_inline_to_html(s)}</p>')
            first_para_after_heading = False

    _close_list()
    return "\n".join(out)


def _novel_css(book: Book, *, rtl: bool = False) -> str:
    d = design_of(book).interior
    indent = "1.6em" if d.paragraph_style == "novel" else "0"
    p_gap = "0" if d.paragraph_style == "novel" else "0.85em"
    dir_css = "direction: rtl; text-align: right; " if rtl else ""
    return (
        f"body {{ {dir_css}font-family: '{d.font_family}', Georgia, serif; "
        f"font-size: {d.font_size}pt; line-height: {d.line_height:.2f}; "
        f"color: {d.text_color}; background: {d.paper_color}; "
        f"max-width: 38em; margin: 2.5em auto; padding: 0 1.5em; }}\n"
        "h1, h2 { text-align: center; font-weight: 600; margin: 2.2em 0 1em 0; }\n"
        "h3, h4 { font-weight: 600; margin: 1.4em 0 0.6em 0; }\n"
        f"p.body {{ text-indent: {indent}; margin: 0 0 {p_gap} 0; text-align: justify; }}\n"
        f"p.first {{ text-indent: 0; margin: 0 0 {p_gap} 0; text-align: justify; }}\n"
        "p.center { text-align: center; text-indent: 0; margin: 0.5em 0; }\n"
        "p.right { text-align: right; text-indent: 0; margin: 0.5em 0; }\n"
        "p.left { text-align: left; text-indent: 0; margin: 0.5em 0; }\n"
        "blockquote { margin: 0.8em 2em; font-style: italic; }\n"
        "ul, ol { margin: 0.6em 0 0.8em 1.8em; }\n"
        "li { margin: 0.25em 0; }\n"
        "mark { background: #f4e3a3; padding: 0 2px; }\n"
        "section.page { page-break-after: always; }\n"
    )


def export_markdown(book: Book, destination: Path) -> Path:
    """Export the full book as a single compiled plain-Markdown manuscript."""
    words, chars = _book_stats(book)
    chunks: list[str] = []
    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        lines: list[str] = []
        for raw in _expand_fields(pg.content, words, chars).splitlines():
            s = raw.strip()
            if s.startswith(("%", "@")):
                continue
            if RX_VSPACE.match(s):
                lines.append("")
                continue
            if s.startswith(("#! ", "##! ", "###! ")):
                hashes = s.split("!", 1)[0]
                lines.append(f"{hashes} {s.split('!', 1)[1].strip()}")
            elif s.startswith(">>") and s.endswith("<<"):
                lines.append(s[2:-2].strip())
            else:
                lines.append(raw.replace("[br]", "  "))
        body = "\n".join(lines).strip()
        if body:
            chunks.append(body)

    out = Path(destination)
    out.write_text("\n\n---\n\n".join(chunks) + "\n", encoding="utf-8")
    return out


def export_html(book: Book, destination: Path) -> Path:
    """Export the book as a standalone styled HTML manuscript with Novel typography."""
    words, chars = _book_stats(book)
    lang, rtl = _book_language_and_rtl(book)
    dir_attr = ' dir="rtl"' if rtl else ""
    sections: list[str] = []
    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        inner = _page_to_xhtml_blocks(pg.content, words, chars)
        if inner:
            sections.append(f'<section class="page" data-kind="{pg.kind}">\n{inner}\n</section>')

    doc = (
        "<!DOCTYPE html>\n"
        f'<html lang="{html.escape(lang)}"{dir_attr}>\n<head>\n<meta charset="utf-8" />\n'
        f"<title>{html.escape(book.title)}</title>\n"
        f"<style>\n{_novel_css(book, rtl=rtl)}</style>\n"
        "</head>\n<body>\n" + "\n".join(sections) + "\n</body>\n</html>\n"
    )
    out = Path(destination)
    out.write_text(doc, encoding="utf-8")
    return out


def _render_cover_png(book: Book, repository: BookRepository | None) -> bytes:
    """Render the book's custom designed Front Cover to high-res PNG bytes for EPUB/PDF."""
    spec = BOOK_SIZES[normalize_book_size(book.size)]
    h = 1200
    w = int(round(h * spec.page_aspect))
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    resolver = repository.resolve_book_asset if repository is not None else None
    draw_front_cover(
        p,
        QRectF(0, 0, w, h),
        book,
        design=design_of(book),
        asset_resolver=resolver,
        show_page_edge=False,
        show_ribbon_peek=False,
    )
    p.end()

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def export_epub(book: Book, destination: Path, repository: BookRepository | None = None) -> Path:
    """Export the book as a standards-compliant EPUB 3 archive."""
    words, chars = _book_stats(book)
    lang, rtl = _book_language_and_rtl(book)
    dir_attr = ' dir="rtl"' if rtl else ""
    page_prog = ' page-progression-direction="rtl"' if rtl else ""
    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_DNS, f'blinking-cursor.{book.id}')}"
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    css = _novel_css(book, rtl=rtl)
    cover_bytes = _render_cover_png(book, repository)

    chapters: list[tuple[str, str, str]] = []
    for idx, pg in enumerate(book.pages):
        if pg.kind == "endpaper":
            continue
        inner = _page_to_xhtml_blocks(pg.content, words, chars)
        if not inner:
            continue
        sec_title = pg.section or book.chapter_title_at(idx) or f"Page {idx + 1}"
        fname = f"sec_{idx + 1:04d}.xhtml"
        xhtml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<!DOCTYPE html>\n"
            f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html.escape(lang)}"{dir_attr}>\n'
            "<head>\n"
            f"<title>{html.escape(sec_title)}</title>\n"
            '<link rel="stylesheet" type="text/css" href="styles.css" />\n'
            "</head>\n<body>\n"
            f"{inner}\n"
            "</body>\n</html>\n"
        )
        chapters.append((fname, sec_title, xhtml))

    cover_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{html.escape(lang)}">\n'
        f"<head><title>{html.escape(book.title)}</title></head>\n"
        '<body style="margin:0;padding:0;text-align:center;">'
        '<img src="cover.png" alt="Cover" style="max-width:100%;max-height:100%;" />'
        "</body></html>\n"
    )

    nav_items = "\n".join(
        f'<li><a href="{fname}">{html.escape(sec_title)}</a></li>'
        for fname, sec_title, _ in chapters
    )
    nav_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE html>\n"
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
        f' lang="{html.escape(lang)}"{dir_attr}>\n'
        "<head><title>Contents</title></head>\n"
        '<body><nav epub:type="toc"><h1>Contents</h1><ol>\n'
        f"{nav_items}\n"
        "</ol></nav></body></html>\n"
    )

    manifest_entries = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '<item id="css" href="styles.css" media-type="text/css" />',
        '<item id="cover-img" href="cover.png" media-type="image/png" properties="cover-image" />',
        '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />',
    ]
    spine_entries = ['<itemref idref="cover" />']
    for i, (fname, _, _) in enumerate(chapters):
        cid = f"sec{i + 1}"
        manifest_entries.append(
            f'<item id="{cid}" href="{fname}" media-type="application/xhtml+xml" />'
        )
        spine_entries.append(f'<itemref idref="{cid}" />')

    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="uid">{book_uuid}</dc:identifier>\n'
        f"<dc:title>{html.escape(book.title)}</dc:title>\n"
        f"<dc:language>{html.escape(lang)}</dc:language>\n"
        f'<meta property="dcterms:modified">{modified}</meta>\n'
        "</metadata>\n"
        "<manifest>\n" + "\n".join(manifest_entries) + "\n</manifest>\n"
        f"<spine{page_prog}>\n" + "\n".join(spine_entries) + "\n</spine>\n"
        "</package>\n"
    )

    container_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "<rootfiles>\n"
        '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml" />\n'
        "</rootfiles>\n</container>\n"
    )

    out = Path(destination)
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip", compress_type=ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml)
        zf.writestr("OEBPS/styles.css", css)
        zf.writestr("OEBPS/cover.png", cover_bytes)
        zf.writestr("OEBPS/cover.xhtml", cover_xhtml)
        for fname, _, xhtml in chapters:
            zf.writestr(f"OEBPS/{fname}", xhtml)
    return out


def _docx_runs_xml(text: str) -> str:
    """Convert inline markdown and shortcodes into OOXML <w:r> elements."""
    parts: list[str] = []
    pos = 0
    for m in RX_INLINE_TOKEN.finditer(text):
        if m.start() > pos:
            plain = text[pos : m.start()]
            parts.append(f'<w:r><w:t xml:space="preserve">{xml_escape(plain)}</w:t></w:r>')
        tok = m.group(0)
        low = tok.lower()
        rpr = ""
        inner = tok
        if low == "[br]":
            parts.append("<w:r><w:br/></w:r>")
            pos = m.end()
            continue
        if tok.startswith("**") and tok.endswith("**"):
            rpr = "<w:b/>"
            inner = tok[2:-2]
        elif tok.startswith("_") and tok.endswith("_"):
            rpr = "<w:i/>"
            inner = tok[1:-1]
        elif tok.startswith("~~") and tok.endswith("~~"):
            rpr = "<w:strike/>"
            inner = tok[2:-2]
        elif tok.startswith("==") and tok.endswith("=="):
            rpr = '<w:highlight w:val="yellow"/>'
            inner = tok[2:-2]
        elif low.startswith("[b]") and low.endswith("[/b]"):
            rpr = "<w:b/>"
            inner = tok[3:-4]
        elif low.startswith("[i]") and low.endswith("[/i]"):
            rpr = "<w:i/>"
            inner = tok[3:-4]
        elif low.startswith("[u]") and low.endswith("[/u]"):
            rpr = '<w:u w:val="single"/>'
            inner = tok[3:-4]
        elif low.startswith("[s]") and low.endswith("[/s]"):
            rpr = "<w:strike/>"
            inner = tok[3:-4]
        elif low.startswith("[m]") and low.endswith("[/m]"):
            rpr = '<w:highlight w:val="yellow"/>'
            inner = tok[3:-4]
        elif low.startswith("[sup]") and low.endswith("[/sup]"):
            rpr = '<w:vertAlign w:val="superscript"/>'
            inner = tok[5:-6]
        elif low.startswith("[sub]") and low.endswith("[/sub]"):
            rpr = '<w:vertAlign w:val="subscript"/>'
            inner = tok[5:-6]
        rpr_xml = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
        parts.append(f'<w:r>{rpr_xml}<w:t xml:space="preserve">{xml_escape(inner)}</w:t></w:r>')
        pos = m.end()

    if pos < len(text):
        tail = text[pos:]
        parts.append(f'<w:r><w:t xml:space="preserve">{xml_escape(tail)}</w:t></w:r>')
    return "".join(parts)


def export_docx(book: Book, destination: Path) -> Path:
    """Export Standard Manuscript Format OOXML (.docx) with rich inline formatting and headers."""
    words, chars = _book_stats(book)
    d = design_of(book).interior
    font_name = xml_escape(d.font_family or "Times New Roman")
    body_xml: list[str] = []
    first_page_emitted = False

    for pg in book.pages:
        if pg.kind == "endpaper":
            continue
        expanded = _expand_fields(pg.content, words, chars)
        lines = [ln.strip() for ln in expanded.splitlines()]
        visible = [ln for ln in lines if ln and not ln.startswith(("%", "@"))]
        if not visible:
            continue

        if first_page_emitted and (
            pg.kind == "front_matter"
            or any(ln.startswith(("# ", "#! ", "## ", "##! ")) for ln in visible[:2])
        ):
            body_xml.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        first_page_emitted = True

        first_after_heading = True
        for s in visible:
            vm = RX_VSPACE.match(s)
            if vm:
                for _ in range(max(1, min(6, int(vm.group(1))))):
                    body_xml.append("<w:p/>")
                continue

            if s.startswith(("#! ", "# ")):
                txt = s.lstrip("#!").strip()
                body_xml.append(
                    '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:jc w:val="center"/></w:pPr>'
                    f"{_docx_runs_xml(txt)}</w:p>"
                )
                first_after_heading = True
            elif s.startswith(("##! ", "## ")):
                txt = s.lstrip("#!").strip()
                body_xml.append(
                    '<w:p><w:pPr><w:pStyle w:val="Heading2"/><w:jc w:val="center"/></w:pPr>'
                    f"{_docx_runs_xml(txt)}</w:p>"
                )
                first_after_heading = True
            elif s.startswith(("###! ", "### ", "#### ")):
                txt = s.lstrip("#!").strip()
                body_xml.append(
                    '<w:p><w:pPr><w:pStyle w:val="Heading3"/></w:pPr>'
                    f"{_docx_runs_xml(txt)}</w:p>"
                )
                first_after_heading = True
            elif s.startswith(">>") and s.endswith("<<"):
                body_xml.append(
                    '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
                    f"{_docx_runs_xml(s[2:-2].strip())}</w:p>"
                )
                first_after_heading = True
            elif s.startswith(">>"):
                body_xml.append(
                    '<w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
                    f"{_docx_runs_xml(s[2:].strip())}</w:p>"
                )
                first_after_heading = True
            elif s.startswith("> "):
                body_xml.append(
                    '<w:p><w:pPr><w:ind w:left="720" w:right="720"/></w:pPr>'
                    f"{_docx_runs_xml(s[2:].strip())}</w:p>"
                )
                first_after_heading = True
            else:
                ul_m = RX_UL_ITEM.match(s)
                ol_m = RX_OL_ITEM.match(s)
                if ul_m:
                    body_xml.append(
                        '<w:p><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>'
                        f'<w:r><w:t xml:space="preserve">• </w:t></w:r>'
                        f"{_docx_runs_xml(ul_m.group(1).strip())}</w:p>"
                    )
                    first_after_heading = True
                elif ol_m:
                    body_xml.append(
                        '<w:p><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>'
                        f"{_docx_runs_xml(s)}</w:p>"
                    )
                    first_after_heading = True
                else:
                    indent_xml = "" if first_after_heading else '<w:ind w:firstLine="720"/>'
                    ppr = f'<w:pPr>{indent_xml}<w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
                    body_xml.append(f"<w:p>{ppr}{_docx_runs_xml(s)}</w:p>")
                    first_after_heading = False

    title_esc = xml_escape(book.title)
    ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    od_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    wml = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    pkg_rel_ct = "application/vnd.openxmlformats-package.relationships+xml"

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Types xmlns="{ct_ns}">'
        f'<Default Extension="rels" ContentType="{pkg_rel_ct}"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/word/document.xml" ContentType="{wml}.document.main+xml"/>'
        f'<Override PartName="/word/styles.xml" ContentType="{wml}.styles+xml"/>'
        f'<Override PartName="/word/header1.xml" ContentType="{wml}.header+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Relationships xmlns="{rel_ns}">'
        f'<Relationship Id="rId1" Type="{od_ns}/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<Relationships xmlns="{rel_ns}">'
        f'<Relationship Id="rId1" Type="{od_ns}/styles" Target="styles.xml"/>'
        f'<Relationship Id="rId2" Type="{od_ns}/header" Target="header1.xml"/>'
        "</Relationships>"
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docDefaults><w:rPrDefault><w:rPr>'
        f'<w:rFonts w:ascii="{font_name}" w:hAnsi="{font_name}"/>'
        '<w:sz w:val="24"/><w:szCs w:val="24"/>'
        "</w:rPr></w:rPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '<w:pPr><w:spacing w:before="480" w:after="240"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
        '<w:pPr><w:spacing w:before="360" w:after="200"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/>'
        '<w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>'
        "</w:styles>"
    )
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
        f'<w:r><w:t xml:space="preserve">{title_esc}  /  </w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p></w:hdr>"
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<w:body>\n"
        + "\n".join(body_xml)
        + "\n<w:sectPr>"
        '<w:headerReference w:type="default" r:id="rId2"/>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"'
        ' w:header="720" w:footer="720"/>'
        "<w:titlePg/>"
        "</w:sectPr></w:body></w:document>"
    )

    out = Path(destination)
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/document.xml", document_xml)
    return out


def _pdf_page_css(book: Book, *, rtl: bool = False) -> str:
    d = design_of(book).interior
    indent = "1.6em" if d.paragraph_style == "novel" else "0"
    p_gap = "0" if d.paragraph_style == "novel" else "0.75em"
    dir_css = "direction: rtl; text-align: right; " if rtl else ""
    return (
        f"body {{ {dir_css}font-family: '{d.font_family}', Georgia, serif; "
        f"font-size: {d.font_size}pt; line-height: {int(round(d.line_height * 100))}%; "
        f"color: {d.text_color}; margin: 0; padding: 0; }}\n"
        "h1 { text-align: center; font-weight: bold; font-size: 165%; margin: 1.5em 0 0.8em 0; }\n"
        "h2 { text-align: center; font-weight: bold; font-size: 140%; margin: 1.3em 0 0.7em 0; }\n"
        "h3 { font-weight: bold; font-size: 118%; margin: 1.0em 0 0.4em 0; }\n"
        "h4 { font-weight: bold; font-size: 108%; margin: 0.8em 0 0.3em 0; }\n"
        f"p.body {{ text-indent: {indent}; margin: 0 0 {p_gap} 0; }}\n"
        f"p.first {{ text-indent: 0; margin: 0 0 {p_gap} 0; }}\n"
        "p.center { text-align: center; text-indent: 0; margin: 0.4em 0; }\n"
        "p.right { text-align: right; text-indent: 0; margin: 0.4em 0; }\n"
        "p.left { text-align: left; text-indent: 0; margin: 0.4em 0; }\n"
        "blockquote { margin: 0.6em 1.6em; font-style: italic; }\n"
        "ul, ol { margin: 0.4em 0 0.6em 1.4em; }\n"
        "mark { background-color: #f4e3a3; }\n"
    )


def export_pdf(book: Book, destination: Path, repository: BookRepository | None = None) -> Path:
    """Export rich print-ready PDF matching trim size, formatting, mirror gutters, and overflow."""
    out = Path(destination)
    spec = BOOK_SIZES[normalize_book_size(book.size)]
    d = design_of(book)
    inter = d.interior
    words, chars = _book_stats(book)
    _, rtl = _book_language_and_rtl(book)

    writer = QPdfWriter(str(out))
    writer.setResolution(150)
    page_size = QPageSize(
        QSizeF(spec.width_in * 25.4, spec.height_in * 25.4), QPageSize.Unit.Millimeter
    )
    writer.setPageLayout(
        QPageLayout(page_size, QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0))
    )

    p = QPainter(writer)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    page_rect = QRectF(0, 0, writer.width(), writer.height())

    # Page 0: Full-bleed designed Front Cover
    resolver = repository.resolve_book_asset if repository is not None else None
    draw_front_cover(
        p,
        page_rect,
        book,
        design=d,
        asset_resolver=resolver,
        show_page_edge=False,
        show_ribbon_peek=False,
    )

    outer_margin = page_rect.width() * {"narrow": 0.075, "classic": 0.105, "generous": 0.14}.get(
        inter.margin_preset, 0.105
    )
    inner_gutter = outer_margin * 1.32
    margin_y = page_rect.height() * 0.10
    css = _pdf_page_css(book, rtl=rtl)

    def _draw_running_chrome(
        is_left: bool,
        hdr_txt: str,
        pnum: str,
        left_m: float,
        right_m: float,
        *,
        show_hdr: bool,
    ) -> None:
        text_w = page_rect.width() - left_m - right_m
        if show_hdr and hdr_txt:
            p.setPen(QColor(inter.header_color))
            p.setFont(QFont(inter.header_font_family, inter.header_size))
            h_rect = QRectF(left_m, margin_y * 0.42, text_w, margin_y * 0.42)
            h_align = (
                Qt.AlignmentFlag.AlignHCenter
                if inter.header_align == "center"
                else (Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight)
            )
            p.drawText(h_rect, h_align, hdr_txt)

        if pnum and inter.page_number_position != "none":
            p.setPen(QColor(inter.page_number_color))
            p.setFont(QFont(inter.header_font_family, inter.page_number_size))
            is_top = inter.page_number_position in ("top_outer", "top_center")
            is_center = inter.page_number_position in ("top_center", "bottom_center")
            ny = margin_y * 0.42 if is_top else page_rect.height() - margin_y * 0.65
            n_align = (
                Qt.AlignmentFlag.AlignHCenter
                if is_center
                else (Qt.AlignmentFlag.AlignLeft if is_left else Qt.AlignmentFlag.AlignRight)
            )
            p.drawText(QRectF(left_m, ny, text_w, margin_y * 0.42), n_align, pnum)

    pdf_sheet = 0
    for idx, pg in enumerate(book.pages):
        if pg.kind == "endpaper":
            continue

        body_html = _page_to_xhtml_blocks(pg.content, words, chars)
        pnum = (
            book.display_page_number(idx, roman_front_matter=inter.front_matter_roman)
            if inter.show_page_numbers
            else ""
        )
        first_line = pg.content.lstrip().splitlines()[0] if pg.content.strip() else ""
        is_opener = (not pg.numbered) or first_line.startswith(("# ", "#! ", "## ", "##! "))

        # Build rich QTextDocument scaled cleanly to the PDF DPI
        doc = QTextDocument()
        doc.setDefaultFont(QFont(inter.font_family, inter.font_size))
        doc.setDefaultStyleSheet(css)
        doc.setHtml(f"<html><body>{body_html}</body></html>")

        text_w = page_rect.width() - outer_margin - inner_gutter
        text_h = page_rect.height() - 2.0 * margin_y
        doc.setPageSize(QSizeF(text_w, text_h))
        sub_pages = max(1, doc.pageCount())

        for sub_idx in range(sub_pages):
            pdf_sheet += 1
            writer.newPage()
            p.fillRect(page_rect, QColor(inter.paper_color))

            # Mirror binding gutter: even sheets are verso (left), odd sheets are recto (right)
            is_left = (pdf_sheet % 2) == 0
            left_m = outer_margin if is_left else inner_gutter
            right_m = inner_gutter if is_left else outer_margin

            hdr_txt = (
                (book.title if is_left else book.chapter_title_at(idx))
                if inter.header_mode == "alternating"
                else (inter.header_text.strip() or book.title)
            )
            show_hdr = inter.show_header and (sub_idx > 0 or not is_opener)
            sheet_pnum = pnum if sub_idx == 0 else ""
            _draw_running_chrome(is_left, hdr_txt, sheet_pnum, left_m, right_m, show_hdr=show_hdr)

            # Render this paginated slice of the rich QTextDocument without truncation
            p.save()
            p.translate(left_m, margin_y - sub_idx * text_h)
            clip = QRectF(0, sub_idx * text_h, text_w, text_h)
            doc.drawContents(p, clip)
            p.restore()

    p.end()
    return out


def export_cover_pdf(
    book: Book,
    destination: Path,
    repository: BookRepository | None = None,
) -> Path:
    """Export print-ready wraparound full cover PDF (Back + Spine + Front + 0.125 in bleed)."""
    out = Path(destination)
    spec = BOOK_SIZES[normalize_book_size(book.size)]
    d = design_of(book)

    bleed_in = 0.125
    writable_pages = max(1, sum(1 for pg in book.pages if pg.kind != "endpaper"))
    spine_in = max(0.30, writable_pages * 0.0025)
    total_w_in = 2.0 * spec.width_in + spine_in + 2.0 * bleed_in
    total_h_in = spec.height_in + 2.0 * bleed_in

    writer = QPdfWriter(str(out))
    writer.setResolution(300)
    page_size = QPageSize(
        QSizeF(total_w_in * 25.4, total_h_in * 25.4), QPageSize.Unit.Millimeter
    )
    writer.setPageLayout(
        QPageLayout(page_size, QPageLayout.Orientation.Landscape, QMarginsF(0, 0, 0, 0))
    )

    p = QPainter(writer)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    full_w = float(writer.width())
    full_h = float(writer.height())

    # Full-bleed cloth/background fill
    p.fillRect(QRectF(0, 0, full_w, full_h), QColor(d.front.bg_color))

    px_per_in_x = full_w / total_w_in
    px_per_in_y = full_h / total_h_in
    bx = bleed_in * px_per_in_x
    by = bleed_in * px_per_in_y
    cov_w = spec.width_in * px_per_in_x
    sp_w = spine_in * px_per_in_x
    cov_h = spec.height_in * px_per_in_y

    resolver = repository.resolve_book_asset if repository is not None else None
    back_rect = QRectF(bx, by, cov_w, cov_h)
    spine_rect = QRectF(bx + cov_w, by, sp_w, cov_h)
    front_rect = QRectF(bx + cov_w + sp_w, by, cov_w, cov_h)

    draw_back_cover(p, back_rect, book, design=d, asset_resolver=resolver)
    draw_spine(p, spine_rect, book, design=d, draw_shadow=False)
    draw_front_cover(
        p,
        front_rect,
        book,
        design=d,
        asset_resolver=resolver,
        show_page_edge=False,
        show_ribbon_peek=False,
    )
    p.end()
    return out
