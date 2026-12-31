"""On-disk book library for 拾页.

Each book lives in its own directory under ``library/``::

    <book-id>/
        meta.json
        toc.json
        content.json
        content.html
        content.md
        bookmarks.json
        source.pdf
        cover.jpg             (optional)
        images/
            0001.jpg
            ...

The JSON files are the app's source of truth.  ``content.html`` and
``content.md`` are portable exports whose image links point at ``images/``.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .cancel import JobCancelled, check_cancel
from .parsers import ParseError, parse_book


class LibraryError(Exception):
    """Base class for user-facing library errors."""


class BookNotFound(LibraryError):
    pass


class InvalidPayload(LibraryError):
    pass


_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
_BOOKMARK_ID_RE = re.compile(r"^bm-[0-9a-f]{10}$")
_FORMATS = {"pdf", "docx", "txt"}


def iso_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        # utf-8-sig also accepts files edited with an editor that adds a BOM.
        with path.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data: Any) -> None:
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass


def _remove_tree(path: Path, attempts: int = 20, delay: float = 0.1) -> None:
    """Remove a directory, retrying briefly for Windows file locks.

    PDF libraries may keep a failed upload's handle open for a moment after
    reporting an error; a single rmtree() can then leave a hidden .tmp folder
    behind.  A short retry loop keeps the library clean without delaying a
    successful import.
    """
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt == attempts - 1:
                shutil.rmtree(path, ignore_errors=True)
                return
            time.sleep(delay)


def _defer_cleanup(path: Path) -> None:
    """Delete a failed import folder after the exception has unwound.

    Some libraries keep a failed file handle alive through the exception's
    traceback for a moment; removing immediately can fail on Windows.  A short
    timer gives the handle time to close while keeping the error response fast.
    """

    def cleanup() -> None:
        _remove_tree(path, attempts=120, delay=0.1)

    timer = threading.Timer(0.2, cleanup)
    timer.daemon = True
    timer.start()


def _clamp_percent(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise InvalidPayload("阅读进度格式不正确。")
    if number != number:  # NaN
        raise InvalidPayload("阅读进度格式不正确。")
    return round(min(100.0, max(0.0, number)), 2)


def _clean_optional_text(value: Any, name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidPayload(f"{name} 格式不正确。")
    value = value.strip()
    if len(value) > limit:
        raise InvalidPayload(f"{name} 不能超过 {limit} 个字符。")
    return value or None


class BookLibrary:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._cleanup_leftovers()

    # -- bookkeeping -----------------------------------------------------

    def _cleanup_leftovers(self) -> None:
        try:
            for child in self.root.iterdir():
                if child.is_dir() and child.name.startswith(".tmp-"):
                    shutil.rmtree(child, ignore_errors=True)
                elif child.is_dir() and child.name == ".incoming":
                    for incoming in child.iterdir():
                        if incoming.is_file():
                            try:
                                incoming.unlink()
                            except OSError:
                                pass
        except OSError:
            pass

    def _book_dir(self, book_id: str) -> Path:
        if not isinstance(book_id, str) or not _ID_RE.match(book_id):
            raise BookNotFound("没有找到这本书。")
        path = self.root / book_id
        try:
            resolved = path.resolve()
        except OSError:
            raise BookNotFound("没有找到这本书。")
        if resolved.parent != self.root or not resolved.is_dir():
            raise BookNotFound("没有找到这本书。")
        return resolved

    def _new_id(self) -> str:
        while True:
            candidate = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
            if not (self.root / candidate).exists():
                return candidate

    # -- reading ---------------------------------------------------------

    def list_books(self) -> list[dict[str, Any]]:
        books: list[dict[str, Any]] = []
        with self._lock:
            children = list(self.root.iterdir())
        for child in children:
            if not child.is_dir() or child.name.startswith("."):
                continue
            if not _ID_RE.match(child.name):
                continue
            meta = _read_json(child / "meta.json")
            if not isinstance(meta, dict):
                continue
            meta["id"] = child.name
            books.append(meta)
        books.sort(key=lambda item: item.get("imported_at") or "", reverse=True)
        return books

    def get_book(self, book_id: str) -> dict[str, Any]:
        directory = self._book_dir(book_id)
        meta = _read_json(directory / "meta.json")
        if not isinstance(meta, dict):
            raise BookNotFound("这本书的信息不完整。")
        meta["id"] = book_id
        return meta

    def get_content(self, book_id: str) -> dict[str, Any]:
        directory = self._book_dir(book_id)
        meta = _read_json(directory / "meta.json")
        toc = _read_json(directory / "toc.json")
        content = _read_json(directory / "content.json")
        bookmarks = _read_json(directory / "bookmarks.json", [])
        if not isinstance(meta, dict) or not isinstance(toc, list) or not isinstance(content, dict):
            raise BookNotFound("这本书的文件不完整，请重新导入。")
        meta["id"] = book_id
        blocks = content.get("blocks")
        if not isinstance(blocks, list):
            raise BookNotFound("这本书的正文文件不完整，请重新导入。")
        if not isinstance(bookmarks, list):
            bookmarks = []
        return {"book": meta, "toc": toc, "blocks": blocks, "bookmarks": bookmarks}

    def get_companion_path(self, book_id: str, filename: str) -> Path | None:
        """Resolve a file living next to meta.json (used for downloads)."""
        directory = self._book_dir(book_id)
        candidate = (directory / filename).resolve()
        try:
            candidate.relative_to(directory)
        except ValueError:
            return None
        if candidate.is_file():
            return candidate
        return None

    # -- import ----------------------------------------------------------

    def add_book(
        self,
        uploaded_path: Path,
        original_filename: str,
        progress: Any | None = None,
        ai_config: Any | None = None,
        cancel_check: Any | None = None,
    ) -> dict[str, Any]:
        check_cancel(cancel_check)
        uploaded_path = Path(uploaded_path).resolve()
        original_filename = Path(original_filename or "未命名").name
        extension = Path(original_filename).suffix.lower().lstrip(".")
        if extension not in _FORMATS:
            raise LibraryError("只支持 PDF、DOCX 和 TXT 文件。")
        if not uploaded_path.is_file():
            raise LibraryError("没有收到上传的文件。")

        with self._lock:
            book_id = self._new_id()
        temp_dir = self.root / f".tmp-{book_id}"
        try:
            temp_dir.mkdir(parents=False, exist_ok=False)
            images_dir = temp_dir / "images"
            source_path = temp_dir / f"source.{extension}"
            shutil.copyfile(uploaded_path, source_path)
            size = source_path.stat().st_size
            parsed = parse_book(
                source_path,
                original_filename,
                images_dir,
                extension,
                progress=progress,
                cancel_check=cancel_check,
            )
            check_cancel(cancel_check)

            ai_meta: dict[str, Any] | None = None
            if ai_config is not None and bool(getattr(ai_config, "enabled", False)):
                try:
                    from .ai import AIError, correct_blocks

                    result = correct_blocks(
                        parsed.blocks,
                        parsed.toc,
                        source_path,
                        extension,
                        parsed.page_count,
                        ai_config,
                        progress,
                        cancel_check,
                    )
                    ai_meta = {
                        "used": bool(result.used),
                        "model": result.model,
                        "vision": bool(result.vision),
                        "corrected_units": int(result.corrected_units),
                        "total_units": int(result.total_units),
                        "requests": int(result.requests),
                        "failed_requests": int(result.failed_requests),
                        "warnings": list(result.warnings),
                        "updated_at": iso_now(),
                    }
                except JobCancelled:
                    raise
                except AIError as exc:
                    ai_meta = {
                        "used": False,
                        "model": str(getattr(ai_config, "model", "") or ""),
                        "error": str(exc),
                        "updated_at": iso_now(),
                    }
                except Exception as exc:  # pragma: no cover - network/library specific
                    ai_meta = {
                        "used": False,
                        "model": str(getattr(ai_config, "model", "") or ""),
                        "error": f"AI 校正发生异常：{exc}",
                        "updated_at": iso_now(),
                    }

            character_total = max(0, int(parsed.character_count))
            reading_minutes = max(1, round(character_total / 400)) if character_total else 0
            stats = {
                "characters": character_total,
                "images": int(parsed.image_count),
                "chapters": len(parsed.toc),
                "reading_minutes": reading_minutes,
            }
            meta = {
                "id": book_id,
                "title": parsed.title or "未命名书籍",
                "author": parsed.author or "",
                "format": extension,
                "original_filename": original_filename,
                "source_file": f"source.{extension}",
                "source_size": size,
                "imported_at": iso_now(),
                "page_count": parsed.page_count,
                "cover": parsed.cover,
                "stats": stats,
                "progress": {
                    "percent": 0.0,
                    "anchor": None,
                    "chapter": None,
                    "updated_at": None,
                },
            }
            if parsed.ocr_used:
                meta["ocr"] = {
                    "used": True,
                    "engine": parsed.ocr_engine or "OCR",
                    "pages": int(parsed.ocr_pages or 0),
                }
            if ai_meta is not None:
                meta["ai"] = ai_meta
            check_cancel(cancel_check)
            if progress:
                progress(
                    {
                        "stage": "save",
                        "current": 0,
                        "total": 1,
                        "fraction": 0.0,
                        "message": "正在写入书库…",
                    }
                )

            _write_json(temp_dir / "toc.json", parsed.toc)
            _write_json(temp_dir / "content.json", {"version": 1, "blocks": parsed.blocks})
            _write_json(temp_dir / "bookmarks.json", [])
            (temp_dir / "content.html").write_text(
                render_content_html(meta, parsed.blocks), encoding="utf-8", newline="\n"
            )
            (temp_dir / "content.md").write_text(
                render_content_markdown(meta, parsed.blocks), encoding="utf-8", newline="\n"
            )
            _write_json(temp_dir / "meta.json", meta)

            final_dir = self.root / book_id
            check_cancel(cancel_check)
            with self._lock:
                if final_dir.exists():
                    raise LibraryError("生成书库目录时发生冲突，请重试。")
                os.replace(temp_dir, final_dir)
            if progress:
                progress(
                    {
                        "stage": "save",
                        "current": 1,
                        "total": 1,
                        "fraction": 1.0,
                        "message": "已经写入书架",
                    }
                )
            return meta
        except ParseError:
            _defer_cleanup(temp_dir)
            raise
        except LibraryError:
            _defer_cleanup(temp_dir)
            raise
        except Exception:
            _defer_cleanup(temp_dir)
            raise

    def correct_book_with_ai(
        self,
        book_id: str,
        ai_config: Any,
        progress: Any | None = None,
        cancel_check: Any | None = None,
    ) -> dict[str, Any]:
        """Run AI text correction on an already imported book, in place.

        The source file, images, bookmarks and reading progress are left
        untouched.  Only text blocks, captions and derived TOC titles change.
        """
        check_cancel(cancel_check)
        directory = self._book_dir(book_id)
        with self._lock:
            meta = _read_json(directory / "meta.json")
            content = _read_json(directory / "content.json")
            toc = _read_json(directory / "toc.json")
        if not isinstance(meta, dict) or not isinstance(content, dict) or not isinstance(toc, list):
            raise BookNotFound("这本书的文件不完整，无法校正。")
        blocks = content.get("blocks")
        if not isinstance(blocks, list):
            raise BookNotFound("这本书的正文文件不完整，无法校正。")
        source_path = directory / str(meta.get("source_file") or "")
        if not source_path.is_file():
            raise LibraryError("找不到这本书的原始文件，无法校正。")

        from .ai import AIError, correct_blocks

        try:
            result = correct_blocks(
                blocks,
                toc,
                source_path,
                str(meta.get("format") or ""),
                meta.get("page_count"),
                ai_config,
                progress,
                cancel_check,
            )
        except JobCancelled:
            raise
        except AIError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise LibraryError(f"AI 校正发生异常：{exc}") from exc
        check_cancel(cancel_check)

        if progress:
            progress(
                {
                    "stage": "save",
                    "current": 0,
                    "total": 1,
                    "fraction": 0.0,
                    "message": "正在更新书库…",
                }
            )

        ai_meta = {
            "used": bool(result.used),
            "model": result.model,
            "vision": bool(result.vision),
            "corrected_units": int(result.corrected_units),
            "total_units": int(result.total_units),
            "requests": int(result.requests),
            "failed_requests": int(result.failed_requests),
            "warnings": list(result.warnings),
            "updated_at": iso_now(),
        }
        with self._lock:
            latest = _read_json(directory / "meta.json")
            if not isinstance(latest, dict):
                latest = meta
            latest["ai"] = ai_meta
            _write_json(directory / "toc.json", toc)
            _write_json(directory / "content.json", {"version": 1, "blocks": blocks})
            (directory / "content.html").write_text(
                render_content_html(latest, blocks), encoding="utf-8", newline="\n"
            )
            (directory / "content.md").write_text(
                render_content_markdown(latest, blocks), encoding="utf-8", newline="\n"
            )
            _write_json(directory / "meta.json", latest)
        if progress:
            progress(
                {
                    "stage": "save",
                    "current": 1,
                    "total": 1,
                    "fraction": 1.0,
                    "message": "AI 校正已经写入书架",
                }
            )
        latest["id"] = book_id
        return latest

    def delete_book(self, book_id: str) -> None:
        directory = self._book_dir(book_id)
        with self._lock:
            _remove_tree(directory)

    # -- bookmarks -------------------------------------------------------

    def _load_bookmarks(self, directory: Path) -> list[dict[str, Any]]:
        bookmarks = _read_json(directory / "bookmarks.json", [])
        return bookmarks if isinstance(bookmarks, list) else []

    def add_bookmark(self, book_id: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
        if not isinstance(payload, dict):
            raise InvalidPayload("书签数据格式不正确。")
        label = _clean_optional_text(payload.get("label"), "书签名称", 120) or "未命名书签"
        anchor = _clean_optional_text(payload.get("anchor"), "书签位置", 80) or "book-start"
        snippet = _clean_optional_text(payload.get("snippet"), "书签摘录", 320) or ""
        percent = _clamp_percent(payload.get("percent", 0))
        directory = self._book_dir(book_id)
        with self._lock:
            bookmarks = self._load_bookmarks(directory)
            bookmark = {
                "id": f"bm-{secrets.token_hex(5)}",
                "label": label,
                "anchor": anchor,
                "percent": percent,
                "snippet": snippet,
                "created_at": iso_now(),
            }
            bookmarks.append(bookmark)
            _write_json(directory / "bookmarks.json", bookmarks)
            return bookmarks

    def delete_bookmark(self, book_id: str, bookmark_id: str) -> list[dict[str, Any]]:
        if not isinstance(bookmark_id, str) or not _BOOKMARK_ID_RE.match(bookmark_id):
            raise BookNotFound("没有找到这个书签。")
        directory = self._book_dir(book_id)
        with self._lock:
            bookmarks = self._load_bookmarks(directory)
            remaining = [item for item in bookmarks if item.get("id") != bookmark_id]
            if len(remaining) == len(bookmarks):
                raise BookNotFound("没有找到这个书签。")
            _write_json(directory / "bookmarks.json", remaining)
            return remaining

    # -- progress --------------------------------------------------------

    def update_progress(self, book_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise InvalidPayload("阅读进度格式不正确。")
        percent = _clamp_percent(payload.get("percent", 0))
        anchor = _clean_optional_text(payload.get("anchor"), "章节位置", 80)
        chapter = _clean_optional_text(payload.get("chapter"), "章节名称", 200)
        directory = self._book_dir(book_id)
        with self._lock:
            meta = _read_json(directory / "meta.json")
            if not isinstance(meta, dict):
                raise BookNotFound("这本书的信息不完整。")
            meta["progress"] = {
                "percent": percent,
                "anchor": anchor,
                "chapter": chapter,
                "updated_at": iso_now(),
            }
            _write_json(directory / "meta.json", meta)
            return meta["progress"]


# ---------------------------------------------------------------------------
# Portable exports
# ---------------------------------------------------------------------------

_HTML_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
html { background: #f1eadc; }
body {
  margin: 0;
  color: #2c2a23;
  background: #f1eadc;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong", "SimSun", serif;
  line-height: 1.95;
}
main { max-width: 820px; margin: 0 auto; padding: 64px 28px 100px; }
header.book-head { padding-bottom: 34px; margin-bottom: 38px; border-bottom: 1px solid rgba(44,42,35,.14); }
.kicker { font-family: "Microsoft YaHei", "PingFang SC", sans-serif; letter-spacing: .16em; text-transform: uppercase; font-size: 12px; color: #8a7f6b; }
h1 { font-size: clamp(34px, 5vw, 48px); line-height: 1.25; margin: 14px 0 10px; font-weight: 700; }
.byline { margin: 0; color: #6f695d; font-size: 16px; }
h2, h3, h4, h5, h6 { line-height: 1.45; margin: 2.2em 0 .8em; font-weight: 700; }
h2 { font-size: 1.8em; } h3 { font-size: 1.45em; } h4 { font-size: 1.22em; } h5 { font-size: 1.08em; } h6 { font-size: 1em; }
p { margin: 0 0 1.2em; white-space: pre-line; font-size: 18px; text-align: justify; }
figure { margin: 2em auto; text-align: center; }
figure img { max-width: 100%; height: auto; border-radius: 6px; box-shadow: 0 16px 40px rgba(50, 40, 24, .14); }
figcaption { margin-top: 10px; color: #8a7f6b; font-size: 13px; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }
.anchor { display: block; height: 0; visibility: hidden; }
.note { border-left: 3px solid #b06a4e; background: rgba(176,106,78,.08); padding: 14px 18px; margin: 0 0 2em; color: #6b4a3e; font-size: 15px; }
.page-label { margin: 3em 0 1.2em; display: flex; align-items: center; gap: 14px; color: #8a7f6b; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; font-size: 12px; letter-spacing: .14em; }
.page-label::before, .page-label::after { content: ""; flex: 1; height: 1px; background: rgba(44,42,35,.14); }
.page-figure-index { margin: 2em 0 2.4em; padding: 16px 16px 15px; background: #f8f3e7; border: 1px solid rgba(44,42,35,.12); border-left: 3px solid #2f5d47; border-radius: 14px; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }
.page-figure-index h3 { margin: 0; display: flex; align-items: center; justify-content: space-between; gap: 12px; color: #2f5d47; font-size: 12px; letter-spacing: .16em; }
.page-figure-index h3 span { color: #8a7f6b; font-size: 11px; font-weight: 400; letter-spacing: .04em; }
.page-figure-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 190px)); gap: 12px; margin-top: 12px; }
.page-figure-link { display: flex; flex-direction: column; overflow: hidden; color: inherit; background: #fffdf8; border: 1px solid rgba(44,42,35,.12); border-radius: 10px; text-decoration: none; }
.page-figure-link:hover { border-color: rgba(47,93,71,.5); }
.page-figure-link img { width: 100%; height: auto; aspect-ratio: 16 / 10; object-fit: cover; border-radius: 0; box-shadow: none; }
.page-figure-link span { padding: 8px 9px; color: #6f695d; font-size: 12px; line-height: 1.6; }
footer { margin-top: 54px; padding-top: 22px; border-top: 1px solid rgba(44,42,35,.14); color: #8a7f6b; text-align: center; font-size: 13px; font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }
a { color: inherit; }
""".strip()


def _html_paragraph(text: str) -> str:
    escaped = html.escape(text, quote=False).replace("\n", "<br>")
    return f"<p>{escaped}</p>"


def render_content_html(meta: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    title = html.escape(str(meta.get("title") or "未命名书籍"))
    author = html.escape(str(meta.get("author") or ""))
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{title}</title>",
        f"<style>{_HTML_STYLE}</style>",
        "</head>",
        "<body>",
        "<main>",
        '<span class="anchor" id="book-start"></span>',
        '<header class="book-head">',
        '<div class="kicker">拾页 · 离线阅读版</div>',
        f"<h1>{title}</h1>",
        f'<p class="byline">{author or "佚名"}</p>' if author else '<p class="byline">佚名</p>',
        "</header>",
    ]
    for block in blocks:
        kind = block.get("type")
        if kind == "anchor":
            parts.append(f'<span class="anchor" id="{html.escape(str(block.get("anchor") or ""))}"></span>')
        elif kind == "heading":
            level = min(max(int(block.get("level") or 1) + 1, 2), 6)
            anchor = html.escape(str(block.get("anchor") or ""))
            text = html.escape(str(block.get("text") or ""))
            parts.append(f'<h{level} id="{anchor}">{text}</h{level}>')
        elif kind == "paragraph":
            parts.append(_html_paragraph(str(block.get("text") or "")))
        elif kind == "image":
            src = html.escape(str(block.get("src") or ""))
            caption = str(block.get("caption") or "")
            alt = html.escape(caption or str(block.get("alt") or "插图"))
            width = int(block.get("width") or 0)
            height = int(block.get("height") or 0)
            size_attrs = f' width="{width}" height="{height}"' if width and height else ""
            caption_html = f"<figcaption>{html.escape(caption)}</figcaption>" if caption else ""
            parts.append(
                f'<figure><img src="{src}" alt="{alt}"{size_attrs} loading="lazy">'
                f"{caption_html}</figure>"
            )
        elif kind == "page_label":
            page = int(block.get("page") or 0)
            parts.append(f'<div class="page-label" data-page="{page}">第 {page} 页</div>')
        elif kind == "figure_index":
            items = block.get("items") or []
            cards: list[str] = []
            for item in items:
                src = html.escape(str(item.get("src") or ""))
                caption = str(item.get("caption") or "")
                label = html.escape(caption or str(item.get("alt") or "插图"))
                cards.append(
                    f'<a class="page-figure-link" href="{src}">'
                    f'<img src="{src}" alt="{label}" loading="lazy"><span>{label}</span></a>'
                )
            if cards:
                parts.append(
                    '<section class="page-figure-index">'
                    f"<h3>本页插图 <span>{len(cards)} 幅</span></h3>"
                    f'<div class="page-figure-grid">{"".join(cards)}</div>'
                    "</section>"
                )
        elif kind == "note":
            parts.append(f'<aside class="note">{html.escape(str(block.get("text") or ""))}</aside>')
    parts.extend(
        [
            "<footer>拾页 · 本地电子书阅读器 · 本书由你上传的文件生成</footer>",
            "</main>",
            "</body>",
            "</html>",
            "",
        ]
    )
    return "\n".join(parts)


def render_content_markdown(meta: dict[str, Any], blocks: list[dict[str, Any]]) -> str:
    title = str(meta.get("title") or "未命名书籍")
    author = str(meta.get("author") or "")
    lines: list[str] = [f"# {title}", ""]
    if author:
        lines.extend([f"*{author}*", ""])
    for block in blocks:
        kind = block.get("type")
        if kind == "anchor":
            continue
        if kind == "heading":
            level = min(max(int(block.get("level") or 1), 1), 6)
            lines.extend([f"{'#' * level} {block.get('text') or ''}", ""])
        elif kind == "paragraph":
            text = str(block.get("text") or "")
            lines.extend([text, ""])
        elif kind == "image":
            caption = str(block.get("caption") or "")
            alt = caption or str(block.get("alt") or "插图")
            src = str(block.get("src") or "")
            lines.append(f"![{alt}]({src})")
            if caption:
                lines.append(f"*{caption}*")
            lines.append("")
        elif kind == "page_label":
            lines.extend(["---", "", f"**第 {int(block.get('page') or 0)} 页**", ""])
        elif kind == "figure_index":
            items = block.get("items") or []
            if items:
                lines.extend(["**本页插图**", ""])
                for item in items:
                    src = str(item.get("src") or "")
                    label = str(item.get("caption") or item.get("alt") or "插图")
                    lines.append(f"- [{label}]({src})")
                lines.append("")
        elif kind == "note":
            lines.extend([f"> **提示：** {block.get('text') or ''}", ""])
    if lines and lines[-1] != "":
        lines.append("")
    return "\n".join(lines)
