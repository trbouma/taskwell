"""Read-only rendering of a saved final answer. No external content is fetched."""
from html import escape
from io import BytesIO
from pathlib import Path
import re
from urllib.parse import urlsplit

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode
import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table

# Only these elements cross the JSON boundary. HTML remains literal text.
TAGS = {"paragraph":"p", "strong":"strong", "em":"em", "s":"s", "blockquote":"blockquote",
        "bullet_list":"ul", "ordered_list":"ol", "list_item":"li", "hr":"hr",
        "table":"table", "thead":"thead", "tbody":"tbody", "tr":"tr", "td":"td", "th":"th",
        "hardbreak":"br"}


def safe_url(value):
    if not isinstance(value, str) or len(value) > 2048 or re.search(r"[\\\s\x00-\x1f]", value):
        return False
    try:
        u = urlsplit(value)
        return (value.startswith("https://") and bool(u.hostname) and u.username is None
                and u.port in (None, 443))
    except ValueError:
        return False


def parts(nodes):
    for n in nodes:
        if n.type in ("text", "image"):
            yield n.content
        elif n.type == "softbreak":
            yield " "
        elif n.type in ("fence", "code_block", "code_inline"):
            yield dict(tag="code" if n.type == "code_inline" else "pre", children=[n.content])
        elif n.type == "heading":
            yield dict(tag=n.tag, children=list(parts(n.children)))
        elif n.type == "link" and safe_url(n.attrs.get("href")):
            yield dict(tag="a", href=n.attrs["href"], children=list(parts(n.children)))
        elif n.type in TAGS:
            yield dict(tag=TAGS[n.type], children=list(parts(n.children)))
        else:
            yield from parts(n.children)


def document(answer, research):
    text, marker, sources = answer.rpartition("\n\nSources\n")
    if not research or not marker:
        text, sources = answer, ""
    # Some providers wrap an entire formatted answer in a Markdown fence.
    wrapper = re.fullmatch(r"```(?:md|markdown)[ \t]*\r?\n(.*)\r?\n```", text.strip(), re.S | re.I)
    parser = MarkdownIt("commonmark", {"html":False, "maxNesting":24}).enable(["table","strikethrough"])
    tree = SyntaxTreeNode(parser.parse(wrapper[1] if wrapper else text))
    result = list(parts(tree.children))
    if sources:
        result.append(dict(tag="h2", children=["Sources"]))
        for line in sources.splitlines():
            number, _, url = line.partition(" ")
            if re.fullmatch(r"\[\d+\]", number) and safe_url(url):
                result.append(dict(tag="p", children=[number+" ", dict(tag="a",href=url,children=[url])]))
    return result


# Use ReportLab's bundled fonts so Docker and the development machine agree.
for name, suffix in [("Body",""),("Bold","Bd"),("Italic","It"),("BoldItalic","BI")]:
    pdfmetrics.registerFont(TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / f"Vera{suffix}.ttf")))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold", italic="Italic", boldItalic="BoldItalic")

INK = "#102848"
BLUE = "#255bd6"


def inline(items):
    # Only application-authored ReportLab markup, never raw model text.
    tags = {"strong":"b", "em":"i", "s":"strike"}
    for item in items:
        if isinstance(item, str):
            yield escape(item)
            continue
        tag = item["tag"]
        text = "".join(inline(item["children"]))
        if tag in tags:
            yield f"<{tags[tag]}>{text}</{tags[tag]}>"
        elif tag == "a":
            yield f'<link href="{escape(item["href"])}" color="{BLUE}">{text}</link>'
        elif tag == "code":
            yield f'<font name="Courier">{text}</font>'
        elif tag == "br":
            yield "<br/>"
        else:
            yield text


def paragraph(text, size=10, **kwargs):
    return Paragraph(text, ParagraphStyle("report", fontName="Body", fontSize=size,
                     leading=size*1.48, textColor=colors.HexColor(INK), spaceAfter=7, **kwargs))


def blocks(items, indent=0, prefix=""):
    for item in items:
        tag, children = item["tag"], item["children"]
        if tag in ("ul", "ol"):
            for i, entry in enumerate(children, 1):
                yield from blocks(entry["children"], indent+12, "• " if tag=="ul" else f"{i}. ")
        elif tag == "blockquote":
            yield from blocks(children, indent+14)
        elif tag == "hr":
            yield Spacer(1, 10)
        elif tag == "pre":
            for line in children[0].expandtabs(4).splitlines():
                code = escape(line).replace(" ", "&#160;") or "&#160;"
                yield paragraph(f'<font name="Courier">{code}</font>', 9, leftIndent=indent)
        elif tag == "table":
            rows = [[("".join(inline(cell["children"]))) for cell in row["children"]]
                    for section in children for row in section["children"]]
            if not rows or not rows[0]:
                continue
            cols = len(rows[0])
            if cols > 6 or any(len(cell)>350 for row in rows for cell in row):
                for row in rows:
                    yield paragraph(" · ".join(row), 9)
                continue
            data = [[paragraph(cell, 9) for cell in row] for row in rows]
            yield Table(data, colWidths=[(492-indent)/cols]*cols, repeatRows=1, splitInRow=1,
                        style=[("VALIGN",(0,0),(-1,-1),"TOP"),
                               ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e4edff")),
                               ("LINEBELOW",(0,0),(-1,-1),0.5,colors.HexColor("#d9e1ee"))])
            yield Spacer(1, 10)
        else:
            text = prefix + "".join(inline(children))
            if tag.startswith("h"):
                yield paragraph(f"<b>{text}</b>", {"h1":18,"h2":14}.get(tag,12),
                                spaceBefore=8, leftIndent=indent, keepWithNext=True)
            else:
                yield paragraph(text, leftIndent=indent)
        prefix = ""


def pdf(items, picture=None):
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, leftMargin=54, rightMargin=54,
                            topMargin=72, bottomMargin=54, title="Taskwell report", author="Taskwell")

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(BLUE))
        canvas.setFont("Bold", 14)
        canvas.drawString(60, 748, "Taskwell")
        canvas.setFont("Body", 9)
        canvas.setFillColor(colors.HexColor(INK))
        canvas.drawRightString(552, 749, "FINAL REPORT")
        canvas.drawRightString(552, 32, f"Taskwell   /   {doc.page}")
        canvas.setStrokeColor(colors.HexColor("#d9e1ee"))
        canvas.line(60, 735, 552, 735)
        canvas.restoreState()

    story = []
    if picture:
        image = Image(BytesIO(picture), mask="auto")
        scale = min(492 / image.imageWidth, (320 if items else 620) / image.imageHeight)
        image.drawWidth = image.imageWidth * scale
        image.drawHeight = image.imageHeight * scale
        story.extend([image, Spacer(1, 16)])
    story.extend(blocks(items))
    doc.build(story or [Spacer(1, 1)], onFirstPage=page, onLaterPages=page)
    return buffer.getvalue()
