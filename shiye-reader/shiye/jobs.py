"""Background import and AI-correction jobs with pollable progress."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .cancel import JobCancelled
from .library import BookLibrary, iso_now


@dataclass
class Job:
    id: str
    kind: str
    filename: str
    file_size: int
    format: str
    status: str = "queued"
    stage: str = "queued"
    stage_label: str = "准备中"
    message: str = "准备开始…"
    current: int = 0
    total: int = 0
    percent: float = 0.0
    ai_enabled: bool = False
    book_id: str | None = None
    error: str | None = None
    book: dict[str, Any] | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    temp_path: Path | None = None
    weights: dict[str, float] = field(default_factory=dict)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "filename": self.filename,
            "file_size": self.file_size,
            "format": self.format,
            "status": self.status,
            "stage": self.stage,
            "stage_label": self.stage_label,
            "message": self.message,
            "current": self.current,
            "total": self.total,
            "percent": round(self.percent, 1),
            "ai_enabled": self.ai_enabled,
            "book_id": self.book_id,
            "cancel_requested": self.cancel_event.is_set(),
            "error": self.error,
            "book": self.book if self.status == "done" else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class JobManager:
    def __init__(self, library: BookLibrary):
        self.library = library
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._prune()

    def _prune(self) -> None:
        now = time.time()
        stale = [
            job_id
            for job_id, job in self._jobs.items()
            if job.status in ("done", "error", "cancelled") and now - job.updated_at > 3600 * 4
        ]
        for job_id in stale:
            self._jobs.pop(job_id, None)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active(self) -> list[dict[str, Any]]:
        with self._lock:
            self._prune()
            return [
                job.public()
                for job in self._jobs.values()
                if job.status in ("queued", "running", "cancelling")
            ]

    def cancel(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in ("queued", "running"):
                job.cancel_event.set()
                job.status = "cancelling"
                job.stage_label = "正在中断"
                job.message = "正在安全中断当前任务，不会关闭拾页服务…"
                job.updated_at = time.time()
            return job

    def _new_job(
        self,
        *,
        kind: str,
        filename: str,
        file_size: int,
        file_format: str,
        ai_enabled: bool,
        weights: dict[str, float],
        temp_path: Path | None = None,
    ) -> Job:
        job_id = f"{'ai' if kind == 'ai' else 'imp'}-{uuid.uuid4().hex[:12]}"
        job = Job(
            id=job_id,
            kind=kind,
            filename=filename,
            file_size=file_size,
            format=file_format,
            ai_enabled=ai_enabled,
            weights=weights,
            temp_path=temp_path,
        )
        with self._lock:
            self._prune()
            self._jobs[job_id] = job
        return job

    def start_import(
        self,
        temp_path: Path,
        filename: str,
        file_format: str,
        file_size: int,
        ai_config: Any | None,
        ai_requested: bool,
    ) -> Job:
        ai_enabled = bool(ai_requested and ai_config is not None and getattr(ai_config, "ready", False))
        if ai_enabled:
            weights = {"local": 0.60, "ai": 0.35, "save": 0.05}
        else:
            weights = {"local": 0.95, "save": 0.05}
        job = self._new_job(
            kind="import",
            filename=filename,
            file_size=file_size,
            file_format=file_format,
            ai_enabled=ai_enabled,
            weights=weights,
            temp_path=temp_path,
        )

        def on_progress(payload: dict[str, Any]) -> None:
            self._apply_progress(job, payload)

        thread = threading.Thread(
            target=self._run_import,
            args=(job, temp_path, filename, ai_config if ai_enabled else None, on_progress),
            name=f"shiye-{job.id}",
            daemon=True,
        )
        thread.start()
        return job

    def start_ai_correction(self, book_id: str, ai_config: Any) -> Job:
        meta = self.library.get_book(book_id)
        job = self._new_job(
            kind="ai",
            filename=str(meta.get("original_filename") or meta.get("title") or book_id),
            file_size=int(meta.get("source_size") or 0),
            file_format=str(meta.get("format") or ""),
            ai_enabled=True,
            weights={"ai": 0.95, "save": 0.05},
        )
        job.book_id = book_id

        def on_progress(payload: dict[str, Any]) -> None:
            self._apply_progress(job, payload)

        thread = threading.Thread(
            target=self._run_ai,
            args=(job, book_id, ai_config, on_progress),
            name=f"shiye-{job.id}",
            daemon=True,
        )
        thread.start()
        return job

    def _set(self, job: Job, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(job, key, value)
            job.updated_at = time.time()

    @staticmethod
    def _stage_label(stage: str) -> str:
        return {
            "queued": "准备中",
            "local": "本地提取 / OCR",
            "ai": "AI 校正",
            "save": "写入书架",
            "done": "完成",
            "cancelled": "已中断",
            "error": "处理失败",
        }.get(stage, stage)

    def _apply_progress(self, job: Job, payload: dict[str, Any]) -> None:
        if not isinstance(payload, dict):
            return
        stage = str(payload.get("stage") or "")
        if stage not in job.weights:
            return
        total = int(payload.get("total") or 0)
        current = int(payload.get("current") or 0)
        fraction_raw = payload.get("fraction")
        try:
            fraction = float(fraction_raw)
        except (TypeError, ValueError):
            fraction = (current / total) if total > 0 else 0.0
        fraction = min(1.0, max(0.0, fraction))
        order = ["local", "ai", "save"]
        overall = 0.0
        for name in order:
            if name == stage:
                overall += job.weights.get(name, 0.0) * fraction
                break
            overall += job.weights.get(name, 0.0)
        with self._lock:
            job.stage = stage
            job.stage_label = self._stage_label(stage)
            job.current = current
            job.total = total
            job.percent = min(100.0, max(0.0, overall * 100.0))
            if job.cancel_event.is_set():
                job.status = "cancelling"
                job.stage_label = "正在中断"
                job.message = "正在安全中断当前任务，不会关闭拾页服务…"
            else:
                job.message = str(payload.get("message") or job.message)
                job.status = "running"
            job.updated_at = time.time()

    def _run_import(
        self,
        job: Job,
        temp_path: Path,
        filename: str,
        ai_config: Any | None,
        on_progress: Any,
    ) -> None:
        self._set(job, status="running", stage="local", stage_label=self._stage_label("local"), message="正在读取原文件…")
        try:
            meta = self.library.add_book(
                temp_path,
                filename,
                progress=on_progress,
                ai_config=ai_config,
                cancel_check=job.cancel_event.is_set,
            )
            ai_error = (meta.get("ai") or {}).get("error") if isinstance(meta.get("ai"), dict) else None
            self._set(
                job,
                status="done",
                stage="done",
                stage_label=self._stage_label("done"),
                percent=100.0,
                message=(
                    f"已加入书架，但 AI 校正未完成：{ai_error}"
                    if ai_error
                    else "已经加入书架"
                ),
                book=meta,
                book_id=str(meta.get("id") or job.book_id or "") or None,
                error=None,
                updated_at=time.time(),
            )
        except JobCancelled:
            self._set(
                job,
                status="cancelled",
                stage="cancelled",
                stage_label=self._stage_label("cancelled"),
                message="任务已中断，没有写入书架。拾页服务仍在运行。",
                book=None,
                book_id=None,
                error=None,
                updated_at=time.time(),
            )
        except Exception as exc:  # noqa: BLE001 - report user-facing job failure
            if job.cancel_event.is_set():
                self._set(
                    job,
                    status="cancelled",
                    stage="cancelled",
                    stage_label=self._stage_label("cancelled"),
                    message="任务已中断。",
                    error=None,
                    updated_at=time.time(),
                )
            else:
                self._set(
                    job,
                    status="error",
                    stage="error",
                    stage_label=self._stage_label("error"),
                    message=str(exc) or "处理失败",
                    error=str(exc) or "处理失败",
                    updated_at=time.time(),
                )
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _run_ai(self, job: Job, book_id: str, ai_config: Any, on_progress: Any) -> None:
        self._set(job, status="running", stage="ai", stage_label=self._stage_label("ai"), message="正在用 AI 校正文字…")
        try:
            meta = self.library.correct_book_with_ai(
                book_id,
                ai_config,
                progress=on_progress,
                cancel_check=job.cancel_event.is_set,
            )
            self._set(
                job,
                status="done",
                stage="done",
                stage_label=self._stage_label("done"),
                percent=100.0,
                message="AI 校正已经完成",
                book=meta,
                book_id=book_id,
                error=None,
                updated_at=time.time(),
            )
        except JobCancelled:
            self._set(
                job,
                status="cancelled",
                stage="cancelled",
                stage_label=self._stage_label("cancelled"),
                message="AI 校正已中断，原书内容没有改动。拾页服务仍在运行。",
                error=None,
                updated_at=time.time(),
            )
        except Exception as exc:  # noqa: BLE001
            if job.cancel_event.is_set():
                self._set(
                    job,
                    status="cancelled",
                    stage="cancelled",
                    stage_label=self._stage_label("cancelled"),
                    message="AI 校正已中断，原书内容没有改动。",
                    error=None,
                    updated_at=time.time(),
                )
            else:
                self._set(
                    job,
                    status="error",
                    stage="error",
                    stage_label=self._stage_label("error"),
                    message=str(exc) or "AI 校正失败",
                    error=str(exc) or "AI 校正失败",
                    updated_at=time.time(),
                )
