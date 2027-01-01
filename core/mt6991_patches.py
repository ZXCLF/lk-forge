#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/mt6991_patches.py -- MT6991 (OnePlus Ace 5 Ultra / PLC110) mirror patch set.

Closed-loop A/B scope: early-boot hook (drv_video_init call site) + L1 API table +
resident SLTX loader (4 KiB page-walk mode) + self-contained IEEE CRC32 helper.

Closed-loop C adds the fastboot tick trampoline.  The stock fastboot loop blocks in
the USB transport recv callback (bin@0xE49C) on event_wait(event, -1) at bin@0xE534;
while idle no periodic code runs.  The hook at 0xE534 replaces that call with a
wrapper that loops event_wait(event, TICK_INTERVAL_MS), dispatches
EVT_FASTBOOT_TICK on -ERR_TIMED_OUT (-13), and preserves the original return value
when the USB event arrives or a different error occurs.

The dputc dispatcher hooks the console write chunk call (bin@0x86354 `bl 0xD6E08`
inside the printf callback wrapper 0x86338): it always replays the stock console
write, then if the slot module is resident and registered UI_STATE+0x38 (dputc_cb),
it locks re-entrancy and forwards each output byte to cb(w0=ch, x1=ui_state,
x2=&api_tbl); a non-zero return self-disarms the callback.

With no valid POLICY/SLTX the loader replays stock drv_video_init() and returns to
the original boot path.

Boot-path mirrors: (a) pre-notify gate at bin@0x130EC validates the POLICY page,
consumes a one-shot boot_ticket (CRC-recomputed write-back) or honors
FLAG_AUTO_BOOT, otherwise redirects to notify_enter_fastboot (fail-closed);
(b) reboot-fastboot/recovery set_nonrst2(2) dispatches EVT_ISSUE_TICKET;
(c) the fastboot 'boot' command is registered and forwards EVT_FASTBOOT_BOOT
with (dl_base, dl_size), then tails to the stock continue handler.

All addresses are device-measured constants (see out/mt6991/stage1-findings.md).
"""
from __future__ import annotations

import struct
from typing import Any, Mapping

from keystone import KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN, Ks

from core.layout import SlotLayout
from core.slot_policy import DEFAULT_WORK_SLOT, normalize_slot
from core.v24_patches import build_boot_slot_ui, _enc_bl
from core.fetch_patches import strict_hex_parser_src

ALIAS = 0xFFFF000090700000

# Text-tail zero cave (0xD9458..0xD9FFF, inside the 0xD9000 code page before .rodata).
# Entries are packed in order; emit_mt6991_minimal_patches asserts each entry stays
# below the next one. Keep this table in sync when adding code.
CAVE_BIN = 0xD9458
GATE_ENTRY_BIN = 0xD9800
FBBOOT_DISP_BIN = 0x1A00
FBBOOT_REG_BIN = 0xD99A0
FETCH_ENTRY_BIN = 0xD99F4
API_TBL_BIN = 0xD9C64
TICK_ENTRY_BIN = 0xD9D44   # kept as the API-table end boundary (no patch now)
# USB-independent ticker: code in the .text padding hole, thread data in the
# writable payload-tail zero run (NX but writable).
TICK_DISPATCH_BIN = 0x1788
TICKER_START_BIN = 0x1820
TICKER_ENTRY_BIN = 0x1900
TICKER_EVENT_BIN = 0x1B5D74
TICKER_STARTED_BIN = 0x1B5DB8
TICKER_PAUSE_BIN = 0x1B5DBC
LOGO_ENTRY_BIN = 0xD9E08
DPUT_ENTRY_BIN = 0xD9E7C
TICKET_ENTRY_BIN = 0xD9F1C
CRC32_BIN = 0xD9F74
FETCH_PUBLISH_ENTRY_BIN = 0xD9FBC
TICK_INTERVAL_MS = 50

VINIT_CALL_BIN = 0x3930
VINIT_ORIG_BIN = 0x46890
LOGO_ORIG_BIN = 0x9F690          # only used by unused loader entry 1
TICK_ORIG_BIN = 0x0              # no stock tick site on this LK (entry 2 not installed)
# LK thread/event primitives (verified from stock callers)
THREAD_CREATE_BIN = 0x1589C   # thread_create(name, entry, arg, prio, stack_size)
THREAD_PREP_BIN = 0x15AC0     # thread prepare step used by stock callers
THREAD_RESUME_BIN = 0x158CC   # thread_resume(thread*)
EVENT_INIT_BIN = 0x15384      # event_init(event*, 0, 1)
USB_INIT_PHY_CALL_BIN = 0xE748  # bl 0x648A4 inside usb_init
USB_INIT_PHY_ORIG_BIN = 0x648A4
FASTBOOT_USB_STATE_FN_BIN = 0xA298
FASTBOOT_CONTINUE_STATE_BIN = 0xA714   # bl after okay() in stock cmd_continue
NOTIFY_BOOT_LINUX_ENTRY_BIN = 0x12DC0   # stock cmd_continue tail target after state=4
POST_OKAY_DELAY_BIN = 0x1B00
POST_OKAY_DELAY_MS = 100
GETVAR_HANDLER_BIN = 0xB7AC      # stock getvar command handler (starts with paciasp)
GETVAR_BODY_BIN = 0xB7B0         # stock getvar `sub sp,sp,#0x60` (hooked to BTI C + branch)
GETVAR_BODY_RESUME_BIN = 0xB7B4  # stock getvar body after the relocated prologue
GETVAR_ENTRY_BIN = 0x1B30        # callback entry: generic partition-size:<name> fallback
MEMCMP_BIN = 0x87594
LOGO_CALL_BIN = 0x6413C          # bl mt_disp_show_fastboot_logo(0x54)
LOGO_ORIG_BIN = 0x9F690
DPUT_HOOK_BIN = 0x86354          # bl 0xD6E08 inside printf putc wrapper 0x86338
DPUT_ORIG_BIN = 0xD6E08
GATE_HOOK_BIN = 0x130EC          # bl 0x154DC (notify_boot_linux) in mt_boot_init
NOTIFY_LINUX_BIN = 0x154DC
NOTIFY_FB_BIN = 0xAD88
TICKET_HOOK_BIN = 0xB9F8         # bl set_nonrst2(2) shared by reboot-fastboot/recovery
FBBOOT_REG_HOOK_BIN = 0xCA7C     # bl fastboot_register('oem ultraflash_en')
FBBOOT_REGISTER_BIN = 0xA2EC
CONTINUE_BIN = 0xBABC

WDT_PET_BIN = 0x46C8C           # writes WDT pet key 0x1971 to wdt_base+8
WDT_SETLEN_BIN = 0x46CAC        # sets WDT timeout (boot uses 0x1e = 30 s)
WDT_EXTENDED_TICKS = 0x78       # 120 s (plenty for staging + AVB, still self-recovers)

FASTBOOT_FAIL_BIN = 0xA698
FASTBOOT_OKAY_BIN = 0xA6D8
FASTBOOT_SEND_BIN = 0xE588       # raw transport send(buf, len); bit31 set = error
FASTBOOT_PUBLISH_BIN = 0xA3C0    # fastboot_publish/add variable node
FASTBOOT_DATA_FMT_BIN = 0x10285F  # "DATA%08x"
FASTBOOT_EMPTY_STR_BIN = 0xEADB8  # empty string for okay("")
SNPRINTF_BIN = 0x87948
MEMSET_BIN = 0x87140
BDEV_SIZE_OFF = 0x20             # partition size (u64) in the opened bdev object
FETCH_CHUNK_MAX = 0x8000         # fetch body chunk size (same as Z8)
FETCH_PUBLISH_HOOK_BIN = 0xB050  # bl fastboot_publish('max-download-size', ...) in fastboot init
CCCI_EARLY_INIT_CALL_BIN = 0xAF68   # fastboot app: bl ccci_init(NULL, 0x63)
CCCI_INIT_FUNC_BIN = 0x2F7BC

API_MAGIC = 0x0000315650414B4C  # b"LKAPV1\0\0"

_KS = Ks(KS_ARCH_ARM64, KS_MODE_LITTLE_ENDIAN)


def _sym_va_map(prof: Mapping[str, Any], alias: int = ALIAS) -> dict[str, int]:
    out: dict[str, int] = {}
    for s in prof.get("sym") or []:
        if not isinstance(s, dict) or "addr" not in s or not s.get("name"):
            continue
        v = int(s["addr"])
        kind = s.get("kind")
        if kind == "func":
            va = alias + v
        elif kind == "imm":
            va = v
        else:
            va = 0xFFFF000000000000 | (v & 0xFFFFFFFF)
        out[str(s["name"])] = va
    return out


def build_crc32_blob(addr: int) -> bytes:
    """Bitwise IEEE CRC32 (init/xorout 0xFFFFFFFF) => w0 = crc32(x0[0:x1])."""
    src = """
crc32_ieee:
    movz w2, #0xffff
    movk w2, #0xffff, lsl #16
    movz w3, #0x8320
    movk w3, #0xedb8, lsl #16
    cbz  x1, crc_done
crc_loop:
    ldrb w4, [x0], #1
    eor  w2, w2, w4
    mov  w5, #8
crc_bit:
    tst  w2, #1
    lsr  w2, w2, #1
    b.eq crc_noxor
    eor  w2, w2, w3
crc_noxor:
    subs w5, w5, #1
    b.ne crc_bit
    subs x1, x1, #1
    b.ne crc_loop
crc_done:
    mvn  w0, w2
    ret
"""
    enc, _ = _KS.asm(src, addr)
    return bytes(enc)


def build_mt6991_api_table(
    prof: Mapping[str, Any],
    layout: SlotLayout,
    *,
    alias: int = ALIAS,
    cap_flags: int = 0,
) -> bytes:
    s = _sym_va_map(prof, alias)
    q = [
        API_MAGIC | ((int(cap_flags) & 0xFFFF) << 48),
        s["info"],
        s["bio_open_label"],
        s["bio_read"],
        s["bio_close"],
        s["gd_ptr"],
        s["fbbase_ptr"],
        s["disp_update"],
        s["varlist_ptr"],
        s["key_pressed"],
        s["pwr_seq_ptr"],
        s["log_hdr_ptr"],
        s["log_buf_ptr"],
        s["boot_reason_ptr"],
        s["rc_base"],
        s["mtk_halt"],
        s["set_nonrst2"],
        s["bio_write"],
        s["current_time"],
        s["ui_state"],
        s["wdt_base"],
        s["video_putc"],
        s["video_cls"],
        s["video_ctx"],
        s["memalign"],
        s["fail"],
        s["vol_down_key_check"],
        s["dprintf"],
    ]
    assert len(q) == 28
    blob = b"".join(struct.pack("<Q", v & 0xFFFFFFFFFFFFFFFF) for v in q)
    assert len(blob) == 224
    return blob


def build_mt6991_tick_dispatch(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    api_tbl_bin: int = API_TBL_BIN,
) -> bytes:
    """USB-independent fastboot tick body: WDT pet + PMIC key edge + EVT_FASTBOOT_TICK."""
    s = _sym_va_map(prof, alias)
    ui_state = s["ui_state"]
    key_pressed = s["key_pressed"]
    pwr_seq = s["pwr_seq_ptr"]
    src = f"""
mt6991_tick_dispatch:
    stp x29, x30, [sp, #-0x40]!
    stp x20, x21, [sp, #0x10]
    str x22, [sp, #0x20]
    bl #{alias + WDT_PET_BIN}
    adrp x20, #{ui_state & ~0xFFF}
    add  x20, x20, #{ui_state & 0xFFF}
    ldr  w8, [x20, #0x00]
    cmp  w8, #1
    b.ne td_done
    adrp x22, #{pwr_seq & ~0xFFF}
    add  x22, x22, #{pwr_seq & 0xFFF}
    mov  w0, #2
    bl #{key_pressed}
    and  w8, w0, #1
    ldr  w9, [x22, #0x04]
    cmp  w8, w9
    b.eq td_pwr_done
    str  w8, [x22, #0x04]
    cbz  w8, td_pwr_done
    ldr  w10, [x22]
    add  w10, w10, #1
    str  w10, [x22]
td_pwr_done:
    ldr  x21, [x20, #0x20]
    cbz  x21, td_done
    ldr  x9, [x20, #0x28]
    cbz  x9, td_done
    mov  x0, x21
    ldr  w1, [x20, #0x30]
    adrp x2, #{(alias + api_tbl_bin) & ~0xFFF}
    add  x2, x2, #{api_tbl_bin & 0xFFF}
    mov  w3, #3
    blr  x9
td_done:
    ldr  x22, [sp, #0x20]
    ldp  x20, x21, [sp, #0x10]
    ldp  x29, x30, [sp], #0x40
    ret
"""
    enc, _cnt = _KS.asm(src, alias + TICK_DISPATCH_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 tick dispatcher")
    return bytes(enc)


def build_mt6991_ticker_thread(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    dispatch_bin: int = TICK_DISPATCH_BIN,
    event_bin: int = TICKER_EVENT_BIN,
    interval_ms: int = TICK_INTERVAL_MS,
) -> bytes:
    """Ticker LK thread: wait 50 ms on a private event, then dispatch a tick forever."""
    s = _sym_va_map(prof, alias)
    event_wait = s["event_wait"]
    ev_va = alias + event_bin
    pause_va = alias + TICKER_PAUSE_BIN
    src = f"""
mt6991_ticker_thread:
    .word 0xD503245F                     // BTI C: thread entry is an indirect branch target
    stp x29, x30, [sp, #-0x20]!
    str x19, [sp, #0x10]
    adrp x19, #{ev_va & ~0xFFF}
    add  x19, x19, #{ev_va & 0xFFF}
mt_ticker_loop:
    mov x0, x19
    mov w1, #{interval_ms}
    bl #{event_wait}
    adrp x9, #{pause_va & ~0xFFF}
    add  x9, x9, #{pause_va & 0xFFF}
    ldr  w8, [x9]
    cbnz w8, mt_ticker_loop
    bl #{alias + dispatch_bin}
    b mt_ticker_loop
"""
    enc, _cnt = _KS.asm(src, alias + TICKER_ENTRY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 ticker thread")
    return bytes(enc)


def build_mt6991_ticker_start(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    entry_bin: int = TICKER_ENTRY_BIN,
    event_bin: int = TICKER_EVENT_BIN,
    started_bin: int = TICKER_STARTED_BIN,
    orig_bin: int = USB_INIT_PHY_ORIG_BIN,
) -> bytes:
    """One-shot thread spawn wrapper for the usb_init call site."""
    ev_va = alias + event_bin
    started_va = alias + started_bin
    entry_va = alias + entry_bin
    src = f"""
mt6991_ticker_start_hook:
    stp x29, x30, [sp, #-0x30]!
    str x19, [sp, #0x10]
    str x20, [sp, #0x18]
    adrp x9, #{started_va & ~0xFFF}
    add  x9, x9, #{started_va & 0xFFF}
    ldr  w8, [x9]
    cbnz w8, ts_done
    mov  w8, #1
    str  w8, [x9]
    adrp x19, #{ev_va & ~0xFFF}
    add  x19, x19, #{ev_va & 0xFFF}
    mov  x0, x19
    mov  w1, #0
    mov  w2, #1
    bl   #{alias + EVENT_INIT_BIN}
    adr  x0, s_ticker
    adrp x1, #{entry_va & ~0xFFF}
    add  x1, x1, #{entry_va & 0xFFF}
    mov  x2, xzr
    mov  w3, #0x1f
    mov  w4, #0x4000
    bl   #{alias + THREAD_CREATE_BIN}
    cbz  x0, ts_done
    mov  x20, x0
    bl   #{alias + THREAD_PREP_BIN}
    mov  x0, x20
    bl   #{alias + THREAD_RESUME_BIN}
ts_done:
    ldr  x20, [sp, #0x18]
    ldr  x19, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    b    #{alias + orig_bin}
    .balign 4
s_ticker: .asciz "lk_tick"
"""
    enc, _cnt = _KS.asm(src, alias + TICKER_START_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 ticker start hook")
    return bytes(enc)


def build_mt6991_post_okay_delay(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    state_bin: int = FASTBOOT_CONTINUE_STATE_BIN,
    delay_ms: int = POST_OKAY_DELAY_MS,
) -> bytes:
    """Delay after stock cmd_continue sends OKAY so the host can read it before USB teardown."""
    s = _sym_va_map(prof, alias)
    current_time = s["current_time"]
    src = f"""
mt6991_post_okay_delay:
    stp x29, x30, [sp, #-0x20]!
    str x19, [sp, #0x10]
    bl #{current_time}
    mov x19, x0
pod_loop:
    bl #{current_time}
    sub x0, x0, x19
    cmp x0, #{delay_ms}
    b.lo pod_loop
    ldr x19, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    b #{alias + state_bin}
"""
    enc, _cnt = _KS.asm(src, alias + POST_OKAY_DELAY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 post-okay delay")
    return bytes(enc)


def build_mt6991_logo_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    api_tbl_bin: int = API_TBL_BIN,
    logo_orig_bin: int = LOGO_ORIG_BIN,
) -> bytes:
    """Fastboot logo hook: dispatch EVT_FASTBOOT_LOGO; fall back to stock logo."""
    s = _sym_va_map(prof, alias)
    ui_state = s["ui_state"]
    src = f"""
mt6991_logo_entry:
    stp x29, x30, [sp, #-0x30]!
    str x19, [sp, #0x10]
    str x0, [sp, #0x18]                  // preserve original w0 (0x54) for fallback

    adrp x19, #{ui_state & ~0xFFF}
    add  x19, x19, #{ui_state & 0xFFF}
    ldr  w8, [x19, #0x00]
    cmp  w8, #1
    b.ne logo_fallback

    str  xzr, [x19, #0x38]               // disable early dputc callback
    str  wzr, [x19, #0x04]               // reset menu fields (+0x04..+0x1F)
    str  xzr, [x19, #0x08]
    stp  xzr, xzr, [x19, #0x10]

    ldr  x0, [x19, #0x20]                // slot_base
    cbz  x0, logo_fallback
    ldr  w1, [x19, #0x30]                // slot_len
    ldr  x9, [x19, #0x28]                // slot_entry
    cbz  x9, logo_fallback
    adrp x2, #{(alias + api_tbl_bin) & ~0xFFF}
    add  x2, x2, #{api_tbl_bin & 0xFFF}
    mov  w3, #2                          // EVT_FASTBOOT_LOGO
    blr  x9
    cbz  w0, logo_fallback             // slot returns 0 -> show stock logo

    ldr  x19, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    ret

logo_fallback:
    ldr  x0, [sp, #0x18]
    ldr  x19, [sp, #0x10]
    ldp  x29, x30, [sp], #0x30
    b #{alias + logo_orig_bin}
"""
    enc, _cnt = _KS.asm(src, alias + LOGO_ENTRY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 logo entry")
    return bytes(enc)


def build_mt6991_dputc_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    api_tbl_bin: int = API_TBL_BIN,
    dputc_orig_bin: int = DPUT_ORIG_BIN,
) -> bytes:
    """Assemble the console chunk dispatcher at 0xD9F00 (replay stock write + slot cb)."""
    s = _sym_va_map(prof, alias)
    ui_state = s["ui_state"]
    src = f"""
mt6991_dputc_entry:
    stp x29, x30, [sp, #-0x60]!
    stp x19, x20, [sp, #0x10]
    stp x21, x22, [sp, #0x20]
    stp x23, x24, [sp, #0x30]
    stp x25, x26, [sp, #0x40]
    str x27, [sp, #0x50]
    mov x19, x0                          // console object
    mov x20, x1                          // output buffer
    mov x21, x2                          // length
    bl #{alias + dputc_orig_bin}         // replay stock console write first
    mov x22, x0                          // preserve original return value

    adrp x23, #{ui_state & ~0xFFF}
    add  x23, x23, #{ui_state & 0xFFF}
    ldr  w8, [x23, #0x00]
    cmp  w8, #1
    b.ne dputc_done                      // slot not resident
    ldr  x24, [x23, #0x38]               // dputc_cb
    cbz  x24, dputc_done
    str  xzr, [x23, #0x38]               // re-entrancy lock
    adrp x25, #{(alias + api_tbl_bin) & ~0xFFF}
    add  x25, x25, #{api_tbl_bin & 0xFFF}
    cbz  x21, dputc_restore
    mov  x26, x20
    add  x27, x20, x21

dputc_loop:
    ldrb w0, [x26], #1
    mov  x1, x23
    mov  x2, x25
    blr  x24
    cbnz w0, dputc_done                  // non-zero -> self-disarm, leave cb=0
    cmp  x26, x27
    b.lo dputc_loop

dputc_restore:
    str  x24, [x23, #0x38]

dputc_done:
    mov  x0, x22
    ldr  x27, [sp, #0x50]
    ldp  x25, x26, [sp, #0x40]
    ldp  x23, x24, [sp, #0x30]
    ldp  x21, x22, [sp, #0x20]
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x60
    ret
"""
    enc, _cnt = _KS.asm(src, alias + DPUT_ENTRY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 dputc entry")
    return bytes(enc)


def build_mt6991_gate_entry(
    prof: Mapping[str, Any],
    layout: SlotLayout,
    *,
    work_slot: str = DEFAULT_WORK_SLOT,
    alias: int = ALIAS,
    crc32_bin: int = CRC32_BIN,
    policy_off: int | None = None,
) -> bytes:
    """Assemble the pre-notify POLICY/ticket gate at 0xD9840."""
    work_slot = normalize_slot(work_slot)
    s = _sym_va_map(prof, alias)
    if policy_off is None:
        policy_off = layout.policy_off
    bio_open = s["bio_open_label"]
    bio_read = s["bio_read"]
    bio_write = s["bio_write"]
    bio_close = s["bio_close"]
    src = f"""
mt6991_gate_entry:
    stp x29, x30, [sp, #-0x60]!
    stp x19, x20, [sp, #0x10]
    stp x21, x22, [sp, #0x20]
    str x23, [sp, #0x30]
    mov x19, x0                          // preserve notify object
    mov x20, x1                          // preserve notify arg

    adr x0, s_lkb
    bl #{bio_open}
    cbz x0, gate_fb_restore
    mov x21, x0

    mov x0, x21
    add x1, sp, #0x38
    movz x2, #{(policy_off & 0xFFFF)}
    movk x2, #{(policy_off >> 16) & 0xFFFF}, lsl #16
    mov x3, #32
    bl #{bio_read}
    cmp x0, #32
    b.ne gate_close_fb

    ldr w8, [sp, #0x38]
    movz w9, #0x4C50
    movk w9, #0x5943, lsl #16            // "PLCY"
    cmp w8, w9
    b.ne gate_close_fb
    ldr w8, [sp, #0x3C]
    cmp w8, #1
    b.ne gate_close_fb

    add x0, sp, #0x38
    mov x1, #28
    bl #{alias + crc32_bin}
    ldr w9, [sp, #0x54]
    cmp w0, w9
    b.ne gate_close_fb

    ldr w22, [sp, #0x48]                 // boot_ticket
    cbz w22, gate_check_auto
    sub w22, w22, #1
    str w22, [sp, #0x48]
    add x0, sp, #0x38
    mov x1, #28
    bl #{alias + crc32_bin}
    str w0, [sp, #0x54]
    mov x0, x21
    add x1, sp, #0x38
    movz x2, #{(policy_off & 0xFFFF)}
    movk x2, #{(policy_off >> 16) & 0xFFFF}, lsl #16
    mov x3, #32
    bl #{bio_write}
    mov x23, x0
    mov x0, x21
    bl #{bio_close}
    cmp x23, #32
    b.ne gate_fb_restore
    b gate_allow

gate_check_auto:
    ldr w22, [sp, #0x40]                 // POLICY.flags
    mov x0, x21
    bl #{bio_close}
    tbz w22, #1, gate_fb_restore         // FLAG_AUTO_BOOT off -> enter fastboot
    b gate_allow

gate_close_fb:
    mov x0, x21
    bl #{bio_close}

gate_fb_restore:
    ldr x23, [sp, #0x30]
    ldp x21, x22, [sp, #0x20]
    ldp x19, x20, [sp, #0x10]
    ldp x29, x30, [sp], #0x60
    b #{alias + NOTIFY_FB_BIN}

gate_allow:
    mov x0, x19
    mov x1, x20
    ldr x23, [sp, #0x30]
    ldp x21, x22, [sp, #0x20]
    ldp x19, x20, [sp, #0x10]
    ldp x29, x30, [sp], #0x60
    b #{alias + NOTIFY_LINUX_BIN}

    .balign 4
s_lkb: .asciz "{work_slot}"
"""
    enc, _cnt = _KS.asm(src, alias + GATE_ENTRY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 gate entry")
    return bytes(enc)


def build_mt6991_ticket_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    api_tbl_bin: int = API_TBL_BIN,
) -> bytes:
    """Assemble the reboot-fastboot/recovery EVT_ISSUE_TICKET dispatcher at 0xD9E80."""
    s = _sym_va_map(prof, alias)
    ui_state = s["ui_state"]
    set_nonrst2 = s["set_nonrst2"]
    src = f"""
mt6991_ticket_entry:
    stp x29, x30, [sp, #-0x20]!
    str x19, [sp, #0x10]
    mov w19, w0
    bl #{set_nonrst2}                    // replay stock set_nonrst2(2)

    adrp x9, #{ui_state & ~0xFFF}
    add  x9, x9, #{ui_state & 0xFFF}
    ldr  w8, [x9, #0x00]
    cmp  w8, #1
    b.ne ticket_done
    ldr  x0, [x9, #0x20]
    cbz  x0, ticket_done
    ldr  w1, [x9, #0x30]
    ldr  x9, [x9, #0x28]
    cbz  x9, ticket_done
    adrp x2, #{(alias + api_tbl_bin) & ~0xFFF}
    add  x2, x2, #{api_tbl_bin & 0xFFF}
    mov  w3, #6                          // EVT_ISSUE_TICKET
    mov  w4, w19                         // arg = reboot mode (2)
    blr  x9
ticket_done:
    ldr x19, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret
"""
    enc, _cnt = _KS.asm(src, alias + TICKET_ENTRY_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 ticket entry")
    return bytes(enc)


def build_mt6991_fbboot_dispatch(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    api_tbl_bin: int = API_TBL_BIN,
    continue_bin: int = CONTINUE_BIN,
    fail_bin: int = FASTBOOT_FAIL_BIN,
    pause_bin: int = TICKER_PAUSE_BIN,
    state_fn_bin: int = FASTBOOT_USB_STATE_FN_BIN,
) -> bytes:
    """Assemble the fastboot 'boot' handler at 0xD9A80 (EVT_FASTBOOT_BOOT forwarder)."""
    s = _sym_va_map(prof, alias)
    ui_state = s["ui_state"]
    current_time = s["current_time"]
    src = f"""
mt6991_fbboot_dispatch:
    .word 0xD503245F                     // bti c: indirect target (fastboot command handler)
    stp x29, x30, [sp, #-0x40]!
    stp x19, x20, [sp, #0x10]
    stp x1, x2, [sp, #0x20]              // (dl_base, dl_size) event pair
    adrp x9, #{(alias + pause_bin) & ~0xFFF}
    add  x9, x9, #{(alias + pause_bin) & 0xFFF}
    mov  w8, #1
    str  w8, [x9]                        // stop ticker thread during boot handoff
    mov w0, #{WDT_EXTENDED_TICKS}
    bl #{alias + WDT_SETLEN_BIN}         // extend WDT well past staging + AVB boot
    bl #{alias + WDT_PET_BIN}            // and pet it once now
    adrp x9, #{ui_state & ~0xFFF}
    add  x9, x9, #{ui_state & 0xFFF}
    ldr  w8, [x9, #0x00]
    cmp  w8, #1
    b.ne fbboot_fail
    ldr  x0, [x9, #0x20]
    cbz  x0, fbboot_fail
    ldr  w1, [x9, #0x30]
    ldr  x9, [x9, #0x28]
    cbz  x9, fbboot_fail
    adrp x2, #{(alias + api_tbl_bin) & ~0xFFF}
    add  x2, x2, #{api_tbl_bin & 0xFFF}
    mov  w3, #5                          // EVT_FASTBOOT_BOOT
    add  x4, sp, #0x20
    blr  x9
    cbz  w0, fbboot_fail
    mov  w0, #1
    bl   #{alias + state_fn_bin}       // state=1 required by the raw send path
    adr  x0, s_okay
    mov  w1, #4
    bl   #{alias + FASTBOOT_SEND_BIN}  // send OKAY directly (raw transport)
    bl   #{current_time}
    mov  x19, x0
pod_loop:
    bl   #{current_time}
    sub  x0, x0, x19
    cmp  x0, #{POST_OKAY_DELAY_MS}
    b.lo pod_loop
    bl   #{alias + FASTBOOT_CONTINUE_STATE_BIN}  // stock state=4 + log
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x40
    b #{alias + NOTIFY_BOOT_LINUX_ENTRY_BIN}
fbboot_fail:
    adrp x9, #{(alias + pause_bin) & ~0xFFF}
    add  x9, x9, #{(alias + pause_bin) & 0xFFF}
    str  wzr, [x9]                       // resume ticker if boot dispatch is rejected
    adr  x0, s_bad
    ldp  x19, x20, [sp, #0x10]
    ldp  x29, x30, [sp], #0x40
    b #{alias + fail_bin}
    .balign 4
s_okay: .asciz "OKAY"
s_bad: .asciz "bad"
"""
    enc, _cnt = _KS.asm(src, alias + FBBOOT_DISP_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 fastboot boot dispatch")
    return bytes(enc)


def build_mt6991_fbboot_reg(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    register_bin: int = FBBOOT_REGISTER_BIN,
    disp_bin: int = FBBOOT_DISP_BIN,
    fetch_bin: int = FETCH_ENTRY_BIN,
) -> bytes:
    """Assemble the command-registration trampoline: replay stock + register boot/fetch."""
    s = _sym_va_map(prof, alias)
    reg_va = s.get("fastboot_register")
    fb = prof.get("fastboot") if isinstance(prof, Mapping) else None
    if reg_va is None and isinstance(fb, Mapping) and "register" in fb:
        reg_va = alias + int(fb["register"])
    if reg_va is None:
        reg_va = alias + register_bin
    src = f"""
mt6991_fbboot_reg:
    stp x29, x30, [sp, #-0x20]!
    mov x29, sp
    bl #{reg_va}                         // replay original registration
    adr x0, s_boot
    adrp x1, #{(alias + disp_bin) & ~0xFFF}
    add  x1, x1, #{disp_bin & 0xFFF}
    mov w2, #1
    mov w3, #0
    bl #{reg_va}
    adr x0, s_fetch
    adrp x1, #{(alias + fetch_bin) & ~0xFFF}
    add  x1, x1, #{fetch_bin & 0xFFF}
    mov w2, #1
    mov w3, #0
    bl #{reg_va}
    ldp x29, x30, [sp], #0x20
    ret
    .balign 4
s_boot: .asciz "boot"
s_fetch: .asciz "fetch:"              // colon so dispatch passes the arg after "fetch:"
"""
    enc, _cnt = _KS.asm(src, alias + FBBOOT_REG_BIN)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 fastboot boot register trampoline")
    return bytes(enc)


def build_mt6991_fetch_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    fetch_bin: int = FETCH_ENTRY_BIN,
    chunk_max: int = FETCH_CHUNK_MAX,
) -> bytes:
    """Assemble the fastboot `fetch:<part>:0x<off>:0x<len>` handler (read-only).

    ABI matches stock fastboot command handlers: x0 = argument string after
    "fetch:", x1 = download_base, w2 = download_size (both unused here).
    Wire format: DATA%08x<len> header, then body chunks <= chunk_max, then OKAY.
    Any parse/bounds/read error fails closed; a short read after DATA completes
    the advertised byte count with zeros first so the host never stalls.
    """
    s = _sym_va_map(prof, alias)
    data_fmt = alias + FASTBOOT_DATA_FMT_BIN
    src = f"""
mt6991_fetch:
    .word 0xD503245F                     // bti c: indirect target (fastboot command handler)
    stp x29, x30, [sp, #-0x100]!
    mov x29, sp
    stp x19, x20, [sp, #0x10]
    stp x21, x22, [sp, #0x20]
    stp x23, x24, [sp, #0x30]
    stp x25, x26, [sp, #0x40]
    cbz x0, fetch_bad
    mov x26, x1                         // fastboot download buffer as chunk scratch
    mov x19, x0                         // arg: part:off:len
    add x20, sp, #0x60                  // part name buffer (64 B)
    mov x21, x20
    mov w22, wzr
fetch_part_loop:
    ldrb w8, [x19]
    cbz w8, fetch_bad                   // missing ':'
    cmp w8, #0x3A                       // ':'
    b.eq fetch_part_done
    cmp w22, #0x3F
    b.hs fetch_bad
    strb w8, [x21], #1
    add w22, w22, #1
    add x19, x19, #1
    b fetch_part_loop
fetch_part_done:
    cbz w22, fetch_bad                  // empty partition name
    strb wzr, [x21]
    add x19, x19, #1
    bl fetch_hex                        // x8=offset, w12=digits, x19 advanced
    cbz w12, fetch_bad
    ldrb w9, [x19]
    cmp w9, #0x3A
    b.ne fetch_bad
    mov x23, x8                         // offset
    add x19, x19, #1
    bl fetch_hex                        // x8=length
    cbz w12, fetch_bad
    ldrb w9, [x19]
    cbnz w9, fetch_bad                  // trailing junk
    mov x24, x8                         // length
    cbz x24, fetch_bad
    lsr x8, x24, #32
    cbnz x8, fetch_bad                  // DATA%08x carries u32 length
    add x9, x23, x24
    cmp x9, x23
    b.lo fetch_bad                      // offset+length overflow
    mov x0, x20
    bl #{s['bio_open_label']}
    cbz x0, fetch_bad
    mov x25, x0                         // bdev
    ldr x8, [x25, #{BDEV_SIZE_OFF}]
    add x9, x23, x24
    cmp x9, x8
    b.hi fetch_close_bad                // out of partition bounds
    cbz x26, fetch_close_bad            // fastboot must provide the download buffer
    add x0, sp, #0xA0
    mov w1, #0x40
    movz x2, #{(data_fmt & 0xFFFF)}
    movk x2, #{((data_fmt >> 16) & 0xFFFF)}, lsl #16
    movk x2, #{((data_fmt >> 32) & 0xFFFF)}, lsl #32
    movk x2, #{((data_fmt >> 48) & 0xFFFF)}, lsl #48
    mov w3, w24
    bl #{alias + SNPRINTF_BIN}
    mov x1, x0
    add x0, sp, #0xA0
    bl #{alias + FASTBOOT_SEND_BIN}
    tbnz w0, #31, fetch_close_bad
    mov x20, x23                        // current offset (part buffer no longer needed)
    mov x23, xzr                        // error flag (0 = clean)
    mov x21, x24                        // remaining length
fetch_chunk_loop:
    cbz x21, fetch_done
    mov x8, #{(chunk_max & 0xFFFF)}
    cmp x21, x8
    csel x22, x8, x21, hi               // chunk = min(remaining, chunk_max)
    mov x0, x25
    mov x1, x26
    mov x2, x20
    mov x3, x22
    bl #{s['bio_read']}
    cmp x0, x22
    b.ne fetch_read_err
    mov x0, x26
    mov x1, x22
    bl #{alias + FASTBOOT_SEND_BIN}
    tbnz w0, #31, fetch_send_abort
    b fetch_chunk_next
fetch_read_err:
    mov x23, #1
    mov x0, x26
    mov w1, wzr
    mov x2, x22
    bl #{alias + MEMSET_BIN}            // zero-fill: keep host byte count exact
    mov x0, x26
    mov x1, x22
    bl #{alias + FASTBOOT_SEND_BIN}
    tbnz w0, #31, fetch_send_abort
fetch_chunk_next:
    add x20, x20, x22
    sub x21, x21, x22
    b fetch_chunk_loop
fetch_done:
    mov x0, x25
    bl #{s['bio_close']}
    cbnz x23, fetch_bad
    adr x0, s_fetch_bad
    add x0, x0, #10                     // point at the NUL terminator = empty string
    bl #{s['okay']}
    b fetch_ret
fetch_send_abort:
    mov x0, x25
    bl #{s['bio_close']}
    b fetch_bad
fetch_close_bad:
    mov x0, x25
    bl #{s['bio_close']}
fetch_bad:
    adr x0, s_fetch_bad
    bl #{s['fail']}
fetch_ret:
    mov w0, wzr
    ldp x25, x26, [sp, #0x40]
    ldp x23, x24, [sp, #0x30]
    ldp x21, x22, [sp, #0x20]
    ldp x19, x20, [sp, #0x10]
    ldp x29, x30, [sp], #0x100
    ret
    .balign 4
s_fetch_bad: .asciz "fetch:bad"
    .balign 4
fetch_hex:
{strict_hex_parser_src()}
"""
    enc, _cnt = _KS.asm(src, alias + fetch_bin)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 fastboot fetch handler")
    return bytes(enc)


def build_mt6991_fetch_publish_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    entry_bin: int = FETCH_PUBLISH_ENTRY_BIN,
) -> bytes:
    """Hook fastboot init's max-download-size publish and also publish max-fetch-size.

    getvar in this LK is a pure varlist lookup, so adding the variable at fastboot
    init is enough for stock `fastboot fetch` (which queries getvar:max-fetch-size).
    Value is "8000" (decimal 8000 = hex 0x8000), valid whether the host parses the
    value as decimal or hex, and never above the handler's 0x8000 chunk size.
    """
    s = _sym_va_map(prof, alias)
    publish = s.get("fastboot_publish") or (alias + FASTBOOT_PUBLISH_BIN)
    src = f"""
mt6991_fetch_publish_hook:
    stp x29, x30, [sp, #-0x20]!
    str x0, [sp, #0x10]
    str x1, [sp, #0x18]
    bl #{publish}                       // replay original max-download-size publish
    adr x0, s_max_fetch_size
    adr x1, s_max_fetch_value
    bl #{publish}
    ldr x0, [sp, #0x10]
    ldr x1, [sp, #0x18]
    ldp x29, x30, [sp], #0x20
    ret
    .balign 4
s_max_fetch_size: .asciz "max-fetch-size"
s_max_fetch_value: .asciz "8000"
"""
    enc, _cnt = _KS.asm(src, alias + entry_bin)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 max-fetch-size publish hook")
    return bytes(enc)


def _enc_b(src_bin: int, dst_bin: int) -> bytes:
    """Encode an unconditional AArch64 B from src_bin to dst_bin."""
    delta = dst_bin - src_bin
    if delta % 4 != 0 or not (-(1 << 27) <= delta < (1 << 27)):
        raise ValueError(f"B out of range: 0x{src_bin:X} -> 0x{dst_bin:X}")
    return struct.pack("<I", 0x14000000 | ((delta >> 2) & 0x03FFFFFF))


def build_mt6991_getvar_entry(
    prof: Mapping[str, Any],
    *,
    alias: int = ALIAS,
    entry_bin: int = GETVAR_ENTRY_BIN,
) -> bytes:
    """Assemble the getvar fallback for `partition-size:<name>`.

    The stock LK getvar is a pure varlist lookup and only publishes
    partition-size for a fixed partition list (expdb is not in it). This entry
    handles any `partition-size:<name>` via bio_open and reports [bdev+0x20]
    in the same lowercase hex format the stock publisher uses. Non-matching
    arguments and open failures fall back to the stock handler body.
    """
    s = _sym_va_map(prof, alias)
    bio_open = s["bio_open_label"]
    bio_close = s["bio_close"]
    src = f"""
mt6991_getvar_entry:
    .word 0xD503233F                     // paciasp (matches stock handler prologue)
    stp x29, x30, [sp, #-0xC0]!
    mov x29, sp
    stp x19, x20, [sp, #0x10]
    stp x21, x22, [sp, #0x20]
    mov x19, x0
    cbz x19, gv_fallback
    mov x0, x19
    adr x1, s_part_size_prefix
    mov w2, #15
    bl #{alias + MEMCMP_BIN}
    cbnz w0, gv_fallback
    add x20, sp, #0x70                   // name buffer (64 B)
    add x1, x19, #15
    mov w2, wzr
gv_copy_name:
    ldrb w3, [x1, x2]
    cbz w3, gv_name_done
    cmp w2, #63
    b.hs gv_fallback
    strb w3, [x20, x2]
    add x2, x2, #1
    b gv_copy_name
gv_name_done:
    cbz w2, gv_fallback
    strb wzr, [x20, x2]
    mov x0, x20
    bl #{bio_open}
    cbz x0, gv_fallback
    mov x21, x0
    ldr x3, [x21, #0x20]                 // bdev size
    add x0, sp, #0x30                    // value buffer (64 B)
    mov w1, #0x40
    adr x2, s_hex_fmt
    bl #{alias + SNPRINTF_BIN}
    mov x0, x21
    bl #{bio_close}
    add x0, sp, #0x30
    bl #{alias + FASTBOOT_OKAY_BIN}
    mov w0, wzr
    ldp x21, x22, [sp, #0x20]
    ldp x19, x20, [sp, #0x10]
    ldp x29, x30, [sp], #0xC0
    .word 0xD50323BF                     // autiasp
    ret
gv_fallback:
    mov x0, x19                          // stock body expects the original argument
    ldp x21, x22, [sp, #0x20]
    ldp x19, x20, [sp, #0x10]
    ldp x29, x30, [sp], #0xC0
    sub sp, sp, #0x60                    // replay the relocated stock prologue
    b #{alias + GETVAR_BODY_RESUME_BIN}
    .balign 4
s_part_size_prefix: .asciz "partition-size:"
s_hex_fmt: .asciz "%llx"
"""
    enc, _cnt = _KS.asm(src, alias + entry_bin)
    if enc is None:
        raise RuntimeError("failed to assemble mt6991 getvar fallback")
    return bytes(enc)


def emit_mt6991_minimal_patches(
    prof: Mapping[str, Any],
    layout: SlotLayout,
    *,
    work_slot: str = DEFAULT_WORK_SLOT,
    stock: bytes | None = None,
) -> list[dict[str, str]]:
    """Return profile-style [[patch]] dicts for closed-loop A/B + fastboot tick trampoline."""
    work_slot = normalize_slot(work_slot)
    s = _sym_va_map(prof)

    loader, _logo_off, _tick_off = build_boot_slot_ui(
        crc32_bin=CRC32_BIN,
        work_slot=work_slot,
        policy_off=layout.policy_off,
        slot_off=layout.slot_off,
        alias=ALIAS,
        cave_bin=CAVE_BIN,
        api_tbl_bin=API_TBL_BIN,
        vinit_orig=VINIT_ORIG_BIN,
        logo_orig=LOGO_ORIG_BIN,
        tick_orig=TICK_ORIG_BIN,
        bio_open=s["bio_open_label"] - ALIAS,
        bio_read=s["bio_read"] - ALIAS,
        bio_close=s["bio_close"] - ALIAS,
        memalign_bin=s["memalign"] - ALIAS,
        key_pressed=s["key_pressed"] - ALIAS,
        ui_state=s["ui_state"],
        pwr_seq=s["pwr_seq_ptr"],
        page_walk=True,
        max_len=CRC32_BIN - CAVE_BIN,
    )
    crc = build_crc32_blob(ALIAS + CRC32_BIN)
    api = build_mt6991_api_table(prof, layout)
    tick_dispatch = build_mt6991_tick_dispatch(prof)
    ticker_start = build_mt6991_ticker_start(prof)
    ticker_thread = build_mt6991_ticker_thread(prof)
    post_okay = build_mt6991_post_okay_delay(prof)
    logo = build_mt6991_logo_entry(prof)
    dput = build_mt6991_dputc_entry(prof)
    gate = build_mt6991_gate_entry(prof, layout, work_slot=work_slot)
    ticket = build_mt6991_ticket_entry(prof)
    fbboot_disp = build_mt6991_fbboot_dispatch(prof)
    fbboot_reg = build_mt6991_fbboot_reg(prof)
    fetch = build_mt6991_fetch_entry(prof)
    fetch_publish = build_mt6991_fetch_publish_entry(prof)
    getvar = build_mt6991_getvar_entry(prof)

    # Layout sanity: entries are packed in address order inside the 0xD9458..0xDA000 cave.
    assert CAVE_BIN + len(loader) <= GATE_ENTRY_BIN, (hex(CAVE_BIN + len(loader)), hex(GATE_ENTRY_BIN))
    assert FBBOOT_REG_BIN + len(fbboot_reg) <= FETCH_ENTRY_BIN, (
        hex(FBBOOT_REG_BIN + len(fbboot_reg)), hex(FETCH_ENTRY_BIN)
    )
    assert FETCH_ENTRY_BIN + len(fetch) <= API_TBL_BIN, (hex(FETCH_ENTRY_BIN + len(fetch)), hex(API_TBL_BIN))
    assert API_TBL_BIN + len(api) <= TICK_ENTRY_BIN, hex(API_TBL_BIN + len(api))
    assert TICK_DISPATCH_BIN + len(tick_dispatch) <= TICKER_START_BIN, (
        hex(TICK_DISPATCH_BIN + len(tick_dispatch)), hex(TICKER_START_BIN)
    )
    assert TICKER_START_BIN + len(ticker_start) <= TICKER_ENTRY_BIN, (
        hex(TICKER_START_BIN + len(ticker_start)), hex(TICKER_ENTRY_BIN)
    )
    assert TICKER_ENTRY_BIN + len(ticker_thread) <= FBBOOT_DISP_BIN, (
        hex(TICKER_ENTRY_BIN + len(ticker_thread)), hex(FBBOOT_DISP_BIN)
    )
    assert FBBOOT_DISP_BIN + len(fbboot_disp) <= POST_OKAY_DELAY_BIN, (
        hex(FBBOOT_DISP_BIN + len(fbboot_disp)), hex(POST_OKAY_DELAY_BIN)
    )
    assert POST_OKAY_DELAY_BIN + len(post_okay) <= GETVAR_ENTRY_BIN, (
        hex(POST_OKAY_DELAY_BIN + len(post_okay)), hex(GETVAR_ENTRY_BIN)
    )
    assert GETVAR_ENTRY_BIN + len(getvar) <= 0x2000, (
        hex(GETVAR_ENTRY_BIN + len(getvar)), hex(0x2000)
    )
    assert GATE_ENTRY_BIN + len(gate) <= FBBOOT_REG_BIN, (
        hex(GATE_ENTRY_BIN + len(gate)), hex(FBBOOT_REG_BIN)
    )
    assert TICKER_EVENT_BIN + 0x40 <= TICKER_STARTED_BIN, hex(TICKER_EVENT_BIN)
    assert TICKER_STARTED_BIN + 4 <= 0x1B6E88, hex(TICKER_STARTED_BIN)
    assert LOGO_ENTRY_BIN + len(logo) <= DPUT_ENTRY_BIN, hex(LOGO_ENTRY_BIN + len(logo))
    assert DPUT_ENTRY_BIN + len(dput) <= TICKET_ENTRY_BIN, hex(DPUT_ENTRY_BIN + len(dput))
    assert TICKET_ENTRY_BIN + len(ticket) <= CRC32_BIN, hex(TICKET_ENTRY_BIN + len(ticket))
    assert CRC32_BIN + len(crc) <= FETCH_PUBLISH_ENTRY_BIN, hex(CRC32_BIN + len(crc))
    assert FETCH_PUBLISH_ENTRY_BIN + len(fetch_publish) <= 0xDA000, hex(FETCH_PUBLISH_ENTRY_BIN + len(fetch_publish))

    hook_expect = _enc_bl(VINIT_CALL_BIN, VINIT_ORIG_BIN)
    hook_write = _enc_bl(VINIT_CALL_BIN, CAVE_BIN)
    ticker_expect = _enc_bl(USB_INIT_PHY_CALL_BIN, USB_INIT_PHY_ORIG_BIN)
    ticker_write = _enc_bl(USB_INIT_PHY_CALL_BIN, TICKER_START_BIN)
    post_okay_expect = _enc_bl(0xBAD4, FASTBOOT_CONTINUE_STATE_BIN)
    post_okay_write = _enc_bl(0xBAD4, POST_OKAY_DELAY_BIN)
    logo_expect = _enc_bl(LOGO_CALL_BIN, LOGO_ORIG_BIN)
    logo_write = _enc_bl(LOGO_CALL_BIN, LOGO_ENTRY_BIN)
    dput_expect = _enc_bl(DPUT_HOOK_BIN, DPUT_ORIG_BIN)
    dput_write = _enc_bl(DPUT_HOOK_BIN, DPUT_ENTRY_BIN)
    gate_expect = _enc_bl(GATE_HOOK_BIN, NOTIFY_LINUX_BIN)
    gate_write = _enc_bl(GATE_HOOK_BIN, GATE_ENTRY_BIN)
    set_nonrst2_bin = s["set_nonrst2"] - ALIAS
    ticket_expect = _enc_bl(TICKET_HOOK_BIN, set_nonrst2_bin)
    ticket_write = _enc_bl(TICKET_HOOK_BIN, TICKET_ENTRY_BIN)
    fbboot_reg_expect = _enc_bl(FBBOOT_REG_HOOK_BIN, FBBOOT_REGISTER_BIN)
    fbboot_reg_write = _enc_bl(FBBOOT_REG_HOOK_BIN, FBBOOT_REG_BIN)
    ccci_skip_expect = _enc_bl(CCCI_EARLY_INIT_CALL_BIN, CCCI_INIT_FUNC_BIN)
    fetch_publish_expect = _enc_bl(FETCH_PUBLISH_HOOK_BIN, FASTBOOT_PUBLISH_BIN)
    fetch_publish_write = _enc_bl(FETCH_PUBLISH_HOOK_BIN, FETCH_PUBLISH_ENTRY_BIN)
    getvar_expect = bytes.fromhex("3f2303d5ff8301d1")  # paciasp; sub sp,sp,#0x60
    getvar_write = bytes.fromhex("5f2403d5") + _enc_b(GETVAR_BODY_BIN, GETVAR_ENTRY_BIN)

    if stock is not None:
        for name, off, blob in (
            ("boot_slot_loader", CAVE_BIN, loader),
            ("crc32_ieee", CRC32_BIN, crc),
            ("l1_api_table", API_TBL_BIN, api),
            ("tick_dispatch", TICK_DISPATCH_BIN, tick_dispatch),
            ("ticker_start", TICKER_START_BIN, ticker_start),
            ("ticker_thread", TICKER_ENTRY_BIN, ticker_thread),
            ("ticker_event", TICKER_EVENT_BIN, bytes(0x40)),
            ("ticker_started", TICKER_STARTED_BIN, bytes(4)),
            ("ticker_pause", TICKER_PAUSE_BIN, bytes(4)),
            ("post_okay_delay", POST_OKAY_DELAY_BIN, post_okay),
            ("logo_entry", LOGO_ENTRY_BIN, logo),
            ("dputc_entry", DPUT_ENTRY_BIN, dput),
            ("gate_entry", GATE_ENTRY_BIN, gate),
            ("ticket_entry", TICKET_ENTRY_BIN, ticket),
            ("fbboot_dispatch", FBBOOT_DISP_BIN, fbboot_disp),
            ("fbboot_reg", FBBOOT_REG_BIN, fbboot_reg),
            ("fetch_entry", FETCH_ENTRY_BIN, fetch),
            ("fetch_publish_entry", FETCH_PUBLISH_ENTRY_BIN, fetch_publish),
            ("getvar_entry", GETVAR_ENTRY_BIN, getvar),
        ):
            seg = stock[0x200 + off : 0x200 + off + len(blob)]
            if seg != bytes(len(blob)):
                raise ValueError(f"stock bytes at {name} @0x{off:X} are not all zero")
        if stock[0x200 + VINIT_CALL_BIN : 0x200 + VINIT_CALL_BIN + 4] != hook_expect:
            raise ValueError("stock bl drv_video_init at 0x3930 does not match expect_bytes")
        if stock[0x200 + LOGO_CALL_BIN : 0x200 + LOGO_CALL_BIN + 4] != logo_expect:
            raise ValueError("stock bl fastboot logo at 0x6413C does not match expect_bytes")
        if stock[0x200 + DPUT_HOOK_BIN : 0x200 + DPUT_HOOK_BIN + 4] != dput_expect:
            raise ValueError("stock bl console write at 0x86354 does not match expect_bytes")
        if stock[0x200 + GATE_HOOK_BIN : 0x200 + GATE_HOOK_BIN + 4] != gate_expect:
            raise ValueError("stock bl notify_boot_linux at 0x130EC does not match expect_bytes")
        if stock[0x200 + TICKET_HOOK_BIN : 0x200 + TICKET_HOOK_BIN + 4] != ticket_expect:
            raise ValueError("stock bl set_nonrst2 at 0xB9F8 does not match expect_bytes")
        if stock[0x200 + FBBOOT_REG_HOOK_BIN : 0x200 + FBBOOT_REG_HOOK_BIN + 4] != fbboot_reg_expect:
            raise ValueError("stock bl fastboot_register at 0xCA7C does not match expect_bytes")
        if stock[0x200 + CCCI_EARLY_INIT_CALL_BIN : 0x200 + CCCI_EARLY_INIT_CALL_BIN + 4] != ccci_skip_expect:
            raise ValueError("stock bl ccci_init at 0xAF68 does not match expect_bytes")
        if stock[0x200 + FETCH_PUBLISH_HOOK_BIN : 0x200 + FETCH_PUBLISH_HOOK_BIN + 4] != fetch_publish_expect:
            raise ValueError("stock bl fastboot_publish at 0xB050 does not match expect_bytes")
        if stock[0x200 + USB_INIT_PHY_CALL_BIN : 0x200 + USB_INIT_PHY_CALL_BIN + 4] != ticker_expect:
            raise ValueError("stock bl usb_init phy at 0xE748 does not match expect_bytes")
        if stock[0x200 + 0xBAD4 : 0x200 + 0xBAD8] != post_okay_expect:
            raise ValueError("stock bl continue_state at 0xBAD4 does not match expect_bytes")
        if stock[0x200 + GETVAR_HANDLER_BIN : 0x200 + GETVAR_HANDLER_BIN + 8] != getvar_expect:
            raise ValueError("stock getvar handler prologue at 0xB7AC does not match paciasp/sub")

    def cave_patch(name: str, off: int, blob: bytes, note: str) -> dict[str, str]:
        return {
            "name": name,
            "container": "lk",
            "body_off": hex(off),
            "file": hex(off + 0x200),
            "expect_bytes": "00" * len(blob),
            "write_bytes": blob.hex(),
            "note": note,
        }

    return [
        {
            "name": "mt6991_early_boot_hook",
            "container": "lk",
            "body_off": hex(VINIT_CALL_BIN),
            "file": hex(VINIT_CALL_BIN + 0x200),
            "expect_bytes": hook_expect.hex(),
            "write_bytes": hook_write.hex(),
            "note": "bl drv_video_init -> resident slot loader (closed-loop A)",
        },
        cave_patch("mt6991_boot_slot_loader", CAVE_BIN, loader, f"{len(loader)} B loader in text-tail cave 0xD9458"),
        cave_patch("mt6991_crc32_ieee", CRC32_BIN, crc, "self-contained bitwise CRC32 helper"),
        cave_patch("mt6991_l1_api_table", API_TBL_BIN, api, "224 B L1ApiTable (28 entries, +vol_down_key_check @0xD0, +dprintf log @0xD8)"),
        cave_patch(
            "mt6991_tick_dispatch",
            TICK_DISPATCH_BIN,
            tick_dispatch,
            f"{len(tick_dispatch)} B tick body (WDT pet + power-key edge + EVT_FASTBOOT_TICK)",
        ),
        {
            "name": "mt6991_ticker_start_hook",
            "container": "lk",
            "body_off": hex(USB_INIT_PHY_CALL_BIN),
            "file": hex(USB_INIT_PHY_CALL_BIN + 0x200),
            "expect_bytes": ticker_expect.hex(),
            "write_bytes": ticker_write.hex(),
            "note": "bl usb_init phy -> one-shot create/resume independent ticker thread, then replay",
        },
        cave_patch(
            "mt6991_ticker_start_entry",
            TICKER_START_BIN,
            ticker_start,
            f"{len(ticker_start)} B ticker thread one-shot spawn wrapper",
        ),
        cave_patch(
            "mt6991_ticker_thread_entry",
            TICKER_ENTRY_BIN,
            ticker_thread,
            f"{len(ticker_thread)} B independent 50 ms ticker thread loop",
        ),
        {
            "name": "mt6991_post_okay_delay_hook",
            "container": "lk",
            "body_off": "0xBAD4",
            "file": "0xBCD4",
            "expect_bytes": post_okay_expect.hex(),
            "write_bytes": post_okay_write.hex(),
            "note": "bl continue_state -> 100 ms delay after OKAY so host reads response before USB teardown",
        },
        cave_patch(
            "mt6991_post_okay_delay_entry",
            POST_OKAY_DELAY_BIN,
            post_okay,
            f"{len(post_okay)} B post-OKAY delay before continue_state",
        ),
        {
            "name": "mt6991_fastboot_logo_hook",
            "container": "lk",
            "body_off": hex(LOGO_CALL_BIN),
            "file": hex(LOGO_CALL_BIN + 0x200),
            "expect_bytes": logo_expect.hex(),
            "write_bytes": logo_write.hex(),
            "note": "bl fastboot logo -> slot EVT_FASTBOOT_LOGO trampoline",
        },
        cave_patch(
            "mt6991_fastboot_logo_entry",
            LOGO_ENTRY_BIN,
            logo,
            f"{len(logo)} B fastboot logo takeover (fallback to stock 0x9F690)",
        ),
        {
            "name": "mt6991_dputc_hook",
            "container": "lk",
            "body_off": hex(DPUT_HOOK_BIN),
            "file": hex(DPUT_HOOK_BIN + 0x200),
            "expect_bytes": dput_expect.hex(),
            "write_bytes": dput_write.hex(),
            "note": "bl console write -> dputc dispatcher (replay + slot dputc_cb)",
        },
        cave_patch(
            "mt6991_dputc_entry",
            DPUT_ENTRY_BIN,
            dput,
            f"{len(dput)} B console chunk dispatcher (replay 0xD6E08 + UI_STATE+0x38 cb)",
        ),
        {
            "name": "mt6991_prenotify_gate_hook",
            "container": "lk",
            "body_off": hex(GATE_HOOK_BIN),
            "file": hex(GATE_HOOK_BIN + 0x200),
            "expect_bytes": gate_expect.hex(),
            "write_bytes": gate_write.hex(),
            "note": "bl notify_boot_linux -> POLICY/ticket pre-notify gate",
        },
        cave_patch(
            "mt6991_prenotify_gate_entry",
            GATE_ENTRY_BIN,
            gate,
            f"{len(gate)} B pre-notify gate (POLICY CRC + boot_ticket + AUTO_BOOT)",
        ),
        {
            "name": "mt6991_reboot_ticket_hook",
            "container": "lk",
            "body_off": hex(TICKET_HOOK_BIN),
            "file": hex(TICKET_HOOK_BIN + 0x200),
            "expect_bytes": ticket_expect.hex(),
            "write_bytes": ticket_write.hex(),
            "note": "bl set_nonrst2(2) -> EVT_ISSUE_TICKET dispatcher",
        },
        cave_patch(
            "mt6991_reboot_ticket_entry",
            TICKET_ENTRY_BIN,
            ticket,
            f"{len(ticket)} B reboot-fastboot/recovery ticket dispatcher",
        ),
        {
            "name": "mt6991_fastboot_boot_reg_hook",
            "container": "lk",
            "body_off": hex(FBBOOT_REG_HOOK_BIN),
            "file": hex(FBBOOT_REG_HOOK_BIN + 0x200),
            "expect_bytes": fbboot_reg_expect.hex(),
            "write_bytes": fbboot_reg_write.hex(),
            "note": "bl fastboot_register -> register 'boot' command trampoline",
        },
        cave_patch(
            "mt6991_fastboot_boot_reg_entry",
            FBBOOT_REG_BIN,
            fbboot_reg,
            f"{len(fbboot_reg)} B fastboot 'boot'+'fetch' registration trampoline",
        ),
        cave_patch(
            "mt6991_fastboot_boot_dispatch",
            FBBOOT_DISP_BIN,
            fbboot_disp,
            f"{len(fbboot_disp)} B fastboot boot -> EVT_FASTBOOT_BOOT forwarder",
        ),
        cave_patch(
            "mt6991_fastboot_fetch_entry",
            FETCH_ENTRY_BIN,
            fetch,
            f"{len(fetch)} B read-only fetch:<part>:0x<off>:0x<len> handler (strict hex, DATA%08x chunks)",
        ),
        {
            "name": "mt6991_fastboot_publish_fetch_hook",
            "container": "lk",
            "body_off": hex(FETCH_PUBLISH_HOOK_BIN),
            "file": hex(FETCH_PUBLISH_HOOK_BIN + 0x200),
            "expect_bytes": fetch_publish_expect.hex(),
            "write_bytes": fetch_publish_write.hex(),
            "note": "bl fastboot_publish -> also publish max-fetch-size=8000",
        },
        cave_patch(
            "mt6991_fastboot_publish_fetch_entry",
            FETCH_PUBLISH_ENTRY_BIN,
            fetch_publish,
            f"{len(fetch_publish)} B max-fetch-size publisher (replay max-download-size)",
        ),
        {
            "name": "mt6991_fastboot_app_skip_ccci_init",
            "container": "lk",
            "body_off": hex(CCCI_EARLY_INIT_CALL_BIN),
            "file": hex(CCCI_EARLY_INIT_CALL_BIN + 0x200),
            "expect_bytes": ccci_skip_expect.hex(),
            "write_bytes": "00008052",
            "note": "fastboot app early bl ccci_init(NULL,0x63) -> mov w0,#0 (avoid duplicate modem 512MiB alloc)",
        },
        {
            "name": "mt6991_getvar_partition_size_hook",
            "container": "lk",
            "body_off": hex(GETVAR_HANDLER_BIN),
            "file": hex(GETVAR_HANDLER_BIN + 0x200),
            "expect_bytes": getvar_expect.hex(),
            "write_bytes": getvar_write.hex(),
            "note": "BTI C landing pad + b generic partition-size getvar fallback (stock body preserved)",
        },
        cave_patch(
            "mt6991_getvar_partition_size_entry",
            GETVAR_ENTRY_BIN,
            getvar,
            f"{len(getvar)} B generic partition-size:<name> getvar via bio_open/bio_close",
        ),
    ]


__all__ = [
    "ALIAS",
    "CAVE_BIN",
    "CRC32_BIN",
    "API_TBL_BIN",
    "TICK_ENTRY_BIN",
    "TICK_DISPATCH_BIN",
    "TICKER_START_BIN",
    "TICKER_ENTRY_BIN",
    "TICKER_EVENT_BIN",
    "TICKER_STARTED_BIN",
    "TICKER_PAUSE_BIN",
    "POST_OKAY_DELAY_BIN",
    "GETVAR_HANDLER_BIN",
    "GETVAR_ENTRY_BIN",
    "GETVAR_BODY_RESUME_BIN",
    "TICK_INTERVAL_MS",
    "LOGO_ENTRY_BIN",
    "VINIT_CALL_BIN",
    "VINIT_ORIG_BIN",
    "build_crc32_blob",
    "build_mt6991_api_table",
    "build_mt6991_tick_dispatch",
    "build_mt6991_ticker_start",
    "build_mt6991_ticker_thread",
    "build_mt6991_post_okay_delay",
    "build_mt6991_logo_entry",
    "build_mt6991_dputc_entry",
    "DPUT_HOOK_BIN",
    "DPUT_ENTRY_BIN",
    "build_mt6991_gate_entry",
    "build_mt6991_ticket_entry",
    "build_mt6991_fbboot_dispatch",
    "build_mt6991_fbboot_reg",
    "build_mt6991_fetch_entry",
    "build_mt6991_fetch_publish_entry",
    "build_mt6991_getvar_entry",
    "GATE_HOOK_BIN",
    "GATE_ENTRY_BIN",
    "TICKET_HOOK_BIN",
    "TICKET_ENTRY_BIN",
    "FBBOOT_REG_HOOK_BIN",
    "FBBOOT_DISP_BIN",
    "FBBOOT_REG_BIN",
    "FETCH_ENTRY_BIN",
    "FETCH_PUBLISH_ENTRY_BIN",
    "emit_mt6991_minimal_patches",
]
