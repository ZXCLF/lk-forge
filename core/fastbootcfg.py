#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/fastbootcfg.py -- fastboot-boot staging layout parameters.

The fbui_pro/ambient EVT_FASTBOOT_BOOT handler reserves staging memory with
mblock_alloc().  MT6991's mblock allocator requires the requested size and
alignment to be multiples of 64 KiB (0x10000); Z8 accepts the historical
4 KiB-aligned reservation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class FastbootStageLayout:
    mblock_align: int = 0x1000
    defer_stage_map: bool = False


FASTBOOT_STAGE_Z8 = FastbootStageLayout()
FASTBOOT_STAGE_MT6991 = FastbootStageLayout(mblock_align=0x10000, defer_stage_map=True)


def validate_fastboot_stage_layout(layout: FastbootStageLayout) -> FastbootStageLayout:
    v = layout.mblock_align
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0 or v > 0x1000000 or (v & (v - 1)):
        raise ValueError(f"invalid fastboot mblock_align: {v!r}")
    if not isinstance(layout.defer_stage_map, bool):
        raise ValueError(f"invalid fastboot defer_stage_map: {layout.defer_stage_map!r}")
    return layout


def fastboot_stage_layout_from_profile(prof: Mapping[str, Any]) -> FastbootStageLayout:
    """Resolve staging layout from [fastboot] (falls back to the Z8 layout)."""
    cfg = prof.get("fastboot") if isinstance(prof, Mapping) else None
    if not isinstance(cfg, Mapping):
        return FASTBOOT_STAGE_Z8
    if "mblock_align" not in cfg and "defer_stage_map" not in cfg:
        return FASTBOOT_STAGE_Z8
    v = cfg.get("mblock_align", FASTBOOT_STAGE_Z8.mblock_align)
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"[fastboot] mblock_align must be an integer, got {v!r}")
    d = cfg.get("defer_stage_map", False)
    if not isinstance(d, bool):
        raise ValueError(f"[fastboot] defer_stage_map must be a bool, got {d!r}")
    return validate_fastboot_stage_layout(FastbootStageLayout(mblock_align=v, defer_stage_map=d))


__all__ = [
    "FASTBOOT_STAGE_Z8",
    "FASTBOOT_STAGE_MT6991",
    "FastbootStageLayout",
    "fastboot_stage_layout_from_profile",
    "validate_fastboot_stage_layout",
]
