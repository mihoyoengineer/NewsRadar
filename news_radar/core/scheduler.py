"""后台抓取调度（Qt）：每秒检查哪些源到点了，用 QThread 在后台跑抓取管线。"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QThread, QTimer, Signal

log = logging.getLogger(__name__)


class FetchWorker(QThread):
    cycle_done = Signal(object)    # CycleReport
    cycle_failed = Signal(str)

    def __init__(self, pipeline, source_ids=None, parent=None):
        super().__init__(parent)
        self.pipeline = pipeline
        self.source_ids = source_ids

    def run(self) -> None:  # noqa: D401 - QThread 入口
        try:
            report = self.pipeline.run_cycle(self.source_ids)
        except Exception as exc:  # noqa: BLE001
            log.exception("抓取线程异常")
            self.cycle_failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.cycle_done.emit(report)


class FetchScheduler(QObject):
    """定时调度器：到期自动抓取 + 手动“立即刷新”。"""

    cycle_started = Signal(object)   # list[str] | None
    cycle_finished = Signal(object)  # CycleReport
    cycle_failed = Signal(str)
    countdown = Signal(int)          # 距离下一轮抓取的秒数，-1 表示无计划/正在抓取

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._worker: FetchWorker | None = None
        self.last_report = None
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------
    def start(self) -> None:
        self._timer.start()
        QTimer.singleShot(150, self.trigger_now)  # 启动后立即抓一轮

    def stop(self) -> None:
        self._timer.stop()
        try:
            worker = self._worker
            if worker is not None and worker.isRunning():
                worker.wait(5000)
        except RuntimeError:
            self._worker = None

    def is_busy(self) -> bool:
        try:
            return self._worker is not None and self._worker.isRunning()
        except RuntimeError:
            self._worker = None
            return False

    def trigger_now(self, source_ids: list[str] | None = None) -> bool:
        if self.is_busy():
            return False
        worker = FetchWorker(self.ctx.pipeline, source_ids, self)
        worker.cycle_done.connect(self._on_done)
        worker.cycle_failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.cycle_started.emit(source_ids)
        worker.start()
        return True

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, FetchWorker):
            worker.deleteLater()
            if self._worker is worker:
                self._worker = None

    def _on_done(self, report) -> None:
        self.last_report = report
        self.cycle_finished.emit(report)

    def _on_failed(self, message: str) -> None:
        self.cycle_failed.emit(message)

    def _tick(self) -> None:
        if self.is_busy():
            self.countdown.emit(-1)
            return
        seconds = self.ctx.pipeline.seconds_to_next_due(time.time())
        if seconds is None:
            self.countdown.emit(-1)
            return
        if seconds <= 0:
            self.trigger_now()
            self.countdown.emit(-1)
            return
        self.countdown.emit(seconds)