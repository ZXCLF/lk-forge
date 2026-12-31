#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify/emu_mt6991_loader.py -- offline Unicorn emulation of the MT6991 minimal loader.

Builds the closed-loop-A forged image in memory from the frozen baseline (never writes
files), then emulates the resident loader's early-boot entry with stubbed stock functions
(drv_video_init / bio_open_label / bio_read / bio_close / memalign), a fake 16 MiB work-slot
partition, a fake 2 MiB arena and a synthesized TTBR1 page table.

Closed-loop A (fail-closed) cases:
  1. no POLICY                         -> loaded=2, no memalign, stock video init replayed
  2. POLICY magic/version ok, bad CRC  -> loaded=2, no memalign
  3. POLICY valid, SLTX header invalid -> loaded=2, no memalign
  4. POLICY flags missing FLAG_SLOT_EXEC -> loaded=2, no memalign
  5. POLICY ok, SLTX header ok, body CRC bad -> loaded=2, no slot call

Closed-loop B (accept path):
  6. POLICY+SLTX valid -> memalign, body read, TTBR1 L2 block flipped RO+X, slot entry called
     with (x0=arena, w1=body_len, x2=&api_tbl, w3=EVT_EARLY_INIT), loader returns drv's x0
  7. memalign returns 0 -> loaded=2, no slot call, fail-closed
  8. TTBR1 table entry invalid -> loaded=2, no slot call (page-table surgery fail-closed)

Fastboot tick wait wrapper (bin@0xE534 event_wait call -> tick entry):
  9. event signaled immediately -> no slot call, returns 0
 10. two timeouts then event -> slot tick twice, event_wait called with 50 ms each time,
     args = (slot_base, slot_len, &api_tbl, EVT_FASTBOOT_TICK=3), return 0
 11. non-timeout error (-5) -> propagated unchanged, no slot call
 12. loaded=2 -> timeouts still wait, no slot call
 13. hook bytes: 0xE534 branches to tick entry; 0xA8DC remains stock bl memalign

Fastboot logo trampoline (bin@0x6413C -> logo entry):
 14. loaded=1, slot returns 1 -> EVT_FASTBOOT_LOGO (w3=2), stock logo skipped
 15. loaded=1, slot returns 0 -> stock logo called with original w0=0x54
 16. loaded=2 -> no slot call, stock logo called with original w0=0x54

dputc dispatcher (bin@0x86354 bl 0xD6E08 -> dputc entry):
 17. loaded!=1 -> stock console write replayed, callback untouched/not called
 18. loaded=1, cb=0 -> stock write replayed, no callback, return value preserved
 19. loaded=1, cb!=0 -> replay + per-byte callback(ch, ui_state, &api), lock during
     callback, callback restored after return, callee-saved regs preserved
 20. callback returns non-zero -> self-disarm (+0x38 stays 0), replay still happens
 21. len==0 -> no callback, callback restored
 22. hook byte + API table entry 0xD8 == dprintf

Cache/TLB maintenance (dc/dsb/tlbi/ic/isb) is skipped in emulation; TCR_EL1 is injected at
its mrs site because Unicorn 2.1.4 does not expose TCR_EL1 as a writable register. The
page-table walk and RO+X descriptor mutation themselves are real loader code.
"""
from __future__ import annotations

import os
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.policy import DEFAULT_POLICY_FLAGS, encode_policy
from core.profile_loader import load_profile
from core.layout import layout_from_profile
from core.slotfmt import pack_slot_module
from core.bdevmap import bdev_layout_from_profile
from core.fbui_pro import build_fbui_pro_module
from core.fastbootcfg import fastboot_stage_layout_from_profile
from core.fbui_pro_parts.symbols import FbuiProSymbols
from core.mt6991_patches import (
    emit_mt6991_minimal_patches,
    ALIAS,
    CAVE_BIN,
    API_TBL_BIN,
    TICK_ENTRY_BIN,
    IDLE_TICK_BIN,
    IDLE_HOOK_BIN,
    IDLE_LAST_BIN,
    FASTBOOT_USB_RECV_DOOR_BIN,
    FASTBOOT_USB_STATE_FN_BIN,
    LOGO_ENTRY_BIN,
    DPUT_ENTRY_BIN,
    DPUT_ORIG_BIN,
    GATE_ENTRY_BIN,
    GATE_HOOK_BIN,
    NOTIFY_LINUX_BIN,
    NOTIFY_FB_BIN,
    TICKET_ENTRY_BIN,
    TICKET_HOOK_BIN,
    FBBOOT_DISP_BIN,
    FBBOOT_REG_BIN,
    FETCH_ENTRY_BIN,
    FBBOOT_REG_HOOK_BIN,
    FBBOOT_REGISTER_BIN,
    CONTINUE_BIN,
    FASTBOOT_FAIL_BIN,
    CRC32_BIN,
    WDT_PET_BIN,
    WDT_SETLEN_BIN,
)

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
        UC_ARM64_REG_X4,
        UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21, UC_ARM64_REG_X22,
        UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X30, UC_ARM64_REG_SP,
        UC_ARM64_REG_X25, UC_ARM64_REG_X26, UC_ARM64_REG_X27,
        UC_ARM64_REG_PC, UC_ARM64_REG_TTBR1_EL1,
    )
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from keystone import Ks, KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN
except Exception as exc:  # pragma: no cover
    print(f"SKIP: unicorn/capstone/keystone unavailable ({exc})")
    sys.exit(0)

PROFILE = ROOT / "profiles/devices/oneplus/ace-5-ultra/fw/plc110-16.0.8.300.toml"
BASE_ENV = ("LK_FORGE_MT6991_BASE",)
DEFAULT_BASE = ROOT / "out/mt6991/base/lk_acc5u_universal.img"

STUB_DRV_VIDEO_INIT = 0x46890
STUB_BIO_OPEN = 0x84318
STUB_BIO_READ = 0x843AC
STUB_BIO_CLOSE = 0x8429C
STUB_MEMALIGN = 0x8584C
STUB_EVENT_WAIT = 0x15450
STUB_CURRENT_TIME = 0x147D0
STUB_USB_STATE_FN = 0xA298
STUB_LOGO_ORIG = 0x9F690
STUB_SET_NONRST2 = 0x46B10
STUB_KEY_PRESSED = 0x2997C
PWR_SEQ_BIN = 0x1BA2A4
STUB_BIO_OPEN_LABEL = 0x84318
STUB_BIO_READ = 0x843AC
STUB_BIO_WRITE = 0x84434
STUB_BIO_CLOSE = 0x8429C
CB_VA = 0xFFFF00008F000000
BUF_VA = 0xFFFF00008F001000

UI_STATE_BIN = 0x1BA420
DRV_RET = 0x1234
EVENT_PTR = 0xFFFF0000B0000000
REG_GUARD = [0xAA19, 0xBB20, 0xCC21, 0xDD22, 0xEE23, 0xFF24]
STACK_VA = 0xFFFF00008E000000
STACK_SIZE = 0x100000
SENTINEL = 0xFFFF00008D000000
MAP_SIZE = 0x300000
PART_SIZE = 0x1000000

# Synthetic memory for the accept path (emulation-only addresses).
PT_PHYS = 0x90A00000                 # L0 at +0x0000 .. L3 at +0x3000
PT_VA = 0xFFFF000090A00000
PT_SIZE = 0x5000
ARENA_VA = 0xFFFF0000A0000000        # 2 MiB aligned
ARENA_SIZE = 0x210000
TTBR1_VAL = PT_PHYS                  # loader masks low 40 bits then adds 0xFFFF<<48
T1SZ = 16                            # MT6991 TCR_EL1.T1SZ -> start shift 55-16 = 39 (4 levels)
TCR_VAL = T1SZ << 16
SHIFTS = (39, 30, 21, 12)            # L0..L3 for 4 KiB granule, 48-bit VA

BLOCK_BEFORE = 0x0060000000000709    # PXN=1 UXN=1 AP=00, normal WB, SH=inner, AF=1, type=block
BLOCK_AFTER = 0x0000000000000789     # PXN=0 UXN=0 AP=10(RO), same attrs
PAGE_BEFORE = 0x006000000000070B     # same attrs, type=3 (L3 page)
PAGE_AFTER = 0x000000000000078B      # PXN=0 UXN=0 AP=10(RO), type=3
PT_PAGES = 4                         # pages of arena body covered by the synthetic L3 table


def find_base() -> Path | None:
    for k in BASE_ENV:
        p = os.environ.get(k)
        if p and Path(p).is_file():
            return Path(p)
    return DEFAULT_BASE if DEFAULT_BASE.is_file() else None


def build_forged(base: bytes) -> bytes:
    prof = load_profile(PROFILE)
    layout = layout_from_profile(prof)
    patches = emit_mt6991_minimal_patches(prof, layout, stock=base)
    img = bytearray(base)
    for pt in patches:
        off = int(pt["file"], 0)
        raw = bytes.fromhex(pt["write_bytes"])
        exp = bytes.fromhex(pt["expect_bytes"])
        assert img[off:off + len(raw)] == exp, pt["name"]
        img[off:off + len(raw)] = raw
    return bytes(img)


def _loader_sys_addrs(forged: bytes) -> set[int]:
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    text = forged[0x200 + CAVE_BIN:0x200 + CAVE_BIN + 880]
    out = set()
    for ins in md.disasm(text, ALIAS + CAVE_BIN):
        if ins.mnemonic in ("dc", "dsb", "dmb", "isb", "tlbi", "ic"):
            out.add(ins.address)
    return out


def _tcr_mrs_addr(forged: bytes) -> int:
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    text = forged[0x200 + CAVE_BIN:0x200 + CAVE_BIN + 880]
    for ins in md.disasm(text, ALIAS + CAVE_BIN):
        if ins.mnemonic == "mrs" and "tcr_el1" in ins.op_str:
            return ins.address
    raise RuntimeError("mrs tcr_el1 not found in loader")


def _small_body(w0: int = 0x42) -> bytes:
    ks = Ks(KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN)
    enc, _ = ks.asm(f"movz w0, #{w0}\nret", 0)
    return bytes(enc)


def run_case(
    forged: bytes,
    *,
    policy: bytes | None,
    sltx_pkg: bytes | None,
    memalign_fail: bool = False,
    page_table: str = "valid",
    slot_body: bytes | None = None,
):
    sys_addrs = _loader_sys_addrs(forged)
    tcr_addr = _tcr_mrs_addr(forged)

    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(PT_VA, PT_SIZE)
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))

    for addr in (STUB_DRV_VIDEO_INIT, STUB_BIO_OPEN, STUB_BIO_READ, STUB_BIO_CLOSE, STUB_MEMALIGN):
        uc.mem_write(ALIAS + addr, b"\xc0\x03\x5f\xd6")  # ret

    # Synthesize TTBR1_EL1 page tables for the arena VA.
    if page_table in ("valid", "block"):
        for lvl in range(3):
            idx = (ARENA_VA >> SHIFTS[lvl]) & 0x1FF
            nxt = (PT_PHYS + (lvl + 1) * 0x1000) | 3
            uc.mem_write(PT_VA + lvl * 0x1000 + idx * 8, struct.pack("<Q", nxt))
        if page_table == "block":
            l2_idx = (ARENA_VA >> SHIFTS[2]) & 0x1FF
            uc.mem_write(PT_VA + 2 * 0x1000 + l2_idx * 8, struct.pack("<Q", BLOCK_BEFORE))
        else:
            for k in range(PT_PAGES):
                idx = ((ARENA_VA >> 12) + k) & 0x1FF
                uc.mem_write(PT_VA + 3 * 0x1000 + idx * 8, struct.pack("<Q", PAGE_BEFORE))
    elif page_table == "invalid":
        pass  # all-zero L0 entry -> type 0 -> loader must fail closed
    else:
        raise ValueError(page_table)
    uc.reg_write(UC_ARM64_REG_TTBR1_EL1, TTBR1_VAL)

    part = bytearray(PART_SIZE)
    if policy is not None:
        part[0xBF0000:0xBF0000 + len(policy)] = policy
    if sltx_pkg is not None:
        part[0xB00000:0xB00000 + len(sltx_pkg)] = sltx_pkg

    st = {
        "drv": 0, "open": 0, "read": 0, "close": 0, "memalign": 0,
        "slot": 0, "slot_args": None, "returned": False,
    }

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ARENA_VA and st["slot"] == 0 and slot_body is not None:
            st["slot"] = 1
            st["slot_args"] = (
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
            )
            return
        if address in sys_addrs or address == tcr_addr:
            if address == tcr_addr:
                uc.reg_write(UC_ARM64_REG_X2, TCR_VAL)
            uc.reg_write(UC_ARM64_REG_PC, address + 4)
            return
        if address == ALIAS + STUB_DRV_VIDEO_INIT:
            st["drv"] += 1
            uc.reg_write(UC_ARM64_REG_X0, DRV_RET)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_OPEN:
            st["open"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 1)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_READ:
            st["read"] += 1
            x0 = uc.reg_read(UC_ARM64_REG_X0)
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            x2 = uc.reg_read(UC_ARM64_REG_X2)
            x3 = uc.reg_read(UC_ARM64_REG_X3)
            if x0 != 1 or x2 + x3 > PART_SIZE:
                uc.reg_write(UC_ARM64_REG_X0, 0)
            else:
                uc.mem_write(x1, bytes(part[x2:x2 + x3]))
                uc.reg_write(UC_ARM64_REG_X0, x3)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_CLOSE:
            st["close"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_MEMALIGN:
            st["memalign"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 0 if memalign_fail else ARENA_VA)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    sp = STACK_VA + STACK_SIZE - 0x1000
    uc.reg_write(UC_ARM64_REG_SP, sp)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    try:
        uc.emu_start(ALIAS + CAVE_BIN, 0, timeout=0, count=2000000)
    except Exception as exc:
        raise RuntimeError(f"unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    ui = bytes(uc.mem_read(ALIAS + UI_STATE_BIN, 0x40))
    loaded = struct.unpack_from("<I", ui, 0x00)[0]
    ui_slot_base = struct.unpack_from("<Q", ui, 0x20)[0]
    ui_slot_entry = struct.unpack_from("<Q", ui, 0x28)[0]
    ui_slot_len = struct.unpack_from("<I", ui, 0x30)[0]
    ui_flags = struct.unpack_from("<I", ui, 0x34)[0]
    block = None
    pages = None
    if page_table == "block":
        l2_idx = (ARENA_VA >> SHIFTS[2]) & 0x1FF
        block = struct.unpack_from("<Q", uc.mem_read(PT_VA + 2 * 0x1000 + l2_idx * 8, 8))[0]
    elif page_table == "valid":
        pages = []
        for k in range(PT_PAGES):
            idx = ((ARENA_VA >> 12) + k) & 0x1FF
            pages.append(struct.unpack_from("<Q", uc.mem_read(PT_VA + 3 * 0x1000 + idx * 8, 8))[0])
    x0 = uc.reg_read(UC_ARM64_REG_X0)
    return st, {
        "loaded": loaded,
        "slot_base": ui_slot_base,
        "slot_entry": ui_slot_entry,
        "slot_len": ui_slot_len,
        "flags": ui_flags,
        "block": block,
        "pages": pages,
        "x0": x0,
        "returned": st["returned"],
        "pc": uc.reg_read(UC_ARM64_REG_PC),
        "drv": st["drv"],
        "memalign": st["memalign"],
    }


def run_tick_wait_sequence(forged: bytes, *, loaded: int, results: list[int], slot_base: int = ARENA_VA, key_results: list[int] | None = None):
    """Run the USB-recv wait wrapper with a scripted event_wait return sequence."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    uc.mem_write(ALIAS + STUB_EVENT_WAIT, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + STUB_KEY_PRESSED, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + WDT_PET_BIN, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + PWR_SEQ_BIN, bytes(8))  # pwr_seq + prev (0x1BA2A4/0x1BA2A8)

    body = _small_body(0x42)
    uc.mem_write(ARENA_VA, body)
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, slot_base)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, len(body))
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))

    st = {
        "wait": 0, "wait_args": [], "idx": 0, "slot": 0, "slot_args": [],
        "returned": False, "key_calls": [], "key_idx": 0, "wdt_pet": 0,
    }

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_EVENT_WAIT:
            st["wait"] += 1
            st["wait_args"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
            ))
            idx = st["idx"]
            assert idx < len(results), "event_wait called more than supplied results"
            uc.reg_write(UC_ARM64_REG_X0, results[idx] & 0xFFFFFFFF)
            st["idx"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ARENA_VA:
            st["slot"] += 1
            st["slot_args"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
            ))
            return
        if address == ALIAS + WDT_PET_BIN:
            st["wdt_pet"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_KEY_PRESSED:
            st["key_calls"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            idx = st["key_idx"]
            val = key_results[idx] if key_results is not None and idx < len(key_results) else 0
            st["key_idx"] += 1
            uc.reg_write(UC_ARM64_REG_X0, val)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, EVENT_PTR)
    uc.reg_write(UC_ARM64_REG_X1, 0xFFFFFFFFFFFFFFFF)
    for reg, val in zip((UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                         UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24), REG_GUARD):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + TICK_ENTRY_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"tick wait unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    regs = [uc.reg_read(r) for r in (UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                                     UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24)]
    return {
        **st,
        "x0": uc.reg_read(UC_ARM64_REG_X0),
        "x1": uc.reg_read(UC_ARM64_REG_X1),
        "regs_ok": regs == REG_GUARD,
        "pwr_seq": struct.unpack("<I", bytes(uc.mem_read(ALIAS + PWR_SEQ_BIN, 4)))[0],
        "pwr_prev": struct.unpack("<I", bytes(uc.mem_read(ALIAS + PWR_SEQ_BIN + 4, 4)))[0],
    }


def run_idle_tick_calls(forged: bytes, *, loaded: int, times: list[int],
                       key_results: list[int] | None = None, slot_base: int = ARENA_VA):
    """Run the 0xE4D4 idle-tick hook N times with scripted current_time values."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    for stub in (STUB_CURRENT_TIME, STUB_USB_STATE_FN, STUB_KEY_PRESSED, WDT_PET_BIN):
        uc.mem_write(ALIAS + stub, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + PWR_SEQ_BIN, bytes(8))
    body = _small_body(0)
    uc.mem_write(ARENA_VA, body)
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, slot_base)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, len(body))
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"slot": 0, "slot_args": [], "key_calls": [], "wdt_pet": 0,
          "state": [], "time_idx": 0, "key_idx": 0, "hit_state": False}
    def hook(uc, address, size, _ud):
        if address == ALIAS + STUB_CURRENT_TIME:
            idx = st["time_idx"]
            assert idx < len(times), "current_time called more than supplied times"
            uc.reg_write(UC_ARM64_REG_X0, times[idx])
            st["time_idx"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_USB_STATE_FN:
            st["state"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            st["hit_state"] = True
            uc.emu_stop()
            return
        if address == ARENA_VA:
            st["slot"] += 1
            st["slot_args"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
            ))
            return
        if address == ALIAS + WDT_PET_BIN:
            st["wdt_pet"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_KEY_PRESSED:
            st["key_calls"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            idx = st["key_idx"]
            val = key_results[idx] if key_results is not None and idx < len(key_results) else 0
            st["key_idx"] += 1
            uc.reg_write(UC_ARM64_REG_X0, val)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
    uc.hook_add(UC_HOOK_CODE, hook)
    for _ in times:
        st["hit_state"] = False
        uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
        uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
        uc.emu_start(ALIAS + IDLE_HOOK_BIN, 0, timeout=0, count=100000)
        assert st["hit_state"], "idle hook did not tail-call usb_state_set"
    st["pwr_seq"] = struct.unpack("<I", bytes(uc.mem_read(ALIAS + PWR_SEQ_BIN, 4)))[0]
    st["pwr_prev"] = struct.unpack("<I", bytes(uc.mem_read(ALIAS + PWR_SEQ_BIN + 4, 4)))[0]
    st["last_time"] = struct.unpack("<Q", bytes(uc.mem_read(ALIAS + IDLE_LAST_BIN, 8)))[0]
    return st


def run_logo_case(forged: bytes, *, loaded: int, slot_ret: int, slot_base: int = ARENA_VA):
    """Run the fastboot logo trampoline against a stub stock logo function."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    uc.mem_write(ALIAS + STUB_LOGO_ORIG, bytes.fromhex("c0035fd6"))  # ret

    body = _small_body(slot_ret)
    uc.mem_write(ARENA_VA, body)
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, slot_base)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, len(body))
    ui[0x04:0x20] = bytes([0x5A]) * 0x1C
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))

    st = {"slot": 0, "slot_args": [], "logo": 0, "logo_args": [], "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ARENA_VA:
            st["slot"] += 1
            st["slot_args"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
            ))
            return
        if address == ALIAS + STUB_LOGO_ORIG:
            st["logo"] += 1
            st["logo_args"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_X0, 0x7777)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, 0x54)
    for reg, val in zip((UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                         UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24), REG_GUARD):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + LOGO_ENTRY_BIN, 0, timeout=0, count=100000)
    except Exception as exc:
        raise RuntimeError(f"logo unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    ui_out = bytes(uc.mem_read(ALIAS + UI_STATE_BIN, 0x40))
    regs = [uc.reg_read(r) for r in (UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                                     UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24)]
    return {
        **st,
        "x0": uc.reg_read(UC_ARM64_REG_X0),
        "regs_ok": regs == REG_GUARD,
        "loaded": struct.unpack_from("<I", ui_out, 0x00)[0],
        "menu_zero": ui_out[0x04:0x20] == bytes(0x1C),
        "menu_untouched": ui_out[0x04:0x20] == bytes([0x5A]) * 0x1C,
        "slot_fields": (
            struct.unpack_from("<Q", ui_out, 0x20)[0],
            struct.unpack_from("<Q", ui_out, 0x28)[0],
            struct.unpack_from("<I", ui_out, 0x30)[0],
        ),
    }


def run_dputc_case(
    forged: bytes,
    *,
    loaded: int,
    cb: int,
    data: bytes,
    cb_nonzero_at: int | None = None,
):
    """Run the dputc dispatcher (bin@0x86354 target) with a stub stock write + callback."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(CB_VA, 0x1000)
    uc.mem_write(CB_VA, bytes.fromhex("c0035fd6"))
    uc.mem_map(BUF_VA, 0x1000)
    uc.mem_write(BUF_VA, data)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    uc.mem_write(ALIAS + DPUT_ORIG_BIN, bytes.fromhex("c0035fd6"))

    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x38, cb)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))

    st = {
        "replay": 0, "replay_args": [], "cb_chars": [], "cb_x1": [], "cb_x2": [],
        "cb_lock": [], "returned": False,
    }

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + DPUT_ORIG_BIN:
            st["replay"] += 1
            st["replay_args"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1),
                uc.reg_read(UC_ARM64_REG_X2),
            ))
            uc.reg_write(UC_ARM64_REG_X0, 0x55)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == CB_VA:
            idx = len(st["cb_chars"])
            st["cb_chars"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFF)
            st["cb_x1"].append(uc.reg_read(UC_ARM64_REG_X1))
            st["cb_x2"].append(uc.reg_read(UC_ARM64_REG_X2))
            st["cb_lock"].append(struct.unpack_from("<Q", bytes(uc.mem_read(ALIAS + UI_STATE_BIN + 0x38, 8)))[0])
            ret = 1 if cb_nonzero_at is not None and idx == cb_nonzero_at - 1 else 0
            uc.reg_write(UC_ARM64_REG_X0, ret)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, 0x1111)
    uc.reg_write(UC_ARM64_REG_X1, BUF_VA)
    uc.reg_write(UC_ARM64_REG_X2, len(data))
    guards = [0x1100 + i for i in range(9)]  # x19..x27
    for reg, val in zip((UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                         UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24,
                         UC_ARM64_REG_X25, UC_ARM64_REG_X26, UC_ARM64_REG_X27), guards):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + DPUT_ENTRY_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"dputc unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    ui_out = bytes(uc.mem_read(ALIAS + UI_STATE_BIN, 0x40))
    regs = [uc.reg_read(r) for r in (UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                                     UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24,
                                     UC_ARM64_REG_X25, UC_ARM64_REG_X26, UC_ARM64_REG_X27)]
    return {
        **st,
        "x0": uc.reg_read(UC_ARM64_REG_X0),
        "regs_ok": regs == guards,
        "cb_after": struct.unpack_from("<Q", ui_out, 0x38)[0],
    }


def _read_cstr(uc, addr: int, max_len: int = 64) -> str:
    out = bytearray()
    for i in range(max_len):
        b = bytes(uc.mem_read(addr + i, 1))[0]
        if b == 0:
            break
        out.append(b)
    return out.decode("latin1")


def run_gate_case(forged: bytes, *, policy: bytes | None, write_fail: bool = False, open_fail: bool = False):
    """Emulate the pre-notify gate at 0xD9840 with stubbed bio/crc/notify functions."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    st = {"open": 0, "read": 0, "write": 0, "close": 0, "writes": [],
          "notify_linux": [], "notify_fb": [], "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_BIO_OPEN_LABEL:
            st["open"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 0 if open_fail else 1)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_READ:
            st["read"] += 1
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            x3 = uc.reg_read(UC_ARM64_REG_X3)
            if policy is not None and x3 <= len(policy):
                uc.mem_write(x1, policy[:x3])
                uc.reg_write(UC_ARM64_REG_X0, x3)
            else:
                uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_WRITE:
            st["write"] += 1
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            x3 = uc.reg_read(UC_ARM64_REG_X3)
            st["writes"].append(bytes(uc.mem_read(x1, x3)))
            uc.reg_write(UC_ARM64_REG_X0, 0 if write_fail else x3)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_BIO_CLOSE:
            st["close"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + CRC32_BIN:
            x0 = uc.reg_read(UC_ARM64_REG_X0)
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            v = zlib.crc32(bytes(uc.mem_read(x0, x1))) & 0xFFFFFFFF
            uc.reg_write(UC_ARM64_REG_X0, v)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + NOTIFY_LINUX_BIN:
            st["notify_linux"].append((uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1)))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + NOTIFY_FB_BIN:
            st["notify_fb"].append((uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1)))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, 0x1234)
    uc.reg_write(UC_ARM64_REG_X1, 0x5678)
    guards = [0x2100 + i for i in range(5)]
    for reg, val in zip((UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                         UC_ARM64_REG_X22, UC_ARM64_REG_X23), guards):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + GATE_ENTRY_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"gate unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    regs = [uc.reg_read(r) for r in (UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
                                     UC_ARM64_REG_X22, UC_ARM64_REG_X23)]
    return {**st, "regs_ok": regs == guards}


def run_ticket_case(forged: bytes, *, loaded: int):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, ARENA_VA)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, 4)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"nonrst": [], "slot": [], "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_SET_NONRST2:
            st["nonrst"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ARENA_VA:
            st["slot"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X4) & 0xFFFFFFFF,
            ))
            uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, 2)
    uc.reg_write(UC_ARM64_REG_X19, 0x3210)
    try:
        uc.emu_start(ALIAS + TICKET_ENTRY_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"ticket unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    return {**st, "x19_ok": uc.reg_read(UC_ARM64_REG_X19) == 0x3210}


def run_fbboot_case(forged: bytes, *, loaded: int, slot_ret: int, dl_base: int = 0x12340000, dl_size: int = 0x5000):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    uc.mem_write(ALIAS + WDT_SETLEN_BIN, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + WDT_PET_BIN, bytes.fromhex("c0035fd6"))
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, ARENA_VA)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, 4)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"slot": [], "pair": None, "continue": 0, "fail": [], "returned": False, "wdt_setlen": [], "wdt_pet": 0}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + WDT_SETLEN_BIN:
            st["wdt_setlen"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + WDT_PET_BIN:
            st["wdt_pet"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ARENA_VA:
            x4 = uc.reg_read(UC_ARM64_REG_X4)
            st["pair"] = struct.unpack("<QQ", bytes(uc.mem_read(x4, 16)))
            st["slot"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
                x4,
            ))
            uc.reg_write(UC_ARM64_REG_X0, slot_ret)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + CONTINUE_BIN:
            st["continue"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + FASTBOOT_FAIL_BIN:
            st["fail"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, 0)
    uc.reg_write(UC_ARM64_REG_X1, dl_base)
    uc.reg_write(UC_ARM64_REG_X2, dl_size)
    for reg, val in zip((UC_ARM64_REG_X19, UC_ARM64_REG_X20), (0x4100, 0x4200)):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + FBBOOT_DISP_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"fbboot unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    return {**st, "regs_ok": (uc.reg_read(UC_ARM64_REG_X19), uc.reg_read(UC_ARM64_REG_X20)) == (0x4100, 0x4200)}


def run_fbboot_reg_case(forged: bytes):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(BUF_VA, 0x1000)
    uc.mem_write(BUF_VA, b"orig\x00")
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    st = {"calls": [], "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + FBBOOT_REGISTER_BIN:
            st["calls"].append((
                _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)),
                uc.reg_read(UC_ARM64_REG_X1),
                uc.reg_read(UC_ARM64_REG_X2) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
            ))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, BUF_VA)
    uc.reg_write(UC_ARM64_REG_X1, 0x4141)
    uc.reg_write(UC_ARM64_REG_X2, 1)
    uc.reg_write(UC_ARM64_REG_X3, 1)
    try:
        uc.emu_start(ALIAS + FBBOOT_REG_BIN, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(f"fbboot reg unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    return st


def main() -> int:
    base_path = find_base()
    if base_path is None:
        print("SKIP: MT6991 baseline image not present (local-only test)")
        return 0
    forged = build_forged(base_path.read_bytes())
    prof = load_profile(PROFILE)
    layout = layout_from_profile(prof)

    good_policy = encode_policy(flags=1, active_slot=0, boot_ticket=0)
    noexec_policy = encode_policy(flags=0, active_slot=0, boot_ticket=0)
    bad_policy = bytearray(good_policy)
    bad_policy[-1] ^= 0xFF

    body = _small_body(0x42)
    good_sltx = pack_slot_module(body)
    # Multi-page body: 0x2008 B spans 3 x 4 KiB pages (entry at offset 0).
    body_multi = body + bytes.fromhex("1f2003d5") * ((0x2008 - len(body)) // 4)
    multi_sltx = pack_slot_module(body_multi)
    bad_magic_sltx = bytes.fromhex("0000000000000000") + good_sltx[8:]
    body_crc_bad = bytearray(good_sltx)
    body_crc_bad[0x20] ^= 0xFF  # corrupt body after valid header

    ok = True

    def fail_case(name, pol, sltx, expect_memalign=0):
        nonlocal ok
        st, res = run_case(forged, policy=pol, sltx_pkg=sltx, slot_body=None)
        passed = (
            st["returned"] and st["drv"] == 1 and st["memalign"] == expect_memalign
            and st["slot"] == 0 and res["loaded"] == 2 and res["x0"] == DRV_RET
        )
        detail = (
            f"returned={st['returned']} drv={st['drv']} memalign={st['memalign']} "
            f"slot={st['slot']} loaded={res['loaded']} x0=0x{res['x0']:X}"
        )
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
        ok = ok and passed

    fail_case("no POLICY", None, None)
    fail_case("POLICY bad CRC", bytes(bad_policy), None)
    fail_case("POLICY flags no SLOT_EXEC", noexec_policy, None)
    fail_case("POLICY ok / SLTX bad magic", good_policy, bad_magic_sltx)
    fail_case("POLICY ok / SLTX body CRC bad", good_policy, bytes(body_crc_bad), expect_memalign=1)

    # Accept path (MT6991 shape: 4 KiB L3 pages, multi-page body).
    st, res = run_case(forged, policy=good_policy, sltx_pkg=multi_sltx, slot_body=body_multi)
    want_args = (ARENA_VA, len(body_multi), ALIAS + API_TBL_BIN, 1)
    want_pages = [PAGE_AFTER, PAGE_AFTER, PAGE_AFTER, PAGE_BEFORE]
    passed = (
        st["returned"] and st["drv"] == 1 and st["memalign"] == 1 and st["slot"] == 1
        and st["slot_args"] == want_args
        and res["loaded"] == 1
        and res["slot_base"] == ARENA_VA
        and res["slot_entry"] == ARENA_VA
        and res["slot_len"] == len(body_multi)
        and res["flags"] == 1
        and res["pages"] == want_pages
        and res["x0"] == DRV_RET
    )
    detail = (
        f"slot={st['slot']} args={st['slot_args']} loaded={res['loaded']} "
        f"base=0x{res['slot_base']:X} entry=0x{res['slot_entry']:X} len={res['slot_len']} "
        f"flags={res['flags']} pages={[hex(x) for x in (res['pages'] or [])]} "
        f"x0=0x{res['x0']:X} returned={res['returned']} pc=0x{res['pc']:X} drv={res['drv']} memalign={res['memalign']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] valid POLICY+SLTX -> slot (4K pages): {detail}")
    ok = ok and passed

    # Accept path with a legacy 2 MiB block descriptor (compat check).
    st, res = run_case(
        forged, policy=good_policy, sltx_pkg=good_sltx,
        page_table="block", slot_body=body,
    )
    passed = (
        st["returned"] and st["drv"] == 1 and st["memalign"] == 1 and st["slot"] == 1
        and st["slot_args"] == (ARENA_VA, len(body), ALIAS + API_TBL_BIN, 1)
        and res["loaded"] == 1 and res["block"] == BLOCK_AFTER and res["x0"] == DRV_RET
    )
    detail = (
        f"slot={st['slot']} loaded={res['loaded']} block={hex(res['block'] or 0)} "
        f"x0=0x{res['x0']:X}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] valid POLICY+SLTX -> slot (2M block): {detail}")
    ok = ok and passed

    # Alloc failure -> fail-closed.
    st, res = run_case(forged, policy=good_policy, sltx_pkg=good_sltx, memalign_fail=True, slot_body=body)
    passed = (
        st["returned"] and st["drv"] == 1 and st["memalign"] == 1
        and st["slot"] == 0 and res["loaded"] == 2 and res["x0"] == DRV_RET
    )
    detail = (
        f"returned={st['returned']} memalign={st['memalign']} slot={st['slot']} "
        f"loaded={res['loaded']} x0=0x{res['x0']:X}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] memalign returns 0: {detail}")
    ok = ok and passed

    # Invalid TTBR1 entry -> fail-closed (not an emulator crash).
    st, res = run_case(
        forged, policy=good_policy, sltx_pkg=good_sltx,
        page_table="invalid", slot_body=body,
    )
    passed = (
        st["returned"] and st["drv"] == 1 and st["memalign"] == 1
        and st["slot"] == 0 and res["loaded"] == 2 and res["x0"] == DRV_RET
    )
    detail = (
        f"returned={st['returned']} memalign={st['memalign']} slot={st['slot']} "
        f"loaded={res['loaded']} x0=0x{res['x0']:X}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] TTBR1 invalid entry: {detail}")
    ok = ok and passed

    # ---- Fastboot tick wait wrapper ----------------------------------------------
    want_tick_args = (ARENA_VA, len(_small_body(0x42)), ALIAS + API_TBL_BIN, 3)

    # 9) event already signaled -> no slot call, return 0.
    r = run_tick_wait_sequence(forged, loaded=1, results=[0])
    passed = (
        r["returned"] and r["wait"] == 1 and r["wait_args"] == [(EVENT_PTR, 50)]
        and r["slot"] == 0 and r["x0"] == 0 and r["regs_ok"]
    )
    detail = (
        f"wait={r['wait']} slot={r['slot']} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] tick wait event immediate: {detail}")
    ok = ok and passed

    # 10) two timeouts then event -> two slot ticks, return 0.
    r = run_tick_wait_sequence(forged, loaded=1, results=[-13, -13, 0])
    passed = (
        r["returned"] and r["wait"] == 3 and r["wait_args"] == [(EVENT_PTR, 50)] * 3
        and r["slot"] == 2 and all(a == want_tick_args for a in r["slot_args"])
        and r["x0"] == 0 and r["regs_ok"]
    )
    detail = (
        f"wait={r['wait']} slot={r['slot']} args_ok={all(a == want_tick_args for a in r['slot_args'])} "
        f"x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] tick wait timeout->tick x2: {detail}")
    ok = ok and passed

    # 11) non-timeout error propagates unchanged, no slot call.
    r = run_tick_wait_sequence(forged, loaded=1, results=[-5])
    passed = (
        r["returned"] and r["wait"] == 1 and r["slot"] == 0
        and (r["x0"] & 0xFFFFFFFF) == 0xFFFFFFFB and r["regs_ok"]
    )
    detail = f"wait={r['wait']} slot={r['slot']} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] tick wait error propagate: {detail}")
    ok = ok and passed

    # 12) loaded != 1 -> timeouts keep waiting, no slot call.
    r = run_tick_wait_sequence(forged, loaded=2, results=[-13, 0])
    passed = (
        r["returned"] and r["wait"] == 2 and r["slot"] == 0
        and r["x0"] == 0 and r["regs_ok"]
    )
    detail = f"wait={r['wait']} slot={r['slot']} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] tick wait loaded=2 no dispatch: {detail}")
    ok = ok and passed

    # 13) hook sites: 0xE534 -> tick entry; 0xA8DC stays stock bl memalign.
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    hook_ins = next(iter(md.disasm(forged[0x200 + 0xE534:0x200 + 0xE538], 0xE534)))
    mem_ins = next(iter(md.disasm(forged[0x200 + 0xA8DC:0x200 + 0xA8E0], 0xA8DC)))
    passed = (
        hook_ins.mnemonic == "bl" and int(hook_ins.op_str.lstrip("#"), 16) == TICK_ENTRY_BIN
        and mem_ins.mnemonic == "bl" and int(mem_ins.op_str.lstrip("#"), 16) == STUB_MEMALIGN
    )
    print(
        f"  [{'PASS' if passed else 'FAIL'}] tick hooks: E534 -> {hook_ins.op_str}; "
        f"A8DC -> {mem_ins.op_str}"
    )
    ok = ok and passed

    # 13b) power-key poll: only 0->1 edges bump pwr_seq; release updates prev.
    r = run_tick_wait_sequence(forged, loaded=1, results=[-13, -13, -13, -13, 0], key_results=[1, 1, 0, 1])
    passed = (
        r["returned"] and r["slot"] == 4 and r["key_calls"] == [2, 2, 2, 2]
        and r["pwr_seq"] == 2 and r["pwr_prev"] == 1 and r["regs_ok"]
        and r["wdt_pet"] == 4
    )
    detail = f"keys={r['key_calls']} pwr_seq={r['pwr_seq']} prev={r['pwr_prev']} slot={r['slot']} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] tick power-key edge counter: {detail}")
    ok = ok and passed

    # 13c) loaded!=1 -> no power polling and no pwr_seq increment.
    r = run_tick_wait_sequence(forged, loaded=2, results=[-13, 0], key_results=[1])
    passed = (
        r["returned"] and r["slot"] == 0 and r["key_calls"] == []
        and r["pwr_seq"] == 0 and r["regs_ok"]
    )
    detail = f"keys={r['key_calls']} pwr_seq={r['pwr_seq']} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] tick loaded=2 no power poll: {detail}")
    ok = ok and passed

    # 13d) no-host idle path: 50 ms throttle dispatches tick, replays state=3.
    r = run_idle_tick_calls(forged, loaded=1, times=[1000, 1020, 1050, 1070], key_results=[1, 0])
    want_idle_args = (ARENA_VA, len(_small_body(0)), ALIAS + API_TBL_BIN, 3)
    passed = (
        r["slot"] == 2 and all(a == want_idle_args for a in r["slot_args"])
        and r["wdt_pet"] == 2 and r["key_calls"] == [2, 2]
        and r["pwr_seq"] == 1 and r["last_time"] == 1050
        and r["state"] == [3, 3, 3, 3]
    )
    detail = (
        f"slot={r['slot']} wdt={r['wdt_pet']} keys={r['key_calls']} "
        f"pwr_seq={r['pwr_seq']} last={r['last_time']} state={r['state']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] idle tick throttle/no-host: {detail}")
    ok = ok and passed

    # 13e) idle path loaded!=1: WDT still petted, no key poll, no slot tick.
    r = run_idle_tick_calls(forged, loaded=2, times=[100, 150])
    passed = (
        r["slot"] == 0 and r["key_calls"] == [] and r["wdt_pet"] == 2
        and r["last_time"] == 150 and r["state"] == [3, 3]
    )
    detail = f"slot={r['slot']} wdt={r['wdt_pet']} keys={r['key_calls']} last={r['last_time']} state={r['state']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] idle tick loaded=2: {detail}")
    ok = ok and passed

    # 13f) idle hook site: 0xE4D4 -> idle entry; tail cave populated; timestamp zero.
    idle_ins = next(iter(md.disasm(forged[0x200 + FASTBOOT_USB_RECV_DOOR_BIN:0x200 + FASTBOOT_USB_RECV_DOOR_BIN + 4], FASTBOOT_USB_RECV_DOOR_BIN)))
    tail_code = forged[0x200 + IDLE_TICK_BIN:0x200 + IDLE_HOOK_BIN]
    last_zero = forged[0x200 + IDLE_LAST_BIN:0x200 + IDLE_LAST_BIN + 8] == bytes(8)
    page_split = IDLE_HOOK_BIN < 0x100000 and IDLE_LAST_BIN >= 0x100000
    passed = (
        idle_ins.mnemonic == "bl" and int(idle_ins.op_str.lstrip("#"), 16) == IDLE_HOOK_BIN
        and any(tail_code) and last_zero and page_split
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] idle tick hook site: {idle_ins.mnemonic} {idle_ins.op_str}; last_zero={last_zero}; page_split={page_split}")
    ok = ok and passed


    # ---- Fastboot logo trampoline ------------------------------------------------
    want_logo_args = (ARENA_VA, len(_small_body(1)), ALIAS + API_TBL_BIN, 2)

    # 14) loaded=1, slot returns 1 -> skip stock logo.
    r = run_logo_case(forged, loaded=1, slot_ret=1)
    passed = (
        r["returned"] and r["slot"] == 1 and r["slot_args"] == [want_logo_args]
        and r["logo"] == 0 and r["regs_ok"] and r["menu_zero"]
        and r["loaded"] == 1
        and r["slot_fields"] == (ARENA_VA, ARENA_VA, len(_small_body(1)))
    )
    detail = (
        f"slot={r['slot']} logo={r['logo']} menu_zero={r['menu_zero']} "
        f"loaded={r['loaded']} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] logo slot takes over: {detail}")
    ok = ok and passed

    # 15) loaded=1, slot returns 0 -> fallback with original w0.
    r = run_logo_case(forged, loaded=1, slot_ret=0)
    passed = (
        r["returned"] and r["slot"] == 1 and r["logo"] == 1
        and r["logo_args"] == [0x54] and r["regs_ok"] and r["menu_zero"]
        and r["x0"] == 0x7777
    )
    detail = (
        f"slot={r['slot']} logo={r['logo']} logo_args={r['logo_args']} "
        f"x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] logo slot returns 0 fallback: {detail}")
    ok = ok and passed

    # 16) loaded=2 -> stock logo only, menu fields untouched.
    r = run_logo_case(forged, loaded=2, slot_ret=1)
    passed = (
        r["returned"] and r["slot"] == 0 and r["logo"] == 1
        and r["logo_args"] == [0x54] and r["regs_ok"] and r["menu_untouched"]
        and r["x0"] == 0x7777
    )
    detail = (
        f"slot={r['slot']} logo={r['logo']} logo_args={r['logo_args']} "
        f"menu_untouched={r['menu_untouched']} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] logo loaded=2 stock fallback: {detail}")
    ok = ok and passed

    # 17) logo hook byte check.
    lhook = next(iter(md.disasm(forged[0x200 + 0x6413C:0x200 + 0x64140], 0x6413C)))
    passed = lhook.mnemonic == "bl" and int(lhook.op_str.lstrip("#"), 16) == LOGO_ENTRY_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] logo hook site: {lhook.mnemonic} {lhook.op_str}")
    ok = ok and passed

    # ---- dputc dispatcher ---------------------------------------------------------
    want_replay = (0x1111, BUF_VA, 5)
    # 17) loaded!=1 -> replay only, callback stays armed but never called.
    r = run_dputc_case(forged, loaded=2, cb=CB_VA, data=b"hello")
    passed = (
        r["returned"] and r["replay"] == 1 and r["replay_args"] == [want_replay]
        and r["cb_chars"] == [] and r["cb_after"] == CB_VA
        and r["x0"] == 0x55 and r["regs_ok"]
    )
    detail = f"replay={r['replay']} cb={len(r['cb_chars'])} cb_after=0x{r['cb_after']:X} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc loaded!=1 replay only: {detail}")
    ok = ok and passed

    # 18) loaded=1, cb=0 -> replay only, no callback.
    r = run_dputc_case(forged, loaded=1, cb=0, data=b"hello")
    passed = (
        r["returned"] and r["replay"] == 1 and r["cb_chars"] == []
        and r["cb_after"] == 0 and r["x0"] == 0x55 and r["regs_ok"]
    )
    detail = f"replay={r['replay']} cb={len(r['cb_chars'])} cb_after=0x{r['cb_after']:X} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc cb=0 passthrough: {detail}")
    ok = ok and passed

    # 19) loaded=1, cb!=0 -> per-byte callback + re-entrancy lock + restore.
    r = run_dputc_case(forged, loaded=1, cb=CB_VA, data=b"AB\n")
    passed = (
        r["returned"] and r["replay"] == 1 and r["replay_args"] == [(0x1111, BUF_VA, 3)]
        and r["cb_chars"] == [0x41, 0x42, 0x0A]
        and all(x == ALIAS + UI_STATE_BIN for x in r["cb_x1"])
        and all(x == ALIAS + API_TBL_BIN for x in r["cb_x2"])
        and r["cb_lock"] == [0, 0, 0]
        and r["cb_after"] == CB_VA and r["x0"] == 0x55 and r["regs_ok"]
    )
    detail = (
        f"replay={r['replay']} chars={r['cb_chars']} lock={r['cb_lock']} "
        f"cb_after=0x{r['cb_after']:X} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc per-byte callback+lock+restore: {detail}")
    ok = ok and passed

    # 20) callback non-zero -> self-disarm, replay still happens.
    r = run_dputc_case(forged, loaded=1, cb=CB_VA, data=b"xyz", cb_nonzero_at=2)
    passed = (
        r["returned"] and r["replay"] == 1 and r["cb_chars"] == [0x78, 0x79]
        and r["cb_lock"] == [0, 0] and r["cb_after"] == 0
        and r["x0"] == 0x55 and r["regs_ok"]
    )
    detail = f"replay={r['replay']} chars={r['cb_chars']} cb_after=0x{r['cb_after']:X} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc cb non-zero self-disarm: {detail}")
    ok = ok and passed

    # 21) len==0 -> no callback, cb restored.
    r = run_dputc_case(forged, loaded=1, cb=CB_VA, data=b"")
    passed = (
        r["returned"] and r["replay"] == 1 and r["cb_chars"] == []
        and r["cb_after"] == CB_VA and r["x0"] == 0x55 and r["regs_ok"]
    )
    detail = f"replay={r['replay']} cb={len(r['cb_chars'])} cb_after=0x{r['cb_after']:X} x0=0x{r['x0']:X} regs_ok={r['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc len=0 restore: {detail}")
    ok = ok and passed

    # 22) hook byte + API table entry 0xD8 == dprintf.
    dhook = next(iter(md.disasm(forged[0x200 + 0x86354:0x200 + 0x86358], 0x86354)))
    api_dput = struct.unpack_from("<Q", forged, 0x200 + API_TBL_BIN + 27 * 8)[0]
    api_vdn = struct.unpack_from("<Q", forged, 0x200 + API_TBL_BIN + 26 * 8)[0]
    passed = (
        dhook.mnemonic == "bl" and int(dhook.op_str.lstrip("#"), 16) == DPUT_ENTRY_BIN
        and api_dput == ALIAS + 0x8640C and api_vdn == ALIAS + 0xFF3C
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] dputc hook+API: {dhook.mnemonic} {dhook.op_str}; api[0xD8]=0x{api_dput:X}")
    ok = ok and passed

    # 22b) block-IO API entries must match the stock read/write wrappers.
    def _api_entry(off: int) -> int:
        return struct.unpack_from("<Q", forged, 0x200 + API_TBL_BIN + off)[0]

    api_r = _api_entry(0x18)
    api_w = _api_entry(0x88)
    api_o = _api_entry(0x10)
    api_c = _api_entry(0x20)
    passed = (
        api_r == ALIAS + STUB_BIO_READ and api_w == ALIAS + STUB_BIO_WRITE
        and api_o == ALIAS + STUB_BIO_OPEN_LABEL and api_c == ALIAS + STUB_BIO_CLOSE
    )
    print(
        f"  [{'PASS' if passed else 'FAIL'}] API bio entries: open=0x{api_o:X} read=0x{api_r:X} "
        f"write=0x{api_w:X} close=0x{api_c:X}"
    )
    ok = ok and passed

    # ---- pre-notify gate ---------------------------------------------------------
    AUTO_BOOT = 1 << 1
    auto_pol = encode_policy(flags=DEFAULT_POLICY_FLAGS | AUTO_BOOT, active_slot=0, boot_ticket=0)

    # 23) POLICY valid + AUTO_BOOT -> allow boot, notify args preserved.
    g = run_gate_case(forged, policy=auto_pol)
    passed = (
        g["returned"] and g["notify_linux"] == [(0x1234, 0x5678)] and g["notify_fb"] == []
        and g["write"] == 0 and g["open"] == 1 and g["read"] == 1 and g["close"] == 1
        and g["regs_ok"]
    )
    detail = f"allow={bool(g['notify_linux'])} fb={bool(g['notify_fb'])} write={g['write']} regs_ok={g['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate AUTO_BOOT allow: {detail}")
    ok = ok and passed

    # 24) POLICY valid, no AUTO_BOOT, ticket=0 -> enter fastboot.
    g = run_gate_case(forged, policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=0))
    passed = (
        g["returned"] and g["notify_linux"] == [] and len(g["notify_fb"]) == 1
        and g["write"] == 0 and g["regs_ok"]
    )
    detail = f"allow={bool(g['notify_linux'])} fb={bool(g['notify_fb'])} regs_ok={g['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate no AUTO_BOOT -> fastboot: {detail}")
    ok = ok and passed

    # 25) ticket=1 -> consumed to 0, CRC recomputed, persisted, allow boot.
    g = run_gate_case(forged, policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=1))
    bad_w = (
        g["write"] != 1 or not g["writes"]
        or struct.unpack_from("<I", g["writes"][0], 0x10)[0] != 0
        or (zlib.crc32(g["writes"][0][:28]) & 0xFFFFFFFF) != struct.unpack_from("<I", g["writes"][0], 0x1C)[0]
    )
    passed = (
        g["returned"] and g["notify_linux"] == [(0x1234, 0x5678)] and g["notify_fb"] == []
        and not bad_w and g["regs_ok"]
    )
    detail = f"write={g['write']} ticket_after={struct.unpack_from('<I', g['writes'][0], 0x10)[0] if g['writes'] else -1} allow={bool(g['notify_linux'])}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate ticket consume+persist: {detail}")
    ok = ok and passed

    # 26) ticket=2 -> decremented to 1 and allow boot.
    g = run_gate_case(forged, policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=2))
    passed = (
        g["returned"] and g["writes"] and struct.unpack_from("<I", g["writes"][0], 0x10)[0] == 1
        and g["notify_linux"] == [(0x1234, 0x5678)] and g["regs_ok"]
    )
    detail = f"ticket_after={struct.unpack_from('<I', g['writes'][0], 0x10)[0] if g['writes'] else -1} allow={bool(g['notify_linux'])}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate ticket decrement: {detail}")
    ok = ok and passed

    # 27) invalid POLICY magic -> enter fastboot.
    bad_magic_pol = bytearray(auto_pol)
    bad_magic_pol[0] ^= 0xFF
    g = run_gate_case(forged, policy=bytes(bad_magic_pol))
    passed = g["returned"] and g["notify_linux"] == [] and len(g["notify_fb"]) == 1 and g["write"] == 0 and g["regs_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] gate invalid POLICY -> fastboot: fb={bool(g['notify_fb'])} allow={bool(g['notify_linux'])}")
    ok = ok and passed

    # 28) ticket write failure -> fail-closed fastboot.
    g = run_gate_case(forged, policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=1), write_fail=True)
    passed = g["returned"] and g["write"] == 1 and g["notify_linux"] == [] and len(g["notify_fb"]) == 1 and g["regs_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] gate ticket write fail -> fastboot: write={g['write']} fb={bool(g['notify_fb'])}")
    ok = ok and passed

    # 29) POLICY read/open failure -> fastboot.
    g = run_gate_case(forged, policy=None, open_fail=True)
    passed = g["returned"] and g["notify_linux"] == [] and len(g["notify_fb"]) == 1 and g["regs_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] gate open failure -> fastboot: fb={bool(g['notify_fb'])}")
    ok = ok and passed

    # 30) gate hook site.
    ghook = next(iter(md.disasm(forged[0x200 + GATE_HOOK_BIN:0x200 + GATE_HOOK_BIN + 4], GATE_HOOK_BIN)))
    passed = ghook.mnemonic == "bl" and int(ghook.op_str.lstrip("#"), 16) == GATE_ENTRY_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] gate hook site: {ghook.mnemonic} {ghook.op_str}")
    ok = ok and passed

    # ---- reboot ticket dispatcher ------------------------------------------------
    # 31) loaded=1 -> set_nonrst2(2) replayed + EVT_ISSUE_TICKET slot call.
    t = run_ticket_case(forged, loaded=1)
    want_ticket = (ARENA_VA, 4, ALIAS + API_TBL_BIN, 6, 2)
    passed = (
        t["returned"] and t["nonrst"] == [2] and t["slot"] == [want_ticket] and t["x19_ok"]
    )
    detail = f"nonrst={t['nonrst']} slot={t['slot']} x19_ok={t['x19_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] reboot ticket dispatcher: {detail}")
    ok = ok and passed

    # 32) loaded=2 -> set_nonrst2(2) still runs, no slot call.
    t = run_ticket_case(forged, loaded=2)
    passed = t["returned"] and t["nonrst"] == [2] and t["slot"] == [] and t["x19_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] reboot ticket loaded=2 passthrough: nonrst={t['nonrst']} slot={t['slot']}")
    ok = ok and passed

    # 33) ticket hook site.
    thook = next(iter(md.disasm(forged[0x200 + TICKET_HOOK_BIN:0x200 + TICKET_HOOK_BIN + 4], TICKET_HOOK_BIN)))
    passed = thook.mnemonic == "bl" and int(thook.op_str.lstrip("#"), 16) == TICKET_ENTRY_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] ticket hook site: {thook.mnemonic} {thook.op_str}")
    ok = ok and passed

    # ---- fastboot boot registration + dispatch -----------------------------------
    # 34) loaded=1 + slot success -> EVT_FASTBOOT_BOOT with pair, then continue.
    f = run_fbboot_case(forged, loaded=1, slot_ret=1)
    want_fb = (ARENA_VA, 4, ALIAS + API_TBL_BIN, 5)
    passed = (
        f["returned"] and len(f["slot"]) == 1 and f["slot"][0][:4] == want_fb
        and f["pair"] == (0x12340000, 0x5000) and f["continue"] == 1 and f["fail"] == []
        and f["wdt_setlen"] == [0x78] and f["wdt_pet"] >= 1
        and f["regs_ok"]
    )
    detail = f"slot={f['slot']} pair={f['pair']} continue={f['continue']} fail={f['fail']} wdt={f['wdt_setlen']}/{f['wdt_pet']} regs_ok={f['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot dispatch success: {detail}")
    ok = ok and passed

    # 35) slot rejects -> fastboot_fail('bad'), no continue.
    f = run_fbboot_case(forged, loaded=1, slot_ret=0)
    passed = (
        f["returned"] and len(f["slot"]) == 1 and f["fail"] == ["bad"]
        and f["continue"] == 0 and f["regs_ok"]
    )
    detail = f"slot={len(f['slot'])} fail={f['fail']} continue={f['continue']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot dispatch fail-closed: {detail}")
    ok = ok and passed

    # 36) loaded!=1 -> fastboot_fail('bad'), no slot call.
    f = run_fbboot_case(forged, loaded=2, slot_ret=1)
    passed = f["returned"] and f["slot"] == [] and f["fail"] == ["bad"] and f["continue"] == 0 and f["regs_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot loaded=2 fail-closed: fail={f['fail']} slot={len(f['slot'])}")
    ok = ok and passed

    # 37) fastboot_register trampoline: replay original + register 'boot' + 'fetch'.
    r = run_fbboot_reg_case(forged)
    want0 = ("orig", 0x4141, 1, 1)
    want1 = ("boot", ALIAS + FBBOOT_DISP_BIN, 1, 0)
    want2 = ("fetch:", ALIAS + FETCH_ENTRY_BIN, 1, 0)
    passed = r["returned"] and r["calls"] == [want0, want1, want2]
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot register trampoline: calls={r['calls']}")
    ok = ok and passed

    # 38) fastboot boot hook site.
    fhook = next(iter(md.disasm(forged[0x200 + FBBOOT_REG_HOOK_BIN:0x200 + FBBOOT_REG_HOOK_BIN + 4], FBBOOT_REG_HOOK_BIN)))
    passed = fhook.mnemonic == "bl" and int(fhook.op_str.lstrip("#"), 16) == FBBOOT_REG_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot hook site: {fhook.mnemonic} {fhook.op_str}")
    ok = ok and passed

    # 38b) indirect fastboot boot handler must begin with a BTI C landing pad.
    first = next(iter(md.disasm(forged[0x200 + FBBOOT_DISP_BIN:0x200 + FBBOOT_DISP_BIN + 4], FBBOOT_DISP_BIN)))
    passed = first.mnemonic == "bti" and first.op_str == "c"
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot BTI landing pad: {first.mnemonic} {first.op_str}")
    ok = ok and passed

    # 39) MT6991 fastboot-boot bdev hook slots: read=+0x70, read_block=+0x78.
    bdev = bdev_layout_from_profile(prof)
    fb_stage = fastboot_stage_layout_from_profile(prof)
    pro_body = build_fbui_pro_module(
        symbols=FbuiProSymbols.from_profile(PROFILE),
        policy_off=layout.policy_off,
        bdev_layout=bdev,
        mblock_align=fb_stage.mblock_align,
    )
    ks = Ks(KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN)
    enc_r, _ = ks.asm("stp x24, x25, [x0, #0x70]", 0)
    enc_old, _ = ks.asm("stp x24, x25, [x0, #0x68]", 0)
    want_r = bytearray()
    for b in enc_r:
        want_r.append(b & 0xFF)
    passed = (
        (bdev.read_off, bdev.read_block_off) == (0x70, 0x78)
        and bytes(want_r) in pro_body
        and bytes(b & 0xFF for b in enc_old) not in pro_body
    )
    print(
        f"  [{'PASS' if passed else 'FAIL'}] MT6991 bdev hook slots: read=0x{bdev.read_off:X} "
        f"read_block=0x{bdev.read_block_off:X} pro_has_0x70={bytes(want_r) in pro_body}"
    )
    ok = ok and passed

    # 40) fastboot boot mblock allocation must be 64 KiB aligned (MT6991 rejects
    # any other size/alignment with "size not align 0x10000").
    seq = "\n".join([
        "add x25, x26, #0x1000",
        "add x25, x25, #0x10000",
        "lsr x25, x25, #16",
        "lsl x25, x25, #16",
        "mov x0, x25",
        "mov x1, #0x10000",
    ])
    enc, _ = ks.asm(seq, 0)
    want = bytes(b & 0xFF for b in enc)
    passed = fb_stage.mblock_align == 0x10000 and want in pro_body
    print(
        f"  [{'PASS' if passed else 'FAIL'}] fastboot boot mblock alloc aligned to 64 KiB ({fb_stage.mblock_align:#x})"
    )
    ok = ok and passed

    print("MT6991 LOADER EMU:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
