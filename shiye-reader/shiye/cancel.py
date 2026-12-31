"""Cooperative cancellation for long-running book jobs."""

from __future__ import annotations

from typing import Callable


class JobCancelled(Exception):
    """Raised when the user interrupts a running import or AI task."""


CancelCheck = Callable[[], bool]


def check_cancel(cancel_check: CancelCheck | None) -> None:
    if cancel_check is not None and cancel_check():
        raise JobCancelled("任务已被用户中断。")
