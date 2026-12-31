"""OCR pipeline for image-only (scanned) PDFs.

The regular PDF path relies on a text layer.  When a PDF contains page scans
instead, this module:

1. renders each page and runs RapidOCR (Chinese + English) on it;
2. rebuilds paragraphs/headings from OCR line boxes;
3. uses a light-weight layout pass to find illustration areas and crops them
   out of the page image;
4. attaches figure captions and groups every page so the reader can show a
   "本页插图" index below that page's text.

The OCR engine is imported lazily so normal PDFs and DOCX/TXT files do not pay
its startup or memory cost.
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import sys
import threading
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from .cancel import JobCancelled, check_cancel
from .parsers import (
    ImageStore,
    ParsedBook,
    _CAPTION_RE,
    _is_page_number,
    _looks_like_chapter_title,
    _normalize_for_compare,
    character_count,
    clean_text,
    join_text_lines,
    plain_text,
)

OCR_DPI = 240
OCR_MIN_SCORE = 0.35
FIGURE_DIFF_THRESHOLD = 14
FIGURE_EDGE_DENSITY = 0.0025
OCR_ENGINE_NAME = "RapidOCR · PP-OCRv4"
WINDOWS_OCR_ENGINE_NAME = "Windows OCR · 中文"
LARGE_BOOK_WINDOWS_THRESHOLD = 80
_CAPTION_PREFIX_RE = re.compile(
    r"^(?:图|圖|插图|插圖|Figure|Fig\.?)\s*[0-9０-９一二三四五六七八九十百]+"
    r"(?:[.\-—．]\s*[0-9０-９]+)?$",
    re.IGNORECASE,
)

_OCR_LOCK = threading.Lock()
_OCR_ENGINE: Any = None
_WINDOWS_LOCK = threading.Lock()
_WINDOWS_ENGINE: Any = None
_WINDOWS_ENGINE_READY = False


class ScannedPdfError(Exception):
    """Raised when OCR cannot be completed for a scanned PDF."""


# ---------------------------------------------------------------------------
# OCR engine
# ---------------------------------------------------------------------------


def _get_ocr_engine() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is not None:
            return _OCR_ENGINE
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as exc:  # pragma: no cover - dependency specific
            raise ScannedPdfError("OCR 引擎未安装或依赖不完整") from exc
        try:
            _OCR_ENGINE = RapidOCR()
        except Exception as exc:  # pragma: no cover - dependency specific
            raise ScannedPdfError("OCR 引擎初始化失败") from exc
    return _OCR_ENGINE


def _get_windows_ocr_engine() -> Any | None:
    """Use the built-in Windows OCR engine when a Chinese recognizer exists.

    It is dramatically faster than ONNX OCR on big books.  Small books still
    prefer RapidOCR for better accuracy; this is used as the fast path for
    large scans and when SHIYE_OCR_ENGINE=windows is set.
    """
    global _WINDOWS_ENGINE, _WINDOWS_ENGINE_READY
    if _WINDOWS_ENGINE_READY:
        return _WINDOWS_ENGINE
    with _WINDOWS_LOCK:
        if _WINDOWS_ENGINE_READY:
            return _WINDOWS_ENGINE
        _WINDOWS_ENGINE_READY = True
        try:
            from winsdk.windows.globalization import Language
            from winsdk.windows.media.ocr import OcrEngine

            available = {
                str(language.language_tag)
                for language in OcrEngine.available_recognizer_languages
            }
            for tag in ("zh-Hans-CN", "zh-CN", "zh-Hant-TW", "zh-Hant-HK"):
                if tag not in available:
                    continue
                engine = OcrEngine.try_create_from_language(Language(tag))
                if engine is not None:
                    _WINDOWS_ENGINE = engine
                    break
        except Exception:
            _WINDOWS_ENGINE = None
        return _WINDOWS_ENGINE


def _select_ocr_engine(page_count: int) -> tuple[str, Any | None]:
    requested = os.environ.get("SHIYE_OCR_ENGINE", "auto").strip().lower()
    if requested not in ("auto", "rapid", "windows"):
        requested = "auto"
    if requested == "rapid":
        return "rapid", None
    if requested == "windows" or page_count > LARGE_BOOK_WINDOWS_THRESHOLD:
        windows_engine = _get_windows_ocr_engine()
        if windows_engine is not None:
            return "windows", windows_engine
    return "rapid", None


def looks_like_scanned_pdf(doc: pymupdf.Document) -> bool:
    """Heuristically decide whether the document needs OCR.

    A document is treated as scanned when at least half of its pages contain
    an image but almost no text layer.  This deliberately ignores a normal
    cover image prepended to a text PDF.
    """
    page_count = doc.page_count
    if page_count <= 0:
        return False
    image_only_pages = 0
    total_chars = 0
    for page_index in range(page_count):
        try:
            page = doc.load_page(page_index)
            text = page.get_text("text") or ""
            images = page.get_images(full=True)
        except Exception:
            continue
        chars = len(re.sub(r"\s+", "", text))
        total_chars += chars
        if images and chars < 40:
            image_only_pages += 1
    return (
        image_only_pages >= max(1, math.ceil(page_count * 0.5))
        and total_chars < page_count * 60
    )


# ---------------------------------------------------------------------------
# OCR text helpers
# ---------------------------------------------------------------------------


def _same_visual_line(left: dict[str, Any], right: dict[str, Any]) -> bool:
    vertical_overlap = min(left["y1"], right["y1"]) - max(left["y0"], right["y0"])
    if vertical_overlap < min(left["h"], right["h"]) * 0.55:
        return False
    height_ratio = max(left["h"], right["h"]) / max(1.0, min(left["h"], right["h"]))
    if height_ratio > 1.6:
        return False
    horizontal_gap = max(0.0, max(left["x0"], right["x0"]) - min(left["x1"], right["x1"]))
    return horizontal_gap <= max(left["h"], right["h"]) * 1.1


def _caption_line_pair(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Caption number and caption text are sometimes separate OCR boxes."""
    vertical_overlap = min(left["y1"], right["y1"]) - max(left["y0"], right["y0"])
    if vertical_overlap < min(left["h"], right["h"]) * 0.5:
        return False
    gap = max(0.0, max(left["x0"], right["x0"]) - min(left["x1"], right["x1"]))
    if gap > max(left["h"], right["h"]) * 12:
        return False
    first, second = (left, right) if left["x0"] <= right["x0"] else (right, left)
    combined = join_text_lines([first["text"], second["text"]])
    return bool(_CAPTION_RE.match(combined) or _CAPTION_PREFIX_RE.match(combined))


def _combine_ocr_lines(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    if left["x0"] > right["x0"]:
        left, right = right, left
    left_text = left["text"]
    right_text = right["text"]
    overlap = 0
    for size in range(min(len(left_text), len(right_text), 16), 0, -1):
        if left_text.endswith(right_text[:size]):
            overlap = size
            break
    if overlap:
        right_text = right_text[overlap:]
    text = join_text_lines([left_text, right_text]) if right_text else left_text
    return {
        "text": text,
        "x0": min(left["x0"], right["x0"]),
        "y0": min(left["y0"], right["y0"]),
        "x1": max(left["x1"], right["x1"]),
        "y1": max(left["y1"], right["y1"]),
        "w": max(left["x1"], right["x1"]) - min(left["x0"], right["x0"]),
        "h": max(left["y1"], right["y1"]) - min(left["y0"], right["y0"]),
        "score": max(left.get("score", 0.0), right.get("score", 0.0)),
        "page": left.get("page", 0),
        "drop": bool(left.get("drop") and right.get("drop")),
        "heading": False,
    }


def _merge_ocr_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge OCR boxes that describe the same visual line.

    OCR detectors sometimes split a heading, caption, or footer into two
    overlapping boxes.  Joining them (and removing duplicated boundary text)
    gives both the reader and the caption/page-header filters much cleaner
    input.
    """
    merged: list[dict[str, Any]] = []
    for line in sorted(lines, key=lambda item: (item["y0"], item["x0"])):
        merged.append(dict(line))
        changed = True
        while changed:
            changed = False
            for left_index in range(len(merged)):
                for right_index in range(left_index + 1, len(merged)):
                    if _same_visual_line(merged[left_index], merged[right_index]) or _caption_line_pair(
                        merged[left_index], merged[right_index]
                    ):
                        merged[left_index] = _combine_ocr_lines(
                            merged[left_index], merged[right_index]
                        )
                        del merged[right_index]
                        changed = True
                        break
                if changed:
                    break
    merged.sort(key=lambda item: (item["y0"], item["x0"]))
    return merged


def _furniture_key(text: str) -> str:
    key = re.sub(r"\d+", "#", text)
    return re.sub(r"[^\w#]+", "", key, flags=re.UNICODE)


def _clean_ocr_text(value: str) -> str:
    """Clean one OCR line, removing spaces OCR puts inside Chinese runs."""
    text = clean_text(value)
    if not text:
        return ""
    cjk = r"\u3400-\u4dbf\u4e00-\u9fff"
    text = re.sub(rf"(?<=[{cjk}])\s+(?=[{cjk}])", "", text)
    text = re.sub(rf"(?<=[{cjk}])\s+(?=[0-9])", "", text)
    text = re.sub(rf"(?<=[0-9])\s+(?=[{cjk}])", "", text)
    text = re.sub(r"\s+([，。！？；：、）】》」』])", r"\1", text)
    text = re.sub(r"([（【《「『])\s+", r"\1", text)
    # Windows OCR puts a space on both sides of Chinese punctuation.
    text = re.sub(r"([，。！？；：、）】》」』])\s+(?=\S)", r"\1", text)
    return text.strip()


def _beautify_caption(text: str) -> str:
    text = plain_text(text)
    match = re.match(
        r"^((?:图|圖|插图|插圖|Figure|Fig\.?)\s*[0-9０-９一二三四五六七八九十百]+"
        r"(?:[.\-—．]\s*[0-9０-９]+)?)\s*(.+)$",
        text,
        re.IGNORECASE,
    )
    if match and match.group(2) and not match.group(2).startswith(("：", ":", "，", ",", "。")):
        prefix = match.group(1)
        prefix = re.sub(r"^(图|圖|插图|插圖)\s*(?=[0-9])", r"\1 ", prefix)
        prefix = re.sub(r"^(Figure|Fig\.?)\s*(?=[0-9])", r"\1 ", prefix, flags=re.IGNORECASE)
        return f"{prefix} {match.group(2)}"
    return text


def _beautify_heading(text: str) -> str:
    text = plain_text(text)
    match = re.match(r"^(第\s*[0-9一二三四五六七八九十百千万零〇两]+\s*[章回卷部篇节])\s*(.+)$", text)
    if match and match.group(2) and not match.group(2).startswith(("：", ":", "、", "，", ",", "。", ".")):
        return f"{match.group(1)} {match.group(2)}"
    match = re.match(r"^(序章|序言|前言|引子|楔子|后记|尾声|终章|结局|番外|附录|致谢)\s*(.+)$", text)
    if match and match.group(2) and not match.group(2).startswith(("：", ":", "、", "，", ",", "。")):
        return f"{match.group(1)} {match.group(2)}"
    return text


def _weighted_line_height(lines: list[dict[str, Any]]) -> float:
    heights: list[float] = []
    for line in lines:
        if line.get("drop"):
            continue
        weight = max(1, len(line.get("text") or ""))
        heights.extend([float(line["h"])] * weight)
    if not heights:
        return 24.0
    heights.sort()
    return heights[len(heights) // 2]


# ---------------------------------------------------------------------------
# Page rendering + OCR
# ---------------------------------------------------------------------------


def _render_page(page: pymupdf.Page) -> tuple[Any, Any]:
    import cv2
    import numpy as np

    pix = page.get_pixmap(dpi=OCR_DPI, alpha=False, colorspace=pymupdf.csRGB)
    stride = getattr(pix, "stride", pix.width * pix.n)
    raw = np.frombuffer(pix.samples, dtype=np.uint8)
    rows = raw.reshape(pix.height, stride)[:, : pix.width * pix.n]
    rgb = np.ascontiguousarray(rows.reshape(pix.height, pix.width, pix.n)[:, :, :3])
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return rgb, bgr


def _run_ocr(engine: Any, bgr: Any) -> list[dict[str, Any]]:
    import numpy as np

    try:
        with _OCR_LOCK:
            result, _ = engine(bgr)
    except Exception as exc:  # pragma: no cover - engine specific
        raise ScannedPdfError("OCR 识别过程出错") from exc

    lines: list[dict[str, Any]] = []
    for item in result or []:
        try:
            box, raw_text, score = item[0], item[1], float(item[2])
            points = np.asarray(box, dtype=float)
            x0, y0 = float(points[:, 0].min()), float(points[:, 1].min())
            x1, y1 = float(points[:, 0].max()), float(points[:, 1].max())
        except Exception:
            continue
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        text = _clean_ocr_text(str(raw_text or ""))
        if not text:
            continue
        lines.append(
            {
                "text": text,
                "x0": x0,
                "y0": y0,
                "x1": x1,
                "y1": y1,
                "w": x1 - x0,
                "h": y1 - y0,
                "score": score,
                "page": 0,
                "drop": score < OCR_MIN_SCORE,
                "heading": False,
            }
        )
    lines.sort(key=lambda line: (line["y0"], line["x0"]))
    return lines


# ---------------------------------------------------------------------------
# Illustration detection and cropping
# ---------------------------------------------------------------------------


def _run_windows_ocr(bgr: Any, engine: Any) -> list[dict[str, Any]]:
    """Recognize one page with the fast Windows.Media.Ocr engine."""
    import numpy as np

    try:
        from winsdk.windows.graphics.imaging import (
            BitmapAlphaMode,
            BitmapPixelFormat,
            SoftwareBitmap,
        )
        from winsdk.windows.security.cryptography import CryptographicBuffer
    except Exception as exc:  # pragma: no cover - Windows specific
        raise ScannedPdfError("Windows OCR 组件不可用") from exc

    height, width = bgr.shape[:2]
    try:
        bgra = np.empty((height, width, 4), dtype=np.uint8)
        bgra[:, :, :3] = bgr
        bgra[:, :, 3] = 255
        buffer = CryptographicBuffer.create_from_byte_array(
            np.ascontiguousarray(bgra).tobytes()
        )
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            buffer,
            BitmapPixelFormat.BGRA8,
            int(width),
            int(height),
            BitmapAlphaMode.PREMULTIPLIED,
        )
        async def _recognize() -> Any:
            return await engine.recognize_async(bitmap)

        with _WINDOWS_LOCK:
            result = asyncio.run(_recognize())
    except Exception as exc:  # pragma: no cover - Windows runtime specific
        raise ScannedPdfError("Windows OCR 识别失败") from exc

    lines: list[dict[str, Any]] = []
    for line in result.lines or []:
        words = list(line.words or [])
        if not words:
            continue
        rects = [word.bounding_rect for word in words]
        x0 = min(float(rect.x) for rect in rects)
        y0 = min(float(rect.y) for rect in rects)
        x1 = max(float(rect.x) + float(rect.width) for rect in rects)
        y1 = max(float(rect.y) + float(rect.height) for rect in rects)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        text = _clean_ocr_text(str(line.text or ""))
        if not text:
            continue
        lines.append(
            {
                "text": text,
                "x0": x0,
                "y0": y0,
                "x1": x1,
                "y1": y1,
                "w": x1 - x0,
                "h": y1 - y0,
                "score": 1.0,
                "page": 0,
                "drop": False,
                "heading": False,
            }
        )
    return lines


def _intersection_x(box_a: tuple[float, float, float, float], box_b: tuple[float, float, float, float]) -> float:
    return max(0.0, min(box_a[2], box_b[2]) - max(box_a[0], box_b[0]))


def _merge_boxes(boxes: list[tuple[int, int, int, int]], gap: float) -> list[tuple[int, int, int, int]]:
    merged: list[tuple[int, int, int, int]] = []
    for box in sorted(boxes, key=lambda b: (b[1], b[0])):
        x, y, w, h = box
        target = None
        for index, (mx, my, mw, mh) in enumerate(merged):
            overlap_x = max(0, min(x + w, mx + mw) - max(x, mx))
            overlap_y = max(0, min(y + h, my + mh) - max(y, my))
            if overlap_x <= 0 and overlap_y <= 0:
                continue
            if overlap_x > 0 and overlap_y > 0:
                target = index
                break
            horizontal_gap = max(0, max(x, mx) - min(x + w, mx + mw))
            vertical_gap = max(0, max(y, my) - min(y + h, my + mh))
            if horizontal_gap <= gap and overlap_y > min(h, mh) * 0.3:
                target = index
                break
            if vertical_gap <= gap and overlap_x > min(w, mw) * 0.3:
                target = index
                break
        if target is None:
            merged.append(box)
        else:
            mx, my, mw, mh = merged[target]
            nx, ny = min(x, mx), min(y, my)
            nx2, ny2 = max(x + w, mx + mw), max(y + h, my + mh)
            merged[target] = (nx, ny, nx2 - nx, ny2 - ny)
    return merged


def _detect_figure_boxes(
    bgr: Any,
    lines: list[dict[str, Any]],
    width: int,
    height: int,
) -> list[tuple[int, int, int, int]]:
    import cv2
    import numpy as np

    background = np.median(bgr.reshape(-1, 3), axis=0)
    diff = np.max(np.abs(bgr.astype(np.int16) - background.astype(np.int16)), axis=2)
    mask = (diff > FIGURE_DIFF_THRESHOLD).astype(np.uint8) * 255

    text_mask = np.zeros((height, width), dtype=np.uint8)
    for line in lines:
        pad = max(3, int(height * 0.004))
        x0 = max(0, int(line["x0"]) - pad)
        y0 = max(0, int(line["y0"]) - pad)
        x1 = min(width - 1, int(line["x1"]) + pad)
        y1 = min(height - 1, int(line["y1"]) + pad)
        cv2.rectangle(mask, (x0, y0), (x1, y1), 0, -1)
        cv2.rectangle(text_mask, (x0, y0), (x1, y1), 255, -1)

    margin_x = int(width * 0.015)
    margin_y = int(height * 0.015)
    mask[:margin_y, :] = 0
    mask[-margin_y:, :] = 0
    mask[:, :margin_x] = 0
    mask[:, -margin_x:] = 0

    kernel_size = max(15, int(width * 0.02) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_size, kernel_size))
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=1)
    closed = cv2.dilate(closed, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 160)
    edges[text_mask > 0] = 0

    components, _, stats, _ = cv2.connectedComponentsWithStats((closed > 0).astype(np.uint8), 8)
    page_chars = sum(len(line.get("text") or "") for line in lines)
    max_area_ratio = 0.80 if page_chars > 80 else 0.965
    candidates: list[tuple[int, int, int, int]] = []
    for index in range(1, components):
        x, y, w, h, _area = (int(value) for value in stats[index])
        if w < width * 0.08 or h < height * 0.035:
            continue
        area_ratio = (w * h) / max(1, width * height)
        if area_ratio < 0.012 or area_ratio > max_area_ratio:
            continue
        if w < h * 0.12 or h < w * 0.12:
            continue
        edge_density = float((edges[y : y + h, x : x + w] > 0).mean())
        if edge_density < FIGURE_EDGE_DENSITY:
            continue
        candidates.append((x, y, w, h))

    return _merge_boxes(candidates, max(6.0, width * 0.012))


def _save_figure(
    rgb: Any,
    box: tuple[int, int, int, int],
    page_width: int,
    page_height: int,
    store: ImageStore,
) -> dict[str, Any] | None:
    x, y, w, h = box
    pad = 2
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(page_width, x + w + pad)
    y1 = min(page_height, y + h + pad)
    if x1 - x0 < 30 or y1 - y0 < 30:
        return None
    crop = Image.fromarray(rgb[y0:y1, x0:x1])
    if crop.width * crop.height < 12000:
        return None
    buffer = BytesIO()
    crop.save(buffer, format="JPEG", quality=93, optimize=True)
    saved = store.save_bytes(buffer.getvalue(), "jpg")
    if not saved:
        return None
    return {
        "src": saved["src"],
        "width": saved["width"],
        "height": saved["height"],
        "bbox": (x0, y0, x1, y1),
        "caption": "",
        "alt": "",
        "page": 0,
        "area_ratio": (w * h) / max(1, page_width * page_height),
    }


def _mark_figure_lines(pages: list[dict[str, Any]]) -> None:
    for page in pages:
        pagelines = page["lines"]
        figures = page["figures"]
        if not figures:
            continue
        for line in pagelines:
            if line.get("drop"):
                continue
            center_x = (line["x0"] + line["x1"]) / 2
            center_y = (line["y0"] + line["y1"]) / 2
            for figure in figures:
                fx0, fy0, fx1, fy1 = figure["bbox"]
                if fx0 <= center_x <= fx1 and fy0 <= center_y <= fy1:
                    overlap = max(0.0, min(line["x1"], fx1) - max(line["x0"], fx0)) * max(
                        0.0, min(line["y1"], fy1) - max(line["y0"], fy0)
                    )
                    if overlap >= 0.4 * max(1.0, line["w"] * line["h"]):
                        line["drop"] = True
                        break

        body_height = _weighted_line_height(pagelines)
        caption_gap = max(body_height * 2.4, page["height_px"] * 0.045)
        for figure in figures:
            fx0, fy0, fx1, fy1 = figure["bbox"]
            best = None
            best_distance = float("inf")
            for line in pagelines:
                if line.get("drop"):
                    continue
                text = line["text"]
                if not _CAPTION_RE.match(text):
                    continue
                overlap = _intersection_x(
                    (line["x0"], line["y0"], line["x1"], line["y1"]),
                    (fx0, fy0, fx1, fy1),
                )
                if overlap < min(line["w"], fx1 - fx0) * 0.2:
                    continue
                below = line["y0"] >= fy1 - 3 and line["y0"] <= fy1 + caption_gap
                above = line["y1"] <= fy0 + 3 and line["y1"] >= fy0 - caption_gap
                if not (below or above):
                    continue
                distance = min(abs(line["y0"] - fy1), abs(fy0 - line["y1"]))
                if distance < best_distance:
                    best_distance = distance
                    best = line
            if best is not None:
                best["drop"] = True
                figure["caption"] = _beautify_caption(best["text"])


# ---------------------------------------------------------------------------
# Furniture, headings, paragraphs
# ---------------------------------------------------------------------------


def _remove_furniture(pages: list[dict[str, Any]]) -> None:
    page_count = len(pages)
    if page_count == 0:
        return
    threshold = 2 if page_count <= 4 else 3
    occurrences: dict[str, set[int]] = {}
    for page in pages:
        height = page["height_px"]
        for line in page["lines"]:
            if line.get("drop"):
                continue
            if line["y0"] < height * 0.075 or line["y1"] > height * 0.925:
                key = _furniture_key(line["text"])
                if len(key) >= 2:
                    occurrences.setdefault(key, set()).add(page["index"])
    repeated_keys = {
        key for key, found in occurrences.items() if len(found) >= threshold
    }
    for page in pages:
        height = page["height_px"]
        for line in page["lines"]:
            if line.get("drop"):
                continue
            in_band = line["y0"] < height * 0.075 or line["y1"] > height * 0.925
            if not in_band:
                continue
            key = _furniture_key(line["text"])
            if key in repeated_keys or _is_page_number(line["text"]):
                line["drop"] = True


def _remove_metadata_duplicates(pages: list[dict[str, Any]], title: str, author: str) -> None:
    if not pages:
        return
    title_norm = _normalize_for_compare(title)
    author_norm = _normalize_for_compare(author)
    exact = {name for name in (title_norm, author_norm) if name}
    body_height = _weighted_line_height(pages[0]["lines"])
    for line in pages[0]["lines"]:
        if line.get("drop"):
            continue
        normalized = _normalize_for_compare(line["text"])
        if not normalized:
            continue
        should_drop = normalized in exact
        if (
            not should_drop
            and title_norm
            and line["h"] >= body_height * 1.15
            and len(normalized) >= 2
        ):
            # Metadata titles sometimes contain an edition suffix such as
            # "（扫描版）" that the title page itself does not show.
            shorter, longer = sorted((normalized, title_norm), key=len)
            if shorter in longer and len(longer) - len(shorter) <= 8:
                should_drop = True
        if should_drop:
            line["drop"] = True


def _ocr_heading_candidate(
    line: dict[str, Any],
    body_height: float,
    page_index: int,
    title: str,
    author: str,
) -> bool:
    text = line["text"]
    if not text or len(text) > 120:
        return False
    if page_index == 0:
        normalized = _normalize_for_compare(text)
        if normalized and normalized in {
            _normalize_for_compare(title),
            _normalize_for_compare(author),
        }:
            return False
    ratio = line["h"] / body_height if body_height else 1.0
    if text.endswith("。"):
        return False
    sentence_marks = text.count("。") + text.count("！") + text.count("？")
    if sentence_marks and ratio < 1.32:
        return False
    if ratio >= 1.32 and len(text) <= 100 and sentence_marks <= 1:
        return True
    if ratio >= 1.18 and len(text) <= 80 and sentence_marks == 0:
        return True
    chapter_level = _looks_like_chapter_title(text)
    if chapter_level and ratio >= 1.03 and len(text) <= 82:
        return True
    return False


def _annotate_headings(
    pages: list[dict[str, Any]],
    title: str,
    author: str,
) -> None:
    for page in pages:
        body_height = _weighted_line_height(page["lines"])
        # Windows OCR occasionally emits tiny hallucinated glyph runs that sit
        # on top of a normal line.  If such a fragment is much shorter than the
        # body text and mostly overlaps a real line, drop it.
        for line in page["lines"]:
            if line.get("drop") or line["h"] >= body_height * 0.6 or len(line["text"]) > 12:
                continue
            for other in page["lines"]:
                if other is line or other.get("drop") or other["h"] < line["h"] * 1.5:
                    continue
                overlap = max(0.0, min(line["x1"], other["x1"]) - max(line["x0"], other["x0"])) * max(
                    0.0, min(line["y1"], other["y1"]) - max(line["y0"], other["y0"])
                )
                if overlap >= 0.55 * max(1.0, line["w"] * line["h"]):
                    line["drop"] = True
                    break
        for line in page["lines"]:
            if line.get("drop"):
                continue
            line["heading"] = bool(
                _ocr_heading_candidate(line, body_height, page["index"], title, author)
            )


def _group_page_lines(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Turn OCR lines into ordered paragraphs/headings for one page."""
    lines = [line for line in page["lines"] if not line.get("drop")]
    lines.sort(key=lambda line: (line["y0"], line["x0"]))
    body_lines = [line for line in lines if not line.get("heading")]
    body_height = _weighted_line_height(body_lines or lines)
    right_edge = max((line["x1"] for line in body_lines), default=0.0)
    figures = page["figures"]
    groups: list[dict[str, Any]] = []

    for line in lines:
        is_heading = bool(line.get("heading"))
        if is_heading:
            previous_group = groups[-1] if groups else None
            if (
                previous_group
                and previous_group["kind"] == "heading"
                and line["y0"] - previous_group["y1"] <= max(1.0, body_height * 0.85)
                and abs(line["h"] - previous_group["size"]) <= max(2.0, body_height * 0.25)
            ):
                previous_group["text"] = join_text_lines(
                    [previous_group["text"], line["text"]]
                )
                previous_group["y1"] = max(previous_group["y1"], line["y1"])
                previous_group["size"] = max(previous_group["size"], line["h"])
                continue
            groups.append(
                {
                    "kind": "heading",
                    "text": line["text"],
                    "y0": line["y0"],
                    "y1": line["y1"],
                    "size": line["h"],
                }
            )
            continue

        previous = None
        for group in reversed(groups):
            if group["kind"] == "paragraph" and group["y1"] <= line["y0"] + body_height:
                previous = group
                break
            if group["kind"] == "heading" or group["kind"] == "paragraph":
                break
        if previous is not None:
            previous_line = previous.get("_last_line")
            aligned = bool(
                previous_line
                and abs(previous_line["x0"] - line["x0"]) <= body_height * 2.4
            )
            close_enough = line["y0"] - previous_line["y1"] <= body_height * 0.9 if previous_line else False
            similar_height = bool(
                previous_line
                and abs(previous_line["h"] - line["h"]) <= max(3.0, body_height * 0.3)
            )
            reaches_right = bool(
                previous_line
                and right_edge
                and previous_line["x1"] >= right_edge - body_height * 1.6
            )
            figure_between = any(
                figure["bbox"][0] < max(previous_line["x1"], line["x1"])
                and figure["bbox"][2] > min(previous_line["x0"], line["x0"])
                and figure["bbox"][1] < line["y0"]
                and figure["bbox"][3] > previous_line["y1"]
                for figure in figures
            ) if previous_line else False
            if (
                previous_line
                and aligned
                and close_enough
                and similar_height
                and reaches_right
                and not figure_between
            ):
                previous["text"] = join_text_lines([previous["text"], line["text"]])
                previous["y1"] = max(previous["y1"], line["y1"])
                previous["_last_line"] = line
                continue

        group = {
            "kind": "paragraph",
            "text": line["text"],
            "y0": line["y0"],
            "y1": line["y1"],
            "size": line["h"],
            "_last_line": line,
        }
        groups.append(group)

    for group in groups:
        group.pop("_last_line", None)
        if group["kind"] == "heading":
            group["text"] = _beautify_heading(group["text"])
    groups.sort(key=lambda group: group["y0"])
    return groups


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------


def _outline_entries(doc: pymupdf.Document) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    try:
        raw = doc.get_toc(simple=True) or []
    except Exception:
        return entries
    for level, title, page in raw:
        try:
            page_index = int(page) - 1
        except (TypeError, ValueError):
            continue
        name = plain_text(title or "")
        if not name or page_index < 0 or page_index >= doc.page_count:
            continue
        entries.append(
            {
                "level": min(max(int(level or 1), 1), 6),
                "title": name,
                "page": page_index,
            }
        )
    return entries


def _build_book(
    doc: pymupdf.Document,
    title: str,
    author: str,
    pages: list[dict[str, Any]],
    engine_name: str,
) -> ParsedBook:
    page_count = doc.page_count
    outline_entries = _outline_entries(doc)
    anchor_counter = 0

    def new_anchor(prefix: str = "sec") -> str:
        nonlocal anchor_counter
        anchor_counter += 1
        return f"{prefix}-{anchor_counter}"

    outline_by_page: list[list[dict[str, Any]]] = [[] for _ in range(page_count)]
    outline_toc: list[dict[str, Any]] = []
    for entry in outline_entries:
        anchor = new_anchor("toc")
        toc_entry = {"anchor": anchor, "title": entry["title"], "level": entry["level"]}
        outline_toc.append(toc_entry)
        outline_by_page[entry["page"]].append(toc_entry)
    use_outline = bool(outline_toc)

    outline_levels = {
        _normalize_for_compare(entry["title"]): entry["level"] for entry in outline_entries
    }

    heading_sizes: list[float] = []
    for page in pages:
        for group in page["groups"]:
            if group["kind"] == "heading":
                heading_sizes.append(group["size"])
    heading_sizes = sorted({round(size, 1) for size in heading_sizes}, reverse=True)
    size_levels: dict[float, int] = {}
    group_representatives: list[float] = []
    for size in heading_sizes:
        if not group_representatives or size < group_representatives[-1] * 0.9:
            group_representatives.append(size)
        size_levels[size] = min(4, len(group_representatives))

    def heading_level(group: dict[str, Any]) -> int:
        level = outline_levels.get(_normalize_for_compare(group["text"]))
        if level:
            return level
        chapter_level = _looks_like_chapter_title(group["text"])
        if chapter_level:
            return chapter_level
        return size_levels.get(round(group["size"], 1), 1)

    blocks: list[dict[str, Any]] = []
    derived_toc: list[dict[str, Any]] = []
    image_count = 0
    char_count = 0
    show_page_labels = page_count > 1

    for page in pages:
        page_index = page["index"]
        for entry in outline_by_page[page_index]:
            blocks.append({"type": "anchor", "anchor": entry["anchor"]})

        has_text = any(not line.get("drop") for line in page["lines"])
        page_figures = sorted(
            page["figures"], key=lambda figure: (figure["bbox"][1], figure["bbox"][0])
        )
        for ordinal, figure in enumerate(page_figures, start=1):
            figure["ordinal"] = ordinal
        has_figures = bool(page_figures)
        if not has_text and not has_figures:
            continue

        if show_page_labels:
            blocks.append(
                {
                    "type": "page_label",
                    "page": page_index + 1,
                    "text": f"第 {page_index + 1} 页",
                }
            )

        entries: list[dict[str, Any]] = []
        for group in page["groups"]:
            entries.append({"kind": group["kind"], "y0": group["y0"], "group": group})
        for figure in page_figures:
            entries.append({"kind": "figure", "y0": figure["bbox"][1], "figure": figure})
        entries.sort(key=lambda entry: (entry["y0"], 0 if entry["kind"] != "figure" else 1))

        for entry in entries:
            if entry["kind"] == "heading":
                group = entry["group"]
                anchor = new_anchor("sec")
                level = heading_level(group)
                blocks.append(
                    {
                        "type": "heading",
                        "text": group["text"],
                        "level": level,
                        "anchor": anchor,
                    }
                )
                if not use_outline:
                    derived_toc.append(
                        {"anchor": anchor, "title": group["text"], "level": level}
                    )
                char_count += character_count(group["text"])
            elif entry["kind"] == "paragraph":
                group = entry["group"]
                blocks.append({"type": "paragraph", "text": group["text"]})
                char_count += character_count(group["text"])
            else:
                figure = entry["figure"]
                image_count += 1
                alt = figure["caption"] or f"第 {page_index + 1} 页插图 {figure['ordinal']}"
                figure["alt"] = alt
                blocks.append(
                    {
                        "type": "image",
                        "src": figure["src"],
                        "width": figure["width"],
                        "height": figure["height"],
                        "alt": alt,
                        "caption": figure["caption"],
                    }
                )
                if figure["caption"]:
                    char_count += character_count(figure["caption"])

        if has_figures:
            page_items: list[dict[str, Any]] = []
            for figure in page_figures:
                caption = figure["caption"]
                page_items.append(
                    {
                        "src": figure["src"],
                        "width": figure["width"],
                        "height": figure["height"],
                        "alt": caption or f"第 {page_index + 1} 页插图 {figure['ordinal']}",
                        "caption": caption,
                    }
                )
            blocks.append(
                {
                    "type": "figure_index",
                    "page": page_index + 1,
                    "items": page_items,
                }
            )

    if use_outline:
        toc = outline_toc
    elif derived_toc:
        toc = derived_toc
    else:
        toc = [{"anchor": "book-start", "title": "全文", "level": 1}]

    if char_count > 0:
        blocks.insert(
            0,
            {
                "type": "note",
                "text": (
                    "这本 PDF 是扫描版，文字由 OCR 自动识别，个别字符可能有误；"
                    "插图已按页面裁剪，并在有插图的页面末尾附上本页插图索引。"
                ),
            },
        )
    elif not image_count:
        blocks.insert(
            0,
            {
                "type": "note",
                "text": "没有从这些扫描页里识别出文字或插图。",
            },
        )

    cover_src: str | None = None
    if pages and pages[0]["figures"]:
        page_zero_chars = sum(
            character_count(line["text"])
            for line in pages[0]["lines"]
            if not line.get("drop")
        )
        candidates = [
            figure for figure in pages[0]["figures"] if figure["area_ratio"] >= 0.62
        ]
        if candidates and page_zero_chars < 80:
            candidates.sort(key=lambda figure: figure["area_ratio"], reverse=True)
            cover_src = candidates[0]["src"]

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
        ocr_used=True,
        ocr_pages=page_count,
        ocr_engine=engine_name,
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def parse_scanned_pdf(
    doc: pymupdf.Document,
    title: str,
    author: str,
    images_dir: Path,
    progress: Any | None = None,
    cancel_check: Any | None = None,
) -> ParsedBook:
    check_cancel(cancel_check)
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except Exception as exc:
        raise ScannedPdfError("OCR 运行库（NumPy / OpenCV）不可用") from exc

    store = ImageStore(images_dir)
    pages: list[dict[str, Any]] = []
    page_count = doc.page_count
    engine_kind, windows_engine = _select_ocr_engine(page_count)
    rapid_engine: Any = None
    if engine_kind == "windows" and windows_engine is not None:
        engine_name = WINDOWS_OCR_ENGINE_NAME
        print(f"[OCR] 使用 {engine_name} 处理 {page_count} 页", flush=True)
    else:
        engine_kind = "rapid"
        rapid_engine = _get_ocr_engine()
        engine_name = OCR_ENGINE_NAME
        print(f"[OCR] 使用 {engine_name} 处理 {page_count} 页", flush=True)
    if progress:
        progress(
            {
                "stage": "local",
                "current": 0,
                "total": page_count,
                "fraction": 0.0,
                "message": f"准备 {engine_name} 本地 OCR…",
            }
        )

    try:
        for page_index in range(page_count):
            check_cancel(cancel_check)
            print(f"[OCR] {page_index + 1}/{page_count}", flush=True)
            try:
                page = doc.load_page(page_index)
                rgb, bgr = _render_page(page)
            except Exception as exc:
                raise ScannedPdfError(f"第 {page_index + 1} 页无法渲染") from exc
            if engine_kind == "windows":
                try:
                    lines = _run_windows_ocr(bgr, windows_engine)
                except ScannedPdfError as exc:
                    print(f"[OCR] {exc}，本页改用 RapidOCR", file=sys.stderr, flush=True)
                    if rapid_engine is None:
                        rapid_engine = _get_ocr_engine()
                    lines = _run_ocr(rapid_engine, bgr)
            else:
                lines = _run_ocr(rapid_engine, bgr)
            lines = _merge_ocr_lines(lines)
            for line in lines:
                line["page"] = page_index
            try:
                boxes = _detect_figure_boxes(bgr, lines, rgb.shape[1], rgb.shape[0])
            except Exception:
                boxes = []
            figures: list[dict[str, Any]] = []
            for box in boxes:
                saved = _save_figure(rgb, box, rgb.shape[1], rgb.shape[0], store)
                if saved:
                    saved["page"] = page_index
                    figures.append(saved)
            pages.append(
                {
                    "index": page_index,
                    "width_px": int(rgb.shape[1]),
                    "height_px": int(rgb.shape[0]),
                    "lines": lines,
                    "figures": figures,
                    "groups": [],
                }
            )
            # Let the page raster go before rendering the next page.
            del rgb, bgr
            if progress:
                progress(
                    {
                        "stage": "local",
                        "current": page_index + 1,
                        "total": page_count,
                        "fraction": (page_index + 1) / page_count,
                        "message": f"本地 OCR 第 {page_index + 1}/{page_count} 页 · {engine_name}",
                    }
                )
            check_cancel(cancel_check)
    except JobCancelled:
        raise
    except ScannedPdfError:
        raise
    except MemoryError as exc:
        raise ScannedPdfError("内存不足，无法处理这么大的扫描文件") from exc
    except Exception as exc:
        raise ScannedPdfError("OCR 处理扫描页时发生错误") from exc

    _mark_figure_lines(pages)
    _remove_furniture(pages)
    _remove_metadata_duplicates(pages, title, author)
    _annotate_headings(pages, title, author)
    for page in pages:
        page["groups"] = _group_page_lines(page)

    return _build_book(doc, title, author, pages, engine_name)
