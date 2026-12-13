"""Decision log (2.24.0): what the plan intended, what the distributor did and what happened.

One JSON line per minute (values averaged over the minute's 10-second cycles), one line per new
plan and one per EV start / pause / resume / stop. Daily files ``<config>/power_controller_log/
YYYY-MM-DD.jsonl``, kept ``days`` days (0 = off). Meant to be downloaded from the panel and handed
over for an evaluation of the control – it stays on the Home Assistant machine otherwise.
"""
from __future__ import annotations

import gzip
import io
import json
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any

_LOGGER = logging.getLogger(__name__)

LOG_DIR = "power_controller_log"
LOG_VERSION = 1


def _r(v: Any, n: int = 3) -> Any:
    """Round floats (also inside lists) to keep the lines short."""
    if isinstance(v, float):
        return round(v, n)
    if isinstance(v, list):
        return [_r(x, n) for x in v]
    return v


class MinuteAverager:
    """Averages numbers over the cycles of one minute; everything else keeps its last value."""

    def __init__(self) -> None:
        self.key: str | None = None
        self.sums: dict[str, float] = {}
        self.counts: dict[str, int] = {}
        self.maxes: dict[str, float] = {}
        self.last: dict[str, Any] = {}

    def add(self, flat: dict[str, Any], max_keys: tuple[str, ...] = ()) -> None:
        for k, v in flat.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                self.sums[k] = self.sums.get(k, 0.0) + float(v)
                self.counts[k] = self.counts.get(k, 0) + 1
                if max_keys and k.endswith(max_keys):
                    self.maxes[k] = max(self.maxes.get(k, float(v)), float(v))
            self.last[k] = v

    def result(self) -> dict[str, Any]:
        out = dict(self.last)
        for k, s in self.sums.items():
            out[k] = s / max(1, self.counts[k])
        for k, m in self.maxes.items():
            out[f"{k}_max"] = m
        return out

    def reset(self, key: str | None) -> None:
        self.__init__()
        self.key = key


def flatten(d: dict, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, f"{key}."))
        else:
            out[key] = v
    return out


def unflatten(flat: dict[str, Any]) -> dict:
    out: dict = {}
    for k, v in flat.items():
        parts = k.split(".")
        cur = out
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = _r(v)
    return out


class DecisionLog:
    def __init__(self, base_dir: str | None, days: int = 14) -> None:
        self.base_dir = os.path.join(base_dir, LOG_DIR) if base_dir else None
        self.days = int(days)
        self._avg = MinuteAverager()
        self._buffer: list[str] = []
        self._last_cleanup: date | None = None

    @property
    def enabled(self) -> bool:
        return self.days > 0 and self.base_dir is not None

    # ---------------------------------------------------------------- recording (event loop)
    def sample(self, now: datetime, record: dict) -> None:
        """Called every distributor cycle; the minute's average goes to the buffer when it ends."""
        if not self.enabled:
            return
        key = now.strftime("%Y-%m-%dT%H:%M")
        if self._avg.key is not None and self._avg.key != key:
            self._flush_minute()
        if self._avg.key is None:
            self._avg.reset(key)
        self._avg.add(flatten(record), max_keys=("_a",))

    def _flush_minute(self) -> None:
        if self._avg.key is None or not self._avg.last:
            self._avg.reset(None)
            return
        rec = {"k": "min", "t": self._avg.key, **unflatten(self._avg.result())}
        self._buffer.append(json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
        self._avg.reset(None)

    def plan(self, now: datetime, record: dict) -> None:
        if self.enabled:
            self._buffer.append(json.dumps({"k": "plan", "t": now.isoformat(timespec="seconds"), "v": LOG_VERSION,
                                            **record}, ensure_ascii=False, separators=(",", ":"), default=str))

    def event(self, now: datetime, record: dict) -> None:
        if self.enabled:
            self._buffer.append(json.dumps({"k": "event", "t": now.isoformat(timespec="seconds"), **record},
                                           ensure_ascii=False, separators=(",", ":"), default=str))

    def take_lines(self) -> list[str]:
        lines, self._buffer = self._buffer, []
        return lines

    # ---------------------------------------------------------------- file work (executor)
    def write(self, lines: list[str], today: date) -> None:
        """Append lines to today's file and drop files older than ``days``."""
        if not lines and self._last_cleanup == today:
            return
        try:
            os.makedirs(self.base_dir, exist_ok=True)
            if lines:
                with open(os.path.join(self.base_dir, f"{today.isoformat()}.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + "\n")
            if self._last_cleanup != today:
                self._last_cleanup = today
                self.cleanup(today)
        except OSError:
            _LOGGER.warning("Decision log could not be written to %s", self.base_dir, exc_info=True)

    def cleanup(self, today: date) -> None:
        keep_from = today - timedelta(days=max(0, self.days - 1))
        try:
            names = os.listdir(self.base_dir)
        except OSError:
            return
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            try:
                day = date.fromisoformat(name[:-6])
            except ValueError:
                continue
            if self.days <= 0 or day < keep_from:
                try:
                    os.remove(os.path.join(self.base_dir, name))
                except OSError:
                    pass

    def export_gz(self, days: int, today: date) -> bytes:
        """The last ``days`` days (today included) as one gzip'ed JSONL file."""
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
            for i in range(max(1, int(days)) - 1, -1, -1):
                path = os.path.join(self.base_dir, f"{(today - timedelta(days=i)).isoformat()}.jsonl")
                if os.path.exists(path):
                    with open(path, "rb") as fh:
                        gz.write(fh.read())
        return buf.getvalue()

    def files(self) -> list[dict]:
        try:
            names = sorted(n for n in os.listdir(self.base_dir) if n.endswith(".jsonl"))
        except OSError:
            return []
        return [{"day": n[:-6], "bytes": os.path.getsize(os.path.join(self.base_dir, n))} for n in names]
