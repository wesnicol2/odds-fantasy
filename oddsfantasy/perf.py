"""Request-scoped, credential-free timing diagnostics for odds loading."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps
from uuid import uuid4

_request_id: ContextVar[str | None] = ContextVar("perf_request_id", default=None)


def enabled() -> bool:
    return os.getenv("ODDS_PERF_LOG", "1").lower() not in {"0", "false", "off"}


@contextmanager
def request_scope():
    request_id = uuid4().hex[:12] if enabled() else None
    token = _request_id.set(request_id)
    try:
        yield request_id
    finally:
        _request_id.reset(token)


def emit(stage: str, **fields) -> None:
    """Only pass static labels and numeric/boolean diagnostic metadata."""
    request_id = _request_id.get()
    if request_id:
        print(
            "[perf] " + json.dumps({"request_id": request_id, "stage": stage, **fields}),
            flush=True,
        )


def elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


@contextmanager
def span(stage: str, **fields):
    if not _request_id.get():
        yield
        return
    start = time.perf_counter()
    outcome = "ok"
    try:
        yield
    except BaseException:
        outcome = "error"
        raise
    finally:
        emit(stage, elapsed_ms=elapsed_ms(start), outcome=outcome, **fields)


def timed(stage: str):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with span(stage):
                return fn(*args, **kwargs)

        return wrapped

    return decorate


def submit(executor, fn, *args, **kwargs):
    """ThreadPoolExecutor doesn't automatically inherit ContextVars."""
    return executor.submit(copy_context().run, fn, *args, **kwargs)
