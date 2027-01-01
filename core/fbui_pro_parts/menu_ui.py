#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/fbui_pro_parts/menu_ui.py -- ABL menu rendering, DebugLog panel, confirm dialog, flush."""
from __future__ import annotations

from core.brand_bitmaps import LOGO_H, LOGO_W, WORD_H, WORD_W
from core.fbui_pro_parts.symbols import (
    API_BIO_CLOSE,
    API_BIO_OPEN,
    API_BIO_READ,
    API_BIO_WRITE,
    API_BOOT_REASON,
    API_DISP_UPD,
    API_LOG_BUF_PTR,
    API_LOG_HDR_PTR,
    API_RC_BASE,
    API_UI_STATE,
    mov_imm,
)


FOOTER_ROW_B_SEG2 = "Forge your MediaTek LK. :)"
FOOTER_RIGHT_MARGIN = 16
FOOTER_SCREEN_W = 1080


def clamp_footer_built_by(built_by: str) -> str:
    """Clamp the Row B maintainer segment so it never clips past the right margin.

    Row B x-layout: 24 + tagline(16px/char) + 16 + maintainer; the maintainer
    segment must end before FOOTER_SCREEN_W - FOOTER_RIGHT_MARGIN on the 1080p
    canvas the footer already assumes. Long maintainer names truncate with '.'.
    """
    seg2_x = 24 + len(FOOTER_ROW_B_SEG2) * 16 + 16
    max_chars = (FOOTER_SCREEN_W - FOOTER_RIGHT_MARGIN - seg2_x) // 16
    if len(built_by) <= max_chars:
        return built_by
    return built_by[: max(1, max_chars - 1)].rstrip() + "."


def emit_menu_ui(
    policy_off: int = 0x7F0000,
    log_size_off: int = 0x18,
    log_start_off: int = 0x48,
    log_len_off: int = 0x4C,
    *,
    built_by: str = "Built by MengWanYu.",
    version_line: str = "v2.5.2 - 2027-01-01",
) -> str:
    """Emit flash metadata loader, ABL screen/banner/dialog/log renderers, and flush_screen."""
    # Row A "Designed by" x-offset: right of the version line (16px/char, 16px gap).
    # Row B maintainer x-offset: after the amber tagline (16px/char, 16px gap).
    _DES_X = 24 + LOGO_W + 18 + WORD_W + 12 + len(version_line) * 16 + 16
    _BUILT_X = len(FOOTER_ROW_B_SEG2) * 16 + 16
    return f"""
// ============================================================================
// load_flash_meta: reads misc@0x800 -> [sp_parent+#0x60], POLICY -> [+#0x80]
// ============================================================================
load_flash_meta:
    stp x29, x30, [sp, #-0x30]!
    stp x25, x26, [sp, #0x10]
    mov x25, x29

    adr x0, s_misc
    ldr x9, [x19, #{API_BIO_OPEN}]
    blr x9
    cbz x0, lfm_pol
    mov x26, x0
    add x1, x25, #0x60
    mov x2, #0x800
    mov x3, #32
    ldr x9, [x19, #{API_BIO_READ}]
    blr x9
    cmp x0, #32
    b.ne lfm_misc_close
    ldr w8, [x25, #0x64]
    movz w9, #0x4342
    movk w9, #0x4241, lsl #16
    cmp w8, w9
    b.ne lfm_misc_close
    mov w8, #1
    str w8, [x25, #0x204]
lfm_misc_close:
    mov x0, x26
    ldr x9, [x19, #{API_BIO_CLOSE}]
    blr x9

lfm_pol:
    adr x0, s_lkb
    ldr x9, [x19, #{API_BIO_OPEN}]
    blr x9
    cbz x0, lfm_ret
    mov x26, x0
    add x1, x25, #0x80
    {mov_imm('x2', policy_off)}
    mov x3, #32
    ldr x9, [x19, #{API_BIO_READ}]
    blr x9
    cmp x0, #32
    b.ne lfm_pol_close
    ldr w8, [x25, #0x80]
    movz w9, #0x4C50
    movk w9, #0x5943, lsl #16
    cmp w8, w9
    b.ne lfm_pol_close
    ldr w8, [x25, #0x84]
    cmp w8, #1
    b.ne lfm_pol_close
    add x0, x25, #0x80
    mov w1, #28
    bl crc32_ieee
    ldr w9, [x25, #0x9C]
    cmp w0, w9
    b.ne lfm_pol_close
    mov w8, #1
    str w8, [x25, #0x200]
lfm_pol_close:
    mov x0, x26
    ldr x9, [x19, #{API_BIO_CLOSE}]
    blr x9
lfm_ret:
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x30
    ret

// ============================================================================
// draw_mode_banner: fast partial redraw of ONLY y=96..300 (10x faster key response!)
// ============================================================================
draw_mode_banner:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    // Clear ONLY banner strip y=96..300 (h=204)
    mov w0, #0
    mov w1, #96
    mov w2, w22
    mov w3, #204
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect

    // Lookup mode entry: modes_tbl[sel] (8 B each, clamped 0..4)
    ldr w8, [x25, #0x1E0]
    cmp w8, #5
    csel w8, wzr, w8, hs
    adr x9, modes_tbl
    add x9, x9, w8, uxtw #3
    ldr w26, [x9, #0]                  // w26 = mode color
    ldrh w27, [x9, #4]                 // w27 = name offset
    ldrb w28, [x9, #6]                 // w28 = scale

    // Top rule (y=110) and bottom rule (y=286), crisp 4 px ABL divider
    mov w0, #24
    mov w1, #110
    sub w2, w22, #48
    mov w3, #4
    mov w4, w26
    bl fill_rect

    mov w0, #24
    mov w1, #286
    sub w2, w22, #48
    mov w3, #4
    mov w4, w26
    bl fill_rect

    // Mode title text (x=24, y=136)
    mov w0, #24
    mov w1, #136
    mov w2, w28
    mov w3, w26
    adr x4, modes_pool
    add x4, x4, x27
    bl draw_ascii

    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// draw_key_counters: at y=1144 ("KEYS U/D/P" + RST/Panic badge).
// Drawn when FLAG_DEBUG_LOG is ON, or when a real Panic/WDT alert is present.
// ============================================================================
draw_key_counters:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    // Determine RST / Panic state first (w27 = 1 if panic/wdt alert, else 0)
    mov w27, #0
    adr x28, s_rst_cold
    movz w3, #0xA3B8
    movk w3, #0xFF94, lsl #16          // #94A3B8 calm slate
    ldr x8, [x19, #{API_BOOT_REASON}]
    cbz x8, dkc_state_done
    ldr w9, [x8]
    cmp w9, #33
    b.eq dkc_is_panic
    cmp w9, #3
    b.eq dkc_is_wdt
    cmp w9, #9
    b.eq dkc_is_wdt
    cmp w9, #10
    b.eq dkc_is_wdt
    cmp w9, #1
    b.ne dkc_chk_br4
    adr x28, s_rst_usb
    b dkc_state_done
dkc_chk_br4:
    cmp w9, #4
    b.ne dkc_state_done
    adr x28, s_rst_reboot
    ldr x10, [x19, #{API_RC_BASE}]
    cbz x10, dkc_state_done
    ldrb w11, [x10]
    cmp w11, #1
    b.ne dkc_state_done
    ldr w11, [x10, #0xC]               // exp_type @ 0x124174 (+0x0C)
    cbnz w11, dkc_is_panic
    b dkc_state_done
dkc_is_panic:
    mov w27, #1
    adr x28, s_rst_panic
    b dkc_state_done
dkc_is_wdt:
    mov w27, #1
    adr x28, s_rst_wdt
dkc_state_done:
    // If DebugLog is OFF and no Panic/WDT alert -> keep normal ABL layout clean!
    ldr w8, [x25, #0x200]
    cbz w8, dkc_chk_alert
    ldr w8, [x25, #0x88]
    tbnz w8, #2, dkc_do_draw
dkc_chk_alert:
    cbz w27, dkc_ret

dkc_do_draw:
    // Clear thin strip y=1140..1180 (h=40)
    mov w0, #24
    mov w1, #1140
    sub w2, w22, #48
    mov w3, #40
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect

    ldr x26, [x25, #0x280]
    add x0, x25, #0xA0
    adr x1, s_keys_u
    bl buf_copy
    mov w9, #0
    cbz x26, dkc_u
    ldr w9, [x26, #0x144]
dkc_u:
    bl fmt_u32_dec
    adr x1, s_keys_d
    bl buf_copy
    mov w9, #0
    cbz x26, dkc_d
    ldr w9, [x26, #0x148]
dkc_d:
    bl fmt_u32_dec
    adr x1, s_keys_p
    bl buf_copy
    mov w9, #0
    cbz x26, dkc_p
    ldr w9, [x26, #0x14C]
dkc_p:
    bl fmt_u32_dec

    mov w0, #24
    mov w1, #1144
    mov w2, #2
    movz w3, #0xA3B8
    movk w3, #0xFF94, lsl #16          // #94A3B8 cool slate
    add x4, x25, #0xA0
    bl draw_ascii

    mov w0, #400
    mov w1, #1144
    mov w2, #2
    movz w9, #0xA3B8
    movk w9, #0xFF94, lsl #16
    movz w10, #0x7171
    movk w10, #0xFFF8, lsl #16         // #F87171 bright red alert
    cmp w27, #0
    csel w3, w9, w10, eq
    mov x4, x28
    bl draw_ascii

dkc_ret:
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// draw_brand_footer: approved ABL footer at bottom (top = H - 230)
//   Row A (y=top):    [88x88 logo] [228x62 LK-Forge wordmark] version + "Designed by MengWanYu."
//   Row B (y=top+108): "Forge your MediaTek LK. :)" (amber) + "Built by <m>." (light)
// ============================================================================
draw_brand_footer:
    stp x29, x30, [sp, #-0x30]!
    stp x25, x26, [sp, #0x10]
    mov w8, #230
    cmp w23, w8
    b.lo dbf_ret
    sub w25, w23, w8                   // w25 = top (2158 on 2388p, 2170 on 2400p)

    // Row A: 88x88 chip-hammer logo (x=24, y=top, cyan #7DE3FF)
    mov w0, #24
    mov w1, w25
    mov w2, #{LOGO_W}
    mov w3, #{LOGO_H}
    movz w4, #0xE3FF
    movk w4, #0xFF7D, lsl #16
    adr x5, brand_logo_1bpp
    bl draw_1bpp

    // 228x62 Impact LK-Forge wordmark (x=130, y=top+13, cyan #7DE3FF)
    mov w0, #{24 + LOGO_W + 18}
    add w1, w25, #{(LOGO_H - WORD_H) // 2}
    mov w2, #{WORD_W}
    mov w3, #{WORD_H}
    movz w4, #0xE3FF
    movk w4, #0xFF7D, lsl #16
    adr x5, brand_word_1bpp
    bl draw_1bpp

    // Version beside the wordmark, bottom-aligned against it (x=370, y=top+41)
    mov w0, #{24 + LOGO_W + 18 + WORD_W + 12}
    add w1, w25, #{(LOGO_H - WORD_H) // 2 + WORD_H - 34}
    mov w2, #2
    movz w3, #0xE3FF
    movk w3, #0xFF7D, lsl #16          // #7DE3FF cyan
    adr x4, s_brand_ver
    bl draw_ascii

    // "Designed by MengWanYu." right of the date (same baseline as the version)
    mov w0, #{_DES_X}
    add w1, w25, #{(LOGO_H - WORD_H) // 2 + WORD_H - 34}
    mov w2, #2
    movz w3, #0xE8F0
    movk w3, #0xFFE2, lsl #16          // #E2E8F0 crisp light
    adr x4, s_brand_author
    bl draw_ascii

    // Row B (y=top+108): amber tagline + light maintainer
    add w26, w25, #108
    mov w0, #24
    mov w1, w26
    mov w2, #2
    movz w3, #0xD54F
    movk w3, #0xFFFF, lsl #16          // #FFD54F amber
    adr x4, s_brand_line
    bl draw_ascii

    mov w0, #{24 + _BUILT_X}
    mov w1, w26
    mov w2, #2
    movz w3, #0xE8F0
    movk w3, #0xFFE2, lsl #16          // #E2E8F0 crisp light
    adr x4, s_brand_by
    bl draw_ascii

dbf_ret:
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x30
    ret

// ============================================================================
// draw_full_screen: ABL-style fastboot layout + Product Info + DebugLog + Brand Footer
// ============================================================================
draw_full_screen:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    // 1) Pure black background
    mov w0, #0
    mov w1, #0
    mov w2, w22
    mov w3, w23
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect

    // 2) Mode banner (reuses partial redraw helper)
    bl draw_mode_banner

    // 3) ABL two-line white hint (scale=3, x=24, y=336 & y=384)
    mov w0, #24
    mov w1, #336
    mov w2, #3
    mov w3, #-1
    adr x4, s_hint1
    bl draw_ascii

    mov w0, #24
    mov w1, #384
    mov w2, #3
    mov w3, #-1
    adr x4, s_hint2
    bl draw_ascii

    // 4) Lower panel: Boot Config table (in_dialog == 2) or Product Info
    ldr w8, [x25, #0x1E4]
    cmp w8, #2
    b.eq dfs_boot_cfg
    bl draw_product_info_body
    b dfs_footer
dfs_boot_cfg:
    bl draw_boot_config_panel

dfs_footer:
    // 8) LK-Forge brand footer. Legacy pages (bits 4..7 all 0) keep it on.
    //    Fine POLICY pages draw it only when FLAG_FBUI_FOOTER (bit 7) is set.
    ldr w8, [x25, #0x200]
    cbz w8, dfs_footer_draw
    ldr w8, [x25, #0x88]
    and w9, w8, #0xF0
    cbz w9, dfs_footer_draw
    tbz w8, #7, dfs_done
dfs_footer_draw:
    bl draw_brand_footer

dfs_done:
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// draw_product_info_body: Product Info rows + key counters + optional DebugLog
// ============================================================================
draw_product_info_body:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    // 4) Red "Product Info" section header (y=476, scale=3)
    mov w0, #24
    mov w1, #476
    mov w2, #3
    movz w3, #0x0000
    movk w3, #0xFFFF, lsl #16          // #FF0000 ABL red
    adr x4, s_prod_info
    bl draw_ascii

    // 5) Product Info rows (72 px step, scale=3, x=24)
    // Row 1 (y=548): PRODUCT_NAME - <product>
    add x0, x25, #0xA0
    adr x1, s_lbl_prod
    bl buf_copy
    mov x26, x0
    adr x0, s_k_product
    bl lookup_var
    mov x1, x0
    cbnz x1, r1_ok
    adr x1, s_na
r1_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #548
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 2 (y=620): lock-state row (<yes/no>)
    add x0, x25, #0xA0
    adr x1, s_lbl_lock
    bl buf_copy
    mov x26, x0
    adr x0, s_k_lock
    bl lookup_var
    mov x27, x0                        // save lock value ptr for Row 8
    mov x1, x0
    cbnz x1, r2_ok
    adr x1, s_no_lc
r2_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #620
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 3 (y=692): BOOTLOADER VERSION - <version or 1.9>
    add x0, x25, #0xA0
    adr x1, s_lbl_blver
    bl buf_copy
    mov x26, x0
    adr x0, s_k_ver
    bl lookup_var
    mov x1, x0
    cbnz x1, r3_ok
    adr x1, s_ver_def
r3_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #692
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 4 (y=764): BASEBAND VERSION - <baseband or unknown>
    add x0, x25, #0xA0
    adr x1, s_lbl_bbver
    bl buf_copy
    mov x26, x0
    adr x0, s_k_bbver
    bl lookup_var
    mov x1, x0
    cbnz x1, r4_ok
    adr x1, s_unknown
r4_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #764
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 5 (y=836): SERIAL NUMBER - <serialno>
    add x0, x25, #0xA0
    adr x1, s_lbl_sn
    bl buf_copy
    mov x26, x0
    adr x0, s_k_serial
    bl lookup_var
    mov x1, x0
    cbnz x1, r5_ok
    adr x1, s_na
r5_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #836
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 6 (y=908): SECURE BOOT - <secure>
    add x0, x25, #0xA0
    adr x1, s_lbl_sec
    bl buf_copy
    mov x26, x0
    adr x0, s_k_secure
    bl lookup_var
    mov x1, x0
    cbnz x1, r6_ok
    adr x1, s_na
r6_ok:
    mov x0, x26
    bl buf_copy
    mov w0, #24
    mov w1, #908
    mov w2, #3
    mov w3, #-1
    add x4, x25, #0xA0
    bl draw_ascii

    // Row 7 (y=980): ACTIVE SLOT - A (retry <ta>) [green] or B (retry <tb>) [yellow]
    mov w0, #24
    mov w1, #980
    mov w2, #3
    mov w3, #-1
    adr x4, s_lbl_slot
    bl draw_ascii

    ldr w8, [x25, #0x204]
    cbz w8, slot_na

    adr x0, s_k_cslot
    bl lookup_var
    mov w28, #0                        // 0=A, 1=B
    cbz x0, slot_cslot_done
    ldrb w8, [x0]
    cmp w8, #0x61                      // 'a'
    cset w28, ne
slot_cslot_done:
    add x0, x25, #0xA0
    cbnz w28, slot_use_b
    adr x1, s_slot_a_pre
    bl buf_copy
    ldrb w9, [x25, #0x6C]
    movz w26, #0xDE80
    movk w26, #0xFF4A, lsl #16         // #4ADE80 slot A green
    b slot_fmt_retry
slot_use_b:
    adr x1, s_slot_b_pre
    bl buf_copy
    ldrb w9, [x25, #0x6E]
    movz w26, #0xCC15
    movk w26, #0xFFFA, lsl #16         // #FACC15 slot B yellow
slot_fmt_retry:
    ubfx w10, w9, #4, #3
    add w10, w10, #0x30
    strb w10, [x0], #1
    mov w10, #0x29                     // ')'
    strb w10, [x0], #1
    strb wzr, [x0]
    mov w0, #360                       // 24 + len("ACTIVE SLOT - ")*24
    mov w1, #980
    mov w2, #3
    mov w3, w26
    add x4, x25, #0xA0
    bl draw_ascii
    b slot_done

slot_na:
    mov w0, #360
    mov w1, #980
    mov w2, #3
    movz w3, #0x7681
    movk w3, #0xFF6E, lsl #16
    adr x4, s_na
    bl draw_ascii
slot_done:

    // Row 8 (y=1052): DEVICE STATE - open (red) / locked (green)
    add x0, x25, #0xA0
    adr x1, s_lbl_state
    bl buf_copy
    movz w26, #0xDE80
    movk w26, #0xFF4A, lsl #16         // #4ADE80 locked green
    adr x1, s_st_locked_lc
    cbz x27, r8_draw
    ldrb w8, [x27]
    cmp w8, #0x79                      // 'y'
    b.ne r8_draw
    adr x1, s_k_lock                   // reuse hex-encoded open-state label
    movz w26, #0x0000
    movk w26, #0xFFFF, lsl #16         // #FF0000 ABL red
r8_draw:
    bl buf_copy
    mov w0, #24
    mov w1, #1052
    mov w2, #3
    mov w3, w26
    add x4, x25, #0xA0
    bl draw_ascii

    // 6) Key counters / Panic badge (only drawn in Debug mode or on Panic/WDT)
    bl draw_key_counters

    // 7) Optional DebugLog panel (ONLY when POLICY valid && FLAG_DEBUG_LOG bit2 == 1)
    ldr w8, [x25, #0x200]
    cbz w8, dpib_done
    ldr w8, [x25, #0x88]
    tbz w8, #2, dpib_done
    bl draw_debug_log

dpib_done:
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// Runtime capability helpers: check CAP_WRITE_GUARD (bit0 of L1ApiTable[0][63:48])
// ============================================================================
classic_has_wguard:
    ldrh w0, [x19, #6]
    and w0, w0, #1
    ret

// classic_cfg_step(w0=cur_row, w1=dir_0up_1dn) -> w0=next_visible_row (skips 2,3 when !CAP_WRITE_GUARD)
classic_cfg_step:
    ldrh w9, [x19, #6]
    and w9, w9, #1
    cbnz w1, ccs_down
    // Vol+ (up)
    cbnz w0, ccs_u_dec
    mov w0, #10
ccs_u_dec:
    sub w0, w0, #1
    cbnz w9, ccs_ret
    cmp w0, #2
    b.eq ccs_u_skip
    cmp w0, #3
    b.ne ccs_ret
ccs_u_skip:
    mov w0, #1
    ret
ccs_down:
    add w0, w0, #1
    cmp w0, #10
    csel w0, wzr, w0, hs
    cbnz w9, ccs_ret
    cmp w0, #2
    b.eq ccs_d_skip
    cmp w0, #3
    b.ne ccs_ret
ccs_d_skip:
    mov w0, #4
ccs_ret:
    ret

// ============================================================================
// draw_boot_config_row(w0=row_idx): pure-ASCII single-row redraw (zero flicker!)
// Rows 0..7: POLICY switches (row 7 = BURN_IN_SAVER inverted bit11);
// Row 8: Switch to Modern UI; Row 9: < Back.
// When CAP_WRITE_GUARD == 0, rows 2 (FALLBACK_RO) & 3 (PRELOADER_RO) are hidden.
// ============================================================================
draw_boot_config_row:
    stp x29, x30, [sp, #-0x50]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    str x20, [sp, #0x30]
    mov x25, x29

    cmp w0, #10
    b.hs dbcr_ret
    mov w26, w0                        // w26 = logical row_idx (0..9)
    mov w8, w26                        // w8  = visual slot
    ldrh w9, [x19, #6]
    tbnz w9, #0, dbcr_vis_ok
    cmp w26, #2
    b.eq dbcr_ret
    cmp w26, #3
    b.eq dbcr_ret
    cmp w26, #4
    b.lo dbcr_vis_ok
    sub w8, w26, #2
dbcr_vis_ok:
    mov w9, #56
    mul w8, w8, w9
    add w27, w8, #540                  // w27 = row_y = 540 + vis_slot * 56

    ldr w8, [x25, #0x1E8]              // cfg_sel (0..9)
    cmp w26, w8
    cset w28, eq                       // w28 = focused (1 or 0)

    // Clear ONLY this row strip: x=16, y=row_y-2, w=W-32, h=52
    mov w0, #16
    sub w1, w27, #2
    sub w2, w22, #32
    mov w3, #52
    movz w9, #0x0000
    movk w9, #0xFF00, lsl #16          // #000000 unfocused
    movz w10, #0x1E29
    movk w10, #0xFF16, lsl #16         // #161E29 subtle focused highlight
    cmp w28, #0
    csel w4, w10, w9, ne
    bl fill_rect

    // Draw '>' cursor at x=24 when focused
    cbz w28, dbcr_badge
    mov w0, #24
    mov w1, w27
    mov w2, #3
    movz w3, #0xCC15
    movk w3, #0xFFFA, lsl #16          // #FACC15 amber cursor
    adr x4, s_cfg_cur_on
    bl draw_ascii

dbcr_badge:
    adr x20, classic_cfg_tbl
    add x20, x20, w26, uxtw #2         // x20 = &classic_cfg_tbl[row_idx]
    ldrb w8, [x20, #0]                 // bit_idx
    ldrb w9, [x20, #1]                 // kind (0=toggle, 1=modern_ui, 2=back)
    cbnz w9, dbcr_badge_act

    // kind == 0: evaluate effective POLICY flag state (bit11 is inverted: 0=ON, 1=OFF)
    cmp w8, #11
    cset w10, eq                       // default ON (1) for bit11 when policy_valid==0
    ldr w11, [x25, #0x200]
    cbz w11, dbcr_have_bit
    ldr w12, [x25, #0x88]
    // Legacy bit3 fallback when bits 4..7 are all 0
    cmp w8, #4
    b.lo dbcr_direct_bit
    cmp w8, #6
    b.hi dbcr_direct_bit
    tst w12, #0xF0
    b.ne dbcr_direct_bit
    mov w8, #3
dbcr_direct_bit:
    lsr w10, w12, w8
    and w10, w10, #1
    cmp w8, #11
    b.ne dbcr_have_bit
    eor w10, w10, #1                   // FLAG_AOD_DISABLE: 0 -> [ON ], 1 -> [OFF]
dbcr_have_bit:
    cbz w10, dbcr_badge_off
    movz w3, #0xDE80
    movk w3, #0xFF4A, lsl #16          // #4ADE80 [ON ] green
    adr x4, s_cfg_on
    b dbcr_draw_badge
dbcr_badge_off:
    movz w9, #0xA3B8
    movk w9, #0xFF94, lsl #16          // #94A3B8 focused [OFF]
    movz w10, #0x7681
    movk w10, #0xFF6E, lsl #16         // #6E7681 dim [OFF]
    cmp w28, #0
    csel w3, w9, w10, ne
    adr x4, s_cfg_off
    b dbcr_draw_badge
dbcr_badge_act:
    movz w9, #0xA3B8
    movk w9, #0xFF94, lsl #16
    movz w10, #0x7681
    movk w10, #0xFF6E, lsl #16
    cmp w28, #0
    csel w3, w9, w10, ne
    adr x4, s_cfg_act
dbcr_draw_badge:
    mov w0, #72
    mov w1, w27
    mov w2, #3
    bl draw_ascii

    // Label at x=216, y=row_y, scale=3
    ldrb w9, [x20, #1]                 // kind
    ldrh w10, [x20, #2]                // str_off
    cmp w9, #1
    b.eq dbcr_col_mod
    cmp w9, #2
    b.eq dbcr_col_back
    mov w9, #-1                        // #FFFFFF focused toggle label
    movz w11, #0xD5E1
    movk w11, #0xFFCB, lsl #16         // #CBD5E1 unfocused toggle label
    cmp w28, #0
    csel w3, w9, w11, ne
    b dbcr_draw_lbl
dbcr_col_mod:
    movz w9, #0xE3FF
    movk w9, #0xFF7D, lsl #16          // #7DE3FF focused Modern UI
    movz w11, #0xBDF8
    movk w11, #0xFF38, lsl #16         // #38BDF8 unfocused Modern UI
    cmp w28, #0
    csel w3, w9, w11, ne
    b dbcr_draw_lbl
dbcr_col_back:
    movz w9, #0xCC15
    movk w9, #0xFFFA, lsl #16          // #FACC15 focused Back
    movz w11, #0xA3B8
    movk w11, #0xFF94, lsl #16         // #94A3B8 unfocused Back
    cmp w28, #0
    csel w3, w9, w11, ne
dbcr_draw_lbl:
    mov w0, #216
    mov w1, w27
    mov w2, #3
    adr x4, classic_cfg_pool
    add x4, x4, x10
    bl draw_ascii

dbcr_ret:
    ldr x20, [sp, #0x30]
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x50
    ret

// ============================================================================
// draw_boot_config_panel: replaces lower half y=468..H-236 in-place (zero top flicker)
// ============================================================================
draw_boot_config_panel:
    stp x29, x30, [sp, #-0x30]!
    stp x25, x26, [sp, #0x10]
    mov x25, x29

    // Clear lower half only: y=468 .. bottom (bottom = H - 236 if H > 236 else H)
    mov w8, #236
    cmp w23, w8
    sub w9, w23, w8
    csel w26, w9, w23, hi
    mov w8, #468
    cmp w26, w8
    b.ls dbcp_hdr
    mov w0, #0
    mov w1, #468
    mov w2, w22
    sub w3, w26, #468
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect

dbcp_hdr:
    mov w0, #24
    mov w1, #476
    mov w2, #3
    movz w3, #0xCC15
    movk w3, #0xFFFA, lsl #16          // #FACC15 Boot Config header
    adr x4, s_cfg_hdr
    bl draw_ascii

    mov w26, #0
dbcp_lp:
    mov w0, w26
    bl draw_boot_config_row
    add w26, w26, #1
    cmp w26, #10
    b.lo dbcp_lp

    mov w8, #236
    cmp w23, w8
    sub w9, w23, w8
    csel w26, w9, w23, hi

    mov w8, #1126
    cmp w26, w8
    b.lo dbcp_keys
    mov w0, #24
    mov w1, #1124
    sub w2, w22, #48
    mov w3, #2
    movz w4, #0x323C
    movk w4, #0xFF26, lsl #16
    bl fill_rect

dbcp_keys:
    bl draw_key_counters

    mov w8, #1224
    cmp w26, w8
    b.lo dbcp_ret
    mov w0, #24
    mov w1, #1192
    mov w2, #2
    movz w3, #0xA3B8
    movk w3, #0xFF94, lsl #16
    adr x4, s_cfg_hint
    bl draw_ascii

dbcp_ret:
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x30
    ret

// ============================================================================
// restore_product_info_panel: clears lower half y=468..H-236 & restores Product Info
// ============================================================================
restore_product_info_panel:
    stp x29, x30, [sp, #-0x20]!
    mov w8, #236
    cmp w23, w8
    sub w9, w23, w8
    csel w10, w9, w23, hi
    mov w8, #468
    cmp w10, w8
    b.ls rpip_draw
    mov w0, #0
    mov w1, #468
    mov w2, w22
    sub w3, w10, #468
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect
rpip_draw:
    bl draw_product_info_body
    ldp x29, x30, [sp], #0x20
    ret

// ============================================================================
// classic_refresh_key_counters: clears y=1140..1180 strip before drawing key counters
// (erases stale KEYS strip cleanly when DEBUG_MODE is toggled OFF)
// ============================================================================
classic_refresh_key_counters:
    stp x29, x30, [sp, #-0x20]!
    mov w8, #236
    cmp w23, w8
    sub w9, w23, w8
    csel w10, w9, w23, hi
    mov w8, #1180
    cmp w10, w8
    b.lo crkc_draw
    mov w0, #24
    mov w1, #1140
    sub w2, w22, #48
    mov w3, #40
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect
crkc_draw:
    bl draw_key_counters
    ldp x29, x30, [sp], #0x20
    ret

// ============================================================================
// draw_boot_config_notice(x0=cstr): transient 1-line ASCII notice at y=1240
// ============================================================================
draw_boot_config_notice:
    stp x29, x30, [sp, #-0x20]!
    str x25, [sp, #0x10]
    mov x25, x0
    mov w8, #236
    cmp w23, w8
    sub w9, w23, w8
    csel w10, w9, w23, hi
    mov w8, #1276
    cmp w10, w8
    b.lo dbcn_ret
    mov w0, #24
    mov w1, #1236
    sub w2, w22, #48
    mov w3, #40
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect
    mov w0, #24
    mov w1, #1240
    mov w2, #2
    movz w3, #0xCC15
    movk w3, #0xFFFA, lsl #16
    mov x4, x25
    bl draw_ascii
dbcn_ret:
    ldr x25, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret

// ============================================================================
// classic_mutate_policy(w0=bit_idx, w1=op) -> w0=new_flags
//   op=0: toggle bit_idx (expands legacy bit3 -> bit4..7 when toggling bit4..6)
//   op=1: clear bit_idx (e.g. clear bit10 FLAG_UI_CLASSIC)
// Syncs legacy bit3, recomputes IEEE CRC32, updates UI_STATE+0x34 & cache, writes UFS.
// ============================================================================
classic_mutate_policy:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29
    mov w27, w0                        // bit_idx
    mov w28, w1                        // op (0=toggle, 1=clear)

    // Ensure valid v1 POLICY header if flash was blank/invalid
    ldr w8, [x25, #0x200]
    cbnz w8, cmp_have
    stp xzr, xzr, [x25, #0x80]
    stp xzr, xzr, [x25, #0x90]
    movz w9, #0x4C50
    movk w9, #0x5943, lsl #16          // "PLCY"
    str w9, [x25, #0x80]
    mov w9, #1
    str w9, [x25, #0x84]
    movz w9, #0x03F9                   // DEFAULT_POLICY_FLAGS
    str w9, [x25, #0x88]
    mov w9, #1
    str w9, [x25, #0x200]
cmp_have:
    ldr w8, [x25, #0x88]
    // If toggling bit4..6 on a legacy page (bits 4..7 == 0), expand legacy overlay first
    cbnz w28, cmp_apply
    cmp w27, #4
    b.lo cmp_apply
    cmp w27, #6
    b.hi cmp_apply
    tst w8, #0xF0
    b.ne cmp_apply
    orr w8, w8, #0x80                  // keep FLAG_FBUI_FOOTER enabled
    tbz w8, #3, cmp_apply
    orr w8, w8, #0x70                  // expand legacy bit3 -> bit4|bit5|bit6
cmp_apply:
    mov w9, #1
    lsl w9, w9, w27
    cbnz w28, cmp_clear
    eor w8, w8, w9
    b cmp_sync_b3
cmp_clear:
    bic w8, w8, w9
cmp_sync_b3:
    tst w8, #0xF0
    b.eq cmp_store
    bic w8, w8, #0x08
    tst w8, #0x70
    b.eq cmp_store
    orr w8, w8, #0x08
cmp_store:
    str w8, [x25, #0x88]

    ldr x10, [x19, #{API_UI_STATE}]
    cbz x10, cmp_crc
    str w8, [x10, #0x34]

cmp_crc:
    add x0, x25, #0x80
    mov w1, #28
    bl crc32_ieee
    str w0, [x25, #0x9C]
    bl cache_save_meta

    // Persist 32 B POLICY to work_slot@0x7F0000
    adr x0, s_lkb
    ldr x9, [x19, #{API_BIO_OPEN}]
    cbz x9, cmp_done
    blr x9
    cbz x0, cmp_done
    mov x26, x0
    add x1, x25, #0x80
    {mov_imm('x2', policy_off)}
    mov x3, #32
    ldr x9, [x19, #{API_BIO_WRITE}]
    cbz x9, cmp_close
    blr x9
cmp_close:
    mov x0, x26
    ldr x9, [x19, #{API_BIO_CLOSE}]
    blr x9
cmp_done:
    ldr w0, [x25, #0x88]
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// is_noisy_log_line(x0=line_start) -> w0 = 1 if noisy key/usb/disp spam, else 0
// ============================================================================
is_noisy_log_line:
    stp x29, x30, [sp, #-0x20]!
    str x20, [sp, #0x10]
    mov x20, x0
    adr x1, s_ign_key
    bl has_substr_ci
    cbnz w0, inl_yes
    mov x0, x20
    adr x1, s_ign_vol
    bl has_substr_ci
    cbnz w0, inl_yes
    mov x0, x20
    adr x1, s_ign_usb
    bl has_substr_ci
    cbnz w0, inl_yes
    mov x0, x20
    adr x1, s_ign_disp1
    bl has_substr_ci
    cbnz w0, inl_yes
    mov x0, x20
    adr x1, s_ign_disp2
    bl has_substr_ci
    cbnz w0, inl_yes
    mov w0, wzr
    b inl_ret
inl_yes:
    mov w0, #1
inl_ret:
    ldr x20, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret

// ============================================================================
// draw_debug_log: renders last <=16 meaningful lines from LK log_store (filters key/usb spam!)
// ============================================================================
draw_debug_log:
    stp x29, x30, [sp, #-0x50]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    mov w0, #24
    mov w1, #1124
    sub w2, w22, #48
    mov w3, #2
    movz w4, #0x323C
    movk w4, #0xFF26, lsl #16
    bl fill_rect

    mov w0, #24
    mov w1, #1192
    mov w2, #2
    movz w3, #0xA3B8
    movk w3, #0xFF94, lsl #16
    adr x4, s_dbg_hdr
    bl draw_ascii

    ldr x8, [x19, #{API_LOG_HDR_PTR}]
    cbz x8, ddl_none
    ldr x9, [x8]
    cbz x9, ddl_none
    ldr x8, [x19, #{API_LOG_BUF_PTR}]
    cbz x8, ddl_none
    ldr x10, [x8]
    cbz x10, ddl_none

    ldr w11, [x9, #0x10]
    tbz w11, #9, ddl_none
    ldr w12, [x9, #{log_size_off}]
    ldr w13, [x9, #{log_start_off}]
    ldr w14, [x9, #{log_len_off}]
    cbz w14, ddl_none
    add w15, w13, w14
    cmp w15, w12
    b.hi ddl_none

    // Scan backwards up to 8192 bytes (wide enough to look past any usb_online/detect_key spam!)
    add x26, x10, w13, uxtw
    add x27, x26, w14, uxtw
    movz w8, #8192
    cmp w14, w8
    csel w8, w14, w8, lo
    sub x28, x27, w8, uxtw

    // Collect up to 16 meaningful lines (using callee-saved x26=cnt, x27=cursor)
    mov w26, #0
ddl_scan:
    cmp w26, #16
    b.hs ddl_render
    cmp x27, x28
    b.ls ddl_render
ddl_skip_nl:
    cmp x27, x28
    b.ls ddl_render
    sub x14, x27, #1
    ldrb w15, [x14]
    cmp w15, #0x0A
    b.eq ddl_dec_nl
    cmp w15, #0x0D
    b.eq ddl_dec_nl
    cbz w15, ddl_dec_nl
    b ddl_find_bol
ddl_dec_nl:
    mov x27, x14
    b ddl_skip_nl
ddl_find_bol:
    mov x14, x27
ddl_bol_lp:
    cmp x14, x28
    b.ls ddl_got_line
    sub x15, x14, #1
    ldrb w16, [x15]
    cmp w16, #0x0A
    b.eq ddl_got_line
    cbz w16, ddl_got_line
    mov x14, x15
    b ddl_bol_lp
ddl_got_line:
    mov x27, x14                       // advance cursor to start of this line
    // Copy up to 58 chars into temp scratch [x25+#0x208] to test noise filter cleanly
    add x10, x25, #0x208
    mov w11, #0
ddl_flt_cp:
    cmp w11, #58
    b.hs ddl_flt_end
    ldrb w12, [x27, w11, uxtw]
    cbz w12, ddl_flt_end
    cmp w12, #0x0A
    b.eq ddl_flt_end
    cmp w12, #0x0D
    b.eq ddl_flt_end
    strb w12, [x10, w11, uxtw]
    add w11, w11, #1
    b ddl_flt_cp
ddl_flt_end:
    strb wzr, [x10, w11, uxtw]
    mov x0, x10
    bl is_noisy_log_line
    cbnz w0, ddl_scan                  // skip noisy detect_key / usb_online / DISP lines!

    add x11, x25, #0x120
    str x27, [x11, w26, uxtw #3]
    add w26, w26, #1
    b ddl_scan

ddl_render:
    cbz w26, ddl_none
    sub w26, w26, #1
    mov w27, #1236
ddl_draw_lp:
    cmp w26, #0
    b.lt ddl_done
    // Stay strictly above the H-230 brand footer on shorter landscape screens
    cmp w23, #240
    b.lo ddl_done
    add w8, w27, #32
    sub w9, w23, #240
    cmp w8, w9
    b.hi ddl_done
    add x8, x25, #0x120
    ldr x9, [x8, w26, uxtw #3]
    add x10, x25, #0x208
    mov w11, #0
ddl_cp_lp:
    cmp w11, #58
    b.hs ddl_cp_end
    ldrb w12, [x9, w11, uxtw]
    cbz w12, ddl_cp_end
    cmp w12, #0x0A
    b.eq ddl_cp_end
    cmp w12, #0x0D
    b.eq ddl_cp_end
    cmp w12, #0x20
    b.lo ddl_sub_sp
    cmp w12, #0x7E
    b.hi ddl_sub_sp
    b ddl_put_ch
ddl_sub_sp:
    mov w12, #0x20
ddl_put_ch:
    strb w12, [x10, w11, uxtw]
    add w11, w11, #1
    b ddl_cp_lp
ddl_cp_end:
    strb wzr, [x10, w11, uxtw]

    add x0, x25, #0x208
    bl classify_log_color
    mov w3, w0
    mov w0, #24
    mov w1, w27
    mov w2, #2
    add x4, x25, #0x208
    bl draw_ascii

    add w27, w27, #46
    sub w26, w26, #1
    b ddl_draw_lp

ddl_none:
    mov w0, #24
    mov w1, #1236
    mov w2, #2
    movz w3, #0x6370
    movk w3, #0xFF5A, lsl #16
    adr x4, s_dbg_empty
    bl draw_ascii

ddl_done:
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x50
    ret

// ============================================================================
// draw_dialog: clean centered YES/NO confirmation card (default NO, CANCEL)
// ============================================================================
draw_dialog:
    stp x29, x30, [sp, #-0x40]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    mov x25, x29

    ldr w8, [x25, #0x1E0]
    cmp w8, #5
    csel w8, wzr, w8, hs
    adr x9, modes_tbl
    add x9, x9, w8, uxtw #3
    ldr w26, [x9, #0]
    ldrh w27, [x9, #4]

    mov w0, #96
    mov w1, #820
    mov w2, #888
    mov w3, #580
    mov w4, w26
    bl fill_rect

    mov w0, #98
    mov w1, #822
    mov w2, #884
    mov w3, #576
    movz w4, #0x1920
    movk w4, #0xFF14, lsl #16
    bl fill_rect

    mov w0, #148
    mov w1, #864
    mov w2, #2
    movz w3, #0x7681
    movk w3, #0xFF6E, lsl #16
    adr x4, s_dlg_hdr
    bl draw_ascii

    mov w0, #148
    mov w1, #912
    mov w2, #4
    mov w3, w26
    adr x4, modes_pool
    add x4, x4, x27
    bl draw_ascii

    ldr w28, [x25, #0x1E8]             // 0=YES (top), 1=NO (bottom)

    mov w0, #148
    mov w1, #1024
    mov w2, #784
    mov w3, #104
    movz w9, #0x242E
    movk w9, #0xFF1E, lsl #16
    cmp w28, #0
    csel w4, w26, w9, eq
    bl fill_rect

    mov w0, #196
    mov w1, #1052
    mov w2, #3
    movz w9, #0x0000
    movk w9, #0xFF00, lsl #16
    mov w10, #-1
    cmp w28, #0
    csel w3, w9, w10, eq
    adr x4, s_yes_sel
    adr x5, s_yes_dim
    cmp w28, #0
    csel x4, x4, x5, eq
    bl draw_ascii

    mov w0, #148
    mov w1, #1158
    mov w2, #784
    mov w3, #104
    movz w9, #0x242E
    movk w9, #0xFF1E, lsl #16
    cmp w28, #1
    csel w4, w26, w9, eq
    bl fill_rect

    mov w0, #196
    mov w1, #1186
    mov w2, #3
    movz w9, #0x0000
    movk w9, #0xFF00, lsl #16
    mov w10, #-1
    cmp w28, #1
    csel w3, w9, w10, eq
    adr x4, s_no_sel
    adr x5, s_no_dim
    cmp w28, #1
    csel x4, x4, x5, eq
    bl draw_ascii

    mov w0, #148
    mov w1, #1322
    mov w2, #2
    movz w3, #0x7681
    movk w3, #0xFF6E, lsl #16
    adr x4, s_dlg_hint
    bl draw_ascii

    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x40
    ret

// ============================================================================
// classify_log_color(x0=line_cstr) -> w0 = ARGB color
// ============================================================================
classify_log_color:
    stp x29, x30, [sp, #-0x20]!
    str x20, [sp, #0x10]
    mov x20, x0

    adr x1, s_kw_err
    bl has_substr_ci
    cbnz w0, clc_red
    mov x0, x20
    adr x1, s_kw_fail
    bl has_substr_ci
    cbnz w0, clc_red
    mov x0, x20
    adr x1, s_kw_panic
    bl has_substr_ci
    cbnz w0, clc_red
    mov x0, x20
    adr x1, s_kw_abort
    bl has_substr_ci
    cbnz w0, clc_red
    mov x0, x20
    adr x1, s_kw_halt
    bl has_substr_ci
    cbnz w0, clc_red
    mov x0, x20
    adr x1, s_kw_warn
    bl has_substr_ci
    cbnz w0, clc_yel

    movz w0, #0xA896
    movk w0, #0xFF7F, lsl #16          // #7FA896 normal sage
    b clc_ret
clc_yel:
    movz w0, #0xCC15
    movk w0, #0xFFFA, lsl #16          // #FACC15 warn yellow
    b clc_ret
clc_red:
    movz w0, #0x7171
    movk w0, #0xFFF8, lsl #16          // #F87171 error red
clc_ret:
    ldr x20, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret

// has_substr_ci(x0=haystack, x1=lower_needle) -> w0 = 1 if found else 0 (bounded 64)
has_substr_ci:
    mov w8, #64
hs_outer:
    cbz w8, hs_no
    ldrb w9, [x0]
    cbz w9, hs_no
    mov x10, x0
    mov x11, x1
hs_inner:
    ldrb w12, [x11], #1
    cbz w12, hs_yes
    ldrb w13, [x10], #1
    cbz w13, hs_no
    cmp w13, #0x41
    b.lo hs_cmp
    cmp w13, #0x5A
    b.hi hs_cmp
    add w13, w13, #0x20
hs_cmp:
    cmp w13, w12
    b.eq hs_inner
    add x0, x0, #1
    sub w8, w8, #1
    b hs_outer
hs_yes:
    mov w0, #1
    ret
hs_no:
    mov w0, #0
    ret

// ============================================================================
// classic_dim_fb_once: dims full framebuffer ONCE by RGB * 97 >> 8 (~38%)
// ============================================================================
classic_dim_fb_once:
    mov w1, #97
    mov w2, #0
cdfo_y:
    cmp w2, w23
    b.ge cdfo_ret
    umull x8, w2, w24
    add x8, x21, x8
    mov w3, w22
cdfo_x:
    cbz w3, cdfo_ny
    ldr w4, [x8]
    and w5, w4, #0xFF
    mul w5, w5, w1
    lsr w6, w5, #8
    ubfx w5, w4, #8, #8
    mul w5, w5, w1
    lsr w5, w5, #8
    orr w6, w6, w5, lsl #8
    ubfx w5, w4, #16, #8
    mul w5, w5, w1
    lsr w5, w5, #8
    orr w6, w6, w5, lsl #16
    orr w6, w6, #0xFF000000
    str w6, [x8], #4
    sub w3, w3, #1
    b cdfo_x
cdfo_ny:
    add w2, w2, #1
    b cdfo_y
cdfo_ret:
    ret

// ============================================================================
// classic_fmt_size_mib(x0=dst, x1=bytes) -> x0 = new dst at NUL ("XX.X MiB" or "N KiB")
// ============================================================================
classic_fmt_size_mib:
    stp x29, x30, [sp, #-0x20]!
    str x19, [sp, #0x10]
    mov x19, x1
    movz x8, #0x10, lsl #16            // 1 MiB = 0x100000
    cmp x19, x8
    b.lo cfsm_kib
    lsr x9, x19, #20                   // whole MiB
    and x10, x19, #0xFFFFF
    mov w11, #10
    mul x10, x10, x11
    add x10, x10, #0x80000
    lsr x10, x10, #20                  // tenths (0..10)
    cmp w10, #10
    b.lo cfsm_mib_ok
    mov w10, #0
    add w9, w9, #1
cfsm_mib_ok:
    str w10, [sp, #0x18]
    bl fmt_u32_dec
    mov w8, #0x2E                      // '.'
    strb w8, [x0], #1
    ldr w10, [sp, #0x18]
    add w10, w10, #0x30
    strb w10, [x0], #1
    adr x1, s_unit_mib
    bl buf_copy
    b cfsm_ret
cfsm_kib:
    add x9, x19, #512
    lsr x9, x9, #10
    cbnz w9, cfsm_kib_nz
    mov w9, #1
cfsm_kib_nz:
    bl fmt_u32_dec
    adr x1, s_unit_kib
    bl buf_copy
cfsm_ret:
    ldr x19, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret

// ============================================================================
// classic_draw_predim_toast(w0=sec_1_10): un-dimmed warm-amber bottom bar
// ============================================================================
classic_draw_predim_toast:
    stp x29, x30, [sp, #-0x80]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    cmp w22, #320
    b.lo cdpt_ret
    cmp w23, #320
    b.lo cdpt_ret

    // Clamp sec to 1..10
    cmp w0, #1
    mov w8, #1
    csel w25, w8, w0, lo
    cmp w25, #10
    mov w8, #10
    csel w25, w8, w25, hi              // w25 = sec

    mov w26, #24                       // tx = 24
    sub w27, w22, #48                  // tw = W - 48
    sub w28, w23, #196                 // ty = H - 148 - 48

    // 3 px crisp amber border + opaque dark amber interior
    mov w0, w26
    mov w1, w28
    mov w2, w27
    mov w3, #148
    movz w4, #0xCC15
    movk w4, #0xFFFA, lsl #16          // #FACC15 amber
    bl fill_rect

    add w0, w26, #3
    add w1, w28, #3
    sub w2, w27, #6
    mov w3, #142
    movz w4, #0x1408
    movk w4, #0xFF1A, lsl #16          // #1A1408 dark amber interior
    bl fill_rect

    // Left inverted [!] badge
    add w0, w26, #22
    add w1, w28, #22
    mov w2, #64
    mov w3, #44
    movz w4, #0xCC15
    movk w4, #0xFFFA, lsl #16
    bl fill_rect
    add w0, w26, #30
    add w1, w28, #28
    mov w2, #2
    movz w3, #0x0000
    movk w3, #0xFF00, lsl #16
    adr x4, s_pd_bang
    bl draw_ascii

    // Line 1: "Idle: burn-in saver in Xs" in [sp, #0x30..#0x6F]
    add x0, sp, #0x30
    adr x1, s_pd_pre
    bl buf_copy
    mov w9, w25
    bl fmt_u32_dec
    mov w8, #0x73                      // 's'
    strb w8, [x0], #1
    strb wzr, [x0]
    add w0, w26, #104
    add w1, w28, #28
    mov w2, #2
    movz w3, #0xE047
    movk w3, #0xFFFD, lsl #16          // #FDE047 bright warm yellow
    add x4, sp, #0x30
    bl draw_ascii

    // Right countdown pill "[Xs]" or "[ Xs]" at scale=3
    add x0, sp, #0x70
    mov w8, #0x5B                      // '['
    strb w8, [x0], #1
    cmp w25, #10
    b.hs cdpt_no_sp
    mov w8, #0x20
    strb w8, [x0], #1
cdpt_no_sp:
    mov w9, w25
    bl fmt_u32_dec
    mov w8, #0x73                      // 's'
    strb w8, [x0], #1
    mov w8, #0x5D                      // ']'
    strb w8, [x0], #1
    strb wzr, [x0]
    add w0, w26, w27
    sub w0, w0, #156
    add w1, w28, #22
    mov w2, #3
    movz w3, #0xCC15
    movk w3, #0xFFFA, lsl #16
    add x4, sp, #0x70
    bl draw_ascii

    // Line 2: wake hint
    add w0, w26, #104
    add w1, w28, #74
    mov w2, #2
    movz w3, #0xD29A
    movk w3, #0xFFE5, lsl #16          // #E5D29A warm cream
    adr x4, s_pd_hint
    bl draw_ascii

    // Bottom amber progress track (sec / 10)
    add w0, w26, #22
    add w1, w28, #122
    sub w2, w27, #44
    mov w3, #10
    movz w4, #0x260C
    movk w4, #0xFF33, lsl #16
    bl fill_rect

    sub w8, w27, #44
    mul w8, w8, w25
    mov w9, #10
    udiv w2, w8, w9
    cbz w2, cdpt_ret
    add w0, w26, #22
    add w1, w28, #122
    mov w3, #10
    movz w4, #0xCC15
    movk w4, #0xFFFA, lsl #16
    bl fill_rect

cdpt_ret:
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x80
    ret

// ============================================================================
// classic_draw_aod_screen(w0=drift_idx_0_3): pure black OLED + drifting dim badge
// ============================================================================
classic_draw_aod_screen:
    stp x29, x30, [sp, #-0x30]!
    stp x25, x26, [sp, #0x10]
    and w25, w0, #3
    mov w0, #0
    mov w1, #0
    mov w2, w22
    mov w3, w23
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect

    // Compute drifted (ax, ay) across 4 quadrants (zero pixel burn-in)
    lsr w8, w22, #2                    // W/4
    lsr w9, w23, #2                    // H/4
    tst w25, #1
    b.eq cdas_x0
    add w26, w8, w8                    // W/2 - 140
    sub w26, w26, #140
    b cdas_y
cdas_x0:
    mov w26, #64
cdas_y:
    tst w25, #2
    b.eq cdas_y0
    add w8, w9, w9                     // H/2 + 80
    add w25, w8, #80
    b cdas_draw
cdas_y0:
    mov w25, w9
cdas_draw:
    mov w0, w26
    mov w1, w25
    mov w2, #2
    movz w3, #0x4654
    movk w3, #0xFF3E, lsl #16          // #3E4654 low-luminance OLED-safe slate
    adr x4, s_aod_l1
    bl draw_ascii

    mov w0, w26
    add w1, w25, #44
    mov w2, #2
    movz w3, #0x323E
    movk w3, #0xFF2A, lsl #16          // #2A323E dimmer wake hint
    adr x4, s_aod_l2
    bl draw_ascii

    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x30
    ret

// ============================================================================
// classic_draw_handoff_screen(w0=kind, x1=dl_size, w2=stage)
//   kind: 0=RAM BOOT (cyan), 1=UEFI (purple), 2=CONTINUE (green)
//   stage: 1=first draw (dims backdrop once), 2=final stage (100% progress)
// ============================================================================
classic_draw_handoff_screen:
    stp x29, x30, [sp, #-0xB0]!
    stp x20, x25, [sp, #0x10]
    stp x26, x27, [sp, #0x20]
    str x28, [sp, #0x30]
    cmp w22, #320
    b.lo cdhs_ret
    cmp w23, #320
    b.lo cdhs_ret

    str w0, [sp, #0x38]                // kind
    str x1, [sp, #0x40]                // dl_size
    str w2, [sp, #0x48]                // stage

    // Dim backdrop ONCE on stage <= 1 or CONTINUE
    cmp w2, #1
    b.ls cdhs_do_dim
    cmp w0, #2
    b.ne cdhs_no_dim
cdhs_do_dim:
    bl classic_dim_fb_once
cdhs_no_dim:
    ldr w8, [sp, #0x38]                // kind
    cmp w8, #1
    b.eq cdhs_uefi
    cmp w8, #2
    b.eq cdhs_cont

    // kind == 0: RAM BOOT (cyan #38BDF8)
    movz w20, #0xBDF8
    movk w20, #0xFF38, lsl #16
    adr x9, s_ho_ram_h
    adr x10, s_ho_ram_1
    adr x11, s_ho_ram_3
    str x9, [sp, #0x50]
    str x10, [sp, #0x58]
    str x11, [sp, #0x60]
    add x0, sp, #0x68
    ldr w12, [sp, #0x48]
    cmp w12, #2
    b.hs cdhs_ram_s2
    adr x1, s_ho_ram_s1
    b cdhs_ram_fmt
cdhs_ram_s2:
    adr x1, s_ho_ram_s2
cdhs_ram_fmt:
    bl buf_copy
    ldr x1, [sp, #0x40]
    bl classic_fmt_size_mib
    mov w8, #0x29                      // ')'
    strb w8, [x0], #1
    strb wzr, [x0]
    b cdhs_layout

cdhs_uefi:
    movz w20, #0x84FC
    movk w20, #0xFFC0, lsl #16         // #C084FC vivid purple
    adr x9, s_ho_uefi_h
    adr x10, s_ho_uefi_1
    adr x11, s_ho_uefi_3
    str x9, [sp, #0x50]
    str x10, [sp, #0x58]
    str x11, [sp, #0x60]
    add x0, sp, #0x68
    adr x1, s_ho_uefi_2
    bl buf_copy
    b cdhs_layout

cdhs_cont:
    movz w20, #0xDE80
    movk w20, #0xFF4A, lsl #16         // #4ADE80 ok green
    adr x9, s_ho_cnt_h
    adr x10, s_ho_cnt_1
    adr x11, s_ho_cnt_3
    str x9, [sp, #0x50]
    str x10, [sp, #0x58]
    str x11, [sp, #0x60]
    add x0, sp, #0x68
    adr x1, s_ho_cnt_2
    bl buf_copy

cdhs_layout:
    // dw = min(920, W - 32), dh = 468
    sub w8, w22, #32
    mov w9, #920
    cmp w8, w9
    csel w27, w9, w8, hi               // w27 = dw
    sub w8, w22, w27
    lsr w25, w8, #1                    // w25 = dx
    mov w9, #468
    sub w8, w23, w9
    lsr w26, w8, #1                    // w26 = dy

    // 3 px accent frame + #10151C dark interior
    mov w0, w25
    mov w1, w26
    mov w2, w27
    mov w3, #468
    mov w4, w20
    bl fill_rect

    add w0, w25, #3
    add w1, w26, #3
    sub w2, w27, #6
    mov w3, #462
    movz w4, #0x151C
    movk w4, #0xFF10, lsl #16
    bl fill_rect

    // Inverted 96 px accent header bar
    add w0, w25, #3
    add w1, w26, #3
    sub w2, w27, #6
    mov w3, #96
    mov w4, w20
    bl fill_rect

    // Center header string at scale=4 (32 px/char)
    ldr x8, [sp, #0x50]
    mov w9, #0
cdhs_hlen:
    ldrb w10, [x8, w9, uxtw]
    cbz w10, cdhs_hlen_ok
    add w9, w9, #1
    b cdhs_hlen
cdhs_hlen_ok:
    lsl w9, w9, #5                     // hlen * 32
    cmp w27, w9
    b.ls cdhs_hx_fb
    sub w0, w27, w9
    lsr w0, w0, #1
    add w0, w25, w0
    b cdhs_hdr_go
cdhs_hx_fb:
    add w0, w25, #24
cdhs_hdr_go:
    add w1, w26, #22
    mov w2, #4
    movz w3, #0x0000
    movk w3, #0xFF00, lsl #16
    ldr x4, [sp, #0x50]
    bl draw_ascii

    // Primary line (scale=3 white) + status detail (scale=2 accent)
    add w0, w25, #44
    add w1, w26, #138
    mov w2, #3
    mov w3, #-1
    ldr x4, [sp, #0x58]
    bl draw_ascii

    add w0, w25, #44
    add w1, w26, #206
    mov w2, #2
    mov w3, w20
    add x4, sp, #0x68
    bl draw_ascii

    // Progress bar track + fill (h=24 at dy+278)
    sub w28, w27, #88                  // pw = dw - 88
    add w0, w25, #44
    add w1, w26, #278
    mov w2, w28
    mov w3, #24
    movz w4, #0x2633
    movk w4, #0xFF1D, lsl #16
    bl fill_rect

    ldr w8, [sp, #0x48]                // stage
    cmp w8, #2
    b.hs cdhs_pw_full
    ldr w9, [sp, #0x38]                // kind
    mov w10, #45
    mov w11, #85
    cmp w9, #0
    csel w10, w10, w11, eq
    mul w8, w28, w10
    mov w11, #100
    udiv w2, w8, w11
    b cdhs_pw_draw
cdhs_pw_full:
    mov w2, w28
cdhs_pw_draw:
    add w0, w25, #44
    add w1, w26, #278
    mov w3, #24
    mov w4, w20
    bl fill_rect

    // Footer rule + amber warning
    add w0, w25, #44
    add w1, w26, #356
    mov w2, w28
    mov w3, #2
    movz w4, #0x323C
    movk w4, #0xFF26, lsl #16
    bl fill_rect

    add w0, w25, #44
    add w1, w26, #388
    mov w2, #2
    movz w3, #0xCC15
    movk w3, #0xFFFA, lsl #16
    ldr x4, [sp, #0x60]
    bl draw_ascii

    bl flush_screen

cdhs_ret:
    ldr x28, [sp, #0x30]
    ldp x26, x27, [sp, #0x20]
    ldp x20, x25, [sp, #0x10]
    ldp x29, x30, [sp], #0xB0
    ret

// ============================================================================
// flush_screen: calls mt_disp_update(0, 0, W, H) via L1 API
// ============================================================================
flush_screen:
    stp x29, x30, [sp, #-0x10]!
    mov w0, #0
    mov w1, #0
    mov w2, w22
    mov w3, w23
    ldr x9, [x19, #{API_DISP_UPD}]
    cbz x9, fs_ret
    blr x9
fs_ret:
    ldp x29, x30, [sp], #0x10
    ret

// flush_rect(w0=x, w1=y, w2=w, w3=h): partial display flush via L1 API disp_update
flush_rect:
    stp x29, x30, [sp, #-0x10]!
    cbz w2, fr_ret
    cbz w3, fr_ret
    ldr x9, [x19, #{API_DISP_UPD}]
    cbz x9, fr_ret
    blr x9
fr_ret:
    ldp x29, x30, [sp], #0x10
    ret

// usb_fmt_tenths(x0=dst, w9=tenths) -> x0 (writes "W.F")
usb_fmt_tenths:
    stp x29, x30, [sp, #-0x20]!
    str x19, [sp, #0x10]
    mov w10, #10
    udiv w11, w9, w10
    msub w19, w11, w10, w9             // frac
    mov w9, w11
    bl fmt_u32_dec
    mov w8, #0x2E                      // '.'
    strb w8, [x0], #1
    add w8, w19, #0x30
    strb w8, [x0], #1
    strb wzr, [x0]
    ldr x19, [sp, #0x10]
    ldp x29, x30, [sp], #0x20
    ret

// usb_fmt_size_mib(x0=dst, w9=bytes) -> x0 (writes "XX.Y MiB" or "NNN KiB")
usb_fmt_size_mib:
    stp x29, x30, [sp, #-0x20]!
    movz w8, #0x10, lsl #16            // 1 MiB
    cmp w9, w8
    b.lo ufsm_kib
    uxtw x8, w9
    mov x10, #10
    mul x8, x8, x10
    movz x11, #0x08, lsl #16           // 512 KiB rounding
    add x8, x8, x11
    lsr x8, x8, #20                    // tenths MiB
    mov w9, w8
    bl usb_fmt_tenths
    adr x1, s_usb_mib
    bl buf_copy
    ldp x29, x30, [sp], #0x20
    ret
ufsm_kib:
    add w9, w9, #512
    lsr w9, w9, #10
    cmp w9, #0
    mov w8, #1
    csel w9, w8, w9, eq
    bl fmt_u32_dec
    adr x1, s_usb_kib
    bl buf_copy
    ldp x29, x30, [sp], #0x20
    ret

// usb_calc_pct(x0=st_ptr) -> w0 (0..100)
usb_calc_pct:
    ldr w8, [x0, #0x04]                // op
    cmp w8, #2                         // DOWNLOAD_OK
    b.eq ucp_100
    cmp w8, #5                         // FLASH_OK
    b.eq ucp_100
    cmp w8, #6                         // DENIED
    b.eq ucp_100
    cmp w8, #7                         // ERROR
    b.eq ucp_100
    cmp w8, #3                         // FLASHING
    b.eq ucp_65
    cmp w8, #4                         // ERASING
    b.eq ucp_45
    ldr w9, [x0, #0x0C]                // total_bytes
    cbz w9, ucp_0
    ldr w10, [x0, #0x08]               // done_bytes
    cmp w10, w9
    b.hs ucp_100
    uxtw x10, w10
    mov x11, #100
    mul x10, x10, x11
    uxtw x9, w9
    udiv x0, x10, x9
    ret
ucp_100:
    mov w0, #100
    ret
ucp_65:
    mov w0, #65
    ret
ucp_45:
    mov w0, #45
    ret
ucp_0:
    mov w0, #0
    ret

// usb_calc_spd10(x0=st_ptr) -> w0 (0.1 MB/s units; 0 if unavailable)
usb_calc_spd10:
    ldr w8, [x0, #0x10]                // elapsed_ms
    cmp w8, #50
    b.lo ucs_0
    ldr w9, [x0, #0x08]                // done_bytes
    cbz w9, ucs_0
    uxtw x9, w9
    uxtw x8, w8
    mov x10, #100
    mul x8, x8, x10
    udiv x0, x9, x8
    ret
ucs_0:
    mov w0, #0
    ret

// usb_calc_eta10(x0=st_ptr) -> w0 (0.1 s units; 0 if unavailable)
usb_calc_eta10:
    ldr w8, [x0, #0x10]                // elapsed_ms
    cmp w8, #100
    b.lo uce_0
    ldr w9, [x0, #0x08]                // done_bytes
    ldr w10, [x0, #0x0C]               // total_bytes
    cmp w10, w9
    b.ls uce_0
    lsr w9, w9, #10
    cbz w9, uce_0
    sub w10, w10, w9, lsl #10
    lsr w10, w10, #10
    uxtw x10, w10
    uxtw x8, w8
    mul x10, x10, x8
    uxtw x9, w9
    mov x11, #100
    mul x9, x9, x11
    udiv x0, x10, x9
    ret
uce_0:
    mov w0, #0
    ret

// classic_clear_usb_status_bar(): clear bottom USB status slot above brand footer
classic_clear_usb_status_bar:
    stp x29, x30, [sp, #-0x20]!
    cmp w22, #320
    b.lo ccus_ret
    cmp w23, #400
    b.lo ccus_ret
    // If modal/config/debug log may overlap, restore full screen cleanly
    ldr w8, [x29, #0x1E4]
    cbnz w8, ccus_full
    ldr w8, [x29, #0x200]
    cbz w8, ccus_rect
    ldr w8, [x29, #0x88]
    tbnz w8, #2, ccus_full
ccus_rect:
    mov w0, #24
    sub w1, w23, #384
    sub w2, w22, #48
    mov w3, #132
    movz w4, #0x0000
    movk w4, #0xFF00, lsl #16
    bl fill_rect
    mov w0, #24
    sub w1, w23, #384
    sub w2, w22, #48
    mov w3, #132
    bl flush_rect
    b ccus_ret
ccus_full:
    bl draw_full_screen
    ldr w8, [x29, #0x1E4]
    cmp w8, #1
    b.ne ccus_ff
    bl draw_dialog
ccus_ff:
    bl flush_screen
ccus_ret:
    ldp x29, x30, [sp], #0x20
    ret

// classic_draw_usb_status_bar(x0=UsbStatusArgs*): themed 2-line Classic ABL status box + partial flush
// Stack frame (0x120 B):
//   +0x40..+0x7F line1 (64 B)
//   +0x80..+0xCF line2 (80 B)
//   +0xD0..+0xDF badge (16 B)
//   +0xE0..+0xFF part  (32 B)
//   +0x100..+0x11F colors (accent, bg, track_bg, title_col, sub_col, pct)
classic_draw_usb_status_bar:
    stp x29, x30, [sp, #-0x120]!
    stp x25, x26, [sp, #0x10]
    stp x27, x28, [sp, #0x20]
    str x20, [sp, #0x30]
    cbz x0, cdus_ret
    cmp w22, #320
    b.lo cdus_ret
    cmp w23, #400
    b.lo cdus_ret
    mov x25, x0                        // x25 = UsbStatusArgs*

    // Sanitize part_name into [sp, #0xE0] (up to 20 printable ASCII chars; default "image")
    add x8, x25, #0x18
    add x9, sp, #0xE0
    mov w10, #0
cdus_cp:
    cmp w10, #20
    b.hs cdus_cp_done
    ldrb w11, [x8, x10]
    cbz w11, cdus_cp_done
    cmp w11, #32
    b.lo cdus_cp_q
    cmp w11, #127
    b.lo cdus_cp_ok
cdus_cp_q:
    mov w11, #0x3F                     // '?'
cdus_cp_ok:
    strb w11, [x9, x10]
    add w10, w10, #1
    b cdus_cp
cdus_cp_done:
    strb wzr, [x9, x10]
    cbnz w10, cdus_part_ok
    add x0, sp, #0xE0
    adr x1, s_usb_img
    bl buf_copy
cdus_part_ok:

    mov x0, x25
    bl usb_calc_pct
    str w0, [sp, #0x114]               // pct
    ldr w20, [x25, #0x04]              // w20 = op

    // Branch by state
    cmp w20, #3                        // FLASHING
    b.eq cdus_st_fl
    cmp w20, #4                        // ERASING
    b.eq cdus_st_fl
    cmp w20, #2                        // DOWNLOAD_OK
    b.eq cdus_st_ok
    cmp w20, #5                        // FLASH_OK
    b.eq cdus_st_ok
    cmp w20, #6                        // DENIED
    b.eq cdus_st_bad
    cmp w20, #7                        // ERROR
    b.eq cdus_st_bad

    // ---- State 1: DOWNLOADING (Sky Blue) ----
    movz w8, #0xBDF8
    movk w8, #0xFF38, lsl #16
    str w8, [sp, #0x100]               // accent
    movz w8, #0x1420
    movk w8, #0xFF0A, lsl #16
    str w8, [sp, #0x104]               // bg
    movz w8, #0x2436
    movk w8, #0xFF16, lsl #16
    str w8, [sp, #0x108]               // track_bg
    movz w8, #0xF6FF
    movk w8, #0xFFEF, lsl #16
    str w8, [sp, #0x10C]               // title_col
    movz w8, #0xC5FD
    movk w8, #0xFF93, lsl #16
    str w8, [sp, #0x110]               // sub_col

    add x0, sp, #0x40
    adr x1, s_usb_dl1
    bl buf_copy
    ldr w9, [x25, #0x0C]
    cbz w9, cdus_dl_nodot
    add x0, sp, #0xD0
    ldr w9, [sp, #0x114]
    bl fmt_u32_dec
    mov w8, #0x25                      // '%'
    strb w8, [x0], #1
    strb wzr, [x0]
    add x0, sp, #0x80
    ldr w9, [x25, #0x08]
    bl usb_fmt_size_mib
    adr x1, s_usb_slash
    bl buf_copy
    ldr w9, [x25, #0x0C]
    bl usb_fmt_size_mib
    mov x26, x0
    mov x0, x25
    bl usb_calc_spd10
    cbz w0, cdus_dl_eta
    mov w27, w0
    mov x0, x26
    adr x1, s_usb_sp2
    bl buf_copy
    mov w9, w27
    bl usb_fmt_tenths
    adr x1, s_usb_mbs
    bl buf_copy
    mov x26, x0
cdus_dl_eta:
    mov x0, x25
    bl usb_calc_eta10
    cbz w0, cdus_draw
    mov w27, w0
    mov x0, x26
    adr x1, s_usb_eta
    bl buf_copy
    mov w9, w27
    bl usb_fmt_tenths
    mov w8, #0x73                      // 's'
    strb w8, [x0], #1
    strb wzr, [x0]
    b cdus_draw
cdus_dl_nodot:
    add x0, sp, #0xD0
    adr x1, s_usb_dots
    bl buf_copy
    add x0, sp, #0x80
    adr x1, s_usb_wait
    bl buf_copy
    b cdus_draw

    // ---- State 2: FLASHING / ERASING (Warm Amber) ----
cdus_st_fl:
    movz w8, #0xCC15
    movk w8, #0xFFFA, lsl #16
    str w8, [sp, #0x100]
    movz w8, #0x1408
    movk w8, #0xFF1A, lsl #16
    str w8, [sp, #0x104]
    movz w8, #0x2610
    movk w8, #0xFF34, lsl #16
    str w8, [sp, #0x108]
    movz w8, #0xF3C7
    movk w8, #0xFFFE, lsl #16
    str w8, [sp, #0x10C]
    movz w8, #0xE047
    movk w8, #0xFFFD, lsl #16
    str w8, [sp, #0x110]
    add x0, sp, #0x40
    adr x1, s_usb_fl1
    cmp w20, #4
    b.ne cdus_fl_p1
    adr x1, s_usb_er1
cdus_fl_p1:
    bl buf_copy
    add x1, sp, #0xE0
    bl buf_copy
    adr x1, s_usb_dots
    bl buf_copy
    add x0, sp, #0xD0
    adr x1, s_usb_b_wr
    cmp w20, #4
    b.ne cdus_fl_b1
    adr x1, s_usb_b_er
cdus_fl_b1:
    bl buf_copy
    add x0, sp, #0x80
    ldr w9, [x25, #0x0C]
    cbz w9, cdus_fl_l2
    bl usb_fmt_size_mib
    adr x1, s_usb_sp2
    bl buf_copy
cdus_fl_l2:
    adr x1, s_usb_nowait
    bl buf_copy
    b cdus_draw

    // ---- State 3: COMPLETED (Calm Green) ----
cdus_st_ok:
    movz w8, #0xDE80
    movk w8, #0xFF4A, lsl #16
    str w8, [sp, #0x100]
    movz w8, #0x1A12
    movk w8, #0xFF0A, lsl #16
    str w8, [sp, #0x104]
    movz w8, #0x3425
    movk w8, #0xFF15, lsl #16
    str w8, [sp, #0x108]
    movz w8, #0xFDF5
    movk w8, #0xFFEC, lsl #16
    str w8, [sp, #0x10C]
    movz w8, #0xEFAC
    movk w8, #0xFF86, lsl #16
    str w8, [sp, #0x110]
    add x0, sp, #0xD0
    adr x1, s_usb_b_100
    bl buf_copy
    // Detect erase_done = (op==5 && total==0 && done==0)
    mov w27, #0
    cmp w20, #2
    b.eq cdus_ok_dl
    ldr w8, [x25, #0x08]
    ldr w9, [x25, #0x0C]
    orr w8, w8, w9
    cbnz w8, cdus_ok_fl
    mov w27, #1
cdus_ok_fl:
    add x0, sp, #0x40
    adr x1, s_usb_ok_fl
    cbz w27, cdus_ok_fl2
    adr x1, s_usb_ok_er
cdus_ok_fl2:
    bl buf_copy
    add x1, sp, #0xE0
    bl buf_copy
    adr x1, s_usb_done_s
    bl buf_copy
    b cdus_ok_l2
cdus_ok_dl:
    add x0, sp, #0x40
    adr x1, s_usb_ok_dl
    bl buf_copy
cdus_ok_l2:
    add x0, sp, #0x80
    ldr w9, [x25, #0x08]
    cbz w9, cdus_ok_dur
    bl usb_fmt_size_mib
    adr x1, s_usb_sp2
    bl buf_copy
cdus_ok_dur:
    ldr w9, [x25, #0x10]
    cbz w9, cdus_ok_tail
    add w9, w9, #50
    mov w10, #100
    udiv w9, w9, w10
    cmp w9, #0
    mov w8, #1
    csel w9, w8, w9, eq
    bl usb_fmt_tenths
    adr x1, s_usb_s_sp2
    bl buf_copy
cdus_ok_tail:
    adr x1, s_usb_wr_ok
    cmp w20, #2
    b.ne cdus_ok_t2
    adr x1, s_usb_ram_ok
    b cdus_ok_t3
cdus_ok_t2:
    cbz w27, cdus_ok_t3
    adr x1, s_usb_er_ok
cdus_ok_t3:
    bl buf_copy
    b cdus_draw

    // ---- State 4: DENIED / ERROR (Soft Alert Red) ----
cdus_st_bad:
    movz w8, #0x3333
    movk w8, #0xFFFF, lsl #16
    str w8, [sp, #0x100]
    movz w8, #0x0A0C
    movk w8, #0xFF1C, lsl #16
    str w8, [sp, #0x104]
    movz w8, #0x1418
    movk w8, #0xFF3A, lsl #16
    str w8, [sp, #0x108]
    movz w8, #0xE4E6
    movk w8, #0xFFFF, lsl #16
    str w8, [sp, #0x10C]
    movz w8, #0xA5A5
    movk w8, #0xFFFF, lsl #16
    str w8, [sp, #0x110]
    add x0, sp, #0x40
    adr x1, s_usb_deny1
    cmp w20, #6
    b.eq cdus_bad_l1
    adr x1, s_usb_err1
cdus_bad_l1:
    bl buf_copy
    add x1, sp, #0xE0
    bl buf_copy
    add x0, sp, #0xD0
    adr x1, s_usb_b_deny
    cmp w20, #6
    b.eq cdus_bad_b
    adr x1, s_usb_b_err
cdus_bad_b:
    bl buf_copy
    add x0, sp, #0x80
    ldr w8, [x25, #0x14]                // reason
    adr x1, s_usb_r_fb
    cmp w8, #1
    b.eq cdus_bad_r
    adr x1, s_usb_r_pl
    cmp w8, #2
    b.eq cdus_bad_r
    adr x1, s_usb_r_pol
    cmp w8, #3
    b.eq cdus_bad_r
    adr x1, s_usb_r_io
cdus_bad_r:
    bl buf_copy

    // ---- Render Classic ABL 2-line box + partial flush ----
cdus_draw:
    mov w26, #24                       // tx
    sub w27, w22, #48                  // tw
    sub w28, w23, #384                 // ty (strictly above brand footer H-230)

    mov w0, w26
    mov w1, w28
    mov w2, w27
    mov w3, #132
    ldr w4, [sp, #0x100]               // accent border
    bl fill_rect

    add w0, w26, #3
    add w1, w28, #3
    sub w2, w27, #6
    mov w3, #126
    ldr w4, [sp, #0x104]               // opaque tinted interior
    bl fill_rect

    // Line 1 left
    add w0, w26, #20
    add w1, w28, #18
    mov w2, #2
    ldr w3, [sp, #0x10C]
    add x4, sp, #0x40
    bl draw_ascii

    // Line 1 right badge (strlen * 16 px)
    add x8, sp, #0xD0
    mov w9, #0
cdus_blen:
    ldrb w10, [x8, x9]
    cbz w10, cdus_blen_d
    add w9, w9, #1
    b cdus_blen
cdus_blen_d:
    lsl w9, w9, #4                     // bpx = blen * 16
    add w10, w9, #44
    cmp w27, w10
    b.ls cdus_l2
    add w0, w26, w27
    sub w0, w0, w9
    sub w0, w0, #20
    add w1, w28, #18
    mov w2, #2
    ldr w3, [sp, #0x100]
    add x4, sp, #0xD0
    bl draw_ascii

cdus_l2:
    add w0, w26, #20
    add w1, w28, #58
    mov w2, #2
    ldr w3, [sp, #0x110]
    add x4, sp, #0x80
    bl draw_ascii

    // Bottom crisp 10 px progress track
    sub w20, w27, #40                  // bar_w
    add w0, w26, #20
    add w1, w28, #104
    mov w2, w20
    mov w3, #10
    ldr w4, [sp, #0x108]
    bl fill_rect

    ldr w8, [sp, #0x114]               // pct
    cbz w8, cdus_flush
    mul w9, w20, w8
    mov w10, #100
    udiv w2, w9, w10
    cmp w2, #8
    mov w11, #8
    csel w2, w11, w2, lo
    cmp w2, w20
    csel w2, w20, w2, hi
    add w0, w26, #20
    add w1, w28, #104
    mov w3, #10
    ldr w4, [sp, #0x100]
    bl fill_rect

cdus_flush:
    mov w0, w26
    mov w1, w28
    mov w2, w27
    mov w3, #132
    bl flush_rect

cdus_ret:
    ldr x20, [sp, #0x30]
    ldp x27, x28, [sp, #0x20]
    ldp x25, x26, [sp, #0x10]
    ldp x29, x30, [sp], #0x120
    ret
"""
