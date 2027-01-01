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
 10. two timeouts then event -> slot tick twice, event_wait called with 30 ms each time,
     args = (slot_base, slot_len, &api_tbl, EVT_FASTBOOT_TICK=3), return 0
 11. non-timeout error (-5) -> propagated unchanged, no slot call
 12. loaded=2 -> timeouts still wait, no slot call
 13. hook bytes: 0xE534 branches to tick entry; 0xA8DC remains stock bl memalign

Fastboot logo trampoline (bin@0x6413C -> logo entry):
 14. loaded=1, slot returns 1 -> EVT_FASTBOOT_LOGO (w3=2), stock logo skipped
 15. loaded=1, slot returns 0 -> stock logo called with original w0=0x54
16. loaded=2 -> no slot call, stock logo called with original w0=0x54

SlotUiExt init + VINIT/LOGO wrappers (bin@0x1E10..):
  - VINIT hook -> wrapper -> init -> shared loader; LOGO hook -> wrapper (x4=ext) -> logo entry
  - init fills LXE3 magic/size, lk_a, asset_off, model/SoC strings, and is idempotent
  - tick/logo/banner slot calls carry x4 = UiState + [slot_c].ui_ext_off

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

from core.policy import (
    DEFAULT_POLICY_FLAGS,
    FLAG_FALLBACK_RO,
    FLAG_PRELOADER_RO,
    encode_policy,
)
from core.profile_loader import load_profile
from core.layout import layout_from_profile
from core.slotfmt import pack_slot_module
from core.bdevmap import bdev_layout_from_profile
from core.fbui_pro import build_fbui_pro_module
from core.fastbootcfg import fastboot_stage_layout_from_profile
from core.fbui_pro_parts.symbols import FbuiProSymbols
from core.slot_c_build import slot_c_ui_ext_off_from_profile
from core.mt6991_patches import (
    emit_mt6991_minimal_patches,
    build_mt6991_ramboot_ext,
    ALIAS,
    RAMBOOT_EXT_BIN,
    RAMBOOT_EXT_SIZE,
    TICK_INTERVAL_MS,
    CAVE_BIN,
    API_TBL_BIN,
    TICK_ENTRY_BIN,
    TICK_DISPATCH_BIN,
    TICKER_START_BIN,
    TICKER_ENTRY_BIN,
    TICKER_EVENT_BIN,
    TICKER_STARTED_BIN,
    TICKER_PAUSE_BIN,
    POST_OKAY_DELAY_BIN,
    USB_INIT_PHY_CALL_BIN,
    USB_INIT_PHY_ORIG_BIN,
    THREAD_CREATE_BIN,
    THREAD_PREP_BIN,
    THREAD_RESUME_BIN,
    EVENT_INIT_BIN,
    LOGO_ENTRY_BIN,
    LOGO_EXT_WRAP_BIN,
    VINIT_WRAP_BIN,
    UI_EXT_INIT_BIN,
    VINIT_CALL_BIN,
    LOGO_CALL_BIN,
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
    NOTIFY_BOOT_LINUX_ENTRY_BIN,
    FASTBOOT_CONTINUE_STATE_BIN,
    FASTBOOT_SEND_BIN,
    FASTBOOT_OKAY_BIN,
    FASTBOOT_FAIL_BIN,
    CRC32_BIN,
    WDT_PET_BIN,
    WDT_SETLEN_BIN,
    GUARD_HOOK_BIN,
    GUARD_ENTRY_BIN,
    OEM_STG1_ENTRY_BIN,
    CMD_DOWNLOAD_BIN,
    CMD_FLASH_BIN,
    CMD_ERASE_BIN,
    GUARD_STUB_BIN,
    USB_DOWNLOAD_REG_BIN,
    USB_FLASH_REG_BIN,
    USB_ERASE_REG_BIN,
    USB_EMIT_BIN,
    USB_FLASH_WRAP_BIN,
    USB_ERASE_WRAP_BIN,
    USB_DOWNLOAD_WRAP_BIN,
    BANNER_DISPATCH_BIN,
    USB_READ_CALL_BIN,
    USB_READ_ORIG_BIN,
    USB_READ_PROGRESS_BIN,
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
_UI_EXT_OFF = slot_c_ui_ext_off_from_profile(load_profile(PROFILE))

STUB_DRV_VIDEO_INIT = 0x46890
STUB_BIO_OPEN = 0x84318
STUB_BIO_READ = 0x843AC
STUB_BIO_CLOSE = 0x8429C
STUB_MEMALIGN = 0x8584C
STUB_EVENT_WAIT = 0x15450
STUB_EVENT_INIT = 0x15384
STUB_THREAD_CREATE = 0x1589C
STUB_THREAD_PREP = 0x15AC0
STUB_THREAD_RESUME = 0x158CC
STUB_USB_INIT_PHY = 0x648A4
STUB_LOGO_ORIG = 0x9F690
STUB_SET_NONRST2 = 0x46B10
STUB_KEY_PRESSED = 0x2997C
PWR_SEQ_BIN = 0x1BA2A4
BOOT_REASON_BIN = 0x1DC6D0   # stock get_boot_reason() global (profile boot_reason_ptr)
RC_BASE_BIN = 0x203338       # ram_console {valid+0, wdt_status+4, exp_type+0xC}
CURRENT_TIME_BIN = 0x147D0   # stock current_time() ms tick (profile current_time)
GATE_SLOT_STUB_VA = 0xFFFF0000B7000000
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
        uc.emu_start(ALIAS + VINIT_WRAP_BIN, 0, timeout=0, count=2000000)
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


def run_ticker_start_case(forged: bytes):
    """Run the one-shot ticker start hook twice (create once, then replay only)."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    for stub in (STUB_EVENT_INIT, STUB_THREAD_CREATE, STUB_THREAD_PREP, STUB_THREAD_RESUME, STUB_USB_INIT_PHY):
        uc.mem_write(ALIAS + stub, bytes.fromhex("c0035fd6"))
    snaps = []
    cur = {}
    done = [False]
    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            done[0] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_EVENT_INIT:
            cur["event_init"] = tuple(uc.reg_read(r) & (0xFFFFFFFFFFFFFFFF if r != UC_ARM64_REG_X1 and r != UC_ARM64_REG_X2 else 0xFFFFFFFF) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_THREAD_CREATE:
            x0 = uc.reg_read(UC_ARM64_REG_X0)
            raw = bytes(uc.mem_read(x0, 32))
            name = raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")
            cur["create"] = (name, uc.reg_read(UC_ARM64_REG_X1), uc.reg_read(UC_ARM64_REG_X2),
                             uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF, uc.reg_read(UC_ARM64_REG_X4) & 0xFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_X0, 0xBEEF)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address in (ALIAS + STUB_THREAD_PREP, ALIAS + STUB_THREAD_RESUME):
            key = "prep" if address == ALIAS + STUB_THREAD_PREP else "resume"
            cur[key] = uc.reg_read(UC_ARM64_REG_X0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_USB_INIT_PHY:
            cur["orig"] = cur.get("orig", 0) + 1
            uc.reg_write(UC_ARM64_REG_X0, 0x1234)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
    uc.hook_add(UC_HOOK_CODE, hook)
    for _ in range(2):
        cur = {}
        done[0] = False
        uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
        uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
        uc.emu_start(ALIAS + TICKER_START_BIN, 0, timeout=0, count=100000)
        assert done[0], "ticker start hook did not return through original"
        snaps.append({**cur, "x0": uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF})
    started = struct.unpack("<I", bytes(uc.mem_read(ALIAS + TICKER_STARTED_BIN, 4)))[0]
    return snaps, started


def run_ticker_thread_case(forged: bytes, *, loaded: int, ticks: int = 2, paused: bool = False):
    """Run the ticker thread loop for N event_wait timeouts, then stop."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(ARENA_VA, ARENA_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    for stub in (STUB_EVENT_WAIT, STUB_KEY_PRESSED, WDT_PET_BIN):
        uc.mem_write(ALIAS + stub, bytes.fromhex("c0035fd6"))
    uc.mem_write(ALIAS + PWR_SEQ_BIN, bytes(8))
    if paused:
        uc.mem_write(ALIAS + TICKER_PAUSE_BIN, struct.pack("<I", 1))
    body = _small_body(0)
    uc.mem_write(ARENA_VA, body)
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, ARENA_VA)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, len(body))
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"wait": 0, "wait_args": [], "slot": 0, "slot_args": [], "key_calls": [], "wdt_pet": 0}
    def hook(uc, address, size, _ud):
        if address == ALIAS + STUB_EVENT_WAIT:
            st["wait"] += 1
            st["wait_args"].append((uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF))
            if st["wait"] > ticks:
                uc.emu_stop()
                return
            uc.reg_write(UC_ARM64_REG_X0, 0xFFFFFFF3)  # -13
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ARENA_VA:
            st["slot"] += 1
            st["slot_args"].append((uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                                     uc.reg_read(UC_ARM64_REG_X2), uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
                                     uc.reg_read(UC_ARM64_REG_X4)))
            return
        if address == ALIAS + WDT_PET_BIN:
            st["wdt_pet"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + STUB_KEY_PRESSED:
            st["key_calls"].append(uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_X0, 0)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.emu_start(ALIAS + TICKER_ENTRY_BIN, 0, timeout=0, count=200000)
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
                uc.reg_read(UC_ARM64_REG_X4),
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
        uc.emu_start(ALIAS + LOGO_EXT_WRAP_BIN, 0, timeout=0, count=100000)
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


def run_slot_ui_ext_case(forged: bytes):
    """Run the SlotUiExt init routine and check field/string/idempotence behavior."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    base = ALIAS + UI_STATE_BIN + _UI_EXT_OFF
    uc.mem_write(base, bytes(0x48))
    st = {"returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook)

    def run_once() -> bool:
        st["returned"] = False
        uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
        uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
        uc.emu_start(ALIAS + UI_EXT_INIT_BIN, 0, timeout=0, count=10000)
        return st["returned"]

    def rd32(raw: bytes, off: int) -> int:
        return struct.unpack_from("<I", raw, off)[0]

    def rd64(raw: bytes, off: int) -> int:
        return struct.unpack_from("<Q", raw, off)[0]

    def cstr(ptr: int) -> str:
        return bytes(uc.mem_read(ptr, 64)).split(b"\x00", 1)[0].decode("utf-8", "replace")

    first = run_once()
    raw = bytes(uc.mem_read(base, 0x48))
    info = {
        "returned": first,
        "magic": rd32(raw, 0x00),
        "size": rd32(raw, 0x04),
        "part": cstr(rd64(raw, 0x08)),
        "asset_off": rd32(raw, 0x10),
        "cache": rd64(raw, 0x18),
        "cache_len": rd32(raw, 0x20),
        "asset_state": rd32(raw, 0x24),
        "model": cstr(rd64(raw, 0x28)),
        "soc": cstr(rd64(raw, 0x30)),
        "ui_screen": rd32(raw, 0x38),
        "ui_sub_sel": rd32(raw, 0x3C),
        "ui_flags": rd32(raw, 0x40),
    }
    # A second call must be idempotent and preserve runtime asset state / menu fields.
    uc.mem_write(base + 0x18, struct.pack("<Q", 0x12345678))
    uc.mem_write(base + 0x20, struct.pack("<I", 0x55))
    uc.mem_write(base + 0x24, struct.pack("<I", 1))
    uc.mem_write(base + 0x38, struct.pack("<I", 3))
    uc.mem_write(base + 0x3C, struct.pack("<I", 4))
    uc.mem_write(base + 0x40, struct.pack("<I", 0xFF))
    second = run_once()
    raw2 = bytes(uc.mem_read(base, 0x48))
    info["returned"] = first and second
    info["idem_ok"] = (
        rd64(raw2, 0x18) == 0x12345678
        and rd32(raw2, 0x20) == 0x55
        and rd32(raw2, 0x24) == 1
        and rd32(raw2, 0x38) == 3
        and rd32(raw2, 0x3C) == 4
        and rd32(raw2, 0x40) == 0xFF
    )
    return info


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


def run_gate_case(
    forged: bytes,
    *,
    policy: bytes | None,
    write_fail: bool = False,
    open_fail: bool = False,
    boot_reason: int = 0,
    rc_valid: int = 0,
    wdt_status: int = 0,
    exp_type: int = 0,
    boot_mode: int = 0,
    ui_loaded: int = 0,
):
    """Emulate the pre-notify gate at 0xD9840 with stubbed bio/crc/notify functions."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_write(ALIAS + BOOT_REASON_BIN, struct.pack("<I", boot_reason))
    uc.mem_write(ALIAS + BOOT_REASON_BIN + 4, struct.pack("<I", boot_mode))
    rc = bytearray(0x10)
    rc[0] = rc_valid & 0xFF
    struct.pack_into("<I", rc, 0x04, wdt_status)
    struct.pack_into("<I", rc, 0x0C, exp_type)
    uc.mem_write(ALIAS + RC_BASE_BIN, bytes(rc))
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("000020d4"))
    uc.mem_map(GATE_SLOT_STUB_VA, 0x1000)
    uc.mem_write(GATE_SLOT_STUB_VA, bytes.fromhex("c0035fd6"))
    ui = bytearray(0x40)
    if ui_loaded:
        struct.pack_into("<I", ui, 0x00, ui_loaded)
        struct.pack_into("<Q", ui, 0x20, 0xFFFF0000A0000000)
        struct.pack_into("<Q", ui, 0x28, GATE_SLOT_STUB_VA)
        struct.pack_into("<I", ui, 0x30, 0x1234)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    uc.mem_write(ALIAS + UI_STATE_BIN + _UI_EXT_OFF, bytes(0x48))
    st = {"open": 0, "read": 0, "write": 0, "close": 0, "writes": [],
          "notify_linux": [], "notify_fb": [], "slot_calls": [], "sub_sels": [],
          "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == GATE_SLOT_STUB_VA:
            x4 = uc.reg_read(UC_ARM64_REG_X4)
            st["slot_calls"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
                x4,
            ))
            st["sub_sels"].append(struct.unpack_from("<I", uc.mem_read(x4 + 0x3C, 4))[0])
            uc.reg_write(UC_ARM64_REG_X0, 1)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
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
    ext_sub = struct.unpack_from("<I", uc.mem_read(ALIAS + UI_STATE_BIN + _UI_EXT_OFF + 0x3C, 4))[0]
    return {**st, "regs_ok": regs == guards, "ext_sub_after": ext_sub}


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
    for stub in (FASTBOOT_SEND_BIN, 0x147D0, FASTBOOT_CONTINUE_STATE_BIN):
        uc.mem_write(ALIAS + stub, bytes.fromhex("c0035fd6"))
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, loaded)
    struct.pack_into("<Q", ui, 0x20, ARENA_VA)
    struct.pack_into("<Q", ui, 0x28, ARENA_VA)
    struct.pack_into("<I", ui, 0x30, 4)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"slot": [], "pair": None, "args": None, "ext": None, "continue": 0, "fail": [], "returned": False, "wdt_setlen": [], "wdt_pet": 0,
          "raw_okay": [], "state4": 0, "notify": 0, "time_calls": 0}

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
            st["args"] = struct.unpack("<QQIIQ", bytes(uc.mem_read(x4, 32)))
            ext_ptr = st["args"][4]
            if ext_ptr:
                st["ext"] = bytes(uc.mem_read(ext_ptr, RAMBOOT_EXT_SIZE))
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
        if address == ALIAS + FASTBOOT_SEND_BIN:
            st["raw_okay"].append((_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)), uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + 0x147D0:
            st["time_calls"] += 1
            uc.reg_write(UC_ARM64_REG_X0, 0 if st["time_calls"] == 1 else 100)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + FASTBOOT_CONTINUE_STATE_BIN:
            st["state4"] += 1
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + NOTIFY_BOOT_LINUX_ENTRY_BIN:
            st["notify"] += 1
            st["returned"] = True
            uc.emu_stop()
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


GUARD_ARG_VA = 0xFFFF0000B1000000
GUARD_BDEV_VA = 0xFFFF0000B2000000


def run_guard_case(
    forged: bytes,
    part: str,
    *,
    policy: bytes | None,
    open_ok: bool = True,
    read_ok: bool = True,
    read_len: int = 32,
):
    """Emulate stock 0xD048 + hooked write guard with stubbed bio functions."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(GUARD_ARG_VA, 0x1000)
    uc.mem_write(GUARD_ARG_VA, part.encode("ascii") + b"\x00")
    uc.mem_map(GUARD_BDEV_VA, 0x1000)
    st = {"opens": [], "reads": [], "closes": 0, "returned": False}

    def ret(uc, value: int):
        uc.reg_write(UC_ARM64_REG_X0, value & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_BIO_OPEN:
            st["opens"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, GUARD_BDEV_VA if open_ok else 0)
            return
        if address == ALIAS + STUB_BIO_READ:
            off = uc.reg_read(UC_ARM64_REG_X2)
            n = uc.reg_read(UC_ARM64_REG_X3)
            buf = uc.reg_read(UC_ARM64_REG_X1)
            st["reads"].append((off, n))
            if read_ok and policy is not None:
                uc.mem_write(buf, policy[:n].ljust(n, b"\x00"))
                ret(uc, read_len)
            else:
                ret(uc, 0)
            return
        if address == ALIAS + STUB_BIO_CLOSE:
            st["closes"] += 1
            ret(uc, 0)
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    guard_regs = {
        UC_ARM64_REG_X19: 0xAA19,
        UC_ARM64_REG_X20: 0xBB20,
        UC_ARM64_REG_X21: 0xCC21,
        UC_ARM64_REG_X22: 0xDD22,
    }
    for reg, val in guard_regs.items():
        uc.reg_write(reg, val)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, GUARD_ARG_VA)
    try:
        uc.emu_start(ALIAS + 0xD048, 0, timeout=0, count=300000)
    except Exception as exc:
        raise RuntimeError(f"guard unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    st["w0"] = uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
    st["w1"] = uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF
    st["regs_ok"] = all(uc.reg_read(r) == v for r, v in guard_regs.items())
    st["pc"] = uc.reg_read(UC_ARM64_REG_PC)
    return st


USB_SLOT_STUB_VA = 0xFFFF0000B6000000
USB_PART_VA = 0xFFFF0000B5000000
USB_BUF_VA = 0xFFFF0000B4000000


def _parse_usb_status(raw: bytes) -> dict:
    magic, op, done, total, elapsed, reason = struct.unpack_from("<IIIIII", raw, 0)
    part = raw[0x18:0x30].split(b"\x00", 1)[0].decode("latin1")
    return {
        "magic": magic, "op": op, "done": done, "total": total,
        "elapsed": elapsed, "reason": reason, "part": part,
    }


def run_usb_case(
    forged: bytes,
    kind: str,
    *,
    arg: bytes,
    length: int = 0x1000,
    allow: bool = True,
    reason: int = 0,
    stock_ret: int = 1,
):
    """Emulate MT6991 download/flash/erase wrappers and their EVT_USB_STATUS(8) events."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(USB_SLOT_STUB_VA, 0x1000)
    uc.mem_write(USB_SLOT_STUB_VA, bytes.fromhex("c0035fd6"))
    uc.mem_map(USB_PART_VA, 0x1000)
    uc.mem_write(USB_PART_VA, arg + b"\x00")
    uc.mem_map(USB_BUF_VA, 0x1000)
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, 1)
    struct.pack_into("<Q", ui, 0x20, 0xFFFF0000A0000000)
    struct.pack_into("<Q", ui, 0x28, USB_SLOT_STUB_VA)
    struct.pack_into("<I", ui, 0x30, 0x1234)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {
        "guard": [], "stock": [], "events": [], "clock": 0,
        "returned": False, "kind": kind,
    }

    def ret(uc, value: int):
        uc.reg_write(UC_ARM64_REG_X0, value & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + GUARD_STUB_BIN:
            st["guard"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            uc.reg_write(UC_ARM64_REG_X0, 1 if allow else 0)
            uc.reg_write(UC_ARM64_REG_X1, reason)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + CURRENT_TIME_BIN:
            st["clock"] += 250
            ret(uc, st["clock"])
            return
        if address in (ALIAS + CMD_FLASH_BIN, ALIAS + CMD_ERASE_BIN, ALIAS + CMD_DOWNLOAD_BIN):
            st["stock"].append((
                address - ALIAS,
                _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)),
                uc.reg_read(UC_ARM64_REG_X1),
                uc.reg_read(UC_ARM64_REG_X2) & 0xFFFFFFFF,
            ))
            ret(uc, stock_ret)
            return
        if address == USB_SLOT_STUB_VA:
            args_ptr = uc.reg_read(UC_ARM64_REG_X4)
            raw = bytes(uc.mem_read(args_ptr, 0x30))
            st["events"].append(_parse_usb_status(raw))
            ret(uc, 1)
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, USB_PART_VA)
    uc.reg_write(UC_ARM64_REG_X1, USB_BUF_VA)
    uc.reg_write(UC_ARM64_REG_X2, length)
    entry = {
        "flash": USB_FLASH_WRAP_BIN,
        "erase": USB_ERASE_WRAP_BIN,
        "download": USB_DOWNLOAD_WRAP_BIN,
    }[kind]
    try:
        uc.emu_start(ALIAS + entry, 0, timeout=0, count=200000)
    except Exception as exc:
        raise RuntimeError(
            f"usb {kind} unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}"
        )
    st["w0"] = uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
    return st


def run_usb_progress_case(
    forged: bytes,
    *,
    total: int,
    ui_loaded: int = 1,
    clock_step: int = 250,
    returns: list[int] | None = None,
):
    """Emulate the chunked usb_read progress wrapper with stubbed stock usb_read."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(USB_SLOT_STUB_VA, 0x1000)
    uc.mem_write(USB_SLOT_STUB_VA, bytes.fromhex("c0035fd6"))
    ui = bytearray(0x40)
    if ui_loaded:
        struct.pack_into("<I", ui, 0x00, ui_loaded)
        struct.pack_into("<Q", ui, 0x20, 0xFFFF0000A0000000)
        struct.pack_into("<Q", ui, 0x28, USB_SLOT_STUB_VA)
        struct.pack_into("<I", ui, 0x30, 0x1234)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))
    st = {"calls": [], "events": [], "clock": 0, "returned": False}
    pending = list(returns) if returns is not None else None

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + CURRENT_TIME_BIN:
            st["clock"] += clock_step
            uc.reg_write(UC_ARM64_REG_X0, st["clock"])
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == ALIAS + USB_READ_ORIG_BIN:
            x0 = uc.reg_read(UC_ARM64_REG_X0)
            w1 = uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF
            st["calls"].append((x0, w1))
            ret_val = pending.pop(0) if pending else w1
            uc.reg_write(UC_ARM64_REG_X0, ret_val & 0xFFFFFFFFFFFFFFFF)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return
        if address == USB_SLOT_STUB_VA:
            args_ptr = uc.reg_read(UC_ARM64_REG_X4)
            raw = bytes(uc.mem_read(args_ptr, 0x30))
            st["events"].append(_parse_usb_status(raw))
            uc.reg_write(UC_ARM64_REG_X0, 1)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, USB_BUF_VA)
    uc.reg_write(UC_ARM64_REG_X1, total)
    try:
        uc.emu_start(ALIAS + USB_READ_PROGRESS_BIN, 0, timeout=0, count=300000)
    except Exception as exc:
        raise RuntimeError(
            f"usb progress unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}"
        )
    st["w0"] = uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
    return st


STG1_DL_VA = 0xFFFF0000B4000000
STG1_ARG_VA = 0xFFFF0000B5000000
STG1_SLOT_STUB_VA = 0xFFFF0000B6000000


def run_stg1_case(
    forged: bytes,
    arg: str,
    *,
    payload: bytes | None = None,
    payload_size: int = 0x4000,
    mapping: str = "page",
    slot_ret: int = 1,
):
    """Emulate oem stg1 q/r handler with synthesized TTBR1 tables and payload stub."""
    if payload is None:
        ks = Ks(KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN)
        enc, _ = ks.asm("mov w0, #0\nret", 0)
        payload = b"STG1RUN\x00" + bytes(enc)
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(PT_VA, PT_SIZE)
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(STG1_DL_VA, 0x10000)
    uc.mem_write(STG1_DL_VA, payload.ljust(0x10000, b"\x00"))
    uc.mem_map(STG1_ARG_VA, 0x1000)
    uc.mem_write(STG1_ARG_VA, arg.encode("ascii") + b"\x00")
    uc.mem_map(STG1_SLOT_STUB_VA, 0x1000)
    uc.mem_write(STG1_SLOT_STUB_VA, bytes.fromhex("c0035fd6"))
    ui = bytearray(0x40)
    struct.pack_into("<I", ui, 0x00, 1)
    struct.pack_into("<Q", ui, 0x20, 0xFFFF0000A0000000)
    struct.pack_into("<Q", ui, 0x28, STG1_SLOT_STUB_VA)
    struct.pack_into("<I", ui, 0x30, 0x1234)
    uc.mem_write(ALIAS + UI_STATE_BIN, bytes(ui))

    # Build TTBR1 tables at PT_VA for STG1_DL_VA
    for lvl in range(3):
        idx = (STG1_DL_VA >> SHIFTS[lvl]) & 0x1FF
        nxt = (PT_PHYS + (lvl + 1) * 0x1000) | 3
        uc.mem_write(PT_VA + lvl * 0x1000 + idx * 8, struct.pack("<Q", nxt))
    pte_addr = None
    if mapping == "block":
        l2_idx = (STG1_DL_VA >> SHIFTS[2]) & 0x1FF
        pte_addr = PT_VA + 2 * 0x1000 + l2_idx * 8
        uc.mem_write(pte_addr, struct.pack("<Q", BLOCK_BEFORE))
    elif mapping == "page":
        for k in range(4):
            idx = ((STG1_DL_VA >> 12) + k) & 0x1FF
            uc.mem_write(PT_VA + 3 * 0x1000 + idx * 8, struct.pack("<Q", PAGE_BEFORE))
        l3_idx = (STG1_DL_VA >> 12) & 0x1FF
        pte_addr = PT_VA + 3 * 0x1000 + l3_idx * 8
    else:
        raise ValueError(mapping)
    uc.reg_write(UC_ARM64_REG_TTBR1_EL1, TTBR1_VAL)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    sys_addrs = set()
    tcr_addr = None
    code = forged[0x200 + OEM_STG1_ENTRY_BIN:0x200 + OEM_STG1_ENTRY_BIN + 0x280]
    for ins in md.disasm(code, ALIAS + OEM_STG1_ENTRY_BIN):
        if ins.mnemonic in ("dc", "dsb", "dmb", "isb", "tlbi", "ic"):
            sys_addrs.add(ins.address)
        if ins.mnemonic == "mrs" and "tcr_el1" in ins.op_str:
            tcr_addr = ins.address
    st = {
        "okay": [], "fail": [], "returned": False, "payload_ran": False,
        "pte_running": None, "pte_after": None,
        "slot_calls": [],
    }

    def ret(uc, value: int):
        uc.reg_write(UC_ARM64_REG_X0, value & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            st["pte_after"] = struct.unpack_from(
                "<Q", bytes(uc.mem_read(pte_addr, 8)), 0
            )[0]
            uc.emu_stop()
            return
        if address == STG1_SLOT_STUB_VA:
            st["slot_calls"].append((
                uc.reg_read(UC_ARM64_REG_X0),
                uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X2),
                uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF,
                uc.reg_read(UC_ARM64_REG_X4) & 0xFFFFFFFF,
            ))
            ret(uc, slot_ret)
            return
        if address == ALIAS + FASTBOOT_OKAY_BIN:
            st["okay"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, 0)
            return
        if address == ALIAS + FASTBOOT_FAIL_BIN:
            st["fail"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, 0)
            return
        if address == STG1_DL_VA + 8:
            st["payload_ran"] = True
            st["pte_running"] = struct.unpack_from(
                "<Q", bytes(uc.mem_read(pte_addr, 8)), 0
            )[0]
            return
        if address == tcr_addr:
            uc.reg_write(UC_ARM64_REG_X2, TCR_VAL)
            uc.reg_write(UC_ARM64_REG_PC, address + 4)
            return
        if address in sys_addrs:
            uc.reg_write(UC_ARM64_REG_PC, address + 4)
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, STG1_ARG_VA)
    uc.reg_write(UC_ARM64_REG_X1, STG1_DL_VA)
    uc.reg_write(UC_ARM64_REG_X2, payload_size)
    try:
        uc.emu_start(ALIAS + OEM_STG1_ENTRY_BIN, 0, timeout=0, count=500000)
    except Exception as exc:
        raise RuntimeError(f"stg1 unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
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

    # ---- SlotUiExt init + VINIT/LOGO wrappers -----------------------------------
    ext = run_slot_ui_ext_case(forged)
    passed = (
        ext["returned"] and ext["magic"] == 0x3345584C and ext["size"] == 0x48
        and ext["part"] == "lk_a"
        and ext["model"] == "OnePlus Ace 5 Ultra (PLC110)"
        and ext["soc"] == "MT6991"
        and ext["asset_off"] == layout.asset_off
        and ext["cache"] == 0 and ext["cache_len"] == 0 and ext["asset_state"] == 0
        and ext["ui_screen"] == 0 and ext["ui_sub_sel"] == 0 and ext["ui_flags"] == 0
        and ext["idem_ok"]
    )
    detail = (
        f"magic=0x{ext['magic']:08X} size=0x{ext['size']:X} part={ext['part']} "
        f"model={ext['model']!r} soc={ext['soc']} asset_off=0x{ext['asset_off']:X} "
        f"idem={ext['idem_ok']} returned={ext['returned']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] SlotUiExt init + idempotence: {detail}")
    ok = ok and passed

    md_ext = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    vhook = next(iter(md_ext.disasm(
        forged[0x200 + VINIT_CALL_BIN:0x200 + VINIT_CALL_BIN + 4], VINIT_CALL_BIN)))
    vw = list(md_ext.disasm(
        forged[0x200 + VINIT_WRAP_BIN:0x200 + VINIT_WRAP_BIN + 32], VINIT_WRAP_BIN))
    bl_init = next((i for i in vw if i.mnemonic == "bl"), None)
    br_loader = next((i for i in vw if i.mnemonic == "b"), None)
    passed = (
        vhook.mnemonic == "bl" and int(vhook.op_str.lstrip("#"), 16) == VINIT_WRAP_BIN
        and bl_init is not None and int(bl_init.op_str.lstrip("#"), 16) == UI_EXT_INIT_BIN
        and br_loader is not None and int(br_loader.op_str.lstrip("#"), 16) == CAVE_BIN
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] VINIT SlotUiExt wrapper: hook->{vhook.op_str} bl->{bl_init.op_str if bl_init else None} b->{br_loader.op_str if br_loader else None}")
    ok = ok and passed

    # ---- USB-independent ticker thread -------------------------------------------
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    snaps, started = run_ticker_start_case(forged)
    first, second = snaps
    exp_ev_va = ALIAS + TICKER_EVENT_BIN
    passed = (
        started == 1
        and first.get("event_init") == (exp_ev_va, 0, 1)
        and first.get("create") == ("lk_tick", ALIAS + TICKER_ENTRY_BIN, 0, 0x1f, 0x4000)
        and first.get("prep") == 0xBEEF and first.get("resume") == 0xBEEF
        and first.get("orig") == 1 and first.get("x0") == 0x1234
        and second.get("event_init") is None and second.get("create") is None
        and second.get("prep") is None and second.get("resume") is None
        and second.get("orig") == 1 and second.get("x0") == 0x1234
    )
    detail = (
        f"started={started} first_ev={first.get('event_init')} create={first.get('create')} "
        f"prep={first.get('prep')} resume={first.get('resume')} orig={first.get('orig')}/{second.get('orig')}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] ticker start one-shot: {detail}")
    ok = ok and passed

    r = run_ticker_thread_case(forged, loaded=1, ticks=2)
    want_tick_args = (
        ARENA_VA, len(_small_body(0)), ALIAS + API_TBL_BIN, 3,
        ALIAS + UI_STATE_BIN + _UI_EXT_OFF,
    )
    passed = (
        r["wait"] == 3 and r["wait_args"] == [(exp_ev_va, TICK_INTERVAL_MS)] * 3
        and r["slot"] == 2 and all(a == want_tick_args for a in r["slot_args"])
        and r["wdt_pet"] == 2 and r["key_calls"] == [2, 2]
    )
    detail = (
        f"wait={r['wait']} args_ok={r['wait_args'] == [(exp_ev_va, TICK_INTERVAL_MS)] * 3} "
        f"slot={r['slot']} wdt={r['wdt_pet']} keys={r['key_calls']}"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] ticker thread loop ticks: {detail}")
    ok = ok and passed

    r = run_ticker_thread_case(forged, loaded=2, ticks=2)
    passed = (
        r["wait"] == 3 and r["slot"] == 0 and r["key_calls"] == [] and r["wdt_pet"] == 2
    )
    detail = f"wait={r['wait']} slot={r['slot']} wdt={r['wdt_pet']} keys={r['key_calls']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] ticker thread loaded=2: {detail}")
    ok = ok and passed

    r = run_ticker_thread_case(forged, loaded=1, ticks=2, paused=True)
    passed = (
        r["wait"] == 3 and r["slot"] == 0 and r["key_calls"] == [] and r["wdt_pet"] == 0
    )
    detail = f"wait={r['wait']} slot={r['slot']} wdt={r['wdt_pet']} keys={r['key_calls']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] ticker thread paused: {detail}")
    ok = ok and passed

    # hook sites: 0xE748 -> ticker start; old USB tick paths restored to stock.
    hook_ins = next(iter(md.disasm(forged[0x200 + USB_INIT_PHY_CALL_BIN:0x200 + USB_INIT_PHY_CALL_BIN + 4], USB_INIT_PHY_CALL_BIN)))
    wait_ins = next(iter(md.disasm(forged[0x200 + 0xE534:0x200 + 0xE538], 0xE534)))
    state_ins = next(iter(md.disasm(forged[0x200 + 0xE4D4:0x200 + 0xE4D8], 0xE4D4)))
    bti = forged[0x200 + TICKER_ENTRY_BIN:0x200 + TICKER_ENTRY_BIN + 4] == bytes.fromhex("5f2403d5")
    delay_ins = next(iter(md.disasm(forged[0x200 + 0xBAD4:0x200 + 0xBAD8], 0xBAD4)))
    passed = (
        hook_ins.mnemonic == "bl" and int(hook_ins.op_str.lstrip("#"), 16) == TICKER_START_BIN
        and wait_ins.mnemonic == "bl" and int(wait_ins.op_str.lstrip("#"), 16) == 0x15450
        and state_ins.mnemonic == "bl" and int(state_ins.op_str.lstrip("#"), 16) == 0xA298
        and bti
        and delay_ins.mnemonic == "bl" and int(delay_ins.op_str.lstrip("#"), 16) == POST_OKAY_DELAY_BIN
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] ticker hook site: E748->{hook_ins.op_str}; E534->{wait_ins.op_str}; E4D4->{state_ins.op_str}; bti={bti}; BAD4->{delay_ins.op_str}")
    ok = ok and passed

    # ---- Fastboot logo trampoline ------------------------------------------------ ------------------------------------------------
    want_logo_args = (
        ARENA_VA, len(_small_body(1)), ALIAS + API_TBL_BIN, 2,
        ALIAS + UI_STATE_BIN + _UI_EXT_OFF,
    )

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
    passed = lhook.mnemonic == "bl" and int(lhook.op_str.lstrip("#"), 16) == LOGO_EXT_WRAP_BIN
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

    # 29a) AEE/WDT panic capture: boot_reason==4 + ram_console evidence forces fastboot
    # before any POLICY read, even when AUTO_BOOT is enabled.
    g = run_gate_case(forged, policy=auto_pol, boot_reason=4, rc_valid=1, exp_type=0x1234)
    passed = (
        g["returned"] and g["notify_linux"] == [] and len(g["notify_fb"]) == 1
        and g["open"] == 0 and g["read"] == 0 and g["write"] == 0 and g["regs_ok"]
    )
    detail = f"fb={bool(g['notify_fb'])} open={g['open']} read={g['read']} regs_ok={g['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate AEE panic exp_type -> fastboot: {detail}")
    ok = ok and passed

    g = run_gate_case(forged, policy=auto_pol, boot_reason=4, rc_valid=1, wdt_status=0x5A)
    passed = (
        g["returned"] and g["notify_linux"] == [] and len(g["notify_fb"]) == 1
        and g["open"] == 0 and g["regs_ok"]
    )
    detail = f"fb={bool(g['notify_fb'])} open={g['open']} regs_ok={g['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] gate AEE panic wdt_status -> fastboot: {detail}")
    ok = ok and passed

    # 29b) reason 4 with no ram_console evidence (normal software reboot) is not a panic.
    for label, kwargs in (
        ("rc invalid", {"rc_valid": 0, "exp_type": 0x1234}),
        ("rc clean", {"rc_valid": 1, "exp_type": 0, "wdt_status": 0}),
        ("reason != 4", {"boot_reason": 3, "rc_valid": 1, "exp_type": 0x1234}),
    ):
        g = run_gate_case(forged, policy=auto_pol, boot_reason=kwargs.get("boot_reason", 4),
                          rc_valid=kwargs["rc_valid"], wdt_status=kwargs.get("wdt_status", 0),
                          exp_type=kwargs.get("exp_type", 0))
        passed = (
            g["returned"] and g["notify_linux"] == [(0x1234, 0x5678)] and g["notify_fb"] == []
            and g["open"] == 1 and g["regs_ok"]
        )
        detail = f"allow={bool(g['notify_linux'])} fb={bool(g['notify_fb'])} open={g['open']} regs_ok={g['regs_ok']}"
        print(f"  [{'PASS' if passed else 'FAIL'}] gate reason 4 non-panic ({label}): {detail}")
        ok = ok and passed

    # 29c) EVT_BOOT_BANNER(4) dispatch on gate allow; not on fastboot path.
    g = run_gate_case(forged, policy=auto_pol, ui_loaded=1, boot_mode=2)
    want_banner = (
        0xFFFF0000A0000000, 0x1234, ALIAS + API_TBL_BIN, 4,
        ALIAS + UI_STATE_BIN + _UI_EXT_OFF,
    )
    passed = (
        g["returned"] and g["slot_calls"] == [want_banner]
        and g["sub_sels"] == [2] and g["ext_sub_after"] == 0
        and g["notify_linux"] == [(0x1234, 0x5678)] and g["notify_fb"] == []
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] gate boot banner allow: calls={g['slot_calls']}")
    ok = ok and passed

    g = run_gate_case(
        forged, policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=0),
        ui_loaded=1, boot_mode=2,
    )
    passed = g["returned"] and g["slot_calls"] == [] and len(g["notify_fb"]) == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] gate boot banner skipped on fastboot: calls={g['slot_calls']}")
    ok = ok and passed

    g = run_gate_case(
        forged,
        policy=encode_policy(flags=DEFAULT_POLICY_FLAGS, active_slot=0, boot_ticket=1),
        ui_loaded=1, boot_mode=2,
    )
    passed = (
        g["returned"] and g["slot_calls"] == [want_banner]
        and g["sub_sels"] == [2 | 0x100] and g["ext_sub_after"] == 0
        and g["write"] == 1 and g["notify_linux"] == [(0x1234, 0x5678)]
        and g["notify_fb"] == [] and g["regs_ok"]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] gate ticket banner flag: sub_sels={g['sub_sels']} after={g['ext_sub_after']}")
    ok = ok and passed

    # 30) gate hook site.
    ghook = next(iter(md.disasm(forged[0x200 + GATE_HOOK_BIN:0x200 + GATE_HOOK_BIN + 4], GATE_HOOK_BIN)))
    passed = ghook.mnemonic == "bl" and int(ghook.op_str.lstrip("#"), 16) == GATE_ENTRY_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] gate hook site: {ghook.mnemonic} {ghook.op_str}")
    ok = ok and passed

    # ---- reboot ticket dispatcher ------------------------------------------------
    # 31) loaded=1 -> set_nonrst2(2) replayed + EVT_ISSUE_TICKET slot call.
    t = run_ticket_case(forged, loaded=1)
    want_ticket = (ARENA_VA, 4, ALIAS + API_TBL_BIN, 6, 0)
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
    want_args = (0x12340000, 0x5000, 0x32414246, 0, ALIAS + RAMBOOT_EXT_BIN)
    passed = (
        f["returned"] and len(f["slot"]) == 1 and f["slot"][0][:4] == want_fb
        and f["pair"] == (0x12340000, 0x5000) and f["notify"] == 1 and f["fail"] == []
        and f["args"] == want_args
        and f["ext"] == build_mt6991_ramboot_ext(prof)
        and f["raw_okay"] == [("OKAY", 4)] and f["state4"] == 1
        and f["wdt_setlen"] == [0x78] and f["wdt_pet"] >= 1
        and f["regs_ok"]
    )
    detail = f"slot={f['slot']} args={f['args']} ext_ok={f['ext'] == build_mt6991_ramboot_ext(prof)} notify={f['notify']} okay={f['raw_okay']} state4={f['state4']} fail={f['fail']} wdt={f['wdt_setlen']}/{f['wdt_pet']} regs_ok={f['regs_ok']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot dispatch success: {detail}")
    ok = ok and passed

    # 35) slot rejects -> fastboot_fail('bad'), no continue.
    f = run_fbboot_case(forged, loaded=1, slot_ret=0)
    passed = (
        f["returned"] and len(f["slot"]) == 1 and f["fail"] == ["bad"]
        and f["notify"] == 0 and f["raw_okay"] == [] and f["regs_ok"]
    )
    detail = f"slot={len(f['slot'])} fail={f['fail']} continue={f['continue']}"
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot dispatch fail-closed: {detail}")
    ok = ok and passed

    # 36) loaded!=1 -> fastboot_fail('bad'), no slot call.
    f = run_fbboot_case(forged, loaded=2, slot_ret=1)
    passed = f["returned"] and f["slot"] == [] and f["fail"] == ["bad"] and f["notify"] == 0 and f["raw_okay"] == [] and f["regs_ok"]
    print(f"  [{'PASS' if passed else 'FAIL'}] fastboot boot loaded=2 fail-closed: fail={f['fail']} slot={len(f['slot'])}")
    ok = ok and passed

    # 37) fastboot_register trampoline: replay original + register 'boot' + 'fetch'.
    r = run_fbboot_reg_case(forged)
    want0 = ("orig", 0x4141, 1, 1)
    want1 = ("boot", ALIAS + FBBOOT_DISP_BIN, 1, 0)
    want2 = ("fetch:", ALIAS + FETCH_ENTRY_BIN, 1, 0)
    want3 = ("oem stg1", ALIAS + OEM_STG1_ENTRY_BIN, 1, 0)
    passed = r["returned"] and r["calls"] == [want0, want1, want2, want3]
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

    # 41) write-guard hook + API capability bit
    ghook = next(iter(md.disasm(
        forged[0x200 + GUARD_HOOK_BIN:0x200 + GUARD_HOOK_BIN + 4], GUARD_HOOK_BIN
    )))
    cap = struct.unpack_from("<H", forged, 0x200 + API_TBL_BIN + 6)[0]
    passed = (
        ghook.mnemonic == "b"
        and int(ghook.op_str.lstrip("#"), 16) == GUARD_ENTRY_BIN
        and bool(cap & 1)
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] write guard hook site: {ghook.mnemonic} {ghook.op_str}; CAP_WRITE_GUARD={cap & 1}")
    ok = ok and passed

    # 42..48) write guard policy decisions
    g = run_guard_case(forged, "boot_a", policy=None)
    passed = g["returned"] and g["regs_ok"] and g["w0"] == 1 and g["w1"] == 0 and g["opens"] == []
    print(f"  [{'PASS' if passed else 'FAIL'}] guard allows unprotected partition: w0={g['w0']} reason={g['w1']} opens={g['opens']}")
    ok = ok and passed

    pol_protect = encode_policy(flags=FLAG_FALLBACK_RO | FLAG_PRELOADER_RO)
    g = run_guard_case(forged, "preloader", policy=pol_protect)
    passed = (
        g["returned"] and g["regs_ok"] and g["w0"] == 0 and g["w1"] == 2
        and g["opens"] == ["lk_a"] and g["closes"] == 1
        and g["reads"] == [(0xBF0000, 32)]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] guard blocks preloader: w0={g['w0']} reason={g['w1']} opens={g['opens']} reads={g['reads']}")
    ok = ok and passed

    g = run_guard_case(forged, "lk_b", policy=pol_protect)
    passed = g["returned"] and g["regs_ok"] and g["w0"] == 0 and g["w1"] == 1 and g["opens"] == ["lk_a"]
    print(f"  [{'PASS' if passed else 'FAIL'}] guard blocks fallback lk_b: w0={g['w0']} reason={g['w1']} opens={g['opens']}")
    ok = ok and passed

    g = run_guard_case(forged, "lk_b", policy=encode_policy(flags=0))
    passed = g["returned"] and g["regs_ok"] and g["w0"] == 1 and g["w1"] == 0 and g["opens"] == ["lk_a"] and g["closes"] == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] guard allows fallback when POLICY bit clear: w0={g['w0']} reason={g['w1']}")
    ok = ok and passed

    bad_crc = bytearray(pol_protect)
    bad_crc[0x1C] ^= 0xFF
    g = run_guard_case(forged, "preloader", policy=bytes(bad_crc))
    passed = g["returned"] and g["regs_ok"] and g["w0"] == 0 and g["w1"] == 3 and g["closes"] == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] guard fail-closed on bad POLICY CRC: w0={g['w0']} reason={g['w1']}")
    ok = ok and passed

    g = run_guard_case(forged, "preloader", policy=pol_protect, open_ok=False)
    passed = g["returned"] and g["w0"] == 0 and g["w1"] == 3 and g["opens"] == ["lk_a"] and g["reads"] == []
    print(f"  [{'PASS' if passed else 'FAIL'}] guard fail-closed on bio_open failure: w0={g['w0']} reason={g['w1']}")
    ok = ok and passed

    g = run_guard_case(forged, "preloader", policy=pol_protect, read_len=0)
    passed = g["returned"] and g["w0"] == 0 and g["w1"] == 3 and g["closes"] == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] guard fail-closed on short POLICY read: w0={g['w0']} reason={g['w1']}")
    ok = ok and passed

    # 48a) EVT_USB_STATUS telemetry wrappers: registration ADRs + PAC landing pads.
    hook_ok = True
    for site, want in (
        (USB_DOWNLOAD_REG_BIN, USB_DOWNLOAD_WRAP_BIN),
        (USB_FLASH_REG_BIN, USB_FLASH_WRAP_BIN),
        (USB_ERASE_REG_BIN, USB_ERASE_WRAP_BIN),
    ):
        ins = next(iter(md.disasm(forged[0x200 + site:0x200 + site + 4], site)))
        hook_ok = hook_ok and ins.mnemonic == "adr" and int(ins.op_str.split("#")[1], 16) == want
    pac_ok = all(
        forged[0x200 + off:0x200 + off + 4] == bytes.fromhex("3f2303d5")
        for off in (USB_FLASH_WRAP_BIN, USB_ERASE_WRAP_BIN, USB_DOWNLOAD_WRAP_BIN)
    )
    passed = hook_ok and pac_ok
    print(f"  [{'PASS' if passed else 'FAIL'}] USB telemetry wrappers: adr hooks={hook_ok} paciasp={pac_ok}")
    ok = ok and passed

    # 48b) flash allow: guard -> FLASHING(3) start -> stock -> FLASH_OK(5)
    r = run_usb_case(forged, "flash", arg=b"boot_a", length=0x2000)
    w1 = {"magic": 0x53425355, "op": 3, "done": 0, "total": 0x2000,
          "elapsed": 0, "reason": 0, "part": "boot_a"}
    w2 = {**w1, "op": 5, "done": 0x2000, "elapsed": 250}
    passed = (
        r["returned"] and r["w0"] == 1 and r["guard"] == ["boot_a"]
        and r["events"] == [w1, w2]
        and r["stock"] == [(CMD_FLASH_BIN, "boot_a", USB_BUF_VA, 0x2000)]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB flash allow events: guard={r['guard']} events={r['events']}")
    ok = ok and passed

    # 48c) flash denied: DENIED(6) with reason, stock handler still emits its FAIL.
    r = run_usb_case(forged, "flash", arg=b"preloader", length=0x2000, allow=False, reason=2, stock_ret=0)
    wd = {"magic": 0x53425355, "op": 6, "done": 0, "total": 0x2000,
          "elapsed": 0, "reason": 2, "part": "preloader"}
    passed = (
        r["returned"] and r["w0"] == 0 and r["guard"] == ["preloader"]
        and r["events"] == [wd] and r["stock"][0][0] == CMD_FLASH_BIN
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB flash denied reason: events={r['events']}")
    ok = ok and passed

    # 48d) erase allow: ERASING(4) -> FLASH_OK(5); denied: DENIED(6) reason=1.
    r = run_usb_case(forged, "erase", arg=b"lk_a")
    we1 = {"magic": 0x53425355, "op": 4, "done": 0, "total": 0,
           "elapsed": 0, "reason": 0, "part": "lk_a"}
    we2 = {**we1, "op": 5, "elapsed": 250}
    passed = (
        r["returned"] and r["w0"] == 1 and r["guard"] == ["lk_a"]
        and r["events"] == [we1, we2] and r["stock"][0][0] == CMD_ERASE_BIN
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB erase allow events: events={r['events']}")
    ok = ok and passed

    r = run_usb_case(forged, "erase", arg=b"lk_b", allow=False, reason=1, stock_ret=0)
    we_d = {"magic": 0x53425355, "op": 6, "done": 0, "total": 0,
            "elapsed": 0, "reason": 1, "part": "lk_b"}
    passed = r["returned"] and r["w0"] == 0 and r["events"] == [we_d]
    print(f"  [{'PASS' if passed else 'FAIL'}] USB erase denied reason: events={r['events']}")
    ok = ok and passed

    # 48e) download hex size + start/OK; failure -> ERROR(7) reason=4.
    r = run_usb_case(forged, "download", arg=b"0x1a2b", stock_ret=1)
    wdl1 = {"magic": 0x53425355, "op": 1, "done": 0, "total": 0x1A2B,
            "elapsed": 0, "reason": 0, "part": ""}
    wdl2 = {**wdl1, "op": 2, "done": 0x1A2B, "elapsed": 250}
    passed = (
        r["returned"] and r["w0"] == 1 and r["guard"] == []
        and r["events"] == [wdl1, wdl2]
        and r["stock"][0][0] == CMD_DOWNLOAD_BIN and r["stock"][0][1] == "0x1a2b"
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB download hex+OK: events={r['events']}")
    ok = ok and passed

    r = run_usb_case(forged, "download", arg=b"1000", stock_ret=1)
    passed = r["returned"] and r["events"] and r["events"][0]["total"] == 0x1000
    print(f"  [{'PASS' if passed else 'FAIL'}] USB download no-prefix hex: total={r['events'][0]['total'] if r['events'] else None}")
    ok = ok and passed

    r = run_usb_case(forged, "download", arg=b"0x2000", stock_ret=0)
    werr = {"magic": 0x53425355, "op": 7, "done": 0, "total": 0x2000,
            "elapsed": 250, "reason": 4, "part": ""}
    passed = r["returned"] and r["w0"] == 0 and r["events"][-1] == werr
    print(f"  [{'PASS' if passed else 'FAIL'}] USB download failure ERROR: events={r['events']}")
    ok = ok and passed

    # 48f) usb_read progress hook + chunked/throttled EVT 1 updates.
    uhook = next(iter(md.disasm(
        forged[0x200 + USB_READ_CALL_BIN:0x200 + USB_READ_CALL_BIN + 4], USB_READ_CALL_BIN
    )))
    passed = uhook.mnemonic == "bl" and int(uhook.op_str.lstrip("#"), 16) == USB_READ_PROGRESS_BIN
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read progress hook: {uhook.mnemonic} {uhook.op_str}")
    ok = ok and passed

    r = run_usb_progress_case(forged, total=0x400000)
    ev = {"magic": 0x53425355, "op": 1, "done": 0x200000, "total": 0x400000,
          "elapsed": 250, "reason": 0, "part": ""}
    passed = (
        r["returned"] and r["w0"] == 0x400000
        and r["calls"] == [(USB_BUF_VA, 0x200000), (USB_BUF_VA + 0x200000, 0x200000)]
        and r["events"] == [ev]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read chunk progress: calls={r['calls']} events={r['events']}")
    ok = ok and passed

    r = run_usb_progress_case(forged, total=0x400000, ui_loaded=0)
    passed = (
        r["returned"] and r["w0"] == 0x400000 and r["events"] == []
        and r["calls"] == [(USB_BUF_VA, 0x400000)]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read unloaded passthrough: calls={r['calls']} events={r['events']}")
    ok = ok and passed

    r = run_usb_progress_case(forged, total=0x400000, clock_step=50)
    passed = (
        r["returned"] and r["w0"] == 0x400000 and r["events"] == []
        and len(r["calls"]) == 2
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read progress throttle: events={r['events']} calls={len(r['calls'])}")
    ok = ok and passed

    r = run_usb_progress_case(forged, total=0x400000, returns=[0x1000])
    passed = r["returned"] and r["w0"] == 0x1000 and r["events"] == [] and len(r["calls"]) == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read short read returned: w0=0x{r['w0']:X} events={r['events']}")
    ok = ok and passed

    r = run_usb_progress_case(forged, total=0x400000, returns=[-1])
    passed = r["returned"] and r["w0"] == 0xFFFFFFFF and r["events"] == [] and len(r["calls"]) == 1
    print(f"  [{'PASS' if passed else 'FAIL'}] USB read error propagated: w0=0x{r['w0']:X} events={r['events']}")
    ok = ok and passed

    # 49) oem stg1 handler landing pad and STG1RUN execution
    stg1_bti = forged[0x200 + OEM_STG1_ENTRY_BIN:0x200 + OEM_STG1_ENTRY_BIN + 4] == bytes.fromhex("5f2403d5")
    s = run_stg1_case(forged, "q")
    passed = stg1_bti and s["returned"] and s["okay"] == [""] and s["fail"] == [] and not s["payload_ran"]
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 BTI + query: bti={stg1_bti} okay={s['okay']} fail={s['fail']}")
    ok = ok and passed

    s = run_stg1_case(forged, "r")
    passed = (
        s["returned"] and s["payload_ran"] and s["okay"] == [""] and s["fail"] == []
        and s["pte_running"] == PAGE_AFTER and s["pte_after"] == PAGE_BEFORE
    )
    print(
        f"  [{'PASS' if passed else 'FAIL'}] oem stg1 runs page-mapped STG1RUN: "
        f"pte_running=0x{s['pte_running'] or 0:X} pte_after=0x{s['pte_after'] or 0:X}"
    )
    ok = ok and passed

    s = run_stg1_case(forged, "r", mapping="block")
    passed = (
        s["returned"] and s["payload_ran"] and s["okay"] == [""] and s["fail"] == []
        and s["pte_running"] == BLOCK_AFTER and s["pte_after"] == BLOCK_BEFORE
    )
    print(
        f"  [{'PASS' if passed else 'FAIL'}] oem stg1 runs block-mapped STG1RUN: "
        f"pte_running=0x{s['pte_running'] or 0:X} pte_after=0x{s['pte_after'] or 0:X}"
    )
    ok = ok and passed

    s = run_stg1_case(forged, "r", payload=b"BADMAGIC" + b"\x00" * 0x4000)
    passed = s["returned"] and s["fail"] == ["stg1: bad"] and not s["payload_ran"] and s["pte_after"] == PAGE_BEFORE
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 rejects bad magic: fail={s['fail']}")
    ok = ok and passed

    s = run_stg1_case(forged, "x")
    passed = s["returned"] and s["fail"] == ["stg1: bad"] and not s["payload_ran"]
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 rejects bad argument: fail={s['fail']}")
    ok = ok and passed

    # 50) oem stg1 remote <hex> dispatches EVT_REMOTE_CMD (7) to the resident slot
    s = run_stg1_case(forged, "remote 0x1")
    want_call = (
        0xFFFF0000A0000000, 0x1234, ALIAS + API_TBL_BIN, 7, 1
    )
    passed = (
        s["returned"] and s["okay"] == [""] and s["fail"] == []
        and s["slot_calls"] == [want_call]
    )
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 remote dispatch: calls={s['slot_calls']}")
    ok = ok and passed

    s = run_stg1_case(forged, "remote 0x103")
    passed = s["returned"] and s["slot_calls"] and s["slot_calls"][0][4] == 0x103
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 remote expdb arg: calls={s['slot_calls']}")
    ok = ok and passed

    for arg in ("remote", "remote 0x100000000", "remote xyz"):
        s = run_stg1_case(forged, arg)
        passed = s["returned"] and s["fail"] == ["stg1: bad"] and s["slot_calls"] == []
        print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 remote rejects {arg!r}: fail={s['fail']}")
        ok = ok and passed

    s = run_stg1_case(forged, "remote 0x1", slot_ret=0)
    passed = s["returned"] and s["fail"] == ["stg1: bad"] and s["okay"] == []
    print(f"  [{'PASS' if passed else 'FAIL'}] oem stg1 remote fail propagates: fail={s['fail']}")
    ok = ok and passed

    print("MT6991 LOADER EMU:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
