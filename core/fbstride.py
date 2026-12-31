#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/fbstride.py -- framebuffer row-stride convention per device.

Most LK builds use a tightly packed framebuffer (stride = W * bpp).  Some builds
(Z8/OS5) align W up to 32 pixels before multiplying by bpp.  Slot module builders
accept ``stride_align_px`` (1 = tight, 32 = legacy aligned) so both stay correct
without changing default byte output.
"""
from __future__ import annotations

from typing import Any, Mapping

STRIDE_ALIGN_DEFAULT = 32


def validate_stride_align(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("stride_align_px must be 1 or 32")
    try:
        v = int(str(value), 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("stride_align_px must be 1 or 32") from exc
    if v not in (1, 32):
        raise ValueError("stride_align_px must be 1 or 32")
    return v


def stride_align_from_profile(prof: Mapping[str, Any]) -> int:
    screen = prof.get("screen") if isinstance(prof, Mapping) else None
    if not isinstance(screen, Mapping) or "stride_align_px" not in screen:
        return STRIDE_ALIGN_DEFAULT
    return validate_stride_align(screen["stride_align_px"])


def stride_bytes_asm(align_px: int = STRIDE_ALIGN_DEFAULT) -> str:
    align = validate_stride_align(align_px)
    if align == 1:
        return "    lsl x24, x22, #2                    // tight stride_bytes = W * 4\n"
    return (
        "    add w8, w22, #31\n"
        "    and w8, w8, #0xFFFFFFE0\n"
        "    lsl x24, x8, #2                    // stride_bytes\n"
    )
