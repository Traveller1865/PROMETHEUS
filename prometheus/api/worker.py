"""Background worker: the single thread that advances objectives."""

from __future__ import annotations

import threading
import time
import traceback

from ..objectives import Orchestrator
from ..schemas import ObjectiveStatus


class Worker:
    def __init__(self, orch: Orchestrator, idle_sleep: float = 0.3, integrity_interval: float = 30.0):
        self.orch = orch
        self.rt = orch.rt
        self.idle_sleep = idle_sleep
        self.integrity_interval = integrity_interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_tick: float | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="prometheus-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _loop(self) -> None:
        last_integrity = time.monotonic()
        while not self._stop.is_set():
            if self.rt.settings.check_integrity and time.monotonic() - last_integrity > self.integrity_interval:
                last_integrity = time.monotonic()
                if not self.rt.governor.is_stopped():
                    self.rt.governor.check_integrity(actor="worker")
            if self.rt.governor.is_stopped():
                self._stop.wait(0.5)
                continue
            # Concurrency limit (Level 0 storage policy): only the first N runnable objectives advance.
            runnable = self.orch.store.runnable()[:max(1, self.rt.policy.storage.max_concurrent_objectives)]
            if not runnable:
                self._stop.wait(self.idle_sleep)
                continue
            for obj in runnable:  # one tick each: fair round-robin, priority order
                if self._stop.is_set():
                    break
                try:
                    self.orch.tick(obj["id"])
                except Exception as exc:  # never let one objective kill the worker
                    self.orch.store.update(obj["id"], status=ObjectiveStatus.needs_human.value,
                                           status_reason=f"internal error: {type(exc).__name__}: {exc}"[:1000])
                    self.rt.audit.record("system", "worker.error", f"Internal error: {exc}"[:200],
                                         objective_id=obj["id"], data={"traceback": traceback.format_exc()[-3000:]})
                self.last_tick = time.time()
