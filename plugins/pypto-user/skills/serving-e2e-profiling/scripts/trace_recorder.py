"""为诊断适配器提供可选的 host-monotonic Chrome 片段录制器，仅依赖标准库。"""

from __future__ import annotations

import contextvars
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path


class TraceRecorder:
    def __init__(self, directory, *, enabled=False):
        self.enabled = enabled
        self.pid = os.getpid()
        self._context = contextvars.ContextVar(f"trace_context_{id(self)}", default={})
        self._lock = threading.Lock()
        self._file = None
        self._written = 0
        self._write_errors = 0
        self._closed = False
        if enabled:
            directory = Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            # Each process/adapter owns a fresh fragment; never truncate an old capture.
            path = directory / f"host-{self.pid}-{time.monotonic_ns()}.jsonl"
            self._file = path.open("x", encoding="utf-8", buffering=1)
            self._emit("process_name", "metadata", time.monotonic_ns(), None,
                       {"name": "serving host", "clock_domain": "host_monotonic"}, phase="M")

    def _emit(self, name, category, started_ns, duration_ns, fields, *, phase="X"):
        if not self.enabled:
            return
        args = {**self._context.get(), **fields, "clock_domain": "host_monotonic"}
        event = {"name": name, "cat": category, "ph": phase, "pid": self.pid,
                 "tid": threading.get_native_id(), "ts": started_ns / 1000, "args": args}
        if duration_ns is not None:
            event["dur"] = duration_ns / 1000
        if phase == "i":
            event["s"] = "t"
        with self._lock:
            if self._closed:
                self._write_errors += 1
                return
            try:
                event["args"]["capture_sequence"] = self._written
                self._file.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                self._written += 1
            except (OSError, TypeError, ValueError):
                # Instrumentation must not replace a model/request exception.
                # The adapter must persist/check status() and reject an incomplete capture.
                self._write_errors += 1

    @contextmanager
    def correlate(self, **fields):
        token = self._context.set({**self._context.get(), **fields})
        try:
            yield
        finally:
            self._context.reset(token)

    @contextmanager
    def span(self, name, category, **fields):
        if not self.enabled:
            yield
            return
        started = time.monotonic_ns()
        try:
            yield
        except BaseException as exc:
            fields = {**fields, "error_type": type(exc).__name__}
            raise
        finally:
            self._emit(name, category, started, time.monotonic_ns() - started, fields)

    def instant(self, name, category, **fields):
        self._emit(name, category, time.monotonic_ns(), None, fields, phase="i")

    def status(self):
        with self._lock:
            return {"enabled": self.enabled, "pid": self.pid, "events_written": self._written,
                    "write_errors": self._write_errors, "closed": self._closed}

    def close(self):
        if not self.enabled or self._closed:
            return
        self.instant("capture.status", "metadata", **self.status())
        with self._lock:
            if not self._closed:
                try:
                    self._file.flush()
                    self._file.close()
                except OSError:
                    self._write_errors += 1
                self._closed = True
