#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify/emu_mt6991_slot_c.py -- Offline Unicorn checks for the MT6991 C slot.

Builds the slot_c bodies through core.slot_c_build and verifies the platform
adaptation added for MT6991:
  - GraphicDevice bpp/width/height offsets and tight (W*4) row pitch
  - Vol-Up = key_pressed(6), Vol-Down = L1 API +0xD0, Power = pwr_seq edge
  - legacy key codes 1/2/3 are ignored
  - POLICY page offset (0xBF0000) and 128 MiB expdb paging bounds
  - PL_LOG_STORE header parse (+0x1C/+0x54/+0x58) instead of a 32 KiB raw scan
  - 1272x2800 layout scaling (banner/hero/menu sheet/config/modal/AOD) while the
    legacy 1080x2340/2388 frames stay on the unscaled layout
"""
from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, Uc, UcError  # noqa: E402
from unicorn.arm64_const import (  # noqa: E402
    UC_ARM64_REG_LR,
    UC_ARM64_REG_PC,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
)

from core.layout import layout_from_profile  # noqa: E402
from core.fbui_ambient import build_ambient_asset_blob  # noqa: E402
from core.policy import (  # noqa: E402
    FLAG_DEBUG_LOG,
    FLAG_SLOT_EXEC,
    FLAG_UI_CLASSIC,
    decode_policy,
    encode_policy,
)
from core.profile_loader import load_profile  # noqa: E402
from core.slot_c_build import build_slot_c_body  # noqa: E402
from core.mt6991_patches import TICK_INTERVAL_MS  # noqa: E402

API_MAGIC_A64 = 0x0000315650414B4C
SCREEN_W = 1272
SCREEN_H = 1400          # >= 1400 so the Classic debug-log panel is entered


def _vscale_q8(fb_h: int) -> int:
    return 256 if fb_h <= 2388 else (fb_h * 256) // 2388


def _make_bcab(slot: str = "a", tries_a: int = 1, tries_b: int = 0) -> bytes:
    buf = bytearray(32)
    buf[0:4] = ("_" + slot + "\x00\x00").encode()
    struct.pack_into("<I", buf, 4, 0x42414342)  # "BCAB"
    buf[8] = 1
    buf[9] = 2
    buf[0x0C] = (tries_a << 4) | 0x0E
    buf[0x0E] = (tries_b << 4) | 0x0F
    struct.pack_into("<I", buf, 28, zlib.crc32(bytes(buf[:28])) & 0xFFFFFFFF)
    return bytes(buf)


def _run_variant(
    code: bytes, *, style: str, layout, asset_blob: bytes = b"",
    screen_w: int = SCREEN_W, screen_h: int = SCREEN_H,
) -> None:
    deep = (screen_w, screen_h) == (1272, 2800)
    policy_off = layout.policy_off
    asset_off = layout.asset_off
    expdb_ring_off = layout.expdb_ring_off
    expdb_ring_size = layout.expdb_ring_size
    max_pages = expdb_ring_size // 64

    BASE = 0x10000000
    API = BASE + 0x80000
    UI_STATE = BASE + 0x82000
    STUB_BASE = BASE + 0x90000
    DATA = BASE + 0x8A000
    STACK = BASE + 0xD0000
    SENTINEL = BASE + 0x98000
    FB = 0x20000000
    LOG_BASE = 0x30000000
    ALLOC_BASE = 0x40000000
    STAGE_RAW = BASE + 0x20000
    DL_ADDR_EP = BASE + 0x50000
    BUF_ADDR = BASE + 0x60000
    BDEV_BASE = DATA + 0x1000
    EP_EXT = DATA + 0x2000
    EP_AVB_OPS = DATA + 0x2100
    EP_ARGS = DATA + 0x2200
    EP_OUT = DATA + 0x2300
    EP_PART = DATA + 0x2400

    INFO_STUB = STUB_BASE + 0x00
    KEY_STUB = STUB_BASE + 0x10
    VOLD_STUB = STUB_BASE + 0x20
    OPEN_STUB = STUB_BASE + 0x30
    READ_STUB = STUB_BASE + 0x40
    CLOSE_STUB = STUB_BASE + 0x50
    WRITE_STUB = STUB_BASE + 0x60
    DISP_STUB = STUB_BASE + 0x70
    MEMALIGN_STUB = STUB_BASE + 0x80
    FAIL_STUB = STUB_BASE + 0x90
    CURTIME_STUB = STUB_BASE + 0xA0
    MTHALT_STUB = STUB_BASE + 0xB0
    NONRST_STUB = STUB_BASE + 0xC0
    MBLOCK_STUB = STUB_BASE + 0xD0
    VMM_STUB = STUB_BASE + 0xE0
    VFREE_STUB = STUB_BASE + 0xF0

    gd_ptr_word = DATA + 0x100
    gd_addr = DATA + 0x200
    fbbase_word = DATA + 0x110
    pwrseq = DATA + 0x120
    log_hdr_word = DATA + 0x130
    log_buf_word = DATA + 0x138
    boot_reason_word = DATA + 0x140
    log_hdr = DATA + 0x300

    fb_bytes = screen_w * screen_h * 4
    fb_map = (fb_bytes + 0xFFF) & ~0xFFF
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(BASE, 0x210000)
    mu.mem_map(FB, fb_map)
    mu.mem_map(LOG_BASE, 0x2000)
    mu.mem_map(ALLOC_BASE - 0x1000, 0x401000)
    mu.mem_write(BASE, code)

    ret = struct.pack("<I", 0xD65F03C0)
    for off in range(0, 0x100, 0x10):
        mu.mem_write(STUB_BASE + off, ret)

    api_tbl = bytearray(28 * 8)
    entries = {
        0: API_MAGIC_A64,
        1: INFO_STUB,
        2: OPEN_STUB,
        3: READ_STUB,
        4: CLOSE_STUB,
        5: gd_ptr_word,
        6: fbbase_word,
        7: DISP_STUB,
        9: KEY_STUB,
        10: pwrseq,
        11: log_hdr_word,
        12: log_buf_word,
        13: boot_reason_word,
        15: MTHALT_STUB,
        16: NONRST_STUB,
        17: WRITE_STUB,
        18: CURTIME_STUB,
        19: UI_STATE,
        24: MEMALIGN_STUB,
        25: FAIL_STUB,
        26: VOLD_STUB,
    }
    for idx, val in entries.items():
        struct.pack_into("<Q", api_tbl, idx * 8, val)
    mu.mem_write(API, bytes(api_tbl))

    # GraphicDevice: MT6991 field offsets (+0x10 bpp, +0x14 width, +0x18 height)
    mu.mem_write(gd_ptr_word, struct.pack("<Q", gd_addr))
    mu.mem_write(gd_addr, b"\x00" * 0x40)
    mu.mem_write(gd_addr + 0x10, struct.pack("<I", 4))
    mu.mem_write(gd_addr + 0x14, struct.pack("<I", screen_w))
    mu.mem_write(gd_addr + 0x18, struct.pack("<I", screen_h))
    mu.mem_write(gd_addr + 0x0C, struct.pack("<I", 0xDEADBEEF))  # must be skipped
    mu.mem_write(fbbase_word, struct.pack("<Q", FB))
    mu.mem_write(pwrseq, struct.pack("<I", 0))
    mu.mem_write(boot_reason_word, struct.pack("<I", 0))

    # PL_LOG_STORE header: size@+0x1C, start@+0x54, len@+0x58
    mu.mem_write(log_hdr_word, struct.pack("<Q", log_hdr))
    mu.mem_write(log_hdr, b"\x00" * 0x100)
    mu.mem_write(log_hdr + 0x1C, struct.pack("<I", 0x2000))
    mu.mem_write(log_hdr + 0x54, struct.pack("<I", 0x1000))
    mu.mem_write(log_hdr + 0x58, struct.pack("<I", 0x40))
    mu.mem_write(log_buf_word, struct.pack("<Q", LOG_BASE))
    # Fill the whole mapped buffer with non-NUL bytes: the legacy 32 KiB raw scan
    # would run off the end of this 0x2000-byte mapping and fault.
    mu.mem_write(LOG_BASE, b"A" * 0x2000)
    mu.mem_write(LOG_BASE + 0x1000, (b"HELLO MT6991 SLOT\n" + b"WARN boundary test\n").ljust(0x40, b"B"))

    state: dict[str, object] = {
        "infos": [],
        "fails": [],
        "writes": [],
        "handles": {},
        "next_h": 0x100,
        "keys": {},
        "vol_down": 0,
        "alloc_ptr": ALLOC_BASE,
        "asset_ok": True,
        "now": 0,
        "clock_step": 1000,
        "flushes": 0,
        "reads": [],
        "halts": [],
        "nonrst": [],
        "misc": _make_bcab("a", 1, 0),
        "bdevs": [],
        "mblock": [],
        "vmm": [],
        "vfree": [],
        "policy_raw": encode_policy(
            flags=FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG,
            active_slot=0,
            boot_ticket=2,
        ),
    }

    def read_cstr(uc: Uc, ptr: int, maxlen: int = 96) -> str:
        return bytes(uc.mem_read(ptr, maxlen)).split(b"\x00", 1)[0].decode("ascii", "replace")

    def hook(uc: Uc, addr: int, _size: int, _ud: object) -> None:
        x0 = uc.reg_read(UC_ARM64_REG_X0)
        if addr == INFO_STUB:
            state["infos"].append(read_cstr(uc, x0))
        elif addr == FAIL_STUB:
            state["fails"].append(read_cstr(uc, x0))
        elif addr == KEY_STUB:
            uc.reg_write(UC_ARM64_REG_X0, int(state["keys"].get(x0, 0)))
        elif addr == VOLD_STUB:
            uc.reg_write(UC_ARM64_REG_X0, int(state["vol_down"]))
        elif addr == OPEN_STUB:
            label = read_cstr(uc, x0, 32)
            if label in ("boot_a", "boot_b", "boot"):
                b = BDEV_BASE + len(state["bdevs"]) * 0x100
                state["bdevs"].append((label, b))
                state["handles"][b] = label
                uc.reg_write(UC_ARM64_REG_X0, b)
            else:
                h = int(state["next_h"])
                state["next_h"] = h + 1
                state["handles"][h] = label
                uc.reg_write(UC_ARM64_REG_X0, h)
        elif addr == READ_STUB:
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            off = uc.reg_read(UC_ARM64_REG_X2)
            n = uc.reg_read(UC_ARM64_REG_X3)
            label = state["handles"].get(x0, "")
            blob = b""
            if label == "expdb":
                blob = bytes(range(64))[:64]
            elif label == "misc" and off == 0x800:
                blob = bytes(state["misc"])[:n]
            elif (
                label in ("lk_a", "lk_b", "lk")
                and asset_blob
                and state.get("asset_ok", True)
                and asset_off <= off < asset_off + len(asset_blob)
            ):
                blob = asset_blob[off - asset_off:][:n]
            elif label in ("lk_a", "lk_b", "lk") and off == policy_off:
                blob = bytes(state["policy_raw"])[:n]
            if blob:
                blob = blob[:n]
                uc.mem_write(x1, blob)
            state["reads"].append((label, off, n))
            uc.reg_write(UC_ARM64_REG_X0, len(blob))
        elif addr == WRITE_STUB:
            src = uc.reg_read(UC_ARM64_REG_X1)
            off = uc.reg_read(UC_ARM64_REG_X2)
            n = uc.reg_read(UC_ARM64_REG_X3)
            label = state["handles"].get(x0, "")
            state["writes"].append((label, off, bytes(uc.mem_read(src, n))))
            if label == "misc" and off == 0x800 and n >= 32:
                state["misc"] = bytes(uc.mem_read(src, 32))
            uc.reg_write(UC_ARM64_REG_X0, n)
        elif addr == MEMALIGN_STUB:
            align = x0
            sz = uc.reg_read(UC_ARM64_REG_X1)
            cur = int(state["alloc_ptr"])
            if align > 0 and cur % align:
                cur = (cur + align - 1) & ~(align - 1)
            state["alloc_ptr"] = cur + sz
            uc.reg_write(UC_ARM64_REG_X0, cur)
        elif addr == MTHALT_STUB:
            state["halts"].append((uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF,
                                    uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF))
        elif addr == NONRST_STUB:
            state["nonrst"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
        elif addr == MBLOCK_STUB:
            state["mblock"].append((x0, uc.reg_read(UC_ARM64_REG_X1),
                                    uc.reg_read(UC_ARM64_REG_X2),
                                    uc.reg_read(UC_ARM64_REG_X4) & 0xFFFFFFFF,
                                    read_cstr(uc, uc.reg_read(UC_ARM64_REG_X5), 32)))
            uc.reg_write(UC_ARM64_REG_X0, 0x50000000)
        elif addr == VMM_STUB:
            state["vmm"].append((x0, read_cstr(uc, uc.reg_read(UC_ARM64_REG_X1), 32),
                                 uc.reg_read(UC_ARM64_REG_X2), uc.reg_read(UC_ARM64_REG_X4),
                                 uc.reg_read(UC_ARM64_REG_X5)))
            uc.mem_write(uc.reg_read(UC_ARM64_REG_X3), struct.pack("<Q", STAGE_RAW))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == VFREE_STUB:
            state["vfree"].append((x0, uc.reg_read(UC_ARM64_REG_X1)))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == DISP_STUB:
            state["flushes"] = int(state["flushes"]) + 1
        elif addr in (CLOSE_STUB, CURTIME_STUB):
            if addr == CURTIME_STUB:
                state["now"] = int(state["now"]) + int(state["clock_step"])
                uc.reg_write(UC_ARM64_REG_X0, state["now"])

    mu.hook_add(UC_HOOK_CODE, hook, begin=STUB_BASE, end=STUB_BASE + 0x100)

    def call(event: int, arg: int = 0) -> int:
        state["infos"].clear()
        state["fails"].clear()
        state["writes"].clear()
        state["reads"].clear()
        state["halts"].clear()
        state["nonrst"].clear()
        state["flushes"] = 0
        mu.reg_write(UC_ARM64_REG_SP, STACK)
        mu.reg_write(UC_ARM64_REG_LR, SENTINEL)
        mu.reg_write(UC_ARM64_REG_X0, BASE)
        mu.reg_write(UC_ARM64_REG_X1, len(code))
        mu.reg_write(UC_ARM64_REG_X2, API)
        mu.reg_write(UC_ARM64_REG_X3, event)
        mu.reg_write(UC_ARM64_REG_X4, arg)
        mu.emu_start(BASE, SENTINEL, count=300_000_000)
        assert mu.reg_read(UC_ARM64_REG_PC) == SENTINEL, f"{style}: call did not return"
        return mu.reg_read(UC_ARM64_REG_X0)

    def invoke(fn: int, x0: int = 0, x1: int = 0, x2: int = 0, x3: int = 0, x4: int = 0) -> int:
        mu.reg_write(UC_ARM64_REG_SP, STACK)
        mu.reg_write(UC_ARM64_REG_LR, SENTINEL)
        for reg, val in ((UC_ARM64_REG_X0, x0), (UC_ARM64_REG_X1, x1),
                         (UC_ARM64_REG_X2, x2), (UC_ARM64_REG_X3, x3), (UC_ARM64_REG_X4, x4)):
            mu.reg_write(reg, val)
        mu.emu_start(fn, SENTINEL, count=300_000_000)
        assert mu.reg_read(UC_ARM64_REG_PC) == SENTINEL, f"invoke 0x{fn:X} did not return"
        return mu.reg_read(UC_ARM64_REG_X0)

    def run_ramboot_checks() -> None:
        src_len = 0x2000
        payload = bytearray(b"ANDROID!" + b"\x00" * (src_len - 8))
        for i in range(8, src_len):
            payload[i] = (i * 7) & 0xFF
        struct.pack_into("<I", payload, 0x24, 0x800)
        mu.mem_write(DL_ADDR_EP, bytes(payload))
        ext_boot = struct.pack(
            "<II7Q6I", 0x3258454C, 88,
            MBLOCK_STUB, VMM_STUB, EP_AVB_OPS, 0x12345678, VFREE_STUB, 0, 0,
            0x4000, 0x20000, 0x70, 0x78, 0x10000, 1,
        )
        mu.mem_write(EP_EXT, ext_boot)
        mu.mem_write(EP_AVB_OPS, b"\x00" * 0x40)
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, src_len, 0x32414246, 0, EP_EXT))

        def ep_call() -> int:
            state["bdevs"] = []
            state["mblock"] = []
            state["vmm"] = []
            state["vfree"] = []
            return call(5, EP_ARGS)

        assert ep_call() == 1 and state["infos"] == ["C-SLOT:FBBOOT_OK"], (state["infos"], state["fails"])
        assert len(state["mblock"]) == 1, state["mblock"]
        msize, malign, mlimit, mmap, mname = state["mblock"][0]
        assert malign == 0x10000 and msize % 0x10000 == 0 and mname == "fb_boot", state["mblock"]
        assert mlimit == 0xFFFFFFFFFFFFFFFF and mmap == 0, state["mblock"]
        assert len(state["vmm"]) == 1 and state["vmm"][0][1] == "fb_boot", state["vmm"]
        assert state["vfree"] == [(0x12345678, STAGE_RAW)], state["vfree"]
        # Deferred mapping leaves stage_va (state+0x10) zero until first use.
        assert struct.unpack_from("<I", mu.mem_read(BASE + 0x200100, 4))[0] == 0x424D4152
        assert struct.unpack_from("<Q", mu.mem_read(BASE + 0x200100 + 0x10, 8))[0] == 0
        assert [l for l, _ in state["bdevs"]] == ["boot_a", "boot_b", "boot"], state["bdevs"]
        hooks = []
        for _label, b in state["bdevs"]:
            rp = struct.unpack_from("<Q", mu.mem_read(b + 0x70, 8))[0]
            bp = struct.unpack_from("<Q", mu.mem_read(b + 0x78, 8))[0]
            assert BASE <= rp < BASE + len(code) and BASE <= bp < BASE + len(code), (hex(rp), hex(bp))
            hooks.append((b, rp, bp))
        avb_pre = struct.unpack_from("<Q", mu.mem_read(EP_AVB_OPS + 0x20, 8))[0]
        assert BASE <= avb_pre < BASE + len(code), hex(avb_pre)

        # First bdev read lazily remaps the staged VA, then serves zeros past dl.
        b, rp, bp = hooks[0]
        state["vmm"].clear()
        rlen = 0x4000
        assert invoke(rp, b, BUF_ADDR, 0, rlen) == rlen
        assert len(state["vmm"]) == 1, state["vmm"]
        assert struct.unpack_from("<Q", mu.mem_read(BASE + 0x200100 + 0x10, 8))[0] == STAGE_RAW + 0x1000
        got = bytes(mu.mem_read(BUF_ADDR, rlen))
        assert got[:src_len] == bytes(payload), "staged payload mismatch"
        assert got[src_len:0x2000] == bytes(0x2000 - src_len), "tail was not zero-filled"
        assert got[0x2000:0x2004] == b"AVB0", got[0x2000:0x2008]
        assert got[0x3FC0:0x3FC4] == b"AVBf", got[0x3FC0:0x3FC8]
        assert struct.unpack_from(">Q", got, 0x2000 + 0x100 + 0x10)[0] == src_len
        # block read shifts block index << 12.
        state["vmm"].clear()
        assert invoke(bp, b, BUF_ADDR, 0, 1) == 0x1000 and len(state["vmm"]) == 0
        assert bytes(mu.mem_read(BUF_ADDR, 8)) == b"ANDROID!"
        # Reads past stage_size return zeros.
        assert invoke(rp, b, BUF_ADDR, 0x3FF0, 0x20) == 0x20
        tail = bytes(mu.mem_read(BUF_ADDR, 0x20))
        assert tail[:16] == got[0x3FF0:0x4000] and tail[16:] == bytes(16), tail.hex()

        # AvbOps->get_preloaded_partition: boot/boot_a/boot_b hit; others miss.
        for part, hit in (("boot", True), ("boot_a", True), ("boot_b", True), ("vendor_boot", False)):
            mu.mem_write(EP_PART, part.encode() + b"\x00")
            mu.mem_write(EP_OUT, b"\xAA" * 16)
            rc = invoke(avb_pre, EP_AVB_OPS, EP_PART, rlen, EP_OUT, EP_OUT + 8)
            out_ptr, out_len = struct.unpack("<QQ", bytes(mu.mem_read(EP_OUT, 16)))
            assert rc == 0, (part, rc)
            if hit:
                assert out_ptr == STAGE_RAW + 0x1000 and out_len == rlen, (part, hex(out_ptr), out_len)
            else:
                assert out_ptr == 0 and out_len == 0, (part, hex(out_ptr), out_len)
        mu.mem_write(EP_PART, b"boot\x00")
        rc = invoke(avb_pre, EP_AVB_OPS, EP_PART, 0x4001, EP_OUT, EP_OUT + 8)
        assert rc == 0 and struct.unpack("<QQ", bytes(mu.mem_read(EP_OUT, 16))) == (0, 0)

        # Existing AVBf footer in the payload is preserved byte-for-byte.
        keep_len = 0x3FE0
        keep = bytearray(b"ANDROID!" + b"\x11" * (keep_len - 8))
        struct.pack_into("<I", keep, 0x24, 0x800)
        keep[0x3FC0:0x3FC4] = b"AVBf"
        mu.mem_write(DL_ADDR_EP, bytes(keep))
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, keep_len, 0x32414246, 0, EP_EXT))
        assert ep_call() == 1, (state["infos"], state["fails"])
        assert bytes(mu.mem_read(STAGE_RAW + 0x1000 + 0x2000, 4)) != b"AVB0"
        assert bytes(mu.mem_read(STAGE_RAW + 0x1000 + 0x3FC0, 4)) == b"AVBf"

        # Oversized bare image (dl > stage_size - 0x2000) must not be overwritten.
        over_len = 0x3000
        over = bytearray(b"ANDROID!" + b"\x22" * (over_len - 8))
        struct.pack_into("<I", over, 0x24, 0x800)
        mu.mem_write(DL_ADDR_EP, bytes(over))
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, over_len, 0x32414246, 0, EP_EXT))
        assert ep_call() == 1, (state["infos"], state["fails"])
        assert bytes(mu.mem_read(STAGE_RAW + 0x1000 + 0x2000, 4)) == b"\x22" * 4
        assert bytes(mu.mem_read(STAGE_RAW + 0x1000 + 0x3FC0, 4)) == bytes(4)

        # Missing ext -> old memalign path still works for Android boot images.
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, over_len, 0, 0, 0))
        assert ep_call() == 1 and state["infos"] == ["C-SLOT:FBBOOT_OK"]
        # Invalid ext magic fails closed before staging.
        bad_ext = bytearray(ext_boot)
        bad_ext[0] ^= 0xFF
        mu.mem_write(EP_EXT, bytes(bad_ext))
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, over_len, 0x32414246, 0, EP_EXT))
        state["mblock"] = []
        assert ep_call() == 0 and state["fails"] == ["c-slot:bad-ext"] and not state["mblock"]
        # Missing RAM boot primitive fails closed.
        mu.mem_write(EP_EXT, ext_boot[:8] + bytes(8) + ext_boot[16:])
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, over_len, 0x32414246, 0, EP_EXT))
        assert ep_call() == 0 and state["fails"] == ["c-slot:no-ramboot"]
        mu.mem_write(EP_EXT, ext_boot)
        mu.mem_write(EP_ARGS, struct.pack("<QQIIQ", DL_ADDR_EP, over_len, 0x32414246, 0, EP_EXT))
        print("[PASS] MT6991 C slot RAM fastboot boot: mblock/vmm staging, AVB synth/preserve, bdev+AvbOps hooks")


    def px(x: int, y: int) -> int:
        return struct.unpack("<I", mu.mem_read(FB + (y * screen_w + x) * 4, 4))[0]

    def vs(y: int) -> int:
        return (y * _vscale_q8(screen_h)) >> 8

    def near_rgb(got: int, want: int, tol: int = 2) -> bool:
        return all(
            abs(((got >> shift) & 0xFF) - ((want >> shift) & 0xFF)) <= tol
            for shift in (0, 8, 16)
        )

    def tap_vd(arg: int = 0, n: int = 1) -> list[int]:
        counts: list[int] = []
        for _ in range(n):
            state["vol_down"] = 1
            call(3, arg)
            counts.append(int(state["flushes"]))
            state["vol_down"] = 0
            call(3, arg)
        return counts

    def tap_power(arg: int = 0) -> int:
        cur = struct.unpack("<I", mu.mem_read(pwrseq, 4))[0]
        mu.mem_write(pwrseq, struct.pack("<I", cur + 1))
        call(3, arg)
        return int(state["flushes"])

    def usb_args(op: int, done: int = 0, total: int = 0, elapsed: int = 0,
                 reason: int = 0, part: bytes = b"") -> bytes:
        raw = bytearray(48)
        struct.pack_into("<I", raw, 0x00, 0x53425355)
        struct.pack_into("<I", raw, 0x04, op)
        struct.pack_into("<I", raw, 0x08, done)
        struct.pack_into("<I", raw, 0x0C, total)
        struct.pack_into("<I", raw, 0x10, elapsed)
        struct.pack_into("<I", raw, 0x14, reason)
        raw[0x18:0x18 + len(part)] = part
        return bytes(raw)

    ui = bytearray(64)
    struct.pack_into(
        "<I", ui, 0x34, FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG
    )
    mu.mem_write(UI_STATE, bytes(ui))

    assert call(1, 0) == 1 and state["infos"] == ["SLTX-C:EARLY_INIT"], state["infos"]
    # Boot-logo event skipped (as on MT6991 fastboot path): the first tick must
    # still paint the full Classic screen instead of leaving drawn==0.
    mu.mem_write(UI_STATE + 0x1C, struct.pack("<I", 0))
    assert call(3, 0) == 1 and state["infos"] == ["SLTX-C:LOGO_OK"], state["infos"]
    first_draw = struct.unpack_from("<I", mu.mem_read(UI_STATE, 64), 0x1C)[0]
    assert (first_draw & 0xF) == 1, hex(first_draw)
    # The debug-log path runs here (header mode); a legacy 32 KiB raw scan would fault.
    assert call(2, 0) == 1 and "SLTX-C:LOGO_OK" in state["infos"], state["infos"]

    # Classic banner rule must sit at abl_vs(110): identity on 2340/2388, scaled above.
    by = vs(110) + 1
    got = px(screen_w // 2, by)
    assert got == 0xFF00FF00, (hex(got), by)
    if screen_h > 2388:
        assert px(screen_w // 2, 110) != 0xFF00FF00

    # Tight stride: the full-screen fill must fit the exact W*H*4 framebuffer mapping.
    last_px = struct.unpack("<I", mu.mem_read(FB + (screen_w * screen_h - 1) * 4, 4))[0]
    assert last_px == 0xFF000000, hex(last_px)

    def ui_word(off: int) -> int:
        return struct.unpack("<I", mu.mem_read(UI_STATE + off, 4))[0]

    # Legacy codes 1/2/3 must be ignored on MT6991.
    state["keys"] = {1: 1, 2: 1, 3: 1}
    assert call(3, 0) == 0 and ui_word(0x04) == 0, (state["infos"], ui_word(0x04))
    state["keys"] = {}

    # Vol-Up = key_pressed(6): sel 0 -> 4; holding must not repeat.
    state["keys"] = {6: 1}
    assert call(3, 0) == 1 and ui_word(0x04) == 4, (state["infos"], ui_word(0x04))
    assert call(3, 0) == 0 and ui_word(0x04) == 4
    state["keys"] = {}
    assert call(3, 0) == 0

    # Vol-Down = L1 API +0xD0: sel 4 -> 0.
    state["vol_down"] = 1
    assert call(3, 0) == 1 and ui_word(0x04) == 0, (state["infos"], ui_word(0x04))
    state["vol_down"] = 0
    assert call(3, 0) == 0

    # Dual-volume combo still works through the MT6991 key helpers.
    state["keys"] = {6: 1}
    state["vol_down"] = 1
    assert call(3, 0) == 2 and state["infos"] == ["SLTX-C:COMBO_VOL"], state["infos"]
    state["keys"] = {}
    state["vol_down"] = 0
    assert call(3, 0) == 0

    # Power is a pwr_seq edge, not key_pressed(2).
    state["keys"] = {2: 1}
    assert call(3, 0) == 0 and ui_word(0x08) == 0
    state["keys"] = {}
    mu.mem_write(pwrseq, struct.pack("<I", 1))
    assert call(3, 0) == 1 and ui_word(0x08) == 1, (state["infos"], ui_word(0x08))
    assert ui_word(0x10) == 1, hex(ui_word(0x10))
    assert call(3, 0) == 0 and ui_word(0x08) == 1

    # Classic confirm dialog: 888 px card centered horizontally, top at abl_vs(820).
    assert px(screen_w // 2, vs(820) + 1) == 0xFF00FF00, (hex(px(screen_w // 2, vs(820) + 1)), vs(820))
    if screen_h > 2388:
        assert px(screen_w // 2, 820) != 0xFF00FF00

    # Cancel the dialog, select Boot Config (sel 4), open the in-place config panel.
    tap_power(0)
    tap_vd(0, 4)
    assert ui_word(0x04) == 4
    tap_power(0)
    assert ui_word(0x08) == 2, ui_word(0x08)
    assert px(screen_w // 2, vs(550) + 2) == 0xFF141920, (
        hex(px(screen_w // 2, vs(550) + 2)), vs(550),
    )

    # POLICY page offset (MT6991 0xBF0000) + fail-closed CRC check.
    assert call(6, 0) == 1 and len(state["writes"]) == 1, state["writes"]
    label, off, data = state["writes"][0]
    assert label == "lk_a" and off == policy_off, (label, hex(off))
    assert decode_policy(data)["boot_ticket"] == 1
    corrupt = bytearray(state["policy_raw"])
    corrupt[28] ^= 0xFF
    state["policy_raw"] = bytes(corrupt)
    assert call(6, 0) == 0 and not state["writes"]

    # expdb 128 MiB paging bounds: page 0 and max-1 succeed, max is rejected.
    assert call(7, 0x100) == 1 and len(state["infos"]) == 1
    assert state["reads"][-1] == ("expdb", expdb_ring_off, 64), state["reads"]
    assert call(7, 0x101) == 1 and state["reads"][-1] == ("expdb", expdb_ring_off + 64, 64)
    assert call(7, 0x100 + max_pages - 1) == 1 and len(state["infos"]) == 1
    assert call(7, 0x100 + max_pages) == 0 and not state["infos"]

    # Restore the valid POLICY page (the CRC negative control above corrupted it).
    state["policy_raw"] = encode_policy(
        flags=FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG,
        active_slot=0, boot_ticket=2,
    )

    # EVT_REMOTE_CMD: ping / status / ui-state (Classic mode active).
    assert call(7, 1) == 1 and state["infos"] == ["REMOTE:PONG_A64"], state["infos"]
    assert call(7, 3) == 1 and state["infos"] == ["REMOTE:STATUS_A64"], state["infos"]
    assert call(7, 4) == 1 and state["infos"] == ["UI:CLASSIC_OK"], state["infos"]

    # EVT_REMOTE_CMD 2: BCAB validation + reset both slots to tries=7.
    state["misc"] = _make_bcab("a", 1, 0)
    assert call(7, 2) == 1 and state["infos"] == ["FBUI:RESET_TRIES"], state["infos"]
    md = state["misc"]
    assert ((md[0x0C] >> 4) & 7) == 7 and ((md[0x0E] >> 4) & 7) == 7
    assert struct.unpack_from("<I", md, 28)[0] == (zlib.crc32(md[:28]) & 0xFFFFFFFF)
    bad = bytearray(md)
    bad[28] ^= 1
    state["misc"] = bytes(bad)
    assert call(7, 2) == 0 and not state["writes"]
    state["misc"] = _make_bcab("a", 1, 0)

    # EVT_USB_STATUS (8): Classic bottom bar, terminal HOLD, 133-tick auto-clear,
    # and any-key clear. Fresh Classic UI with no pending dialog.
    usb_addr = DATA + 0x500
    ui_usb = bytearray(64)
    struct.pack_into("<I", ui_usb, 0x00, 1)
    struct.pack_into("<I", ui_usb, 0x1C, 1)
    struct.pack_into("<I", ui_usb, 0x34, FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG)
    mu.mem_write(UI_STATE, bytes(ui_usb))
    state["keys"] = {}
    state["vol_down"] = 0
    mu.mem_write(pwrseq, struct.pack("<I", 0))
    mu.mem_write(usb_addr, usb_args(1, done=0x1000, total=0x400000, elapsed=250))
    assert call(8, usb_addr) == 1
    d = ui_word(0x1C)
    assert (d & 0x01000000) and not (d & 0x02000000), hex(d)
    bar_y = screen_h - 384
    got = px(screen_w // 2, bar_y + 1)
    assert got == 0xFF38BDF8, (hex(got), bar_y)
    # Bad magic fails closed.
    bad_usb = bytearray(usb_args(1))
    bad_usb[0] ^= 0xFF
    mu.mem_write(usb_addr, bytes(bad_usb))
    assert call(8, usb_addr) == 0
    # Terminal op -> USB_HOLD; 133 no-key ticks (~4 s @ 30 ms) auto-clear it.
    mu.mem_write(usb_addr, usb_args(2))
    assert call(8, usb_addr) == 1 and (ui_word(0x1C) & 0x02000000)
    for k in range(132):
        call(3, 0)
    assert ui_word(0x1C) & 0x02000000, k
    call(3, 0)
    assert not (ui_word(0x1C) & 0x03000000), hex(ui_word(0x1C))
    # Terminal card cleared by any key.
    mu.mem_write(usb_addr, usb_args(2))
    assert call(8, usb_addr) == 1 and (ui_word(0x1C) & 0x02000000)
    state["keys"] = {6: 1}
    assert call(3, 0) >= 1
    state["keys"] = {}
    assert not (ui_word(0x1C) & 0x03000000), hex(ui_word(0x1C))

    # Pre-dim threshold: idle 1666 -> 1667 enters the 50..60 s amber warning (10 s).
    ui_pre = bytearray(64)
    struct.pack_into("<I", ui_pre, 0x00, 1)
    struct.pack_into("<I", ui_pre, 0x1C, 1 | (1666 << 4))
    struct.pack_into("<I", ui_pre, 0x34, FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG)
    mu.mem_write(UI_STATE, bytes(ui_pre))
    state["keys"] = {}
    state["vol_down"] = 0
    mu.mem_write(pwrseq, struct.pack("<I", 0))
    call(3, 0)
    d = ui_word(0x1C)
    assert (d & 0x08000000) and ((d >> 20) & 0xF) == 10, hex(d)

    # AOD drift box (grid pos 3 = bottom-right cell) follows the real panel height.
    ui_aod = bytearray(64)
    struct.pack_into("<I", ui_aod, 0x00, 1)
    struct.pack_into("<I", ui_aod, 0x1C, 1 | (1999 << 4) | (3 << 16))
    struct.pack_into("<I", ui_aod, 0x34, FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG)
    mu.mem_write(UI_STATE, bytes(ui_aod))
    state["keys"] = {}
    state["vol_down"] = 0
    mu.mem_write(pwrseq, struct.pack("<I", 0))
    call(3, 0)
    aod_x = 64 + (screen_w - 356 - 128)   # grid col = 3
    aod_y = 220 + (screen_h - 84 - 440)   # grid row = 3
    got = px(aod_x + 10, aod_y)
    assert got == 0xFF151D28, (hex(got), aod_x, aod_y)

    # AOD drift: 332 -> 333 ticks advances the grid position by one cell.
    ui_drift = bytearray(64)
    struct.pack_into("<I", ui_drift, 0x00, 1)
    struct.pack_into("<I", ui_drift, 0x1C, 1 | 0x10000000 | (332 << 4) | (3 << 16))
    struct.pack_into("<I", ui_drift, 0x34, FLAG_SLOT_EXEC | FLAG_UI_CLASSIC | FLAG_DEBUG_LOG)
    mu.mem_write(UI_STATE, bytes(ui_drift))
    state["keys"] = {}
    state["vol_down"] = 0
    mu.mem_write(pwrseq, struct.pack("<I", 0))
    call(3, 0)
    d = ui_word(0x1C)
    assert ((d >> 16) & 0xF) == 4 and ((d >> 4) & 0xFFF) == 0, hex(d)

    if deep:
        # Classic UI actions must use the MT6991 stock ABI: reset (1,7), boot mode
        # 0/3/2 for normal/bootloader/recovery, power-off action 2.
        for sel, want_nrst, want_halt in (
            (0, [0], [(1, 7)]),
            (1, [3], [(1, 7)]),
            (2, [2], [(1, 7)]),
            (3, [], [(2, 8)]),
        ):
            ui_act = bytearray(64)
            struct.pack_into("<I", ui_act, 0x00, 1)
            struct.pack_into("<I", ui_act, 0x04, sel)
            struct.pack_into("<I", ui_act, 0x08, 1)
            struct.pack_into("<I", ui_act, 0x0C, 0)
            struct.pack_into("<I", ui_act, 0x1C, 1)
            struct.pack_into("<I", ui_act, 0x34, FLAG_SLOT_EXEC)
            cur_pw = struct.unpack("<I", mu.mem_read(pwrseq, 4))[0]
            struct.pack_into("<I", ui_act, 0x10, cur_pw)
            mu.mem_write(UI_STATE, bytes(ui_act))
            state["keys"] = {}
            state["vol_down"] = 0
            tap_power(0)
            assert state["nonrst"] == want_nrst, (sel, state["nonrst"])
            assert state["halts"] == want_halt, (sel, state["halts"])

    if style == "ambient" and asset_blob:
        state["misc"] = _make_bcab("a", 1, 0)
        # Aurora path: a valid SlotUiExt at UiState+SLOT_UI_EXT_OFF + the AMBA pack
        # on lk_a@asset_off must be accepted by the C slot's asset loader.
        part_addr = DATA + 0x400
        model_addr = DATA + 0x420
        soc_addr = DATA + 0x460
        mu.mem_write(part_addr, b"lk_a\x00")
        mu.mem_write(model_addr, b"OnePlus Ace 5 Ultra (PLC110)\x00")
        mu.mem_write(soc_addr, b"MT6991\x00")
        ext_addr = UI_STATE + 0x40
        ext = bytearray(0x48)
        struct.pack_into("<I", ext, 0x00, 0x3345584C)
        struct.pack_into("<I", ext, 0x04, 0x48)
        struct.pack_into("<Q", ext, 0x08, part_addr)
        struct.pack_into("<I", ext, 0x10, asset_off)
        struct.pack_into("<Q", ext, 0x18, 0)
        struct.pack_into("<I", ext, 0x20, 0)
        struct.pack_into("<I", ext, 0x24, 0)
        struct.pack_into("<Q", ext, 0x28, model_addr)
        struct.pack_into("<Q", ext, 0x30, soc_addr)
        mu.mem_write(ext_addr, bytes(ext))
        ui = bytearray(64)
        struct.pack_into("<I", ui, 0x00, 1)
        struct.pack_into("<I", ui, 0x34, FLAG_SLOT_EXEC)
        mu.mem_write(UI_STATE, bytes(ui))
        state["keys"] = {}
        state["vol_down"] = 0
        mu.mem_write(pwrseq, struct.pack("<I", 0))
        rc = call(2, ext_addr)
        assert rc == 1 and "SLTX-C:AMB_LOGO_OK" in state["infos"], (rc, state["infos"])
        asset_state = struct.unpack("<I", mu.mem_read(ext_addr + 0x24, 4))[0]
        asset_cache = struct.unpack("<Q", mu.mem_read(ext_addr + 0x18, 8))[0]
        assert asset_state == 1 and asset_cache != 0, (asset_state, hex(asset_cache))

        def ext_word(off: int) -> int:
            return struct.unpack("<I", mu.mem_read(ext_addr + off, 4))[0]

        def ab_cache_word(off: int) -> int:
            cache = struct.unpack("<Q", mu.mem_read(ext_addr + 0x18, 8))[0]
            clen = struct.unpack("<I", mu.mem_read(ext_addr + 0x20, 4))[0]
            rt = cache + ((clen + 63) & ~63)
            return struct.unpack("<I", mu.mem_read(rt + off, 4))[0]

        # The Aurora main screen caches the real misc BCAB values (slot A, tries=1).
        assert ab_cache_word(68) == 1 and ab_cache_word(72) == 0 and ab_cache_word(76) == 1, (
            ab_cache_word(68), ab_cache_word(72), ab_cache_word(76),
        )

        # Remote ui-state + USB status integration on Aurora.
        assert call(7, 4) == 1 and state["infos"] == ["UI:AMBIENT_OK"], state["infos"]
        usb_addr = DATA + 0x500
        card_ty = screen_h - 332
        before = px(screen_w // 2, card_ty + 40)
        mu.mem_write(usb_addr, usb_args(1, done=0x2000, total=0x400000, elapsed=300))
        assert call(8, usb_addr) == 1 and (ui_word(0x1C) & 0x01000000)
        after = px(screen_w // 2, card_ty + 40)
        assert after != before, (hex(before), hex(after))
        mu.mem_write(usb_addr, usb_args(2))
        assert call(8, usb_addr) == 1 and (ui_word(0x1C) & 0x02000000)
        for _ in range(133):
            call(3, ext_addr)
        assert not (ui_word(0x1C) & 0x03000000), hex(ui_word(0x1C))

        # Aurora main menu sheet top border at amb_vs(496).
        got = px(screen_w // 2, vs(496))
        assert got == 0xFF222E44, (hex(got), vs(496))
        if screen_h > 2388:
            assert px(screen_w // 2, 496) != 0xFF222E44

        # Action confirmation modal (Power on main sel 0): card top at amb_vs(920).
        f = tap_power(ext_addr)
        if deep:
            assert f >= 1, ("modal-in flush", f)
        assert ext_word(0x38) == 4, ext_word(0x38)
        modal_pt = px(screen_w // 2, vs(920) + 30)
        r = (modal_pt >> 16) & 0xFF
        g = (modal_pt >> 8) & 0xFF
        b = modal_pt & 0xFF
        assert r < 0x20 and g < 0x26 and b < 0x38, hex(modal_pt)
        if deep:
            state["clock_step"] = 16
            c = tap_vd(ext_addr, 1)   # Cancel -> Confirm (modal button morph)
            state["clock_step"] = 1000
            assert c[0] >= 6, ("modal-btn frames", c)
            c = tap_vd(ext_addr, 1)   # Confirm -> Cancel
            assert c[0] >= 1, ("modal-btn reset", c)
        tap_power(ext_addr)   # default Cancel -> back to main
        assert ext_word(0x38) == 0, ext_word(0x38)

        # Tools page sheet, then Boot Config cards, then Crash page.
        if deep:
            state["clock_step"] = 16
            counts = tap_vd(ext_addr, 1)
            state["clock_step"] = 1000
            assert counts[0] >= 6, ("main-focus frames", counts)
            tap_vd(ext_addr, 3)
        else:
            tap_vd(ext_addr, 4)
        f = tap_power(ext_addr)
        if deep:
            assert f >= 1, ("page push flush", f)
        assert ext_word(0x38) == 1, ext_word(0x38)
        got = px(screen_w // 2, vs(342))
        assert got == 0xFF222E44, (hex(got), vs(342))
        if deep:
            state["clock_step"] = 16
            counts = tap_vd(ext_addr, 1)
            state["clock_step"] = 1000
            assert counts[0] >= 6, ("tools-focus frames", counts)
        else:
            tap_vd(ext_addr, 1)
        f = tap_power(ext_addr)
        if deep:
            assert f >= 1, ("page push flush", f)
        assert ext_word(0x38) == 2, ext_word(0x38)
        got = px(screen_w // 2, vs(516))
        assert got == 0xFF222E44, (hex(got), vs(516))

        if deep:
            state["clock_step"] = 16
            counts = tap_vd(ext_addr, 1)   # config row focus
            state["clock_step"] = 1000
            assert counts[0] >= 6, ("cfg-focus frames", counts)
            state["clock_step"] = 16
            f = tap_power(ext_addr)        # toggle AUTO_BOOT -> switch glide
            state["clock_step"] = 1000
            assert f >= 6, ("cfg-switch frames", f)

        # Dual-volume: Config -> Tools; select item 2 -> Crash page.
        state["keys"] = {6: 1}
        state["vol_down"] = 1
        call(3, ext_addr)
        state["keys"] = {}
        state["vol_down"] = 0
        call(3, ext_addr)
        assert ext_word(0x38) == 1, ext_word(0x38)
        tap_vd(ext_addr, 1 if deep else 2)
        f = tap_power(ext_addr)
        if deep:
            assert f >= 1, ("page push flush", f)
        assert ext_word(0x38) == 3, ext_word(0x38)
        got = px(screen_w // 2, vs(342))
        assert near_rgb(got, 0xFF7C323C), (hex(got), vs(342))

        # Back to Main (two combos), then idle into AOD at grid pos 3.
        for _ in range(2):
            state["keys"] = {6: 1}
            state["vol_down"] = 1
            call(3, ext_addr)
            state["keys"] = {}
            state["vol_down"] = 0
            call(3, ext_addr)
        assert ext_word(0x38) == 0, ext_word(0x38)
        ui = bytearray(mu.mem_read(UI_STATE, 64))
        struct.pack_into("<I", ui, 0x1C, 2 | (1999 << 4) | (3 << 16))
        mu.mem_write(UI_STATE, bytes(ui))
        cur_pw = struct.unpack("<I", mu.mem_read(pwrseq, 4))[0]
        struct.pack_into("<I", ui, 0x10, cur_pw)
        struct.pack_into("<I", ui, 0x14, 0)
        struct.pack_into("<I", ui, 0x18, 0)
        mu.mem_write(UI_STATE, bytes(ui))
        call(3, ext_addr)
        aod_x = 64 + (screen_w - 356 - 128)
        aod_y = 220 + (screen_h - 96 - 440)
        got = px(aod_x + 178, aod_y)
        assert got == 0xFF151D28, (hex(got), aod_x, aod_y)

        # AOD drift after 333 ticks (10 s @ 30 ms) advances the grid cell.
        ui = bytearray(mu.mem_read(UI_STATE, 64))
        d = struct.unpack_from("<I", ui, 0x1C)[0]
        struct.pack_into("<I", ui, 0x1C, (d & ~0xFFF0) | (332 << 4))
        mu.mem_write(UI_STATE, bytes(ui))
        call(3, ext_addr)
        d = struct.unpack("<I", mu.mem_read(UI_STATE + 0x1C, 4))[0]
        assert ((d >> 16) & 0xF) == 4 and ((d >> 4) & 0xFFF) == 0, hex(d)

        if deep:
            # Tools row 4 resets A/B retries (misc@0x800); row 0 switches the
            # active slot. Both must persist BCAB + CRC and refresh the cache.
            state["misc"] = _make_bcab("a", 1, 0)
            ui_ab = bytearray(64)
            struct.pack_into("<I", ui_ab, 0x00, 1)
            struct.pack_into("<I", ui_ab, 0x1C, 2)
            struct.pack_into("<I", ui_ab, 0x34, FLAG_SLOT_EXEC)
            cur_pw = struct.unpack("<I", mu.mem_read(pwrseq, 4))[0]
            struct.pack_into("<I", ui_ab, 0x10, cur_pw)
            mu.mem_write(UI_STATE, bytes(ui_ab))
            mu.mem_write(ext_addr + 0x38, struct.pack("<I", 0))
            state["keys"] = {}
            state["vol_down"] = 0
            call(2, ext_addr)
            assert ab_cache_word(76) == 1, ab_cache_word(76)
            tap_vd(ext_addr, 4)
            tap_power(ext_addr)
            assert ext_word(0x38) == 1, ext_word(0x38)
            tap_vd(ext_addr, 4)
            tap_power(ext_addr)          # Tools row 4 -> confirm modal
            assert ext_word(0x38) == 4, ext_word(0x38)
            mu.mem_write(UI_STATE + 0x0C, struct.pack("<I", 1))
            tap_power(ext_addr)          # execute reset retries
            md = state["misc"]
            assert ((md[0x0C] >> 4) & 7) == 7 and ((md[0x0E] >> 4) & 7) == 7, md.hex()
            assert struct.unpack_from("<I", md, 28)[0] == (zlib.crc32(md[:28]) & 0xFFFFFFFF)
            assert ext_word(0x38) == 1 and ab_cache_word(76) == 7, (ext_word(0x38), ab_cache_word(76))
            tap_vd(ext_addr, 2)          # tools row 4 -> 5 -> 0
            tap_power(ext_addr)          # Tools row 0 -> confirm modal
            assert ext_word(0x38) == 4, ext_word(0x38)
            mu.mem_write(UI_STATE + 0x0C, struct.pack("<I", 1))
            tap_power(ext_addr)          # execute switch active slot
            md = state["misc"]
            assert md[1:2] == b"b" and md[0x0C] == 0x7E and md[0x0E] == 0x7F, md.hex()
            assert struct.unpack_from("<I", md, 28)[0] == (zlib.crc32(md[:28]) & 0xFFFFFFFF)
            assert ext_word(0x38) == 1 and ab_cache_word(72) == 1 and ab_cache_word(76) == 7

            # Aurora actions (confirm modal): same MT6991 stock ABI as Classic,
            # except menu 3 now enters FastbootD (BCB + ticket + recovery reboot).
            for sel, want_nrst in ((0, 0), (2, 2), (3, 2)):
                ui_act = bytearray(64)
                struct.pack_into("<I", ui_act, 0x00, 1)
                struct.pack_into("<I", ui_act, 0x04, sel)
                struct.pack_into("<I", ui_act, 0x1C, 2)
                struct.pack_into("<I", ui_act, 0x34, FLAG_SLOT_EXEC)
                cur_pw = struct.unpack("<I", mu.mem_read(pwrseq, 4))[0]
                struct.pack_into("<I", ui_act, 0x10, cur_pw)
                mu.mem_write(UI_STATE, bytes(ui_act))
                mu.mem_write(ext_addr + 0x38, struct.pack("<I", 0))
                state["keys"] = {}
                state["vol_down"] = 0
                tap_power(ext_addr)   # open confirmation modal
                assert ext_word(0x38) == 4, ext_word(0x38)
                mu.mem_write(UI_STATE + 0x0C, struct.pack("<I", 1))  # Confirm
                tap_power(ext_addr)   # execute action
                assert state["nonrst"] == [want_nrst], (sel, state["nonrst"])
                assert state["halts"] == [(1, 7)], (sel, state["halts"])
                if sel == 3:
                    bcb_writes = [w for w in state["writes"] if w[0] == "misc" and w[1] == 0]
                    assert bcb_writes and bcb_writes[0][2][:13] == b"boot-fastboot", bcb_writes

        print(
            f"[PASS] MT6991 C slot ({style}): SlotUiExt + AMBA load -> Aurora logo "
            f"(asset_state={asset_state}, {len(asset_blob)} B pack, "
            f"{screen_w}x{screen_h} layout probes OK"
            f"{', 16 ms cadence probes OK' if deep else ''})"
        )

        # Negative control: missing AMBA pack must fall back to the Classic logo.
        state["asset_ok"] = False
        ext2 = bytearray(ext)
        ext2[0x18:0x20] = bytes(8)
        ext2[0x20:0x24] = bytes(4)
        ext2[0x24:0x28] = bytes(4)
        mu.mem_write(ext_addr, bytes(ext2))
        ui = bytearray(64)
        struct.pack_into("<I", ui, 0x00, 1)
        struct.pack_into("<I", ui, 0x34, FLAG_SLOT_EXEC)
        mu.mem_write(UI_STATE, bytes(ui))
        rc = call(2, ext_addr)
        assert rc == 1 and "SLTX-C:LOGO_OK" in state["infos"], (rc, state["infos"])
        drawn = struct.unpack("<I", mu.mem_read(UI_STATE + 0x1C, 4))[0]
        assert (drawn & 0xF) == 1, hex(drawn)
        print(
            f"[PASS] MT6991 C slot ({style}): missing AMBA -> Classic fallback "
            f"(drawn={drawn & 0xF})"
        )

    if deep:
        run_ramboot_checks()

    print(
        f"[PASS] MT6991 C slot ({style}): GD/stride, keys, policy 0x{policy_off:X}, "
        f"expdb {max_pages} pages, log-header decode"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="MT6991 C slot platform adaptation emulation")
    ap.add_argument(
        "--profile",
        default=str(ROOT / "profiles" / "devices" / "oneplus" / "ace-5-ultra" / "fw" / "plc110-16.0.8.300.toml"),
    )
    a = ap.parse_args(argv)
    prof = load_profile(a.profile)
    assert TICK_INTERVAL_MS == 30, TICK_INTERVAL_MS
    layout = layout_from_profile(prof)
    asset_blob = build_ambient_asset_blob()
    # (1272x2800 is the Ace 5 Ultra panel; 1080x2388/2340 keep the legacy layout,
    # 1272x1400 keeps the short-panel Classic debug-log path.)
    sizes = [(1272, 2800), (1080, 2388), (1080, 2340), (1272, 1400)]
    for style in ("ambient", "pro"):
        code = build_slot_c_body(prof, style=style, work_slot="lk_a")
        for w, h in sizes:
            # The 1400-high run only exercises the Classic debug-log path; the Aurora
            # navigation probes assume a real phone-height panel.
            blob = asset_blob if h >= 2340 else b""
            _run_variant(code, style=style, layout=layout, asset_blob=blob,
                         screen_w=w, screen_h=h)
    print("MT6991 SLOT_C EMU: PASS (ambient + pro)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
