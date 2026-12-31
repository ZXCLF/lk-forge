#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/bdevmap.py -- block-device vtable offsets hooked by the fastboot-boot stub.

The fbui_pro/ambient EVT_FASTBOOT_BOOT handler rewrites the read/read_block slots
of each opened boot partition.  The struct layout differs by platform:

  Z8 (MT6896):    read = +0x68, read_block = +0x70
  MT6991 (PLC110): read = +0x70, read_block = +0x78

The byte-read wrapper used by the loader (0x843AC on MT6991) dispatches through
the read slot; placing a block-shifting function there corrupts AVB/boot reads.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class BdevHookLayout:
    read_off: int = 0x68
    read_block_off: int = 0x70


BDEV_LAYOUT_Z8 = BdevHookLayout()
BDEV_LAYOUT_MT6991 = BdevHookLayout(read_off=0x70, read_block_off=0x78)


def validate_bdev_hook_layout(layout: BdevHookLayout) -> BdevHookLayout:
    for name in ("read_off", "read_block_off"):
        v = getattr(layout, name)
        if not isinstance(v, int) or v < 0 or v > 0xF8 or v % 8:
            raise ValueError(f"invalid bdev hook {name}: {v!r}")
    if layout.read_block_off != layout.read_off + 8:
        raise ValueError(
            "bdev read/read_block slots must be adjacent (stp writes both): "
            f"read=0x{layout.read_off:X} read_block=0x{layout.read_block_off:X}"
        )
    return layout


def bdev_layout_from_profile(prof: Mapping[str, Any]) -> BdevHookLayout:
    """Resolve the bdev hook layout from [bdev] (falls back to the Z8 layout)."""
    cfg = prof.get("bdev") if isinstance(prof, Mapping) else None
    if not isinstance(cfg, Mapping):
        return BDEV_LAYOUT_Z8

    def _get(key: str, default: int) -> int:
        if key not in cfg:
            return default
        v = cfg[key]
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"[bdev] {key} must be an integer, got {v!r}")
        return v

    base = BDEV_LAYOUT_Z8
    layout = BdevHookLayout(
        read_off=_get("read_off", base.read_off),
        read_block_off=_get("read_block_off", base.read_block_off),
    )
    return validate_bdev_hook_layout(layout)


__all__ = [
    "BDEV_LAYOUT_Z8",
    "BDEV_LAYOUT_MT6991",
    "BdevHookLayout",
    "bdev_layout_from_profile",
    "validate_bdev_hook_layout",
]
