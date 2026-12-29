"""Zero-dependency ASCII progress bar and decimal-MB formatting helpers.

All progress output is written strictly to ``sys.stderr`` so ``sys.stdout``
(for example ``indian-legal get BNS 103 --json > out.json``) is never corrupted.
"""

from __future__ import annotations

import sys
import time
from typing import TextIO

# Use decimal megabytes (1,000,000 bytes) consistently across the entire package
# so individual file sizes match totals and Windows/Hugging Face/PyPI displays.
BYTES_PER_MB = 1_000_000


def bytes_to_mb(num_bytes: int) -> float:
    """Convert raw byte count to decimal megabytes rounded to 2 places."""
    return round(max(int(num_bytes), 0) / BYTES_PER_MB, 2)


def format_size(num_bytes: int) -> str:
    """Format a byte count cleanly using decimal units."""
    n = max(int(num_bytes), 0)
    if n >= 10_000:
        return f"{n / BYTES_PER_MB:.2f} MB"
    if n >= 1_000:
        return f"{n / 1_000:.1f} KB"
    return f"{n} B"


def _is_tty(stream: TextIO) -> bool:
    checker = getattr(stream, "isatty", None)
    if not callable(checker):
        return False
    try:
        return bool(checker())
    except Exception:
        return False


def emit_status(message: str, *, enabled: bool = True, stream: TextIO | None = None) -> None:
    """Write a single clean status line to ``sys.stderr`` (never ``stdout``)."""
    if not enabled:
        return
    out = sys.stderr if stream is None else stream
    try:
        out.write(f"{message}\n")
        out.flush()
    except Exception:
        pass


class ProgressBar:
    """Lightweight ASCII progress bar with throttling and non-TTY safety.

    - Writes exclusively to ``sys.stderr`` (or an explicitly injected stream).
    - Redraws with ``\\r`` at most once every ``interval`` seconds (default ``0.1s``)
      and ONLY when ``stream.isatty()`` is ``True``.
    - Handles unknown/missing/compressed ``total`` gracefully without showing ``%``
      or crashing.
    """

    def __init__(
        self,
        label: str,
        total: int | None = None,
        *,
        enabled: bool = True,
        interval: float = 0.1,
        width: int = 24,
        stream: TextIO | None = None,
    ) -> None:
        self.label = label
        self.total = total if (total is not None and total > 0) else None
        self.enabled = bool(enabled)
        self.interval = max(float(interval), 0.0)
        self.width = max(int(width), 8)
        self._stream = stream
        self.current = 0
        self._start_time = time.monotonic()
        self._last_draw = 0.0
        self._started = False
        self._finished = False
        self._max_len = 0

    def _out(self) -> TextIO:
        return sys.stderr if self._stream is None else self._stream

    def _tty(self) -> bool:
        return _is_tty(self._out())

    def _make_bar(self, ratio: float) -> str:
        r = max(0.0, min(1.0, ratio))
        filled = int(round(r * self.width))
        if filled >= self.width:
            return "[" + "=" * self.width + "]"
        if filled <= 0:
            return "[>" + " " * (self.width - 1) + "]"
        return "[" + "=" * (filled - 1) + ">" + " " * (self.width - filled) + "]"

    def _render_line(self, elapsed: float, *, final: bool = False) -> str:
        speed = (self.current / elapsed) if elapsed > 0 else 0.0
        speed_txt = f"{speed / BYTES_PER_MB:.2f} MB/s" if speed >= 100_000 else f"{speed / 1_000:.1f} KB/s"
        if self.total is not None:
            pct = min(100, int((self.current * 100) / self.total))
            bar = self._make_bar(1.0 if final else (self.current / self.total))
            if final:
                return f"{self.label} {bar} 100%  {format_size(self.current)} in {elapsed:.1f}s"
            return (
                f"{self.label} {bar} {pct:3d}%  "
                f"{format_size(self.current)} / {format_size(self.total)} | {speed_txt}"
            )
        if final:
            return f"{self.label}  {format_size(self.current)} in {elapsed:.1f}s"
        return f"{self.label}  {format_size(self.current)} | {speed_txt}"

    def _write_raw(self, text: str) -> None:
        out = self._out()
        try:
            out.write(text)
            out.flush()
        except Exception:
            pass

    def start(self) -> None:
        """Emit the initial progress line."""
        if not self.enabled or self._started:
            return
        self._started = True
        self._start_time = time.monotonic()
        self._last_draw = self._start_time
        if self._tty():
            line = self._render_line(0.0, final=False)
            self._max_len = max(self._max_len, len(line))
            self._write_raw("\r" + line)
        else:
            size_hint = f" ({format_size(self.total)})" if self.total is not None else ""
            emit_status(f"{self.label}{size_hint}...", enabled=True, stream=self._out())

    def update(self, advance: int = 0) -> None:
        """Advance progress by ``advance`` bytes and redraw if interval elapsed."""
        if not self.enabled or self._finished:
            return
        if not self._started:
            self.start()
        self.current += max(int(advance), 0)
        if not self._tty():
            return
        now = time.monotonic()
        if (now - self._last_draw) < self.interval:
            return
        self._last_draw = now
        elapsed = now - self._start_time
        line = self._render_line(elapsed, final=False)
        self._max_len = max(self._max_len, len(line))
        pad = " " * max(0, self._max_len - len(line))
        self._write_raw("\r" + line + pad)

    def finish(self, detail: str = "") -> None:
        """Complete the progress bar and print a final newline."""
        if not self.enabled or self._finished:
            return
        self._finished = True
        elapsed = max(time.monotonic() - self._start_time, 0.001)
        line = self._render_line(elapsed, final=True)
        if detail:
            line = f"{line} ({detail})"
        if self._tty() and self._started:
            pad = " " * max(0, self._max_len - len(line))
            self._write_raw("\r" + line + pad + "\n")
        else:
            emit_status(line, enabled=True, stream=self._out())

    def abort(self) -> None:
        """End an active TTY progress line cleanly before printing an error."""
        if not self.enabled or self._finished:
            return
        self._finished = True
        if self._tty() and self._started:
            self._write_raw("\n")
