"""Local HTTP server for 拾页.

Only the Python standard library is used for serving.  The server binds to
127.0.0.1 and refuses requests whose Host header is not local, which keeps a
browser page on another site from quietly reading the local library.
"""

from __future__ import annotations

import json
import mimetypes
import shutil
import sys
import threading
import time
import traceback
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .ai import (
    AIConfigurationError,
    AIError,
    load_config,
    merge_config,
    test_connection,
    update_config,
)
from .jobs import JobManager
from .library import (
    BookLibrary,
    BookNotFound,
    InvalidPayload,
    LibraryError,
)
from .parsers import ParseError

MAX_UPLOAD_BYTES = 250 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}

APP_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = APP_DIR / "static"
LIBRARY_DIR = APP_DIR / "library"

_MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
}


def _safe_child(root: Path, relative: str) -> Path | None:
    """Return a resolved file below root, or None if it escapes/misses."""
    root = root.resolve()
    try:
        candidate = (root / relative).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError):
        return None
    if not candidate.is_file():
        return None
    return candidate


class ShiyeHandler(BaseHTTPRequestHandler):
    library: BookLibrary
    jobs: JobManager
    static_dir: Path = STATIC_DIR
    server_version = "Shiye/1.0"
    protocol_version = "HTTP/1.1"

    # -- plumbing --------------------------------------------------------

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A003
        # Static asset requests would otherwise make the console very noisy.
        if fmt.startswith("code"):
            sys.stderr.write(f"[{self.log_date_time_string()}] {fmt % args}\n")

    def _log_action(self, message: str) -> None:
        print(f"[拾页] {message}", flush=True)

    def _host_is_local(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        hostname = host.split(":")[0].strip("[]")
        return hostname in {"127.0.0.1", "localhost", "::1"}

    def _send_json(
        self,
        payload: dict,
        status: int = 200,
        close: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _send_error_json(self, status: int, message: str, close: bool = False) -> None:
        self._send_json({"error": message}, status=status, close=close)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise InvalidPayload("请求长度不正确。")
        if length <= 0:
            return {}
        if length > MAX_JSON_BYTES:
            raise InvalidPayload("请求内容过大。")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise InvalidPayload("请求格式不正确。")
        if not isinstance(payload, dict):
            raise InvalidPayload("请求格式不正确。")
        return payload

    def _api_path(self) -> list[str]:
        path = unquote(urlsplit(self.path).path)
        parts = [part for part in path.split("/") if part]
        if not parts or parts[0] != "api":
            return []
        return parts

    # -- dispatch --------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_is_local():
            self._send_error_json(403, "只允许通过本机地址访问。", close=True)
            return
        try:
            self._handle_get()
        except (BookNotFound, InvalidPayload, LibraryError) as exc:
            self._send_error_json(400 if isinstance(exc, InvalidPayload) else 404, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._send_error_json(500, "服务器处理请求时出错。", close=True)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_is_local():
            self._send_error_json(403, "只允许通过本机地址访问。", close=True)
            return
        try:
            self._handle_post()
        except (BookNotFound, InvalidPayload, LibraryError) as exc:
            self._send_error_json(400 if isinstance(exc, InvalidPayload) else 404, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._send_error_json(500, "服务器处理请求时出错。", close=True)

    def do_PATCH(self) -> None:  # noqa: N802
        if not self._host_is_local():
            self._send_error_json(403, "只允许通过本机地址访问。", close=True)
            return
        try:
            self._handle_patch()
        except (BookNotFound, InvalidPayload, LibraryError) as exc:
            self._send_error_json(400 if isinstance(exc, InvalidPayload) else 404, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._send_error_json(500, "服务器处理请求时出错。", close=True)

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._host_is_local():
            self._send_error_json(403, "只允许通过本机地址访问。", close=True)
            return
        try:
            self._handle_delete()
        except (BookNotFound, InvalidPayload, LibraryError) as exc:
            self._send_error_json(400 if isinstance(exc, InvalidPayload) else 404, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._send_error_json(500, "服务器处理请求时出错。", close=True)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_error_json(405, "不支持这个请求方法。", close=True)

    # -- GET -------------------------------------------------------------

    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)

        if path in ("/", ""):
            self._serve_static("index.html")
            return
        if path == "/favicon.ico":
            self._serve_static("favicon.svg")
            return
        if path.startswith("/static/"):
            self._serve_static(path[len("/static/") :])
            return
        if path.startswith("/library/"):
            self._serve_library(path[len("/library/") :])
            return

        parts = self._api_path()
        if not parts:
            self._send_error_json(404, "没有找到这个页面。")
            return
        if parts == ["api", "health"]:
            self._send_json({"ok": True, "name": "拾页", "books": len(self.library.list_books())})
            return
        if parts == ["api", "ai", "settings"]:
            self._send_json({"settings": load_config().public_dict()})
            return
        if parts == ["api", "jobs"]:
            self._send_json({"jobs": self.jobs.active()})
            return
        if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
            job = self.jobs.get(parts[2])
            if job is None:
                self._send_error_json(404, "没有找到这个处理任务。")
                return
            self._send_json({"job": job.public()})
            return
        if parts == ["api", "books"]:
            self._send_json({"books": self.library.list_books()})
            return
        if len(parts) == 4 and parts[:2] == ["api", "books"] and parts[3] == "content":
            self._send_json(self.library.get_content(parts[2]))
            return
        if len(parts) == 3 and parts[:2] == ["api", "books"]:
            self._send_json({"book": self.library.get_book(parts[2])})
            return
        self._send_error_json(404, "没有找到这个接口。")

    def _serve_static(self, relative: str) -> None:
        file_path = _safe_child(self.static_dir, relative)
        if file_path is None:
            self._send_error_json(404, "没有找到这个文件。")
            return
        self._send_file(file_path, cache="no-cache")

    def _serve_library(self, relative: str) -> None:
        # /library/<book-id>/<file...>
        file_path = _safe_child(self.library.root, relative)
        if file_path is None:
            self._send_error_json(404, "没有找到这个文件。")
            return
        self._send_file(file_path, cache="public, max-age=86400")

    def _send_file(self, file_path: Path, cache: str) -> None:
        try:
            size = file_path.stat().st_size
        except OSError:
            self._send_error_json(404, "没有找到这个文件。")
            return
        content_type = _MIME_OVERRIDES.get(file_path.suffix.lower())
        if content_type is None:
            guessed, _ = mimetypes.guess_type(str(file_path))
            content_type = guessed or "application/octet-stream"
        try:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                with file_path.open("rb") as handle:
                    shutil.copyfileobj(handle, self.wfile, length=256 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    # -- POST ------------------------------------------------------------

    def _handle_post(self) -> None:
        parts = self._api_path()
        if parts == ["api", "books", "upload"]:
            self._handle_upload()
            return
        if parts == ["api", "imports"]:
            self._handle_import_start()
            return
        if parts == ["api", "ai", "test"]:
            self._handle_ai_test()
            return
        if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "cancel":
            self._read_json_body()
            job = self.jobs.cancel(parts[2])
            if job is None:
                self._send_error_json(404, "没有找到这个处理任务。")
                return
            self._send_json({"job": job.public()}, status=202)
            return
        if len(parts) == 4 and parts[:2] == ["api", "books"] and parts[3] == "ai-correct":
            self._handle_ai_correct(parts[2])
            return
        if len(parts) == 4 and parts[:2] == ["api", "books"] and parts[3] == "bookmarks":
            payload = self._read_json_body()
            bookmarks = self.library.add_bookmark(parts[2], payload)
            self._send_json({"bookmarks": bookmarks})
            return
        self._send_error_json(404, "没有找到这个接口。")

    def _receive_upload(self) -> tuple[Path, str, str, int] | None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_error_json(400, "上传请求的长度不正确。", close=True)
            return None
        raw_name = self.headers.get("X-Filename") or ""
        filename = Path(unquote(raw_name)).name.strip()
        extension = Path(filename).suffix.lower().lstrip(".")
        if not filename or extension not in ALLOWED_EXTENSIONS:
            self._send_error_json(400, "只支持上传 PDF、DOCX 和 TXT 文件。", close=True)
            return None
        if length <= 0:
            self._send_error_json(400, "没有收到文件内容。", close=True)
            return None
        if length > MAX_UPLOAD_BYTES:
            self._send_error_json(413, "文件太大了，请上传小于 250 MB 的文件。", close=True)
            return None

        incoming_dir = self.library.root / ".incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)
        temp_path = incoming_dir / f"{uuid.uuid4().hex}.{extension}"
        try:
            remaining = length
            with temp_path.open("wb") as handle:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise LibraryError("上传中断了，请重新试一次。")
                    handle.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return temp_path, filename, extension, length

    def _handle_upload(self) -> None:
        received = self._receive_upload()
        if received is None:
            return
        temp_path, filename, extension, length = received
        try:
            self._log_action(f"收到上传：{filename}（{length / 1024 / 1024:.1f} MB），开始解析")
            config = load_config()
            ai_config = config if (config.enabled and config.ready) else None
            meta = self.library.add_book(
                temp_path,
                filename,
                ai_config=ai_config,
            )
            self._log_action(
                f"上架完成：《{meta.get('title', '')}》 "
                f"{meta.get('stats', {}).get('chapters', 0)} 个目录项，"
                f"{meta.get('stats', {}).get('images', 0)} 幅插图"
            )
            self._send_json({"book": meta}, status=201)
        except (LibraryError, ParseError) as exc:
            self._send_error_json(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _handle_import_start(self) -> None:
        received = self._receive_upload()
        if received is None:
            return
        temp_path, filename, extension, length = received
        config = load_config()
        requested_header = self.headers.get("X-AI-Enabled")
        if requested_header is None:
            ai_requested = bool(config.enabled)
        else:
            ai_requested = requested_header.strip().lower() in ("1", "true", "yes", "on")
        try:
            self._log_action(
                f"收到上传：{filename}（{length / 1024 / 1024:.1f} MB），开始后台处理"
                + ("（AI 校正）" if ai_requested else "")
            )
            job = self.jobs.start_import(
                temp_path,
                filename,
                extension,
                length,
                config if ai_requested else None,
                ai_requested,
            )
            self._send_json({"job": job.public()}, status=202)
        except (LibraryError, ParseError) as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._send_error_json(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _handle_ai_test(self) -> None:
        try:
            payload = self._read_json_body()
            config = merge_config(payload, load_config())
        except (AIConfigurationError, InvalidPayload) as exc:
            self._send_error_json(400, str(exc))
            return
        if not config.ready:
            self._send_error_json(400, "请先填写 API Key、接口地址和模型。")
            return
        try:
            reply = test_connection(config)
        except AIError as exc:
            self._send_error_json(400, str(exc))
            return
        self._send_json({"ok": True, "model": config.model, "reply": reply[:200]})

    def _handle_ai_correct(self, book_id: str) -> None:
        self._read_json_body()
        config = load_config()
        if not config.ready:
            self._send_error_json(400, "请先在 AI 设置中填写 API Key、接口地址和模型。")
            return
        try:
            self.library.get_book(book_id)
            job = self.jobs.start_ai_correction(book_id, config)
        except (BookNotFound, LibraryError) as exc:
            self._send_error_json(400, str(exc))
            return
        self._log_action(f"开始 AI 校正：{book_id}")
        self._send_json({"job": job.public()}, status=202)

    # -- PATCH -----------------------------------------------------------

    def _handle_patch(self) -> None:
        parts = self._api_path()
        if parts == ["api", "ai", "settings"]:
            payload = self._read_json_body()
            try:
                config = update_config(payload)
            except AIConfigurationError as exc:
                self._send_error_json(400, str(exc))
                return
            self._send_json({"settings": config.public_dict()})
            return
        if len(parts) == 4 and parts[:2] == ["api", "books"] and parts[3] == "progress":
            payload = self._read_json_body()
            progress = self.library.update_progress(parts[2], payload)
            self._send_json({"progress": progress})
            return
        self._send_error_json(404, "没有找到这个接口。")

    # -- DELETE ----------------------------------------------------------

    def _handle_delete(self) -> None:
        parts = self._api_path()
        if len(parts) == 3 and parts[:2] == ["api", "books"]:
            book_id = parts[2]
            self.library.delete_book(book_id)
            self._log_action(f"已移除书籍 {book_id}")
            self._send_json({"ok": True})
            return
        if len(parts) == 5 and parts[:2] == ["api", "books"] and parts[3] == "bookmarks":
            bookmarks = self.library.delete_bookmark(parts[2], parts[4])
            self._send_json({"bookmarks": bookmarks})
            return
        self._send_error_json(404, "没有找到这个接口。")


def _make_handler_class(library: BookLibrary, static_dir: Path, jobs: JobManager):
    class BoundHandler(ShiyeHandler):
        pass

    BoundHandler.library = library
    BoundHandler.static_dir = static_dir
    BoundHandler.jobs = jobs
    BoundHandler.__name__ = "BoundShiyeHandler"
    return BoundHandler


class ShiyeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def build_server(
    library_dir: Path | None = None,
    static_dir: Path | None = None,
    preferred_port: int = 8765,
    host: str = "127.0.0.1",
) -> tuple[ShiyeHTTPServer, BookLibrary, int]:
    library = BookLibrary(Path(library_dir or LIBRARY_DIR))
    jobs = JobManager(library)
    handler = _make_handler_class(library, Path(static_dir or STATIC_DIR), jobs)
    last_error: OSError | None = None
    for port in range(preferred_port, preferred_port + 25):
        try:
            server = ShiyeHTTPServer((host, port), handler)
            return server, library, port
        except OSError as exc:
            last_error = exc
            continue
    raise OSError(f"无法在 {preferred_port}–{preferred_port + 24} 之间找到可用端口。") from last_error


def find_existing_server(host: str, start_port: int, span: int = 25) -> int | None:
    """Look for an already-running Shiye instance on the local port range."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in range(start_port, start_port + span):
        try:
            with opener.open(f"http://{host}:{port}/api/health", timeout=0.25) as response:
                if response.status != 200:
                    continue
                data = json.loads(response.read().decode("utf-8"))
                if data.get("ok") is True and data.get("name") == "拾页":
                    return port
        except Exception:
            continue
    return None


def run_server(
    preferred_port: int = 8765,
    host: str = "127.0.0.1",
    open_browser: bool = False,
    library_dir: Path | None = None,
    static_dir: Path | None = None,
    reuse_existing: bool = True,
) -> int:
    if reuse_existing:
        existing_port = find_existing_server(host, preferred_port)
        if existing_port is not None:
            url = f"http://{host}:{existing_port}/"
            print("", flush=True)
            print("  拾页已经在运行", flush=True)
            print(f"  书架地址   {url}", flush=True)
            print("  直接打开上面的地址即可；如果要另起一个实例，请加 --new。", flush=True)
            print("", flush=True)
            if open_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            return 0

    try:
        server, library, port = build_server(
            library_dir=library_dir,
            static_dir=static_dir,
            preferred_port=preferred_port,
            host=host,
        )
    except OSError as exc:
        print(f"无法启动拾页：{exc}", file=sys.stderr)
        return 1

    url = f"http://{host}:{port}/"
    print("", flush=True)
    print("  拾页 · 本地电子书阅读器", flush=True)
    print("  ----------------------------------------", flush=True)
    print(f"  书架地址   {url}", flush=True)
    if port != preferred_port:
        print(f"  提示       端口 {preferred_port} 已被占用，已自动改用 {port}", flush=True)
    print(f"  书库目录   {library.root}", flush=True)
    print("  中断任务   在网页右下角进度卡点“中断任务”；不需要关闭这个控制台。", flush=True)
    print("  按 Ctrl+C 才会结束服务", flush=True)
    print("", flush=True)
    if open_browser:
        def _open() -> None:
            time.sleep(0.6)
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open, daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n正在关闭拾页……")
    finally:
        server.server_close()
    return 0
