"""Giữ cấu trúc Word bằng Mammoth, bổ sung kiểu chữ và đoạn từ OOXML."""
from __future__ import annotations

from collections import defaultdict, deque
from hashlib import sha256
from base64 import b64decode
from io import BytesIO
import re

import mammoth
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.parfmt import ParagraphFormat
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree, html
from docx.opc.constants import RELATIONSHIP_TYPE as RT


def _style_chain(style):
    chain = []
    seen = set()
    while style is not None and style.style_id not in seen:
        seen.add(style.style_id)
        chain.append(style)
        style = style.base_style
    return reversed(chain)


def _apply_font(css, props, theme):
    if props is None:
        return
    font = props.find(qn("w:rFonts"))
    if font is not None:
        name = font.get(qn("w:hAnsi")) or font.get(qn("w:ascii"))
        theme_key = font.get(qn("w:hAnsiTheme")) or font.get(qn("w:asciiTheme"), "")
        name = theme.get(theme_key[:5], name)
        if name and re.fullmatch(r"[\w .-]+", name):
            fallback = "sans-serif" if name.lower() in {
                "arial", "aptos", "calibri", "tahoma", "verdana", "helvetica", "segoe ui"
            } else "serif"
            css["font-family"] = f"'{name}', {fallback}"
    for key, attr, yes, no in (("b", "font-weight", "bold", "normal"),
                               ("i", "font-style", "italic", "normal")):
        node = props.find(qn("w:" + key))
        if node is not None:
            css[attr] = no if node.get(qn("w:val")) in ("false", "0", "off") else yes
    for key, attr in (("sz", "font-size"), ("color", "color"), ("u", "text-decoration")):
        node = props.find(qn("w:" + key))
        value = node.get(qn("w:val"), "") if node is not None else ""
        if key == "sz" and value.isdigit() and int(value) > 0:
            css[attr] = f"{int(value) / 2:g}pt"
        elif key == "color" and re.fullmatch(r"[a-fA-F0-9]{6}", value):
            css[attr] = "#" + value
        elif key == "u" and value:
            css[attr] = "none" if value == "none" else "underline"


def _apply_paragraph(css, fmt):
    if fmt.alignment is not None:
        css["text-align"] = {1: "center", 2: "right", 3: "justify"}.get(int(fmt.alignment), "left")
    for field, prop in (("space_before", "margin-top"), ("space_after", "margin-bottom"),
                        ("first_line_indent", "text-indent"), ("left_indent", "margin-left"),
                        ("right_indent", "margin-right")):
        value = getattr(fmt, field)
        if value is not None:
            css[prop] = f"{value.pt:g}pt"
    spacing = fmt.line_spacing
    if spacing is not None:
        css["line-height"] = f"{spacing.pt:g}pt" if hasattr(spacing, "pt") else str(spacing)


def _css(props):
    return "; ".join(f"{k}: {v}" for k, v in props.items())


def docx_sang_html(data: bytes) -> str:
    document = Document(BytesIO(data))
    theme = {}
    for rel in document.part.rels.values():
        if rel.reltype == RT.THEME and not rel.is_external:
            root = etree.fromstring(rel.target_part.blob, etree.XMLParser(resolve_entities=False, no_network=True))
            for family in ("major", "minor"):
                latin = root.find(f".//{{*}}{family}Font/{{*}}latin")
                if latin is not None:
                    theme[family] = latin.get("typeface")
            break
    defaults = document.styles.element.xpath("w:docDefaults/w:rPrDefault/w:rPr")
    base_font = {}
    if defaults:
        _apply_font(base_font, defaults[0], theme)
    base_layout = {}
    default_p = document.styles.element.xpath("w:docDefaults/w:pPrDefault/w:pPr")
    if default_p:
        # ParagraphFormat đọc w:pPr thông qua phần tử cha w:p.
        from copy import deepcopy
        parent = OxmlElement("w:p")
        parent.append(deepcopy(default_p[0]))
        _apply_paragraph(base_layout, ParagraphFormat(parent))
    image_widths = defaultdict(deque)
    for drawing in document.element.body.xpath(".//wp:inline|.//wp:anchor"):
        extent = drawing.find(qn("wp:extent"))
        for blip in drawing.xpath(".//a:blip"):
            part = document.part.related_parts.get(blip.get(qn("r:embed")))
            if part is not None and extent is not None:
                width = int(extent.get("cx", "0")) / 12700
                image_widths[sha256(part.blob).digest()].append(width)
    styles = {}
    paragraphs = {}
    # Dùng bản sao trong bộ nhớ. Mammoth vẫn xử lý danh sách, bảng gộp ô, liên kết và ảnh.
    for i, element in enumerate(document.element.body.xpath(".//w:p")):
        p = Paragraph(element, document)
        font = dict(base_font)
        layout = dict(base_layout)
        for style in _style_chain(p.style):
            _apply_font(font, style.element.rPr, theme)
            _apply_paragraph(layout, style.paragraph_format)
        _apply_paragraph(layout, p.paragraph_format)
        marker = f"LgbWordPara{i}"
        paragraphs[marker] = _css(layout)
        bookmark = OxmlElement("w:bookmarkStart")
        bookmark.set(qn("w:name"), marker)
        bookmark.set(qn("w:id"), str(i))
        element.insert(1 if element.pPr is not None else 0, bookmark)
        for run_element in element.xpath("./w:r|./w:hyperlink/w:r"):
            run = Run(run_element, p)
            css = dict(font)
            for style in _style_chain(run.style):
                _apply_font(css, style.element.rPr, theme)
            _apply_font(css, run_element.rPr, theme)
            value = _css(css)
            if value:
                style_id = styles.setdefault(value, f"LgbFont{len(styles)}")
                run_element.get_or_add_rPr().get_or_add_rStyle().val = style_id

    buf = BytesIO()
    document.save(buf)
    buf.seek(0)
    style_map = "\n".join(f"r.{name} => span.{name}:fresh" for name in styles.values())
    rendered = mammoth.convert_to_html(buf, style_map=style_map, include_embedded_style_map=False)
    article = html.fragment_fromstring(rendered.value, create_parent="article")
    article.set("class", "lgb-word")
    css_by_class = {name: css for css, name in styles.items()}
    for span in article.xpath(".//span[@class]"):
        name = span.get("class")
        if name in css_by_class:
            del span.attrib["class"]
            span.set("style", css_by_class[name])
    for anchor in article.xpath(".//a[@id]"):
        marker = anchor.get("id")
        if marker in paragraphs:
            block = anchor.getparent()
            if paragraphs[marker]:
                block.set("style", paragraphs[marker])
            anchor.drop_tag()
            if not len(block) and not block.text:
                block.text = "\u00a0"
    # Khổ cột tính theo tỉ lệ để bảng có thể thu lại theo màn hình.
    for table, source in zip(article.iter("table"), document.element.body.xpath(".//w:tbl")):
        cols = source.xpath("./w:tblGrid/w:gridCol")
        widths = [int(col.get(qn("w:w"), "0")) for col in cols]
        if widths and all(width > 0 for width in widths):
            group = etree.Element("colgroup")
            for width in widths:
                etree.SubElement(group, "col", style=f"width:{100 * width / sum(widths):.3f}%")
            table.insert(0, group)
    for image in article.xpath(".//img[starts-with(@src,'data:')]"):
        _, separator, data_uri = image.get("src").partition(";base64,")
        if separator:
            widths = image_widths.get(sha256(b64decode(data_uri)).digest())
            if widths:
                width = widths.popleft()
                if width > 0:
                    image.set("style", f"width:{width:g}pt;max-width:100%;height:auto")
    for link in article.xpath(".//a[@href]"):
        if not re.match(r"^(?:https?://|mailto:|tel:|#)", link.get("href"), re.I):
            link.attrib.pop("href")
    return html.tostring(article, encoding="unicode", method="html")
