"""Document parsers for 拾页.

The parsers turn PDF / DOCX / TXT files into a common, ordered block model:

    {"type": "heading", "text": ..., "level": 1, "anchor": "sec-1"}
    {"type": "paragraph", "text": ...}
    {"type": "image", "src": "images/0001.jpg", "width": 800, "height": 600, "alt": ...}
    {"type": "anchor", "anchor": "toc-1"}
    {"type": "note", "text": ...}

Images are written into ``<book_dir>/images`` while parsing.  A short table of
contents is built from the PDF outline, from DOCX heading styles, or from
chapter-like lines in a TXT file.
"""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable

import pymupdf
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from .cancel import check_cancel


# ---------------------------------------------------------------------------
# Constants and small helpers
# ---------------------------------------------------------------------------

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
V_NS = "{urn:schemas-microsoft-com:vml}"

MIN_IMAGE_AREA = 12_000
MIN_IMAGE_MAX_SIDE = 120
MIN_IMAGE_MIN_SIDE = 40

_CHAPTER_NUM = r"[0-9一二三四五六七八九十百千万零〇两]+"
_CN_CHAPTER_RE = re.compile(
    rf"^第\s*{_CHAPTER_NUM}\s*[章回卷部篇](?:\s*[:：·—\-、]?\s*.{{0,52}})?$"
)
_CN_SECTION_RE = re.compile(
    rf"^第\s*{_CHAPTER_NUM}\s*节(?:\s*[:：·—\-、]?\s*.{{0,52}})?$"
)
_SPECIAL_CHAPTER_RE = re.compile(
    r"^(?:序章|序言|前言|引子|楔子|后记|尾声|终章|结局|番外|附录|致谢)"
    r"(?:\s*[:：·—\-]?\s*.{0,48})?$"
)
_EN_CHAPTER_RE = re.compile(r"^Chapter\s+[0-9IVXLCDM]+\b.{0,60}$", re.IGNORECASE)
_EN_PART_RE = re.compile(r"^Part\s+[0-9IVXLCDM]+\b.{0,60}$", re.IGNORECASE)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CAPTION_RE = re.compile(
    r"^(?:图|圖|插图|插圖|Figure|Fig\.?)\s*[0-9０-９一二三四五六七八九十百]+"
    r"(?:[.\-—．]\s*[0-9０-９]+)?(?:\s|[:：.．、\-—])?\S.{0,140}$",
    re.IGNORECASE,
)


@dataclass
class ParsedBook:
    title: str
    author: str
    format: str
    page_count: int | None
    blocks: list[dict[str, Any]]
    toc: list[dict[str, Any]]
    image_count: int
    character_count: int
    cover: str | None = None
    ocr_used: bool = False
    ocr_pages: int = 0
    ocr_engine: str | None = None


class ParseError(Exception):
    """Raised when a file cannot be read as a supported ebook."""


def clean_text(value: str) -> str:
    """Collapse accidental whitespace while keeping meaningful line breaks."""
    if not value:
        return ""
    value = value.replace("\ufeff", "").replace("\u00ad", "")
    value = value.replace("\u00a0", " ").replace("\u3000", " ")
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)
    value = re.sub(r"[ \t]+", " ", value)
    if "\n" in value:
        value = re.sub(r"[ \t]*\n[ \t]*", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def plain_text(value: str) -> str:
    """Single-line text for titles, headings and captions."""
    return re.sub(r"\s+", " ", clean_text(value)).strip()


def character_count(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def title_from_filename(filename: str) -> str:
    stem = Path(filename).stem.strip()
    if not stem:
        return "未命名书籍"
    return stem


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x2FA1F
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


_CJK_PUNCT = set("，。！？；：、（）《》【】「」『』〈〉…—～·")


def _join_without_space(left: str, right: str) -> bool:
    if not left or not right:
        return True
    a, b = left[-1], right[0]
    if a in _CJK_PUNCT or b in _CJK_PUNCT:
        return True
    if _is_cjk(a) and _is_cjk(b):
        return True
    if a in "(\"'“‘[【（" and _is_cjk(b):
        return True
    return False


def join_text_lines(lines: Iterable[str]) -> str:
    """Join wrapped lines, avoiding spaces between Chinese characters."""
    result = ""
    for raw in lines:
        line = plain_text(raw)
        if not line:
            continue
        if not result:
            result = line
            continue
        if result.endswith(("-", "‐", "‑")) and line[:1].isalpha():
            result = result[:-1] + line
        elif _join_without_space(result, line):
            result += line
        else:
            result += " " + line
    return result.strip()


def _normalize_for_compare(value: str) -> str:
    return re.sub(r"[\s《》〈〉“”\"'·—\-:：,，.。!！?？]", "", value).lower()


def _looks_like_chapter_title(text: str) -> int | None:
    """Return a heading level for chapter-like short lines, if any."""
    s = plain_text(text)
    if not s or len(s) > 82:
        return None
    if s.endswith(("。", "！", "？", "；", "，", ".", "!", "?", ";", ",")):
        return None
    if re.search(r"[.·…]{3,}\s*\d{1,4}\s*$", s):
        return None
    if re.search(r"\s{3,}\d{1,4}\s*$", s):
        return None
    if _CN_CHAPTER_RE.match(s):
        return 1
    if _CN_SECTION_RE.match(s):
        return 2
    if _SPECIAL_CHAPTER_RE.match(s):
        return 1
    if _EN_CHAPTER_RE.match(s) or _EN_PART_RE.match(s):
        return 1
    return None


def _is_page_number(text: str) -> bool:
    s = plain_text(text)
    if not s:
        return False
    return bool(
        re.fullmatch(r"[-–—·•\s]*\d{1,4}[-–—·•\s]*", s)
        or re.fullmatch(r"\d{1,4}\s*[/／]\s*\d{1,4}", s)
        or re.fullmatch(r"第\s*\d{1,4}\s*页(?:\s*[/／]?\s*共?\s*\d+\s*页?)?", s)
        or re.fullmatch(r"(?i)page\s+\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?", s)
        or re.fullmatch(r"(?i)p\.\s*\d{1,4}", s)
    )


# ---------------------------------------------------------------------------
# Image storage
# ---------------------------------------------------------------------------


def _clear_directory(directory: Path) -> None:
    """Remove files from a temporary images directory before a retry path."""
    try:
        for child in directory.iterdir():
            if child.is_file():
                try:
                    child.unlink()
                except OSError:
                    pass
    except OSError:
        pass


class ImageStore:
    def __init__(self, images_dir: Path):
        self.images_dir = images_dir
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self._seen: dict[str, dict[str, Any]] = {}
        self.count = 0

    def save_bytes(self, data: bytes, ext_hint: str = "") -> dict[str, Any] | None:
        """Save an image if it is large enough.

        Returns a dict with src/width/height/new.  ``new`` is False when the
        exact image bytes have been encountered before (e.g. a running logo).
        """
        if not data:
            return None
        try:
            with Image.open(BytesIO(data)) as image:
                image.load()
                width, height = image.size
                source_format = (image.format or "").upper()
                mode = image.mode
                has_transparency = mode in ("RGBA", "LA") or (
                    mode == "P" and "transparency" in image.info
                )
                info = dict(image.info)
                rgba = image.convert("RGBA") if has_transparency else None
                rgb = None if has_transparency else image.convert("RGB")
        except Exception:
            return None

        if (
            width * height < MIN_IMAGE_AREA
            or max(width, height) < MIN_IMAGE_MAX_SIDE
            or min(width, height) < MIN_IMAGE_MIN_SIDE
        ):
            return None

        digest = hashlib.sha1(data).hexdigest()
        if digest in self._seen:
            existing = dict(self._seen[digest])
            existing["new"] = False
            return existing

        save_ext: str
        out_bytes: bytes

        if source_format == "JPEG" and mode in ("RGB", "L"):
            save_ext, out_bytes = "jpg", data
        elif source_format in ("PNG", "GIF", "WEBP") and mode in (
            "RGB",
            "RGBA",
            "L",
            "LA",
            "P",
        ):
            save_ext, out_bytes = source_format.lower(), data
        elif has_transparency and rgba is not None:
            buffer = BytesIO()
            rgba.save(buffer, format="PNG", optimize=True)
            save_ext, out_bytes = "png", buffer.getvalue()
        elif rgb is not None:
            buffer = BytesIO()
            if (source_format in ("JPEG", "JPX", "TIFF", "BMP")) or width * height > 500_000:
                rgb.save(buffer, format="JPEG", quality=92, optimize=True)
                save_ext = "jpg"
            else:
                rgb.save(buffer, format="PNG", optimize=True)
                save_ext = "png"
            out_bytes = buffer.getvalue()
        else:
            return None

        self.count += 1
        filename = f"{self.count:04d}.{save_ext}"
        path = self.images_dir / filename
        path.write_bytes(out_bytes)
        result = {
            "src": f"images/{filename}",
            "width": width,
            "height": height,
            "new": True,
        }
        self._seen[digest] = result
        return result


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _line_text_and_style(line: dict[str, Any]) -> dict[str, Any] | None:
    spans = line.get("spans") or []
    chunks: list[str] = []
    weight = 0
    size_sum = 0.0
    max_size = 0.0
    bold_spans = 0
    text_spans = 0
    for span in spans:
        text = span.get("text") or ""
        if not text.strip():
            continue
        spans_text = re.sub(r"\s*\n\s*", " ", text)
        chunks.append(spans_text)
        length = max(1, len(spans_text.strip()))
        size = float(span.get("size") or 0)
        size_sum += size * length
        weight += length
        max_size = max(max_size, size)
        text_spans += 1
        flags = int(span.get("flags") or 0)
        font_name = (span.get("font") or "").lower()
        if (flags & 16) or "bold" in font_name or "black" in font_name:
            bold_spans += 1
    if not chunks:
        return None
    text = "".join(chunks)
    if not clean_text(text):
        return None
    bbox = list(line.get("bbox") or (0, 0, 0, 0))
    return {
        "text": text,
        "bbox": bbox,
        "size": size_sum / weight if weight else max_size,
        "max_size": max_size,
        "bold": bool(text_spans and bold_spans == text_spans),
    }


def _pdf_page_paragraphs(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    infos: list[dict[str, Any]] = []
    for line in lines:
        info = _line_text_and_style(line)
        if info:
            infos.append(info)
    groups: list[list[dict[str, Any]]] = []
    for info in infos:
        if not groups:
            groups.append([info])
            continue
        previous = groups[-1][-1]
        line_height = max(1.0, float(previous["bbox"][3]) - float(previous["bbox"][1]))
        prev_height = max(1.0, float(info["bbox"][3]) - float(info["bbox"][1]))
        gap = float(info["bbox"][1]) - float(previous["bbox"][3])
        size_changed = abs(info["max_size"] - previous["max_size"]) > max(
            2.2, previous["max_size"] * 0.2
        )
        # A large vertical gap or a size change usually means a new paragraph.
        if gap > max(line_height, prev_height) * 0.8 or size_changed:
            groups.append([info])
        else:
            groups[-1].append(info)

    paragraphs: list[dict[str, Any]] = []
    for group in groups:
        text = join_text_lines(item["text"] for item in group)
        if not text:
            continue
        max_size = max(item["max_size"] for item in group)
        weight = sum(max(1, len(item["text"])) for item in group)
        size = sum(item["size"] * max(1, len(item["text"])) for item in group) / weight
        bold = all(item["bold"] for item in group)
        bbox = [
            min(float(item["bbox"][0]) for item in group),
            min(float(item["bbox"][1]) for item in group),
            max(float(item["bbox"][2]) for item in group),
            max(float(item["bbox"][3]) for item in group),
        ]
        paragraphs.append(
            {
                "kind": "text",
                "text": text,
                "bbox": bbox,
                "size": size,
                "max_size": max_size,
                "bold": bold,
            }
        )
    return paragraphs


def _pdf_image_bytes(doc: pymupdf.Document, xref: int) -> dict[str, Any] | None:
    try:
        info = doc.extract_image(xref)
    except Exception:
        return None
    if not info or not info.get("image"):
        return None
    data = info["image"]
    ext = (info.get("ext") or "").lower()
    smask = info.get("smask") or 0
    if smask:
        try:
            base = Image.open(BytesIO(data)).convert("RGBA")
            mask_info = doc.extract_image(smask)
            mask = Image.open(BytesIO(mask_info["image"])).convert("L")
            if mask.size != base.size:
                mask = mask.resize(base.size, Image.Resampling.LANCZOS)
            base.putalpha(mask)
            out = BytesIO()
            base.save(out, format="PNG")
            return {"data": out.getvalue(), "ext": "png", "width": base.width, "height": base.height}
        except Exception:
            # Fall through to MuPDF's own decoder for exotic masks.
            pass
    try:
        with Image.open(BytesIO(data)) as image:
            image.load()
            return {
                "data": data,
                "ext": ext,
                "width": image.width,
                "height": image.height,
            }
    except Exception:
        # Last resort: let MuPDF decode and re-encode it.
        try:
            pix = pymupdf.Pixmap(doc, xref)
            if smask:
                try:
                    pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, smask))
                except Exception:
                    pass
            if pix.colorspace is not None and pix.colorspace.n not in (1, 3):
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            if pix.alpha:
                return {
                    "data": pix.tobytes("png"),
                    "ext": "png",
                    "width": pix.width,
                    "height": pix.height,
                }
            return {
                "data": pix.tobytes("jpeg"),
                "ext": "jpg",
                "width": pix.width,
                "height": pix.height,
            }
        except Exception:
            return None


def _outline_furniture(pages: list[dict[str, Any]]) -> set[str]:
    """Find running headers/footers repeated on at least half the pages."""
    occurrences: dict[str, set[int]] = {}
    for page_index, page in enumerate(pages):
        height = page["height"] or 1.0
        for item in page["items"]:
            if item["kind"] != "text":
                continue
            bbox = item["bbox"]
            if bbox[1] < height * 0.09 or bbox[3] > height * 0.91:
                if len(item["text"]) <= 120:
                    key = re.sub(r"\s+", "", re.sub(r"\d+", "#", item["text"]))
                    if len(key) >= 2:
                        occurrences.setdefault(key, set()).add(page_index)
    threshold = max(2, int(len(pages) * 0.5 + 0.999))
    return {key for key, found in occurrences.items() if len(found) >= threshold}


def _merge_pdf_paragraphs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Re-join body lines that a PDF producer wrote as separate text blocks.

    Some PDF generators put every wrapped line in its own block.  A line is
    only joined when it is aligned with the previous line, uses the same font
    size, is close vertically, and the previous line reaches the right edge of
    its text column (the usual sign that the sentence continues).
    """
    text_items = [item for item in items if item["kind"] == "text"]
    if not text_items:
        return items

    right_edges: dict[int, float] = {}
    for item in text_items:
        size = max(float(item["size"]), 1.0)
        x0 = float(item["bbox"][0])
        same_column = [
            peer
            for peer in text_items
            if abs(float(peer["bbox"][0]) - x0) <= size * 0.8
            and abs(float(peer["size"]) - size) <= max(0.8, size * 0.1)
        ]
        right_edges[id(item)] = max(float(peer["bbox"][2]) for peer in same_column)

    merged: list[dict[str, Any]] = []
    for item in items:
        if (
            item["kind"] == "text"
            and merged
            and merged[-1]["kind"] == "text"
            and not item["furniture"]
            and not merged[-1]["furniture"]
            and not item.get("heading")
            and not merged[-1].get("heading")
        ):
            previous = merged[-1]
            previous_size = max(float(previous["size"]), 1.0)
            current_size = max(float(item["size"]), 1.0)
            size_limit = max(previous_size, current_size)
            size_close = abs(previous_size - current_size) <= max(0.75, size_limit * 0.1)
            aligned = abs(float(previous["bbox"][0]) - float(item["bbox"][0])) <= size_limit * 0.8
            gap = float(item["bbox"][1]) - float(previous["bbox"][3])
            close_enough = -size_limit * 0.3 <= gap <= size_limit * 0.85
            reaches_right_edge = (
                float(previous["bbox"][2])
                >= right_edges.get(id(previous), float(previous["bbox"][2])) - size_limit * 1.35
            )
            if size_close and aligned and close_enough and reaches_right_edge:
                previous["text"] = join_text_lines([previous["text"], item["text"]])
                previous["bbox"] = [
                    min(float(previous["bbox"][0]), float(item["bbox"][0])),
                    min(float(previous["bbox"][1]), float(item["bbox"][1])),
                    max(float(previous["bbox"][2]), float(item["bbox"][2])),
                    max(float(previous["bbox"][3]), float(item["bbox"][3])),
                ]
                previous["size"] = (
                    previous_size * 0.5 + current_size * 0.5
                    if abs(previous_size - current_size) > 0.1
                    else previous_size
                )
                previous["max_size"] = max(float(previous["max_size"]), float(item["max_size"]))
                previous["bold"] = bool(previous["bold"] and item["bold"])
                continue
        merged.append(item)
    return merged


def _pdf_heading_candidate(
    item: dict[str, Any],
    body_size: float,
    title: str,
    author: str,
    page_index: int,
) -> bool:
    text = plain_text(item["text"])
    if not text or len(text) > 125:
        return False
    if page_index == 0:
        normalized = _normalize_for_compare(text)
        if normalized and normalized in {
            _normalize_for_compare(title),
            _normalize_for_compare(author),
        }:
            return False
    if text.startswith(("图 ", "图1", "图2", "图3", "表 ", "Figure", "Fig.", "Table")) and (
        item["max_size"] < body_size * 1.32
    ):
        return False
    if text.endswith(("。", "！", "？", ".", "!", "?")) and item["max_size"] < body_size * 1.45:
        return False
    ratio = item["max_size"] / body_size if body_size else 1.0
    sentence_marks = text.count("。") + text.count("！") + text.count("？")
    if ratio >= 1.32:
        return sentence_marks <= 1
    if ratio >= 1.16 and len(text) <= 82 and sentence_marks <= 1:
        return True
    if ratio >= 1.04 and item["bold"] and len(text) <= 52:
        return True
    if ratio >= 0.98 and item["bold"] and len(text) <= 38 and _looks_like_chapter_title(text):
        return True
    return False


def parse_pdf(
    path: Path,
    source_filename: str,
    images_dir: Path,
    progress: Any | None = None,
    cancel_check: Any | None = None,
) -> ParsedBook:
    check_cancel(cancel_check)
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        raise ParseError("无法打开这个 PDF 文件，它可能已经损坏。") from exc
    if doc.needs_pass:
        doc.close()
        raise ParseError("这个 PDF 有密码保护，请先解除密码后再上传。")

    try:
        metadata = doc.metadata or {}
        fallback_title = title_from_filename(source_filename)
        title = plain_text(metadata.get("title") or "")
        generic_titles = {"untitled", "untitled document", "无标题", "未命名", "未命名文档"}
        if not title or title.lower() in generic_titles:
            title = fallback_title
        author = plain_text(metadata.get("author") or "")
        page_count = doc.page_count
        ocr_warning: str | None = None

        # Image-only PDFs get a dedicated OCR pass: page text is rebuilt from
        # the scan, illustrations are cropped out, and each page ends with an
        # illustration index.  If OCR is unavailable, fall through to the old
        # image-only behaviour instead of losing the whole upload.
        try:
            from .scanned import ScannedPdfError, looks_like_scanned_pdf, parse_scanned_pdf
        except Exception as exc:  # pragma: no cover - defensive
            ocr_warning = f"OCR 模块加载失败：{exc}"
        else:
            if looks_like_scanned_pdf(doc):
                try:
                    return parse_scanned_pdf(
                        doc, title, author, images_dir, progress, cancel_check
                    )
                except ScannedPdfError as exc:
                    ocr_warning = str(exc)
                    print(f"[OCR] {exc}", file=sys.stderr, flush=True)
                    _clear_directory(images_dir)

        store = ImageStore(images_dir)

        # Embedded outline is authoritative when present.
        outline_entries: list[dict[str, Any]] = []
        try:
            raw_outline = doc.get_toc(simple=True) or []
        except Exception:
            raw_outline = []
        for level, outline_title, page in raw_outline:
            try:
                page_index = int(page) - 1
            except (TypeError, ValueError):
                continue
            name = plain_text(outline_title or "")
            if not name or page_index < 0 or page_index >= page_count:
                continue
            outline_entries.append(
                {
                    "level": min(max(int(level or 1), 1), 6),
                    "title": name,
                    "page": page_index,
                }
            )

        image_cache: dict[int, dict[str, Any] | None] = {}
        pages: list[dict[str, Any]] = []
        for page_index in range(page_count):
            check_cancel(cancel_check)
            try:
                page = doc.load_page(page_index)
                page_rect = page.rect
                page_dict = page.get_text("dict", sort=True)
                image_infos = page.get_image_info(xrefs=True)
            except Exception:
                continue
            info_by_number = {
                info.get("number"): info for info in image_infos if info.get("number") is not None
            }
            items: list[dict[str, Any]] = []
            for block in page_dict.get("blocks", []):
                block_type = block.get("type")
                bbox = block.get("bbox") or (0, 0, 0, 0)
                if block_type == 0:
                    paragraphs = _pdf_page_paragraphs(block.get("lines", []))
                    for paragraph in paragraphs:
                        paragraph["page"] = page_index
                        paragraph["furniture"] = False
                        items.append(paragraph)
                elif block_type == 1:
                    display_width = float(bbox[2]) - float(bbox[0])
                    display_height = float(bbox[3]) - float(bbox[1])
                    if display_width < 24 or display_height < 24:
                        continue
                    # PyMuPDF's dict blocks identify images by their image
                    # number, while get_image_info() carries the xref.
                    info = info_by_number.get(block.get("number"), {})
                    xref = int(info.get("xref") or block.get("xref") or 0)
                    if xref and xref in image_cache:
                        saved = image_cache[xref]
                    elif xref:
                        raw_image = _pdf_image_bytes(doc, xref)
                        saved = store.save_bytes(raw_image["data"], raw_image["ext"]) if raw_image else None
                        image_cache[xref] = saved
                    elif block.get("image"):
                        # Inline image without an xref.
                        saved = store.save_bytes(block["image"], block.get("ext") or "")
                    else:
                        saved = None
                    if not saved or not saved["new"]:
                        continue
                    items.append(
                        {
                            "kind": "image",
                            "page": page_index,
                            "bbox": list(bbox),
                            "src": saved["src"],
                            "width": saved["width"],
                            "height": saved["height"],
                            "furniture": False,
                        }
                    )
            pages.append(
                {
                    "width": float(page_rect.width),
                    "height": float(page_rect.height),
                    "items": items,
                }
            )
            if progress:
                progress(
                    {
                        "stage": "local",
                        "current": page_index + 1,
                        "total": page_count,
                        "fraction": (page_index + 1) / max(1, page_count),
                        "message": f"本地解析第 {page_index + 1}/{page_count} 页",
                    }
                )
        check_cancel(cancel_check)

        furniture_keys = _outline_furniture(pages)
        for page in pages:
            for item in page["items"]:
                if item["kind"] == "text" and (
                    _is_page_number(item["text"])
                    or re.sub(r"\s+", "", re.sub(r"\d+", "#", item["text"])) in furniture_keys
                ):
                    item["furniture"] = True

        # Body font size: weighted mode by number of characters.
        size_weights: dict[float, int] = {}
        for page in pages:
            for item in page["items"]:
                if item["kind"] == "text" and not item["furniture"]:
                    key = round(float(item["size"]), 1)
                    size_weights[key] = size_weights.get(key, 0) + character_count(item["text"])
        if size_weights:
            body_size = max(size_weights.items(), key=lambda pair: pair[1])[0]
        else:
            body_size = 12.0

        # Decide which paragraphs should become headings.
        for page in pages:
            for item in page["items"]:
                if item["kind"] == "text" and not item["furniture"]:
                    item["heading"] = bool(
                        _pdf_heading_candidate(item, body_size, title, author, item["page"])
                    )

        for page in pages:
            page["items"] = _merge_pdf_paragraphs(page["items"])

        heading_sizes = sorted(
            {
                round(float(item["max_size"]), 1)
                for page in pages
                for item in page["items"]
                if item["kind"] == "text" and item.get("heading")
            },
            reverse=True,
        )

        outline_levels = {
            _normalize_for_compare(entry["title"]): entry["level"] for entry in outline_entries
        }
        # Group nearly equal heading sizes into one level; 23pt and 21.5pt are
        # usually chapter titles of the same rank, not two different levels.
        size_levels: dict[float, int] = {}
        group_representatives: list[float] = []
        for size in heading_sizes:
            if not group_representatives or size < group_representatives[-1] * 0.9:
                group_representatives.append(size)
            size_levels[size] = min(4, len(group_representatives))

        def heading_level(size: float, text: str = "") -> int:
            outline_level = outline_levels.get(_normalize_for_compare(text))
            if outline_level:
                return outline_level
            if not heading_sizes:
                return 1
            return size_levels.get(round(size, 1), 1)

        # Choose a cover only when an early image really dominates its page.
        # A small figure on a text page should not be mistaken for a cover.
        cover_src: str | None = None
        cover_candidates: list[tuple[int, float, str]] = []
        page_text_lengths = [
            sum(
                character_count(item["text"])
                for item in page["items"]
                if item["kind"] == "text" and not item["furniture"]
            )
            for page in pages
        ]
        for page_index, page in enumerate(pages[:3]):
            page_area = max(1.0, page["width"] * page["height"])
            for item in page["items"]:
                if item["kind"] != "image":
                    continue
                bbox = item["bbox"]
                display_area = max(0.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
                ratio = display_area / page_area
                if item["width"] < 300 or item["height"] < 300:
                    continue
                if ratio >= 0.45 or (
                    page_index == 0 and page_text_lengths[page_index] < 40 and ratio >= 0.3
                ):
                    cover_candidates.append((page_index, -ratio, item["src"]))
        if cover_candidates:
            cover_candidates.sort()
            cover_src = cover_candidates[0][2]

        anchor_counter = 0

        def new_anchor(prefix: str = "sec") -> str:
            nonlocal anchor_counter
            anchor_counter += 1
            return f"{prefix}-{anchor_counter}"

        # Assign anchors to the outline and group entries by target page.
        outline_by_page: list[list[dict[str, Any]]] = [[] for _ in range(page_count)]
        outline_toc: list[dict[str, Any]] = []
        for entry in outline_entries:
            anchor = new_anchor("toc")
            toc_entry = {
                "anchor": anchor,
                "title": entry["title"],
                "level": entry["level"],
            }
            outline_toc.append(toc_entry)
            outline_by_page[entry["page"]].append(toc_entry)

        blocks: list[dict[str, Any]] = []
        derived_toc: list[dict[str, Any]] = []
        image_count = 0
        char_count = 0
        use_outline = bool(outline_toc)
        duplicate_metadata_text = {
            _normalize_for_compare(title),
            _normalize_for_compare(author),
        }
        duplicate_metadata_text.discard("")

        for page_index, page in enumerate(pages):
            # Outline entries point at specific pages; marker anchors are placed
            # just before that page's first block.  They are invisible.
            for entry in outline_by_page[page_index]:
                blocks.append({"type": "anchor", "anchor": entry["anchor"]})
            for item in page["items"]:
                if item["kind"] == "text":
                    if item["furniture"]:
                        continue
                    text = plain_text(item["text"])
                    if not text:
                        continue
                    if (
                        page_index == 0
                        and not item.get("heading")
                        and _normalize_for_compare(text) in duplicate_metadata_text
                    ):
                        # The title page repeats the title/author already shown
                        # in the book header; keep the visible metadata once.
                        continue
                    if item.get("heading"):
                        anchor = new_anchor("sec")
                        level = heading_level(item["max_size"], text)
                        blocks.append(
                            {
                                "type": "heading",
                                "text": text,
                                "level": level,
                                "anchor": anchor,
                            }
                        )
                        if not use_outline:
                            derived_toc.append(
                                {"anchor": anchor, "title": text, "level": level}
                            )
                        char_count += character_count(text)
                    else:
                        blocks.append({"type": "paragraph", "text": item["text"]})
                        char_count += character_count(item["text"])
                elif item["kind"] == "image":
                    image_count += 1
                    blocks.append(
                        {
                            "type": "image",
                            "src": item["src"],
                            "width": item["width"],
                            "height": item["height"],
                            "alt": f"插图 {image_count}",
                        }
                    )

        if use_outline:
            toc = outline_toc
        elif derived_toc:
            toc = derived_toc
        else:
            toc = [{"anchor": "book-start", "title": "全文", "level": 1}]

        if char_count < 30 and image_count:
            if ocr_warning:
                note_text = (
                    f"这本 PDF 没有可提取的文字层，OCR 识别也未能完成（{ocr_warning}）。"
                    "页面图像已经按顺序保存，可以像翻看扫描书一样阅读。"
                )
            else:
                note_text = (
                    "这本 PDF 没有可提取的文字层，可能是扫描版。"
                    "页面图像已经按顺序保存，可以像翻看扫描书一样阅读。"
                )
            blocks.insert(0, {"type": "note", "text": note_text})
        elif char_count < 20 and not image_count:
            blocks.insert(
                0,
                {
                    "type": "note",
                    "text": "这本 PDF 里没有找到可显示的文字或图片。",
                },
            )

        return ParsedBook(
            title=title,
            author=author,
            format="pdf",
            page_count=page_count,
            blocks=blocks,
            toc=toc,
            image_count=image_count,
            character_count=char_count,
            cover=cover_src,
        )
    finally:
        try:
            doc.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def _paragraph_pieces(paragraph: Paragraph) -> list[tuple[str, str]]:
    """Return ordered ('text', str) / ('image', relationship_id) pieces."""
    pieces: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            text = clean_text("".join(buffer))
            buffer.clear()
            if text:
                pieces.append(("text", text))

    for element in paragraph._p.iter():
        tag = element.tag
        if tag == W_NS + "t":
            if element.text:
                buffer.append(element.text)
        elif tag == W_NS + "tab":
            buffer.append("\t")
        elif tag in (W_NS + "br", W_NS + "cr"):
            buffer.append("\n")
        elif tag == W_NS + "noBreakHyphen":
            buffer.append("-")
        elif tag == W_NS + "softHyphen":
            buffer.append("")
        elif tag == A_NS + "blip":
            rid = element.get(R_NS + "embed")
            if rid:
                flush()
                pieces.append(("image", rid))
        elif tag == V_NS + "imagedata":
            rid = element.get(R_NS + "id")
            if rid:
                flush()
                pieces.append(("image", rid))
    flush()
    return pieces


def _paragraph_plain(paragraph: Paragraph) -> str:
    chunks: list[str] = []
    for kind, value in _paragraph_pieces(paragraph):
        if kind == "text":
            chunks.append(value)
    return plain_text("".join(chunks))


def _docx_style_heading(paragraph: Paragraph) -> tuple[int | None, bool]:
    """Return (heading level, is_title_style) from paragraph styles."""
    style = paragraph.style
    style_name = (getattr(style, "name", None) or "").strip()
    normalized = style_name.lower()
    if normalized in ("title", "标题") or style_name == "标题":
        return 1, True
    match = re.match(r"^(?:heading|标题)\s*([1-9])$", style_name, re.IGNORECASE)
    if match:
        return int(match.group(1)), False
    # Outline level stored directly on the paragraph.
    p_pr = paragraph._p.find(qn("w:pPr"))
    if p_pr is not None:
        outline = p_pr.find(qn("w:outlineLvl"))
        if outline is not None:
            value = outline.get(qn("w:val"))
            if value is not None:
                try:
                    level = int(value) + 1
                except ValueError:
                    level = 0
                if 1 <= level <= 9:
                    return level, False
    return None, False


def _docx_heading_level(paragraph: Paragraph, normal_size: float) -> tuple[int | None, bool]:
    level, is_title = _docx_style_heading(paragraph)
    if level:
        return min(level, 6), is_title

    text = _paragraph_plain(paragraph)
    if not text or len(text) > 82:
        return None, False
    if re.search(r"[.·…]{3,}\s*\d{1,4}\s*$", text):
        return None, False

    sizes: list[float] = []
    bold_count = 0
    run_count = 0
    for run in paragraph.runs:
        run_count += 1
        if run.bold:
            bold_count += 1
        if run.font.size is not None:
            sizes.append(float(run.font.size.pt))
    max_size = max(sizes) if sizes else 0.0
    is_centered = paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
    chapter_level = _looks_like_chapter_title(text)
    if chapter_level:
        if max_size >= normal_size * 1.08 or bold_count or is_centered:
            return chapter_level, False
    if (
        len(text) <= 60
        and is_centered
        and (max_size >= normal_size * 1.25 or (run_count and bold_count == run_count))
    ):
        return 1, False
    return None, False


def _docx_normal_font_size(doc: Document) -> float:
    try:
        normal = doc.styles["Normal"]
        if normal.font.size is not None:
            return float(normal.font.size.pt)
    except Exception:
        pass
    return 11.0


def _docx_title_and_author(doc: Document, source_filename: str) -> tuple[str, str]:
    properties = doc.core_properties
    title = plain_text(properties.title or "")
    author = plain_text(properties.author or "")
    if not title:
        try:
            for paragraph in doc.paragraphs[:30]:
                style_name = (paragraph.style.name if paragraph.style else "") or ""
                if style_name.strip().lower() in ("title", "标题"):
                    candidate = _paragraph_plain(paragraph)
                    if candidate:
                        title = candidate
                        break
        except Exception:
            pass
    if not title:
        title = title_from_filename(source_filename)
    if author.lower() in {"unknown", "administrator", "user", "作者"}:
        author = ""
    return title, author


def parse_docx(path: Path, source_filename: str, images_dir: Path) -> ParsedBook:
    try:
        doc = Document(str(path))
    except Exception as exc:
        raise ParseError("无法打开这个 DOCX 文件，它可能已经损坏。") from exc

    title, author = _docx_title_and_author(doc, source_filename)
    normal_size = _docx_normal_font_size(doc)
    store = ImageStore(images_dir)
    image_cache: dict[str, dict[str, Any] | None] = {}
    blocks: list[dict[str, Any]] = []
    toc: list[dict[str, Any]] = []
    anchor_counter = 0
    image_count = 0
    char_count = 0

    def new_anchor() -> str:
        nonlocal anchor_counter
        anchor_counter += 1
        return f"sec-{anchor_counter}"

    def add_paragraph(text: str) -> None:
        nonlocal char_count
        text = clean_text(text)
        if not text:
            return
        blocks.append({"type": "paragraph", "text": text})
        char_count += character_count(text)

    def add_heading(text: str, level: int) -> None:
        nonlocal char_count
        text = plain_text(text)
        if not text:
            return
        anchor = new_anchor()
        blocks.append({"type": "heading", "text": text, "level": min(max(level, 1), 6), "anchor": anchor})
        toc.append({"anchor": anchor, "title": text, "level": min(max(level, 1), 6)})
        char_count += character_count(text)

    def save_docx_image(rid: str) -> dict[str, Any] | None:
        if rid in image_cache:
            return image_cache[rid]
        try:
            part = doc.part.related_parts.get(rid)
        except Exception:
            part = None
        if part is None:
            image_cache[rid] = None
            return None
        try:
            blob = part.blob
        except Exception:
            blob = None
        if not blob:
            image_cache[rid] = None
            return None
        result = store.save_bytes(blob)
        image_cache[rid] = result
        return result

    def add_image(rid: str) -> None:
        nonlocal image_count
        saved = save_docx_image(rid)
        if not saved or not saved["new"]:
            return
        image_count += 1
        blocks.append(
            {
                "type": "image",
                "src": saved["src"],
                "width": saved["width"],
                "height": saved["height"],
                "alt": f"插图 {image_count}",
            }
        )

    def process_paragraph(paragraph: Paragraph) -> None:
        pieces = _paragraph_pieces(paragraph)
        if not pieces:
            return
        level, is_title_style = _docx_heading_level(paragraph, normal_size)
        has_text = any(kind == "text" for kind, _ in pieces)
        if not has_text:
            for kind, value in pieces:
                if kind == "image":
                    add_image(value)
            return

        all_text = plain_text("".join(value for kind, value in pieces if kind == "text"))
        skip_title_text = bool(
            is_title_style and not blocks and all_text and _normalize_for_compare(all_text) == _normalize_for_compare(title)
        )
        heading_used = False
        buffer: list[str] = []

        def flush() -> None:
            nonlocal heading_used, char_count
            if not buffer:
                return
            text = clean_text("".join(buffer))
            buffer.clear()
            if not text:
                return
            if skip_title_text:
                return
            if level and not heading_used:
                add_heading(text, level)
                heading_used = True
            else:
                add_paragraph(text)

        for kind, value in pieces:
            if kind == "text":
                buffer.append(value)
                continue
            # An image.  Invalid images (icons, EMF, duplicates) are ignored
            # without splitting the surrounding paragraph.
            rid = value
            saved = save_docx_image(rid)
            if not saved or not saved["new"]:
                continue
            flush()
            add_image(rid)
        flush()

    def process_table(table: Table) -> None:
        seen_cells: set[int] = set()
        for row in table.rows:
            row_texts: list[str] = []
            row_image_rids: list[str] = []
            for cell in row.cells:
                cell_key = cell._tc
                if cell_key in seen_cells:
                    continue
                seen_cells.add(cell_key)
                cell_parts: list[str] = []
                try:
                    cell_paragraphs = list(cell.paragraphs)
                except Exception:
                    cell_paragraphs = []
                for paragraph in cell_paragraphs:
                    text = _paragraph_plain(paragraph)
                    if text:
                        cell_parts.append(text)
                    for kind, value in _paragraph_pieces(paragraph):
                        if kind == "image":
                            row_image_rids.append(value)
                if cell_parts:
                    row_texts.append(" ".join(cell_parts))
            if row_texts:
                add_paragraph(" ｜ ".join(row_texts))
            for rid in row_image_rids:
                add_image(rid)

    def process_container(container: Any) -> None:
        for child in container.iterchildren():
            tag = child.tag
            if tag == W_NS + "p":
                process_paragraph(Paragraph(child, doc))
            elif tag == W_NS + "tbl":
                process_table(Table(child, doc))
            elif tag == W_NS + "sdt":
                content = child.find(W_NS + "sdtContent")
                if content is not None:
                    process_container(content)

    try:
        process_container(doc.element.body)
    except Exception as exc:
        raise ParseError("解析 DOCX 内容时出错，文档里可能有不受支持的对象。") from exc

    if toc:
        toc = _clean_toc(toc)
    else:
        toc = [{"anchor": "book-start", "title": "全文", "level": 1}]

    # Use a leading image as the cover when it is portrait-ish.
    cover_src: str | None = None
    for index, block in enumerate(blocks[:3]):
        if block["type"] == "image":
            if block["height"] >= block["width"] * 0.95 and block["width"] >= 260:
                cover_src = block["src"]
            break

    if char_count < 20 and not image_count:
        blocks.insert(0, {"type": "note", "text": "这个 DOCX 里没有找到可显示的文字或图片。"})

    return ParsedBook(
        title=title,
        author=author,
        format="docx",
        page_count=None,
        blocks=blocks,
        toc=toc,
        image_count=image_count,
        character_count=char_count,
        cover=cover_src,
    )


def _clean_toc(toc: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove adjacent duplicate TOC entries while preserving anchors."""
    result: list[dict[str, Any]] = []
    for entry in toc:
        if result and result[-1]["title"] == entry["title"]:
            continue
        result.append(entry)
    return result


# ---------------------------------------------------------------------------
# TXT
# ---------------------------------------------------------------------------


def _decode_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            pass
    if b"\x00" in data[:2000]:
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                return data.decode(encoding)
            except UnicodeError:
                continue
    for encoding in ("utf-8", "gb18030", "big5", "shift_jis", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _txt_heading(line: str) -> tuple[int, str] | None:
    raw = line.strip()
    if not raw:
        return None
    markdown = _MD_HEADING_RE.match(raw)
    if markdown:
        text = plain_text(markdown.group(2))
        if text:
            return min(6, len(markdown.group(1))), text
    level = _looks_like_chapter_title(raw)
    if level:
        return level, raw
    if raw.lower() in {"contents", "table of contents"}:
        return 1, raw
    return None


def parse_txt(path: Path, source_filename: str, images_dir: Path) -> ParsedBook:
    try:
        raw = path.read_bytes()
    except Exception as exc:
        raise ParseError("无法读取这个 TXT 文件。") from exc

    text = _decode_text(raw).replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ParseError("这个 TXT 文件是空的。")

    lines = text.split("\n")
    title = title_from_filename(source_filename)
    author = ""
    metadata_line_indexes: set[int] = set()

    # Well-known metadata at the top of plain-text books.
    inspected = 0
    for index, line in enumerate(lines):
        if inspected >= 40:
            break
        stripped = line.strip()
        if not stripped:
            continue
        inspected += 1
        title_match = re.match(r"^(?:书名|書名|title)\s*[:：]\s*(.+)$", stripped, re.IGNORECASE)
        author_match = re.match(r"^(?:作者|著者|author)\s*[:：]\s*(.+)$", stripped, re.IGNORECASE)
        if title_match:
            title = plain_text(title_match.group(1)) or title
            metadata_line_indexes.add(index)
        elif author_match:
            author = plain_text(author_match.group(1))
            metadata_line_indexes.add(index)
        elif (
            not author
            and len(stripped) <= 30
            and re.match(r"^《[^》]{1,50}》$", stripped)
        ):
            title = plain_text(stripped.strip("《》"))
            metadata_line_indexes.add(index)
        elif not author:
            byline = re.match(r"^(.{1,24}?)\s*著\s*$", stripped)
            if byline:
                author = plain_text(byline.group(1))
                metadata_line_indexes.add(index)

    # Decide how paragraphs are delimited.
    content_lines = [
        (index, line)
        for index, line in enumerate(lines)
        if index not in metadata_line_indexes and line.strip() and not _txt_heading(line)
    ]
    if content_lines:
        ending_count = sum(
            1
            for _, line in content_lines
            if line.strip().endswith(("。", "！", "？", "…", "”", "」", "』", ".", "!", "?"))
        )
        average_length = sum(len(line.strip()) for _, line in content_lines) / len(content_lines)
        line_per_paragraph = (
            len(content_lines) >= 2
            and ending_count / len(content_lines) >= 0.55
            and average_length <= 80
        )
    else:
        line_per_paragraph = False

    blocks: list[dict[str, Any]] = []
    toc: list[dict[str, Any]] = []
    anchor_counter = 0
    char_count = 0
    buffer: list[str] = []

    def new_anchor() -> str:
        nonlocal anchor_counter
        anchor_counter += 1
        return f"sec-{anchor_counter}"

    def add_paragraph_from_buffer() -> None:
        nonlocal char_count
        if not buffer:
            return
        paragraph_text = join_text_lines(buffer)
        buffer.clear()
        if not paragraph_text:
            return
        blocks.append({"type": "paragraph", "text": paragraph_text})
        char_count += character_count(paragraph_text)

    def add_heading(text: str, level: int) -> None:
        nonlocal char_count
        text = plain_text(text)
        if not text:
            return
        anchor = new_anchor()
        blocks.append({"type": "heading", "text": text, "level": min(max(level, 1), 6), "anchor": anchor})
        toc.append({"anchor": anchor, "title": text, "level": min(max(level, 1), 6)})
        char_count += character_count(text)

    for index, line in enumerate(lines):
        if index in metadata_line_indexes:
            continue
        if not line.strip():
            if not line_per_paragraph:
                add_paragraph_from_buffer()
            continue
        heading = _txt_heading(line)
        if heading:
            if not line_per_paragraph:
                add_paragraph_from_buffer()
            elif buffer:
                add_paragraph_from_buffer()
            add_heading(heading[1], heading[0])
            continue
        if line_per_paragraph:
            add_paragraph_from_buffer()
            buffer.append(line)
            add_paragraph_from_buffer()
        else:
            buffer.append(line)
    add_paragraph_from_buffer()

    if not toc:
        toc = [{"anchor": "book-start", "title": "全文", "level": 1}]
    if not blocks:
        blocks.insert(0, {"type": "note", "text": "这个 TXT 文件里没有找到可显示的文字。"})

    return ParsedBook(
        title=title,
        author=author,
        format="txt",
        page_count=None,
        blocks=blocks,
        toc=toc,
        image_count=0,
        character_count=char_count,
        cover=None,
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _attach_image_captions(blocks: list[dict[str, Any]]) -> None:
    """Fold a paragraph such as "图 1 春日的花园" into the preceding image."""
    result: list[dict[str, Any]] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if block.get("type") == "image" and index + 1 < len(blocks):
            following = blocks[index + 1]
            if following.get("type") == "paragraph":
                caption = plain_text(following.get("text") or "")
                if caption and len(caption) <= 160 and _CAPTION_RE.match(caption):
                    image_block = dict(block)
                    image_block["caption"] = caption
                    result.append(image_block)
                    index += 2
                    continue
        result.append(block)
        index += 1
    blocks[:] = result


def parse_book(
    path: Path,
    source_filename: str,
    images_dir: Path,
    file_format: str,
    progress: Any | None = None,
    cancel_check: Any | None = None,
) -> ParsedBook:
    check_cancel(cancel_check)
    images_dir.mkdir(parents=True, exist_ok=True)
    file_format = file_format.lower()
    if progress:
        progress(
            {
                "stage": "local",
                "current": 0,
                "total": 0,
                "fraction": 0.0,
                "message": "正在读取原文件，本地提取文字…",
            }
        )
    if file_format == "pdf":
        parsed = parse_pdf(path, source_filename, images_dir, progress, cancel_check)
    elif file_format == "docx":
        parsed = parse_docx(path, source_filename, images_dir)
        check_cancel(cancel_check)
    elif file_format in ("txt", "text"):
        parsed = parse_txt(path, source_filename, images_dir)
        check_cancel(cancel_check)
    else:
        raise ParseError("只支持 PDF、DOCX 和 TXT 文件。")
    _attach_image_captions(parsed.blocks)
    if progress:
        progress(
            {
                "stage": "local",
                "current": 1,
                "total": 1,
                "fraction": 1.0,
                "message": "本地文字提取完成",
            }
        )
    return parsed
