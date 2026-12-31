#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/logmap.py -- LK PL_LOG_STORE header field offsets per SoC.

The slot DebugLog panel reads the stock LK ring-buffer header.  Field positions
differ between platforms; Z8 uses +0x18 size / +0x48 start / +0x4C len while
MT6991 uses +0x1C size / +0x54 start / +0x58 len (flags stay at +0x10, bit9).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class LogHeaderLayout:
    size_off: int = 0x18
    start_off: int = 0x48
    len_off: int = 0x4C


LOG_LAYOUT_Z8 = LogHeaderLayout()
LOG_LAYOUT_MT6991 = LogHeaderLayout(size_off=0x1C, start_off=0x54, len_off=0x58)


def validate_log_header_layout(layout: LogHeaderLayout) -> LogHeaderLayout:
    for name in ("size_off", "start_off", "len_off"):
        v = getattr(layout, name)
        if not isinstance(v, int) or v < 0 or v > 0xFF or v % 4:
            raise ValueError(f"invalid log header {name}: {v!r}")
    if len({layout.size_off, layout.start_off, layout.len_off}) != 3:
        raise ValueError("log header offsets must be distinct")
    return layout


def log_layout_from_profile(prof: Mapping[str, Any]) -> LogHeaderLayout:
    """Resolve the log header layout from [log] (falls back to the Z8 layout)."""
    cfg = prof.get("log") if isinstance(prof, Mapping) else None
    if not isinstance(cfg, Mapping):
        return LOG_LAYOUT_Z8
    def _get(key: str, default: int) -> int:
        if key not in cfg:
            return default
        v = cfg[key]
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"[log] {key} must be an integer, got {v!r}")
        return v
    base = LOG_LAYOUT_Z8
    layout = LogHeaderLayout(
        size_off=_get("size_off", base.size_off),
        start_off=_get("start_off", base.start_off),
        len_off=_get("len_off", base.len_off),
    )
    return validate_log_header_layout(layout)


__all__ = [
    "LOG_LAYOUT_Z8",
    "LOG_LAYOUT_MT6991",
    "LogHeaderLayout",
    "log_layout_from_profile",
    "validate_log_header_layout",
]
