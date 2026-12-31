#!/usr/bin/env python3
"""拾页 · 本地电子书阅读器

Usage:
    python app.py            start on http://127.0.0.1:8765/
    python app.py --open     also open the default browser
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
VENDOR_DIR = BASE_DIR / ".vendor"

# Use the bundled dependencies first.  They are regular Python packages on
# Windows/macOS/Linux, so this works even when the interpreter only has the
# standard library available.
if VENDOR_DIR.is_dir():
    sys.path.insert(0, str(VENDOR_DIR))
sys.path.insert(0, str(BASE_DIR))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="拾页 · 本地电子书阅读器")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--new", action="store_true", help="即使拾页已经在运行，也另起一个服务实例")
    args = parser.parse_args()

    try:
        from shiye.server import run_server
    except ImportError as exc:
        print("缺少运行依赖，无法启动拾页。", file=sys.stderr)
        print(f"详细信息：{exc}", file=sys.stderr)
        print("请确认 .vendor 文件夹完整，或执行：pip install -r requirements.txt", file=sys.stderr)
        return 1
    return run_server(
        preferred_port=args.port,
        open_browser=args.open,
        reuse_existing=not args.new,
    )


if __name__ == "__main__":
    raise SystemExit(main())
