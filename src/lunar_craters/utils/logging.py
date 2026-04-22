"""Rich-backed project logger with a small stage-timing helper."""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Iterator

from rich.logging import RichHandler

_CONFIGURED = False


def configure_logging(level: str = "INFO") -> None:
    """Install a rich handler on the root logger.

    Idempotent — subsequent calls are no-ops, so importing multiple modules
    does not duplicate handlers.
    """
    global _CONFIGURED
    if _CONFIGURED:
        return
    logging.basicConfig(
        level=level.upper(),
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(rich_tracebacks=True, show_path=False, markup=False)],
    )
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    configure_logging()
    return logging.getLogger(name)


@contextmanager
def stage_timer(log: logging.Logger, name: str) -> Iterator[None]:
    """Log a "begin / end" pair around a pipeline stage with elapsed time."""
    start = time.perf_counter()
    log.info("[begin] %s", name)
    try:
        yield
    finally:
        dt = time.perf_counter() - start
        log.info("[done]  %s  (%.2fs)", name, dt)
