#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/layout.py -- per-device work-slot byte layout (SLTX / AMBA assets / POLICY).

All slot offsets default to the original MT6896/OS5 values so existing profiles and
bit-exact tests keep the same behavior.  A profile may override them with a
`[layout]` table:

    [layout]
    slot_off   = 0x700000   # SLTX header+body
    asset_off  = 0x720000   # external AMBA v2 asset pack
    policy_off = 0x7F0000   # 32 B POLICY page (4 KiB owned page)

`layout_from_profile(prof)` validates ordering/alignment fail-closed before any
builder consumes the values.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

DEFAULT_SLOT_OFF = 0x700000
DEFAULT_ASSET_OFF = 0x720000
DEFAULT_POLICY_OFF = 0x7F0000
SLOT_REGION_MAX = 0x10000      # SLTX header (32 B) + max body (64 KiB)
ASSET_REGION_MAX = 0xC0000     # AMBA v2 safety ceiling (see assets.py)
POLICY_REGION_SIZE = 0x1000    # one owned 4 KiB page
PARTITION_MAX = 0x1000000      # 16 MiB lk partition ceiling


@dataclass(frozen=True)
class SlotLayout:
    slot_off: int = DEFAULT_SLOT_OFF
    asset_off: int = DEFAULT_ASSET_OFF
    policy_off: int = DEFAULT_POLICY_OFF

    def validate(self) -> "SlotLayout":
        vals = (self.slot_off, self.asset_off, self.policy_off)
        for name, v in zip(("slot_off", "asset_off", "policy_off"), vals):
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValueError(f"[layout].{name} must be an int, got {v!r}")
            if v < 0x10000 or v >= PARTITION_MAX:
                raise ValueError(f"[layout].{name} out of range: 0x{v:X}")
        if self.slot_off % 4:
            raise ValueError(f"[layout].slot_off must be 4-byte aligned: 0x{self.slot_off:X}")
        if self.asset_off % 0x1000:
            raise ValueError(f"[layout].asset_off must be 4 KiB-aligned: 0x{self.asset_off:X}")
        if self.policy_off % 0x1000:
            raise ValueError(f"[layout].policy_off must be 4 KiB-aligned: 0x{self.policy_off:X}")
        slot_end = self.slot_off + SLOT_REGION_MAX
        if asset_off := self.asset_off:
            if asset_off < slot_end:
                raise ValueError(
                    f"[layout].asset_off 0x{asset_off:X} overlaps SLTX region "
                    f"[0x{self.slot_off:X}, 0x{slot_end:X})"
                )
        if self.asset_off + ASSET_REGION_MAX > self.policy_off:
            raise ValueError(
                f"[layout] AMBA asset pack 0x{self.asset_off:X}..0x{self.asset_off + ASSET_REGION_MAX:X} "
                f"overlaps POLICY page at 0x{self.policy_off:X}"
            )
        if self.policy_off + POLICY_REGION_SIZE > PARTITION_MAX:
            raise ValueError(
                f"[layout].policy_off 0x{self.policy_off:X} page exceeds 16 MiB partition"
            )
        return self


def default_layout() -> SlotLayout:
    return SlotLayout().validate()


def layout_from_profile(prof: Mapping[str, Any]) -> SlotLayout:
    sec = prof.get("layout") if isinstance(prof, Mapping) else None
    if not isinstance(sec, dict):
        sec = {}
    return SlotLayout(
        slot_off=int(sec.get("slot_off", DEFAULT_SLOT_OFF)),
        asset_off=int(sec.get("asset_off", DEFAULT_ASSET_OFF)),
        policy_off=int(sec.get("policy_off", DEFAULT_POLICY_OFF)),
    ).validate()


__all__ = [
    "SlotLayout",
    "DEFAULT_SLOT_OFF",
    "DEFAULT_ASSET_OFF",
    "DEFAULT_POLICY_OFF",
    "default_layout",
    "layout_from_profile",
]
