#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/slot_c_build.py -- Build the pure-C slot_c SLTX for opted-in profiles.

Profiles opt in with::

    [features]
    slot_c = true

    [slot_c]
    ui_ext_off = 0x40   # SlotUiExt offset relative to UiState (default 0x80)

MT6991 uses ui_ext_off=0x40 so the 72-byte SlotUiExt lives in the verified
zero run 0x1BA458..0x1BA4D0 (UiState@0x1BA420) without touching the stock
0x1BA414 word or the dead 8-byte `bti c; b .` padding stubs at 0x1BA450,
0x1BA4D0 and 0x1BA550.

Only ARM64 is built here; slot_c/build_slot_c.py remains the cross-architecture
entry point used by the public ARMv7 tests.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Mapping

from core.layout import layout_from_profile
from core.buildinfo import DEFAULT_MAINTAINER, version_line_ascii, version_line_utf8
from core.fbstride import stride_align_from_profile
from core.keymap import KEY_SCHEME_MT6991, key_scheme_from_profile
from core.logmap import log_layout_from_profile
from core.profile_loader import feature_enabled
from core.slotfmt import verify_slot_package

SLOT_C_SRC = Path(__file__).resolve().parents[1] / "slot_c" / "src" / "slot_universal.c"
SLOT_C_MAX_BODY = 0x10000
DEFAULT_UI_EXT_OFF = 0x80
DEFAULT_GD_FRAME_OFF = 0x0C
DEFAULT_GD_BPP_OFF = 0x2C
DEFAULT_GD_W_OFF = 0x38
DEFAULT_GD_H_OFF = 0x3C


def slot_c_enabled(prof: Mapping[str, Any] | None) -> bool:
    """Return True only when the profile explicitly opts into the C slot."""
    return feature_enabled(prof, "slot_c")


def _slot_c_table(prof: Mapping[str, Any]) -> Mapping[str, Any]:
    sec = prof.get("slot_c") if isinstance(prof, Mapping) else None
    if sec is None:
        return {}
    if not isinstance(sec, Mapping):
        raise ValueError("[slot_c] must be a table")
    return sec


def slot_c_ui_ext_off_from_profile(prof: Mapping[str, Any]) -> int:
    """Read [slot_c].ui_ext_off (default 0x80); fail-closed on bad values."""
    raw = _slot_c_table(prof).get("ui_ext_off", DEFAULT_UI_EXT_OFF)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"[slot_c].ui_ext_off must be an int, got {raw!r}")
    if raw < 0x40 or raw > 0xF00 or raw % 8:
        raise ValueError(
            f"[slot_c].ui_ext_off must be 8-byte aligned in [0x40, 0xF00], got 0x{raw:X}"
        )
    return raw


def slot_c_banner_top_pad_from_profile(prof: Mapping[str, Any]) -> int:
    """Read [slot_c].banner_top_pad (default 0); fail-closed on bad values."""
    raw = _slot_c_table(prof).get("banner_top_pad", 0)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"[slot_c].banner_top_pad must be an int, got {raw!r}")
    if raw < 0 or raw > 512:
        raise ValueError(f"[slot_c].banner_top_pad must be in [0, 512], got {raw}")
    return raw


def _slot_c_gd_offsets(prof: Mapping[str, Any]) -> tuple[int, int, int, int]:
    """Read GraphicDevice field offsets from [slot_c] (legacy defaults)."""
    table = _slot_c_table(prof)
    frame = table.get("gd_frame_off", DEFAULT_GD_FRAME_OFF)
    if isinstance(frame, bool) or not isinstance(frame, int):
        raise ValueError(f"[slot_c].gd_frame_off must be an int, got {frame!r}")
    if frame != -1 and (frame < 0 or frame > 0xFC or frame % 4):
        raise ValueError(
            f"[slot_c].gd_frame_off must be -1 or a 4-byte aligned offset in [0, 0xFC], got {frame!r}"
        )
    out = [frame]
    for name, default in (
        ("gd_bpp_off", DEFAULT_GD_BPP_OFF),
        ("gd_w_off", DEFAULT_GD_W_OFF),
        ("gd_h_off", DEFAULT_GD_H_OFF),
    ):
        v = table.get(name, default)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 0xFC or v % 4:
            raise ValueError(
                f"[slot_c].{name} must be a 4-byte aligned offset in [0, 0xFC], got {v!r}"
            )
        out.append(v)
    return out[0], out[1], out[2], out[3]


def slot_c_extra_defines(prof: Mapping[str, Any], *, style: str) -> list[str]:
    """Compile-time defines for the C slot; style selects the Classic-only variant."""
    if style not in ("ambient", "pro"):
        raise ValueError(f"unsupported slot_c style: {style!r}")
    layout = layout_from_profile(prof)
    key_scheme = key_scheme_from_profile(prof)
    stride_align = stride_align_from_profile(prof)
    log_layout = log_layout_from_profile(prof)
    gd_frame, gd_bpp, gd_w, gd_h = _slot_c_gd_offsets(prof)
    log_use_hdr = _slot_c_table(prof).get("log_use_hdr", False)
    if not isinstance(log_use_hdr, bool):
        raise ValueError(f"[slot_c].log_use_hdr must be a bool, got {log_use_hdr!r}")
    defines = [
        "SLOT_UI_VSCALE=1",
        "SLOT_AB_UI=1",
        f"SLOT_BANNER_TOP_PAD={slot_c_banner_top_pad_from_profile(prof)}u",
        f"SLOT_UI_EXT_OFF=0x{slot_c_ui_ext_off_from_profile(prof):X}u",
        f"SLOT_EXPDB_RING_SIZE=0x{layout.expdb_ring_size:X}u",
        f"SLOT_STRIDE_ALIGN_PX={stride_align}u",
        f"SLOT_GD_FRAME_OFF={gd_frame}",
        f"SLOT_GD_BPP_OFF=0x{gd_bpp:X}u",
        f"SLOT_GD_W_OFF=0x{gd_w:X}u",
        f"SLOT_GD_H_OFF=0x{gd_h:X}u",
        f"SLOT_LOG_SIZE_OFF=0x{log_layout.size_off:X}u",
        f"SLOT_LOG_START_OFF=0x{log_layout.start_off:X}u",
        f"SLOT_LOG_LEN_OFF=0x{log_layout.len_off:X}u",
    ]
    if key_scheme == KEY_SCHEME_MT6991:
        defines.append("SLOT_KEY_SCHEME_MT6991=1")
        defines.append("SLOT_RAMBOOT=1")
    if log_use_hdr:
        defines.append("SLOT_LOG_USE_HDR=1")
    if style == "pro":
        defines.append("SLOT_FORCE_CLASSIC=1")
    # Footer maintainer: from [device].maintainer, fail closed to project default.
    dev = prof.get("device") if isinstance(prof, Mapping) else None
    raw_maintainer = dev.get("maintainer") if isinstance(dev, Mapping) else None
    if raw_maintainer is None:
        maintainer = DEFAULT_MAINTAINER
    elif not isinstance(raw_maintainer, str):
        raise ValueError(f"[device].maintainer must be a string, got {raw_maintainer!r}")
    else:
        maintainer = raw_maintainer.strip() or DEFAULT_MAINTAINER
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in maintainer):
        raise ValueError("[device].maintainer must not contain control characters")
    built_by = f"Built by {maintainer}."
    defines.extend(
        (
            f"ABL_VERSION_LINE={_c_string_literal(version_line_ascii())}",
            f"ABL_BUILT_BY={_c_string_literal(built_by)}",
            f"AMB_SIG_TAIL={_c_string_literal(' · ' + version_line_utf8() + ' · ' + built_by)}",
        )
    )
    return defines


def _c_string_literal(value: str) -> str:
    """Encode a Python string as a safe C string literal (UTF-8 bytes, octal escapes)."""
    out = ['"']
    for b in value.encode("utf-8"):
        if b == 0x22:
            out.append('\\"')
        elif b == 0x5C:
            out.append("\\\\")
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
        else:
            out.append(f"\\{b:03o}")
    out.append('"')
    return "".join(out)


def build_slot_c_body(prof: Mapping[str, Any], *, style: str, work_slot: str) -> bytes:
    """Compile + verify one C slot module and return the raw SLTX body bytes."""
    layout = layout_from_profile(prof)
    extra = slot_c_extra_defines(prof, style=style)
    from slot_c.build_slot_c import compile_arch

    with tempfile.TemporaryDirectory(prefix="lkforge_slotc_") as td:
        body, pkg = compile_arch(
            "arm64",
            SLOT_C_SRC,
            out_dir=Path(td),
            work_part=work_slot,
            policy_off=layout.policy_off,
            expdb_ring_off=layout.expdb_ring_off,
            extra_defines=extra,
        )
    if len(body) > SLOT_C_MAX_BODY:
        raise ValueError(
            f"slot_c body {len(body)} B exceeds SLTX cap {SLOT_C_MAX_BODY} B "
            f"(over by {len(body) - SLOT_C_MAX_BODY} B)"
        )
    v = verify_slot_package(pkg)
    if not v.get("valid"):
        raise RuntimeError(f"slot_c SLTX self-verify failed: {v.get('reason')}")
    return body


__all__ = [
    "DEFAULT_UI_EXT_OFF",
    "SLOT_C_MAX_BODY",
    "SLOT_C_SRC",
    "build_slot_c_body",
    "slot_c_enabled",
    "slot_c_extra_defines",
    "slot_c_banner_top_pad_from_profile",
    "slot_c_ui_ext_off_from_profile",
]
