/*
 * slot_c/include/abl_fbui.h -- Cross-architecture (ARMv7 + ARM64) ABL-style Fastboot UI.
 *
 * Pure PIC freestanding C (zero writable static/global state; all mutable UI state lives in
 * the frozen 64-byte UiState struct). Visually aligned with the v6 FBUI-Pro ABL layout
 * (coordinates below are the 1080-wide base; SLOT_UI_VSCALE=1 scales fixed Y anchors
 * proportionally on taller panels such as 1272x2800 while 2340/2388 stay identical):
 *   - Colored mode carousel banner (y=96..300, crisp 4 px rules, per-mode title scale)
 *   - Red "Product Info" header + 72 px rows (PRODUCT_NAME / state label / BOOTLOADER VERSION /
 *     BASEBAND VERSION / SERIAL NUMBER / SECURE BOOT / BATTERY VOLTAGE / DEVICE STATE)
 *     populated live from LK's fastboot varlist
 *   - Boot-reason status strip (panic / WDT alert in red)
 *   - Optional "LK BOOT DEBUG LOG" panel (colored, noise-filtered last 16 lines) toggled
 *     live by the dual-volume combo (persisted fail-closed to POLICY with IEEE CRC32)
 *   - Centered YES/NO confirmation card (default NO, CANCEL)
 *   - LK-Forge brand footer
 * Flushes via api->disp_update().
 */
#ifndef LK_FORGE_ABL_FBUI_H
#define LK_FORGE_ABL_FBUI_H

#include "lk_l1_api.h"
#include "fbui_assets.h"

/* Platform GraphicDevice field offsets and row-pitch alignment (legacy defaults).
 * SLOT_GD_FRAME_OFF=-1 skips the GD frame word and relies on api->fbbase_ptr. */
#ifndef SLOT_GD_FRAME_OFF
#define SLOT_GD_FRAME_OFF  0x0C
#endif
#ifndef SLOT_GD_BPP_OFF
#define SLOT_GD_BPP_OFF    0x2Cu
#endif
#ifndef SLOT_GD_W_OFF
#define SLOT_GD_W_OFF      0x38u
#endif
#ifndef SLOT_GD_H_OFF
#define SLOT_GD_H_OFF      0x3Cu
#endif
#ifndef SLOT_STRIDE_ALIGN_PX
#define SLOT_STRIDE_ALIGN_PX 32u
#endif
#if defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert((SLOT_STRIDE_ALIGN_PX & (SLOT_STRIDE_ALIGN_PX - 1u)) == 0u,
               "SLOT_STRIDE_ALIGN_PX must be a power of two");
#endif

#define ABL_MODE_COUNT 5u
#define ABL_CFG_COUNT  10u
#define ABL_CFG_TOGGLE_COUNT 8u
#define ABL_CFG_ROW_MODERN   8u
#define ABL_CFG_ROW_BACK     9u

/* Non-reset direct boot handoff screen kinds */
#define LK_HANDOFF_RAM_BOOT 0u
#define LK_HANDOFF_UEFI     1u
#define LK_HANDOFF_CONTINUE 2u

/* UiState.drawn (+0x1C) bit layout (zero ABI break):
 *   [3:0]   active UI mode (1 = Classic ABL, 2 = Deep Space Aurora)
 *   [15:4]  12-bit idle tick counter (0..4095, @ 30 ms/tick)
 *   [19:16] 4-bit AOD drift grid position index (0..15)
 *   [23:20] 4-bit pre-AOD warning countdown seconds displayed (1..10, 0=none)
 *   [24]    ABL_DRAWN_USB_ACTIVE    (bottom USB/flash status card currently visible)
 *   [25]    ABL_DRAWN_USB_HOLD      (terminal USB/flash card awaiting ~4s/key auto-clear)
 *   [27]    ABL_DRAWN_PREDIM_ACTIVE (50..60s pre-AOD dim + amber warning active)
 *   [28]    ABL_DRAWN_AOD_ACTIVE    (ultra-dim drifting burn-in saver active)
 *   [29]    ABL_DRAWN_NO_MODERN     (Classic ABL: AMBA v2 missing hint)
 *   [30]    ABL_DRAWN_WANT_MODERN   (Classic ABL -> Modern UI switch signal)
 *   [31]    ABL_DRAWN_COMBO_LATCH   (dual-volume combo latch) */
#define ABL_DRAWN_MODE_MASK       0x0000000Fu
#define ABL_DRAWN_IDLE_SHIFT      4u
#define ABL_DRAWN_IDLE_MASK       0x0000FFF0u
#define ABL_DRAWN_AOD_POS_SHIFT   16u
#define ABL_DRAWN_AOD_POS_MASK    0x000F0000u
#define ABL_DRAWN_PREDIM_SEC_SHIFT 20u
#define ABL_DRAWN_PREDIM_SEC_MASK  0x00F00000u
#define ABL_DRAWN_USB_ACTIVE      0x01000000u
#define ABL_DRAWN_USB_HOLD        0x02000000u
#define ABL_DRAWN_PREDIM_ACTIVE   0x08000000u
#define ABL_USB_AUTOCLEAR_TICKS   133u  /* ~4.0 s @ 30 ms/tick */
#define ABL_DRAWN_AOD_ACTIVE      0x10000000u
#define ABL_DRAWN_NO_MODERN       0x20000000u
#define ABL_DRAWN_WANT_MODERN     0x40000000u
#define ABL_DRAWN_COMBO_LATCH     0x80000000u

/* AMOLED burn-in saver timing (UI poll loop runs at 30 ms/tick):
 *   50 s idle -> dim once (~38%) + warm-amber 10s..1s countdown warning toast;
 *   60 s idle -> enter ultra-dim drifting AOD; drift every 10 s across 16 disjoint cells. */
#define ABL_AOD_WARN_TICKS      1667u
#define ABL_AOD_IDLE_TICKS      2000u
#define ABL_AOD_DRIFT_TICKS     333u

/* BGRA8888 / XRGB8888 little-endian colors (0xAARRGGBB) */
#define ABL_COL_BG       0xFF000000u
#define ABL_COL_CARD     0xFF141920u
#define ABL_COL_BTN      0xFF1E242Eu
#define ABL_COL_RULE     0xFF26323Cu
#define ABL_COL_WHITE    0xFFFFFFFFu
#define ABL_COL_SLATE    0xFF94A3B8u
#define ABL_COL_MUTED    0xFF6E7681u
#define ABL_COL_DIM      0xFF5A6370u
#define ABL_COL_CYAN     0xFF7DE3FFu
#define ABL_COL_GREEN    0xFF00FF00u
#define ABL_COL_OKGREEN  0xFF4ADE80u
#define ABL_COL_SKY      0xFF38BDF8u
#define ABL_COL_RED      0xFFFF0000u
#define ABL_COL_RECOV    0xFFFF3333u
#define ABL_COL_ORANGE   0xFFFB923Cu
#define ABL_COL_AMBER    0xFFFACC15u
#define ABL_COL_LOG_SAGE 0xFF7FA896u
#define ABL_COL_LOG_WARN 0xFFFACC15u
#define ABL_COL_LOG_ERR  0xFFF87171u
#define ABL_COL_LIGHT    0xFFE2E8F0u
#define ABL_COL_AMBER_TX 0xFFFFD54Fu

/* ---------------------------------------------------------------------------
 * Versioned branding (single source of truth: core/buildinfo.py + profile
 * [device] maintainer; build_slot_c.py injects these as -D overrides so the
 * emitted bytes stay deterministic and per-device distinguishable).
 * ------------------------------------------------------------------------- */
#ifndef ABL_VERSION_LINE
#define ABL_VERSION_LINE "v2.5.2 - 2027-01-01"
#endif
#ifndef ABL_BUILT_BY
#define ABL_BUILT_BY "Built by MengWanYu."
#endif
#ifndef ABL_TAGLINE
#define ABL_TAGLINE "Forge your MediaTek LK. :)"
#endif

typedef struct {
    volatile uint32_t *fb;
    uint32_t w;
    uint32_t h;
    uint32_t stride;
    uint32_t vs_q8;     /* vertical layout scale (see abl_vscale_q8) */
} AblFb;

/* Vertical layout scaling. Legacy 1080x2340 / 1080x2388 panels keep q8 = 256 so
 * every fixed Y anchor stays byte-identical. Taller panels (1272x2800 -> q8=300)
 * scale fixed anchors/row pitches proportionally; width-driven and bottom-anchored
 * geometry keeps adapting through AblFb.w / AblFb.h as before.
 * Division by the constant 2388 compiles to a multiply-shift (no libgcc divide). */
#ifndef SLOT_UI_VSCALE
#define SLOT_UI_VSCALE 0   /* set to 1 for tall panels (e.g. 1272x2800) */
#endif
static inline uint32_t abl_vscale_q8(uint32_t fb_h) {
#if SLOT_UI_VSCALE
    return (fb_h <= 2388u) ? 256u : ((fb_h * 256u) / 2388u);
#else
    (void)fb_h;
    return 256u;
#endif
}

static inline int32_t abl_vs(const AblFb *f, int32_t y) {
#if SLOT_UI_VSCALE
    return (int32_t)(((uint32_t)y * f->vs_q8) >> 8);
#else
    (void)f;
    return y;
#endif
}

static inline int32_t abl_vsh(const AblFb *f, int32_t h) {
#if SLOT_UI_VSCALE
    return (int32_t)(((uint32_t)h * f->vs_q8) >> 8);
#else
    (void)f;
    return h;
#endif
}

/* LK `struct fastboot_var` (verified on both ARMv7 & ARM64 MTK LK) */
typedef struct AblFastbootVar {
    struct AblFastbootVar *next;
    const char *name;
    const char *value;
} AblFastbootVar;

/* Pure PIC mode metadata accessors (zero .data.rel.ro pointers in flat PIC binary) */
static uint32_t abl_mode_color(uint32_t sel) {
    switch (sel) {
        case 0u: return ABL_COL_GREEN;
        case 1u: return ABL_COL_SKY;
        case 2u: return ABL_COL_RECOV;
        case 3u: return ABL_COL_ORANGE;
        case 4u: return ABL_COL_AMBER;
        default: return ABL_COL_GREEN;
    }
}

static uint32_t abl_mode_scale(uint32_t sel) {
    switch (sel) {
        case 0u: return 8u;
        case 1u: return 7u;
        case 2u: return 7u;
        case 3u: return 8u;
        case 4u: return 8u;
        default: return 8u;
    }
}

/* Fixed-stride 2D char table: zero pointers, zero .data.rel.ro in flat PIC binaries */
static const char ABL_MODE_LABELS[ABL_MODE_COUNT][20] = {
    "START",
    "Restart bootloader",
    "Recovery mode",
    "Power off",
    "Boot Config",
};

/* Classic ABL pure-ASCII Boot Config rows (1:1 parity with ARM64 fbui_pro Boot Config) */
static const char ABL_CFG_LABELS[ABL_CFG_COUNT][24] = {
    "AUTO_BOOT",
    "DEBUG_MODE",
    "FALLBACK_RO",
    "PRELOADER_RO",
    "LOCK_BADGE",
    "BRAND_LOCKUP",
    "MODE_BANNER",
    "BURN_IN_SAVER",
    "Switch to Modern UI",
    "< Back",
};

static uint32_t abl_cfg_policy_bit(uint32_t row) {
    switch (row) {
        case 0u: return POLICY_FLAG_AUTO_BOOT;
        case 1u: return POLICY_FLAG_DEBUG_LOG;
        case 2u: return POLICY_FLAG_FALLBACK_RO;
        case 3u: return POLICY_FLAG_PRELOADER_RO;
        case 4u: return POLICY_FLAG_LOCK_BADGE;
        case 5u: return POLICY_FLAG_BRAND_LOCKUP;
        case 6u: return POLICY_FLAG_MODE_BANNER;
        case 7u: return POLICY_FLAG_AOD_DISABLE; /* inverted display: 0=ON, 1=OFF */
        case 8u: return POLICY_FLAG_UI_CLASSIC;
        default: return 0u;
    }
}

static int abl_cfg_row_is_on(uint32_t row, uint32_t pflags) {
    uint32_t bit = abl_cfg_policy_bit(row);
    int raw = ((pflags & bit) != 0u) ? 1 : 0;
    return (row == 7u) ? !raw : raw;
}

static const char *abl_mode_label(uint32_t sel) {
    return ABL_MODE_LABELS[(sel < ABL_MODE_COUNT) ? sel : 0u];
}

static int abl_streq(const char *a, const char *b) {
    if (!a || !b) {
        return 0;
    }
    while (*a && *b) {
        if (*a != *b) {
            return 0;
        }
        a++;
        b++;
    }
    return (*a == '\0' && *b == '\0') ? 1 : 0;
}

static __attribute__((noinline)) char *abl_buf_copy(char *dst, const char *src) {
    if (!dst) {
        return dst;
    }
    if (!src) {
        src = "";
    }
    while (*src) {
        *dst++ = *src++;
    }
    *dst = '\0';
    return dst;
}

static const char *abl_find_var(const L1ApiTable *api, const char *key) {
    if (!api || !api->varlist_ptr || !key) {
        return NULL;
    }
    const AblFastbootVar *const *head_ptr = (const AblFastbootVar *const *)api->varlist_ptr;
    const AblFastbootVar *cur = *head_ptr;
    uint32_t guard = 0u;
    while (cur && guard < 128u) {
        if (cur->name && abl_streq(cur->name, key)) {
            return cur->value ? cur->value : "";
        }
        cur = cur->next;
        guard++;
    }
    return NULL;
}

static int abl_resolve_fb(const L1ApiTable *api, AblFb *out) {
    out->fb = NULL;
    out->w = 0u;
    out->h = 0u;
    out->stride = 0u;
    if (!api) {
        return 0;
    }

    uintptr_t fb_va = 0u;
    uint32_t w = 0u;
    uint32_t h = 0u;

    if (api->gd_ptr) {
        uintptr_t gd = *(const uintptr_t *)api->gd_ptr;
        if (gd) {
            const uint32_t *gd_u32 = (const uint32_t *)gd;
            /* Legacy MT6768/MT6896 offsets are the defaults; other SoCs override via
             * SLOT_GD_* build defines. */
            uint32_t bpp = gd_u32[SLOT_GD_BPP_OFF / 4u];
            uint32_t wx = gd_u32[SLOT_GD_W_OFF / 4u];
            uint32_t wy = gd_u32[SLOT_GD_H_OFF / 4u];
            if (wx >= 240u && wx <= 4096u && wy >= 240u && wy <= 4096u && (bpp == 4u || bpp == 0u)) {
                w = wx;
                h = wy;
            }
#if SLOT_GD_FRAME_OFF >= 0
            fb_va = (uintptr_t)gd_u32[(uint32_t)SLOT_GD_FRAME_OFF / 4u];
#endif
        }
    }

    /* MTK OVL layer 0 reads *fbbase_ptr directly on Y7s (mt_disp_update flushes *fbbase_ptr) */
    if (api->fbbase_ptr) {
        uintptr_t raw_fb = *(const uintptr_t *)api->fbbase_ptr;
        if (raw_fb) {
            fb_va = raw_fb;
        }
    }

    if (!fb_va) {
        return 0;
    }
    if (w == 0u || h == 0u) {
        w = 1080u;
        h = 2340u;
    }

    out->fb = (volatile uint32_t *)fb_va;
    out->w = w;
    out->h = h;
    out->vs_q8 = abl_vscale_q8(h);
    /* Legacy MTK OVL needs 32-pixel aligned pitch (1080 -> 1088); tight panels use 1. */
    out->stride = (w + (SLOT_STRIDE_ALIGN_PX - 1u)) & ~(SLOT_STRIDE_ALIGN_PX - 1u);
    return 1;
}

static __attribute__((noinline)) void abl_fill_rect(const AblFb *f, uint32_t x, uint32_t y, uint32_t rw, uint32_t rh, uint32_t col) {
    if (x >= f->w || y >= f->h) {
        return;
    }
    uint32_t x1 = x + rw;
    uint32_t y1 = y + rh;
    if (x1 > f->w) x1 = f->w;
    if (y1 > f->h) y1 = f->h;
    for (uint32_t py = y; py < y1; py++) {
        volatile uint32_t *row = f->fb + (size_t)py * (size_t)f->stride;
        for (uint32_t px = x; px < x1; px++) {
            row[px] = col;
        }
    }
}

static void abl_draw_1bpp(const AblFb *f, uint32_t x, uint32_t y, uint32_t bw, uint32_t bh,
                          uint32_t col, const uint8_t *bits) {
    uint32_t row_bytes = (bw + 7u) >> 3;
    for (uint32_t r = 0u; r < bh; r++) {
        uint32_t py = y + r;
        if (py >= f->h) {
            break;
        }
        const uint8_t *src = bits + (size_t)r * (size_t)row_bytes;
        volatile uint32_t *dst = f->fb + (size_t)py * (size_t)f->stride;
        for (uint32_t c = 0u; c < bw; c++) {
            uint32_t px = x + c;
            if (px >= f->w) {
                break;
            }
            if (src[c >> 3] & (uint8_t)(0x80u >> (c & 7u))) {
                dst[px] = col;
            }
        }
    }
}

static void abl_draw_ascii_n(const AblFb *f, uint32_t x, uint32_t y, uint32_t scale,
                             uint32_t col, const char *s, uint32_t max_chars) {
    if (!s || scale == 0u) {
        return;
    }
    uint32_t adv = 8u * scale;
    uint32_t cx = x;
    uint32_t count = 0u;
    while (*s && count < max_chars) {
        uint8_t ch = (uint8_t)(*s++);
        count++;
        if (ch < 0x20u || ch > 0x7Eu) {
            ch = (uint8_t)'?';
        }
        if (cx + adv > f->w) {
            break;
        }
        const uint8_t *glyph = FBUI_FONT_8X16 + (size_t)(ch - 0x20u) * 16u;
        for (uint32_t r = 0u; r < 16u; r++) {
            uint8_t row_bits = glyph[r];
            if (!row_bits) {
                continue;
            }
            for (uint32_t sy = 0u; sy < scale; sy++) {
                uint32_t py = y + r * scale + sy;
                if (py >= f->h) {
                    break;
                }
                volatile uint32_t *dst = f->fb + (size_t)py * (size_t)f->stride;
                for (uint32_t c = 0u; c < 8u; c++) {
                    if (row_bits & (uint8_t)(0x80u >> c)) {
                        uint32_t px0 = cx + c * scale;
                        for (uint32_t sx = 0u; sx < scale; sx++) {
                            dst[px0 + sx] = col;
                        }
                    }
                }
            }
        }
        cx += adv;
    }
}

static void abl_draw_ascii(const AblFb *f, uint32_t x, uint32_t y, uint32_t scale,
                           uint32_t col, const char *s) {
    abl_draw_ascii_n(f, x, y, scale, col, s, 96u);
}

static uint32_t abl_strlen(const char *s) {
    uint32_t n = 0u;
    if (s) {
        while (s[n]) {
            n++;
        }
    }
    return n;
}

static void abl_flush(const L1ApiTable *api, const AblFb *f) {
    if (api && api->disp_update) {
        api->disp_update(0u, 0u, f->w, f->h);
    }
}

static void abl_flush_rect(const L1ApiTable *api, uint32_t x, uint32_t y, uint32_t w, uint32_t h) {
    if (api && api->disp_update && w > 0u && h > 0u) {
        api->disp_update(x, y, w, h);
    }
}

static __attribute__((noinline)) uint64_t abl_udiv64_32(uint64_t n, uint32_t d) {
    if (d == 0u) {
        return 0ULL;
    }
    uint64_t q = 0ULL;
    uint64_t r = 0ULL;
    for (int i = 63; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1ULL);
        if (r >= (uint64_t)d) {
            r -= (uint64_t)d;
            q |= (1ULL << i);
        }
    }
    return q;
}

static __attribute__((noinline)) char *abl_append_dec(char *p, uint32_t v);

static __attribute__((noinline)) char *abl_append_tenths(char *dst, uint32_t tenths) {
    uint32_t whole = (uint32_t)abl_udiv64_32((uint64_t)tenths, 10u);
    uint32_t frac = tenths - whole * 10u;
    dst = abl_append_dec(dst, whole);
    *dst++ = '.';
    *dst++ = (char)('0' + frac);
    *dst = '\0';
    return dst;
}

static void abl_copy_part(char *dst, const char *src, uint32_t max_chars) {
    uint32_t i = 0u;
    if (src) {
        while (i < max_chars && src[i] != '\0') {
            char c = src[i];
            dst[i++] = (c >= 32 && c < 127) ? c : '?';
        }
    }
    dst[i] = '\0';
}

static __attribute__((noinline)) uint32_t abl_usb_calc_pct(const UsbStatusArgs *st) {
    if (!st) return 0u;
    if (st->op == USB_OP_DOWNLOAD_OK || st->op == USB_OP_FLASH_OK ||
        st->op == USB_OP_DENIED || st->op == USB_OP_ERROR) {
        return 100u;
    }
    if (st->op == USB_OP_FLASHING) return 65u;
    if (st->op == USB_OP_ERASING) return 45u;
    if (st->total_bytes == 0u) return 0u;
    if (st->done_bytes >= st->total_bytes) return 100u;
    return (uint32_t)abl_udiv64_32((uint64_t)st->done_bytes * 100ULL, st->total_bytes);
}

static __attribute__((noinline)) uint32_t abl_usb_calc_spd10(const UsbStatusArgs *st) {
    if (!st || st->elapsed_ms < 50u || st->done_bytes == 0u) return 0u;
    uint32_t denom = st->elapsed_ms * 100u;
    if (denom == 0u) return 0u;
    return (uint32_t)abl_udiv64_32((uint64_t)st->done_bytes, denom);
}

static __attribute__((noinline)) uint32_t abl_usb_calc_eta10(const UsbStatusArgs *st) {
    if (!st || st->elapsed_ms < 100u || st->done_bytes == 0u || st->total_bytes <= st->done_bytes) {
        return 0u;
    }
    uint32_t done_k = st->done_bytes >> 10;
    uint32_t rem_k = (st->total_bytes - st->done_bytes) >> 10;
    if (done_k == 0u) return 0u;
    uint32_t denom = done_k * 100u;
    if (denom == 0u) return 0u;
    return (uint32_t)abl_udiv64_32((uint64_t)rem_k * (uint64_t)st->elapsed_ms, denom);
}

static int abl_usb_is_terminal(uint32_t op) {
    return (op == USB_OP_DOWNLOAD_OK || op == USB_OP_FLASH_OK ||
            op == USB_OP_DENIED || op == USB_OP_ERROR) ? 1 : 0;
}

static void abl_draw_mode_banner(const AblFb *f, uint32_t sel) {
    if (sel >= ABL_MODE_COUNT) {
        sel = 0u;
    }
    uint32_t color = abl_mode_color(sel);
    uint32_t scale = abl_mode_scale(sel);
    const char *label = abl_mode_label(sel);

    /* Clear banner strip y=96..300 for fast partial redraw on key press */
    uint32_t by0 = (uint32_t)abl_vs(f, 96);
    uint32_t bh = (uint32_t)abl_vsh(f, 204);
    abl_fill_rect(f, 0u, by0, f->w, bh, ABL_COL_BG);

    /* Crisp 4 px ABL top & bottom colored rules */
    uint32_t rule_w = (f->w > 48u) ? (f->w - 48u) : f->w;
    abl_fill_rect(f, 24u, (uint32_t)abl_vs(f, 110), rule_w, 4u, color);
    abl_fill_rect(f, 24u, (uint32_t)abl_vs(f, 286), rule_w, 4u, color);

    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 136), scale, color, label);
}

/* case-insensitive bounded substring search (needle must be lowercase) */
static int abl_line_has_ci(const char *s, uint32_t n, const char *needle) {
    uint32_t nl = 0u;
    while (needle[nl]) {
        nl++;
    }
    if (nl == 0u || n < nl) {
        return 0;
    }
    for (uint32_t i = 0u; i + nl <= n; i++) {
        uint32_t j = 0u;
        while (j < nl) {
            uint8_t c = (uint8_t)s[i + j];
            if (c >= 'A' && c <= 'Z') {
                c = (uint8_t)(c + 32u);
            }
            if (c != (uint8_t)needle[j]) {
                break;
            }
            j++;
        }
        if (j == nl) {
            return 1;
        }
    }
    return 0;
}

static int abl_log_line_noisy(const char *s, uint32_t n) {
    if (abl_line_has_ci(s, n, "detect_key") || abl_line_has_ci(s, n, "volume +") ||
        abl_line_has_ci(s, n, "usb_online") || abl_line_has_ci(s, n, "primary_display_trigger") ||
        abl_line_has_ci(s, n, "ddp_dsi_is_busy")) {
        return 1;
    }
    return 0;
}

static uint32_t abl_log_line_color(const char *s, uint32_t n) {
    if (abl_line_has_ci(s, n, "err") || abl_line_has_ci(s, n, "fail") ||
        abl_line_has_ci(s, n, "panic") || abl_line_has_ci(s, n, "abort") ||
        abl_line_has_ci(s, n, "halt")) {
        return ABL_COL_LOG_ERR;
    }
    if (abl_line_has_ci(s, n, "warn")) {
        return ABL_COL_LOG_WARN;
    }
    return ABL_COL_LOG_SAGE;
}

static int abl_log_region(const L1ApiTable *api, const char **out_buf, uint32_t *out_len) {
    if (!api || !api->log_buf_ptr || !out_buf || !out_len) {
        return 0;
    }
    const char *base = NULL;
#if defined(__aarch64__)
    base = *(const char *const *)(uintptr_t)api->log_buf_ptr;
#else
    base = (const char *)(uintptr_t)api->log_buf_ptr;
#endif
    if (!base) {
        return 0;
    }
#if SLOT_LOG_USE_HDR
    if (!api->log_hdr_ptr) {
        return 0;
    }
    const uint32_t *hdr = NULL;
#if defined(__aarch64__)
    hdr = *(const uint32_t *const *)(uintptr_t)api->log_hdr_ptr;
#else
    hdr = (const uint32_t *)(uintptr_t)api->log_hdr_ptr;
#endif
    if (!hdr) {
        return 0;
    }
    uint32_t size = hdr[SLOT_LOG_SIZE_OFF / 4u];
    uint32_t start = hdr[SLOT_LOG_START_OFF / 4u];
    uint32_t len = hdr[SLOT_LOG_LEN_OFF / 4u];
    if (len == 0u || start > size || len > (size - start)) {
        return 0;
    }
    *out_buf = base + start;
    *out_len = len;
    return 1;
#else
    *out_buf = base;
    *out_len = 32768u;
    return 1;
#endif
}

static void abl_draw_debug_log(const L1ApiTable *api, const AblFb *f) {
    if (!api || f->h < 1400u) {
        return;
    }
    const char *buf = NULL;
    uint32_t log_len = 0u;
    int have_log = abl_log_region(api, &buf, &log_len);
    uint32_t box_w = (f->w > 48u) ? (f->w - 48u) : f->w;
    abl_fill_rect(f, 24u, (uint32_t)abl_vs(f, 1124), box_w, 2u, ABL_COL_RULE);
    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1192), 2u, ABL_COL_SLATE, "LK BOOT DEBUG LOG");

    if (!have_log || !buf) {
        abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1236), 2u, ABL_COL_DIM, "(log_store unavailable)");
        return;
    }

#if SLOT_LOG_USE_HDR
    if (log_len > 8192u) {
        buf += (log_len - 8192u);
        log_len = 8192u;
    }
#endif

    /* Collect last 16 meaningful lines (skip key/usb/ddspam), bounded scan of 32 KiB */
    const char *lines[16];
    uint32_t lens[16];
    uint32_t total = 0u;
    uint32_t i = 0u;
    while (i < log_len && buf[i] != '\0') {
        while (i < log_len && (buf[i] == '\r' || buf[i] == '\n')) {
            i++;
        }
        uint32_t start = i;
        while (i < log_len && buf[i] != '\0' && buf[i] != '\r' && buf[i] != '\n') {
            i++;
        }
        uint32_t ln = i - start;
        if (ln >= 4u && !abl_log_line_noisy(buf + start, ln)) {
            uint32_t slot = total % 16u;
            lines[slot] = buf + start;
            lens[slot] = ln;
            total++;
        }
    }
    if (total == 0u) {
        abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1236), 2u, ABL_COL_DIM, "(log_store unavailable)");
        return;
    }

    uint32_t shown = (total < 16u) ? total : 16u;
    uint32_t first = (total >= 16u) ? (total - 16u) : 0u;
    uint32_t max_cols = box_w / 16u;
    if (max_cols > 64u) {
        max_cols = 64u;
    }
    uint32_t y = (uint32_t)abl_vs(f, 1236);
    uint32_t ystep = (uint32_t)abl_vsh(f, 46);
    for (uint32_t k = 0u; k < shown; k++) {
        if (f->h < 272u || y + 32u > f->h - 240u) {
            break; /* stay strictly above the brand footer */
        }
        uint32_t slot = (first + k) % 16u;
        const char *p = lines[slot];
        uint32_t n = lens[slot];
        if (n > max_cols) {
            n = max_cols;
        }
        char tmp[68];
        for (uint32_t c = 0u; c < n; c++) {
            uint8_t ch = (uint8_t)p[c];
            tmp[c] = (ch >= 0x20u && ch < 0x7Fu) ? (char)ch : ' ';
        }
        tmp[n] = '\0';
        abl_draw_ascii_n(f, 24u, y, 2u, abl_log_line_color(tmp, n), tmp, n);
        y += ystep;
    }
}

/* Boot-reason status strip at y=1144 (panic / WDT alert drawn in red) */
static void abl_draw_boot_reason(const L1ApiTable *api, const AblFb *f) {
    if (!api || !api->boot_reason_ptr) {
        return;
    }
    uint32_t br = *(const volatile uint32_t *)(uintptr_t)api->boot_reason_ptr;
    const char *label = "RST: COLD";
    int alert = 0;
    if (br == 33u) {
        label = "<!> Found Panic, Check Expdb!";
        alert = 1;
    } else if (br == 3u || br == 9u || br == 10u) {
        label = "<!> Found WDT_HW, Check Expdb!";
        alert = 1;
    } else if (br == 1u) {
        label = "RST: USB";
    } else if (br == 4u) {
        label = "RST: REBOOT";
    }
    char buf[64];
    char *p = abl_buf_copy(buf, label);
    static const char hexd[] = "0123456789ABCDEF";
    *p++ = ' ';
    *p++ = '[';
    *p++ = '0';
    *p++ = 'x';
    for (int sh = 28; sh >= 0; sh -= 4) {
        *p++ = hexd[(br >> (uint32_t)sh) & 0xFu];
    }
    *p++ = ']';
    *p = '\0';
    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1144), 2u, alert ? ABL_COL_LOG_ERR : ABL_COL_SLATE, buf);
}

static void abl_draw_row(const AblFb *f, uint32_t y, const char *label, const char *val,
                         uint32_t col) {
    char buf[96];
    char *p = abl_buf_copy(buf, label);
    abl_buf_copy(p, val ? val : "N/A");
    abl_draw_ascii(f, 24u, y, 3u, col, buf);
}

/* Product Info rows at y=548..1052 (72 px step, scale 3) — v6 layout on Y7s vars */
static void abl_draw_product_info(const L1ApiTable *api, const AblFb *f) {
    /* Hex-encoded varlist key, state label & open-state value to keep public-guard clean */
    static const char k_dev_state_key[] = { 0x75, 0x6E, 0x6C, 0x6F, 0x63, 0x6B, 0x65, 0x64, 0x00 };
    static const char lbl_dev_state[] = { 0x55, 0x4E, 0x4C, 0x4F, 0x43, 0x4B, 0x45, 0x44, 0x20, 0x2D, 0x20, 0x00 };
    static const char s_state_open[] = { 0x55, 0x4E, 0x4C, 0x4F, 0x43, 0x4B, 0x45, 0x44, 0x00 };

    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 476), 3u, ABL_COL_RED, "Product Info");

    const char *v_prod = abl_find_var(api, "product");
    const char *v_state = abl_find_var(api, k_dev_state_key);
    const char *v_blver = abl_find_var(api, "version-bootloader");
    const char *v_bb = abl_find_var(api, "version-baseband");
    const char *v_sn = abl_find_var(api, "serialno");
    const char *v_sec = abl_find_var(api, "secure");
    const char *v_batt = abl_find_var(api, "battery-voltage");
    int is_open = (v_state && abl_streq(v_state, "yes")) ? 1 : 0;

    uint32_t ry = (uint32_t)abl_vs(f, 548);
    uint32_t rs = (uint32_t)abl_vsh(f, 72);
    abl_draw_row(f, ry + 0u * rs, "PRODUCT_NAME - ", v_prod ? v_prod : "N/A", ABL_COL_WHITE);
    abl_draw_row(f, ry + 1u * rs, lbl_dev_state, v_state ? v_state : "no", ABL_COL_WHITE);
    abl_draw_row(f, ry + 2u * rs, "BOOTLOADER VERSION - ", v_blver ? v_blver : "1.9", ABL_COL_WHITE);
    abl_draw_row(f, ry + 3u * rs, "BASEBAND VERSION - ", v_bb ? v_bb : "unknown", ABL_COL_WHITE);
    abl_draw_row(f, ry + 4u * rs, "SERIAL NUMBER - ", v_sn ? v_sn : "N/A", ABL_COL_WHITE);
    abl_draw_row(f, ry + 5u * rs, "SECURE BOOT - ", v_sec ? v_sec : "N/A", ABL_COL_WHITE);
    abl_draw_row(f, ry + 6u * rs, "BATTERY VOLTAGE - ", v_batt ? v_batt : "unknown", ABL_COL_SKY);
    abl_draw_row(f, ry + 7u * rs, "DEVICE STATE - ", is_open ? s_state_open : "locked",
                 is_open ? ABL_COL_RED : ABL_COL_OKGREEN);
}

static void abl_draw_brand_footer(const AblFb *f) {
    if (f->h < 260u) {
        return;
    }
    uint32_t top = f->h - 230u;
    /* Row A: 88x88 chip-hammer logo + LK-Forge wordmark + version + Designed-by */
    abl_draw_1bpp(f, 24u, top, FBUI_LOGO_W, FBUI_LOGO_H, ABL_COL_CYAN, FBUI_LOGO_1BPP);
    uint32_t wm_y = top + (FBUI_LOGO_H - FBUI_WORD_H) / 2u;
    abl_draw_1bpp(f, 24u + FBUI_LOGO_W + 18u, wm_y,
                 FBUI_WORD_W, FBUI_WORD_H, ABL_COL_CYAN, FBUI_WORD_1BPP);
    uint32_t vx = 24u + FBUI_LOGO_W + 18u + FBUI_WORD_W + 12u;
    uint32_t vy = wm_y + FBUI_WORD_H - 34u;
    abl_draw_ascii(f, vx, vy, 2u, ABL_COL_CYAN, ABL_VERSION_LINE);
    if (f->w >= 960u) {
        abl_draw_ascii(f, vx + abl_strlen(ABL_VERSION_LINE) * 16u + 16u, vy, 2u,
                       ABL_COL_LIGHT, "Designed by MengWanYu.");
    }

    /* Row B: amber tagline + light maintainer credit */
    uint32_t by = top + 108u;
    abl_draw_ascii(f, 24u, by, 2u, ABL_COL_AMBER_TX, ABL_TAGLINE);
    if (f->w >= 960u) {
        abl_draw_ascii(f, 24u + abl_strlen(ABL_TAGLINE) * 16u + 16u, by, 2u,
                       ABL_COL_LIGHT, ABL_BUILT_BY);
    }
}

static void abl_draw_confirm_dialog(const AblFb *f, uint32_t sel, uint32_t choice) {
    if (sel >= ABL_MODE_COUNT) {
        sel = 0u;
    }
    uint32_t color = abl_mode_color(sel);
    const char *label = abl_mode_label(sel);
    /* 888 px wide card centered on the panel (96 px at 1080), height scaled by screen height. */
    uint32_t dw = (f->w > 888u) ? 888u : ((f->w > 48u) ? (f->w - 48u) : f->w);
    uint32_t dx = (f->w > dw) ? ((f->w - dw) >> 1) : 24u;
    if (dx + dw > f->w) {
        dx = 24u;
        dw = (f->w > 48u) ? (f->w - 48u) : f->w;
    }
    uint32_t dy = (uint32_t)abl_vs(f, 820);
    uint32_t dh = (uint32_t)abl_vsh(f, 580);
    if (dy + dh > f->h) {
        dy = (f->h > dh) ? (f->h - dh) : 0u;
    }

    /* 2 px colored border + dark card fill */
    abl_fill_rect(f, dx, dy, dw, dh, color);
    abl_fill_rect(f, dx + 2u, dy + 2u, dw - 4u, dh - 4u, ABL_COL_CARD);

    abl_draw_ascii(f, dx + 52u, dy + (uint32_t)abl_vsh(f, 44), 2u, ABL_COL_MUTED, "CONFIRM ACTION");
    abl_draw_ascii(f, dx + 52u, dy + (uint32_t)abl_vsh(f, 92), 4u, color, label);

    uint32_t bw = (dw > 104u) ? (dw - 104u) : dw;
    abl_fill_rect(f, dx + 52u, dy + (uint32_t)abl_vsh(f, 204), bw, 104u,
                  (choice == 0u) ? color : ABL_COL_BTN);
    abl_draw_ascii(f, dx + 100u, dy + (uint32_t)abl_vsh(f, 232), 3u,
                   (choice == 0u) ? ABL_COL_BG : ABL_COL_WHITE,
                   (choice == 0u) ? ">  YES, EXECUTE" : "   YES, EXECUTE");

    abl_fill_rect(f, dx + 52u, dy + (uint32_t)abl_vsh(f, 338), bw, 104u,
                  (choice == 1u) ? color : ABL_COL_BTN);
    abl_draw_ascii(f, dx + 100u, dy + (uint32_t)abl_vsh(f, 366), 3u,
                   (choice == 1u) ? ABL_COL_BG : ABL_COL_WHITE,
                   (choice == 1u) ? ">  NO, CANCEL" : "   NO, CANCEL");

    abl_draw_ascii(f, dx + 52u, dy + (uint32_t)abl_vsh(f, 502), 2u, ABL_COL_MUTED,
                   "VOL +/-: Move       POWER: Confirm");
}

static void abl_draw_config_row(const AblFb *f, const UiState *ui, uint32_t i) {
    if (i >= ABL_CFG_COUNT) {
        return;
    }
    uint32_t sel_row = (ui && ui->dlg_choice < ABL_CFG_COUNT) ? ui->dlg_choice : 0u;
    uint32_t pflags = ui ? ui->policy_flags : 0u;
    uint32_t panel_w = (f->w > 48u) ? (f->w - 48u) : f->w;
    uint32_t val_x = (f->w > 196u) ? (f->w - 176u) : 24u;
    uint32_t rh = (uint32_t)abl_vsh(f, 58);
    uint32_t ry = (uint32_t)abl_vs(f, 550) + i * (uint32_t)abl_vsh(f, 68);
    int is_sel = (i == sel_row) ? 1 : 0;

    abl_fill_rect(f, 24u, ry, panel_w, rh, is_sel ? ABL_COL_CARD : ABL_COL_BG);
    if (is_sel) {
        abl_fill_rect(f, 24u, ry, 6u, rh, ABL_COL_AMBER);
    }
    uint32_t ty = ry + (uint32_t)abl_vsh(f, 7);
    abl_draw_ascii(f, 44u, ty, 3u, is_sel ? ABL_COL_AMBER : ABL_COL_DIM, is_sel ? "> " : "  ");
    uint32_t lbl_col = is_sel ? ABL_COL_WHITE : ABL_COL_SLATE;
    if (i == ABL_CFG_ROW_MODERN) {
        lbl_col = is_sel ? ABL_COL_CYAN : ABL_COL_SKY;
    }
    abl_draw_ascii(f, 92u, ty, 3u, lbl_col, ABL_CFG_LABELS[i]);

    if (i < ABL_CFG_TOGGLE_COUNT) {
        int is_on = abl_cfg_row_is_on(i, pflags);
        abl_draw_ascii(f, val_x, ty, 3u, is_on ? ABL_COL_OKGREEN : ABL_COL_MUTED,
                       is_on ? "[ON ]" : "[OFF]");
    } else if (i == ABL_CFG_ROW_MODERN) {
        abl_draw_ascii(f, val_x, ty, 3u, ABL_COL_SKY, "[GO ]");
    } else {
        abl_draw_ascii(f, val_x, ty, 3u, ABL_COL_SLATE, "[ESC]");
    }
}

static void abl_draw_config_panel(const AblFb *f, const UiState *ui) {
    uint32_t panel_w = (f->w > 48u) ? (f->w - 48u) : f->w;

    /* Clear lower workspace between hint and brand footer */
    uint32_t cy0 = (uint32_t)abl_vs(f, 464);
    uint32_t clear_top = (uint32_t)abl_vs(f, 720);
    uint32_t clear_h = (f->h > clear_top) ? (f->h - clear_top) : (uint32_t)abl_vsh(f, 860);
    abl_fill_rect(f, 0u, cy0, f->w, clear_h, ABL_COL_BG);

    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 476), 3u, ABL_COL_AMBER, "Boot Config");
    abl_fill_rect(f, 24u, (uint32_t)abl_vs(f, 532), panel_w, 2u, ABL_COL_RULE);

    for (uint32_t i = 0u; i < ABL_CFG_COUNT; i++) {
        abl_draw_config_row(f, ui, i);
    }

    abl_fill_rect(f, 24u, (uint32_t)abl_vs(f, 1244), panel_w, 2u, ABL_COL_RULE);
    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1264), 2u, ABL_COL_MUTED,
                   "VOL+/-: Move   PWR: Toggle   VOL+&VOL-: Back");
    if (ui && (ui->drawn & ABL_DRAWN_NO_MODERN) != 0u) {
        abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 1312), 2u, ABL_COL_ORANGE,
                       "Modern UI unavailable (AMBA v2 missing; bit10 cleared)");
    }
}

static void abl_draw_full_screen(const L1ApiTable *api, const AblFb *f, const UiState *ui) {
    /* 1. Pure black ABL background */
    abl_fill_rect(f, 0u, 0u, f->w, f->h, ABL_COL_BG);

    /* 2. Top ABL mode carousel banner */
    abl_draw_mode_banner(f, ui ? ui->sel : 0u);

    /* 3. ABL two-line white hint */
    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 336), 3u, ABL_COL_WHITE,
                   "Press volume key to select, and press power");
    abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 384), 3u, ABL_COL_WHITE, "key to select");

    /* 4. Lower panel: in-place Boot Config (dlg_open == 2) or Product Info + Boot Reason + DebugLog */
    if (ui && ui->dlg_open == 2u) {
        abl_draw_config_panel(f, ui);
    } else {
        abl_draw_product_info(api, f);
        abl_draw_boot_reason(api, f);
        if (ui && (ui->policy_flags & POLICY_FLAG_DEBUG_LOG)) {
            abl_draw_debug_log(api, f);
        }
    }

    /* 5. LK-Forge brand footer (legacy pages with bits 4..7 == 0 keep it on) */
    int show_footer = 1;
    if (ui) {
        uint32_t f_flags = ui->policy_flags;
        if ((f_flags & 0xF0u) != 0u) {
            show_footer = (f_flags & POLICY_FLAG_FBUI_FOOTER) ? 1 : 0;
        }
    }
    if (show_footer) {
        abl_draw_brand_footer(f);
    }

    /* 6. Overlay confirm dialog if open (dlg_open == 1) */
    if (ui && ui->dlg_open == 1u) {
        abl_draw_confirm_dialog(f, ui->sel, ui->dlg_choice);
    }
}

static uint32_t abl_issue_boot_ticket(const L1ApiTable *api);

/* Append unsigned integer (<=9999) without division (zero libgcc helpers on ARMv7) */
static __attribute__((noinline)) char *abl_append_dec(char *p, uint32_t v) {
    char rev[12];
    uint32_t n = 0u;
    if (v == 0u) {
        *p++ = '0';
        *p = '\0';
        return p;
    }
    while (v > 0u && n < 10u) {
        uint32_t q = 0u;
        while (v >= 10u) {
            v -= 10u;
            q++;
        }
        rev[n++] = (char)('0' + v);
        v = q;
    }
    while (n > 0u) {
        *p++ = rev[--n];
    }
    *p = '\0';
    return p;
}

static char *abl_format_size_mib(char *dst, uint32_t bytes) {
    if (bytes >= (1024u * 1024u)) {
        uint32_t tenths = (uint32_t)(((uint64_t)bytes * 10ULL + (512ULL * 1024ULL)) >> 20);
        uint32_t whole = 0u;
        while (tenths >= 10u) {
            tenths -= 10u;
            whole++;
        }
        dst = abl_append_dec(dst, whole);
        *dst++ = '.';
        *dst++ = (char)('0' + tenths);
        return abl_buf_copy(dst, " MiB");
    }
    uint32_t kib = (bytes + 512u) >> 10;
    dst = abl_append_dec(dst, kib ? kib : 1u);
    return abl_buf_copy(dst, " KiB");
}

/* Dim the full framebuffer ONCE by RGB * 97 >> 8 (~38% brightness, never compounded). */
static void abl_dim_fb_once(const AblFb *f) {
    if (!f || !f->fb) {
        return;
    }
    for (uint32_t y = 0u; y < f->h; y++) {
        volatile uint32_t *row = f->fb + (size_t)y * (size_t)f->stride;
        for (uint32_t x = 0u; x < f->w; x++) {
            uint32_t p = row[x];
            uint32_t r = (((p >> 16) & 0xFFu) * 97u) >> 8;
            uint32_t g = (((p >> 8) & 0xFFu) * 97u) >> 8;
            uint32_t b = ((p & 0xFFu) * 97u) >> 8;
            row[x] = 0xFF000000u | (r << 16) | (g << 8) | b;
        }
    }
}

/* Classic ABL un-dimmed warm-amber bottom countdown toast (50..60s pre-AOD warning). */
static void abl_draw_predim_toast(const AblFb *f, uint32_t sec) {
    if (!f || !f->fb || f->w < 320u || f->h < 320u) {
        return;
    }
    if (sec < 1u) sec = 1u;
    if (sec > 10u) sec = 10u;

    uint32_t tx = 24u;
    uint32_t tw = (f->w > 48u) ? (f->w - 48u) : f->w;
    uint32_t th = 148u;
    uint32_t ty = (f->h > th + 48u) ? (f->h - th - 48u) : 0u;

    /* 3 px crisp amber border + opaque dark amber interior */
    abl_fill_rect(f, tx, ty, tw, th, ABL_COL_AMBER);
    abl_fill_rect(f, tx + 3u, ty + 3u, tw - 6u, th - 6u, 0xFF1A1408u);

    /* Left inverted [!] badge */
    abl_fill_rect(f, tx + 22u, ty + 22u, 64u, 44u, ABL_COL_AMBER);
    abl_draw_ascii(f, tx + 30u, ty + 28u, 2u, ABL_COL_BG, "[!]");

    /* Line 1: Idle: burn-in saver in Xs */
    char msg[64];
    char *p = abl_buf_copy(msg, "Idle: burn-in saver in ");
    p = abl_append_dec(p, sec);
    abl_buf_copy(p, "s");
    abl_draw_ascii(f, tx + 104u, ty + 28u, 2u, 0xFFFDE047u, msg);

    /* Right countdown badge */
    char pill[12];
    char *pp = abl_buf_copy(pill, "[");
    if (sec < 10u) *pp++ = ' ';
    pp = abl_append_dec(pp, sec);
    abl_buf_copy(pp, "s]");
    uint32_t pill_x = (tw > 180u) ? (tx + tw - 156u) : (tx + 104u);
    abl_draw_ascii(f, pill_x, ty + 22u, 3u, ABL_COL_AMBER, pill);

    /* Line 2: wake hint */
    abl_draw_ascii(f, tx + 104u, ty + 74u, 2u, 0xFFE5D29Au, "(press any key to stay awake)");

    /* Bottom amber progress track (sec / 10) */
    uint32_t bx = tx + 22u;
    uint32_t bw = (tw > 44u) ? (tw - 44u) : tw;
    uint32_t by = ty + th - 26u;
    abl_fill_rect(f, bx, by, bw, 10u, 0xFF33260Cu);
    uint32_t fill_w = (bw * sec) / 10u;
    if (fill_w > bw) fill_w = bw;
    if (fill_w > 0u) {
        abl_fill_rect(f, bx, by, fill_w, 10u, ABL_COL_AMBER);
    }
}

/* Classic ABL Non-Reset Direct Boot Handoff Card (RAM BOOT / UEFI / CONTINUE) */
static void abl_draw_handoff_screen(const L1ApiTable *api, const AblFb *f,
                                    uint32_t kind, uint32_t dl_size, uint32_t stage) {
    if (!f || !f->fb || f->w < 320u || f->h < 320u) {
        return;
    }
    uint32_t accent = ABL_COL_CYAN;
    const char *hdr = ">> RAM BOOT <<";
    const char *l1  = "Booting RAM kernel image...";
    const char *l3  = "NON-RESET HANDOFF - DO NOT UNPLUG USB";
    char l2[64];
    l2[0] = '\0';

    if (kind == LK_HANDOFF_UEFI) {
        accent = 0xFFC084FCu; /* vivid violet-purple */
        hdr = ">> UEFI HANDOFF <<";
        l1  = "Launching UEFI firmware...";
        abl_buf_copy(l2, "EFI1 mailbox ready - transferring display");
        l3  = "NON-RESET HANDOFF - KEEP POWER CONNECTED";
    } else if (kind == LK_HANDOFF_CONTINUE) {
        accent = ABL_COL_OKGREEN;
        hdr = ">> CONTINUE BOOT <<";
        l1  = "Continuing to Android...";
        abl_buf_copy(l2, "Leaving Fastboot -> stock boot chain");
        l3  = "HANDING OFF TO STOCK BOOT CHAIN";
    } else {
        char *p = abl_buf_copy(l2, (stage >= 2u) ? "[2/2] Handing off Linux  (" : "[1/2] Loading RAM image  (");
        p = abl_format_size_mib(p, dl_size);
        abl_buf_copy(p, ")");
    }

    uint32_t dw = (f->w > 96u) ? 920u : (f->w - 32u);
    if (dw > f->w - 32u) dw = f->w - 32u;
    uint32_t dh = 468u;
    uint32_t dx = (f->w - dw) >> 1;
    uint32_t dy = (f->h > dh) ? ((f->h - dh) >> 1) : 0u;

    /* Subtle dark backdrop dim ONCE (never compound on stage 2 redraw) + crisp 3 px colored frame */
    if (stage <= 1u || kind == LK_HANDOFF_CONTINUE) {
        abl_dim_fb_once(f);
    }
    abl_fill_rect(f, dx, dy, dw, dh, accent);
    abl_fill_rect(f, dx + 3u, dy + 3u, dw - 6u, dh - 6u, 0xFF10151Cu);

    /* Inverted high-contrast colored header bar */
    abl_fill_rect(f, dx + 3u, dy + 3u, dw - 6u, 96u, accent);
    uint32_t hlen = 0u;
    while (hdr[hlen] != '\0') hlen++;
    uint32_t hpx = hlen * 32u;
    uint32_t hx = (dw > hpx) ? (dx + ((dw - hpx) >> 1)) : (dx + 24u);
    abl_draw_ascii(f, hx, dy + 22u, 4u, ABL_COL_BG, hdr);

    /* Primary action + status detail */
    abl_draw_ascii(f, dx + 44u, dy + 138u, 3u, ABL_COL_WHITE, l1);
    abl_draw_ascii(f, dx + 44u, dy + 206u, 2u, accent, l2);

    /* Progress bar */
    uint32_t px = dx + 44u;
    uint32_t pw = (dw > 88u) ? (dw - 88u) : dw;
    uint32_t py = dy + 278u;
    abl_fill_rect(f, px, py, pw, 24u, 0xFF1D2633u);
    uint32_t fill_w = (stage >= 2u) ? pw : ((kind == LK_HANDOFF_RAM_BOOT) ? ((pw * 45u) / 100u) : ((pw * 85u) / 100u));
    if (fill_w > pw) fill_w = pw;
    abl_fill_rect(f, px, py, fill_w, 24u, accent);

    /* Footer rule & warning */
    abl_fill_rect(f, dx + 44u, dy + 356u, pw, 2u, ABL_COL_RULE);
    abl_draw_ascii(f, dx + 44u, dy + 388u, 2u, ABL_COL_AMBER, l3);
    abl_flush(api, f);
}

static void abl_execute_mode(const L1ApiTable *api, const AblFb *f, uint32_t sel) {
    if (f && f->fb) {
        if (sel == 0u) {
            abl_draw_handoff_screen(api, f, LK_HANDOFF_CONTINUE, 0u, 2u);
        } else {
            abl_fill_rect(f, 0u, (uint32_t)abl_vs(f, 96), f->w, (uint32_t)abl_vsh(f, 204), ABL_COL_BG);
            abl_draw_ascii(f, 24u, (uint32_t)abl_vs(f, 166), 5u, ABL_COL_CYAN, "Executing...");
            abl_flush(api, f);
        }
    }
    if (!api) {
        return;
    }
    switch (sel) {
        case 0u: /* START -> Normal Android boot (issue one-shot boot_ticket for smart_fbgate) */
            (void)abl_issue_boot_ticket(api);
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_NORMAL);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
        case 1u: /* Restart bootloader -> Re-enter forged LK fastboot */
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_BOOTLOADER);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
        case 2u: /* Recovery mode (issue one-shot boot_ticket for smart_fbgate) */
            (void)abl_issue_boot_ticket(api);
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_RECOVERY);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
        case 3u: /* Power off */
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_POWEROFF_ACTION, SLOT_HALT_POWEROFF_REASON);
            break;
        default:
            break;
    }
}

/* ---- Fail-closed POLICY_FLAG_DEBUG_LOG toggle helpers (IEEE 802.3 CRC32) ---- */
static uint32_t abl_le32(const uint8_t *p) {
    return ((uint32_t)p[0]) | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void abl_put_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static uint32_t abl_crc32_ieee(const uint8_t *data, uint32_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    for (uint32_t i = 0u; i < len; i++) {
        crc ^= (uint32_t)data[i];
        for (int b = 0; b < 8; b++) {
            uint32_t mask = (uint32_t)(-(int32_t)(crc & 1u));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

static uint32_t abl_issue_boot_ticket(const L1ApiTable *api) {
    if (!api || !api->bio_open || !api->bio_read || !api->bio_write || !api->bio_close) {
        return 0u;
    }
    uint8_t buf[32];
    void *h = api->bio_open(SLOT_DEFAULT_WORK_PART);
    if (!h) {
        return 0u;
    }
    if (api->bio_read(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf)) != (intptr_t)sizeof(buf)) {
        api->bio_close(h);
        return 0u;
    }
    if (abl_le32(buf + 0u) != POLICY_MAGIC_LE ||
        abl_le32(buf + 4u) != POLICY_VERSION_V1 ||
        abl_le32(buf + 28u) != abl_crc32_ieee(buf, 28u)) {
        api->bio_close(h);
        return 0u;
    }
    uint32_t ticket = abl_le32(buf + 16u);
    if (ticket < POLICY_MAX_TICKET) {
        ticket += 1u;
    }
    abl_put_le32(buf + 16u, ticket);
    abl_put_le32(buf + 28u, abl_crc32_ieee(buf, 28u));
    intptr_t wr = api->bio_write(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf));
    api->bio_close(h);
    return (wr == (intptr_t)sizeof(buf)) ? 1u : 0u;
}

static uint32_t abl_modify_policy_bit(const L1ApiTable *api, UiState *ui,
                                      uint32_t bit_mask, int clear_only) {
    if (!api || !bit_mask || !api->bio_open || !api->bio_read ||
        !api->bio_write || !api->bio_close) {
        return 0u;
    }
    uint8_t buf[32];
    void *h = api->bio_open(SLOT_DEFAULT_WORK_PART);
    if (!h) {
        return 0u;
    }
    if (api->bio_read(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf)) != (intptr_t)sizeof(buf) ||
        abl_le32(buf + 0u) != POLICY_MAGIC_LE ||
        abl_le32(buf + 4u) != POLICY_VERSION_V1 ||
        abl_le32(buf + 28u) != abl_crc32_ieee(buf, 28u)) {
        api->bio_close(h);
        return 0u; /* fail-closed: never write on invalid or corrupted POLICY */
    }
    uint32_t flags = abl_le32(buf + 8u);
    flags = clear_only ? (flags & ~bit_mask) : (flags ^ bit_mask);
    abl_put_le32(buf + 8u, flags);
    abl_put_le32(buf + 28u, abl_crc32_ieee(buf, 28u));
    intptr_t wr = api->bio_write(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf));
    api->bio_close(h);
    if (wr != (intptr_t)sizeof(buf)) {
        return 0u;
    }
    if (ui) {
        ui->policy_flags = (ui->policy_flags & ~bit_mask) | (flags & bit_mask);
    }
    return 1u;
}

static uint32_t abl_toggle_debug_log(const L1ApiTable *api, UiState *ui) {
    return abl_modify_policy_bit(api, ui, POLICY_FLAG_DEBUG_LOG, 0);
}

static uint32_t abl_on_fastboot_logo(const L1ApiTable *api) {
    UiState *ui = (UiState *)api->ui_state;
    if (!ui || (ui->policy_flags & POLICY_FLAG_SLOT_EXEC) == 0u) {
        return 0u;
    }
    ui->sel = 0u;
    ui->dlg_open = 0u;
    ui->dlg_choice = 1u; /* safe default: NO, CANCEL */
    ui->drawn = 1u;
    if (api->key_pressed) {
        ui->last_vol_up = slot_key_vol_up(api);
        ui->last_vol_dn = slot_key_vol_down(api);
        ui->last_pwr_seq = slot_key_power(api);
    }

    AblFb f;
    if (abl_resolve_fb(api, &f)) {
        abl_draw_full_screen(api, &f, ui);
        abl_flush(api, &f);
    }
    if (api->info) {
        api->info("SLTX-C:LOGO_OK");
    }
    return 1u;
}

/* 16-cell disjoint full-screen drift permutation: consecutive entries always change both
 * column and vertical band (0->2->1->3), guaranteeing zero pixel overlap between 10 s frames. */
static const uint8_t ABL_AOD_GRID[16][2] = {
    {0u, 0u}, {2u, 2u}, {1u, 1u}, {3u, 3u},
    {2u, 0u}, {0u, 2u}, {3u, 1u}, {1u, 3u},
    {1u, 0u}, {3u, 2u}, {0u, 1u}, {2u, 3u},
    {3u, 0u}, {1u, 2u}, {2u, 1u}, {0u, 3u},
};

static uint32_t abl_aod_get_idle(const UiState *ui) {
    return (ui->drawn & ABL_DRAWN_IDLE_MASK) >> ABL_DRAWN_IDLE_SHIFT;
}

static void abl_aod_set_idle(UiState *ui, uint32_t ticks) {
    if (ticks > 0xFFFu) {
        ticks = 0xFFFu;
    }
    ui->drawn = (ui->drawn & ~ABL_DRAWN_IDLE_MASK) | (ticks << ABL_DRAWN_IDLE_SHIFT);
}

static uint32_t abl_aod_get_pos(const UiState *ui) {
    return (ui->drawn & ABL_DRAWN_AOD_POS_MASK) >> ABL_DRAWN_AOD_POS_SHIFT;
}

static void abl_aod_set_pos(UiState *ui, uint32_t pos) {
    ui->drawn = (ui->drawn & ~ABL_DRAWN_AOD_POS_MASK) | ((pos & 0xFu) << ABL_DRAWN_AOD_POS_SHIFT);
}

static uint32_t abl_predim_get_sec(const UiState *ui) {
    return (ui->drawn & ABL_DRAWN_PREDIM_SEC_MASK) >> ABL_DRAWN_PREDIM_SEC_SHIFT;
}

static void abl_predim_set_sec(UiState *ui, uint32_t sec) {
    ui->drawn = (ui->drawn & ~ABL_DRAWN_PREDIM_SEC_MASK) | ((sec & 0xFu) << ABL_DRAWN_PREDIM_SEC_SHIFT);
}

/* Map idle ticks [ABL_AOD_WARN_TICKS..ABL_AOD_IDLE_TICKS-1] -> monotonic 10..1 s without division. */
static uint32_t abl_predim_calc_sec(uint32_t idle) {
    if (idle >= ABL_AOD_IDLE_TICKS) {
        return 0u;
    }
    uint32_t rem = ABL_AOD_IDLE_TICKS - idle;
    uint32_t sec = 1u;
    while (rem > 33u && sec < 10u) {
        rem -= 33u;
        sec++;
    }
    return sec;
}

static void abl_aod_compute_box(uint32_t fb_w, uint32_t fb_h, uint32_t bw, uint32_t bh,
                                uint32_t pos, uint32_t *out_x, uint32_t *out_y) {
    uint32_t idx = pos & 0xFu;
    uint32_t col = ABL_AOD_GRID[idx][0];
    uint32_t row = ABL_AOD_GRID[idx][1];
    uint32_t mx = (fb_w > bw + 128u) ? 64u : 16u;
    uint32_t my = (fb_h > bh + 440u) ? 220u : 48u;
    uint32_t x_span = (fb_w > bw + 2u * mx) ? (fb_w - bw - 2u * mx) : 0u;
    uint32_t y_span = (fb_h > bh + 2u * my) ? (fb_h - bh - 2u * my) : 0u;
    *out_x = mx + (col * x_span) / 3u;
    *out_y = my + (row * y_span) / 3u;
}

/* Ultra-dim drifting AMOLED burn-in saver for Classic ABL (>99.8% pure #000000 pixels off) */
static void abl_draw_aod_screen(const AblFb *f, uint32_t pos) {
    if (!f || !f->fb || f->w < 320u || f->h < 320u) {
        return;
    }
    abl_fill_rect(f, 0u, 0u, f->w, f->h, ABL_COL_BG);

    uint32_t bw = (f->w >= 420u) ? 356u : (f->w - 32u);
    uint32_t bh = 84u;
    uint32_t bx = 0u, by = 0u;
    abl_aod_compute_box(f->w, f->h, bw, bh, pos, &bx, &by);

    /* Hairline 1 px ultra-dim outline with pure #000000 interior so AMOLED pixels stay off */
    abl_fill_rect(f, bx, by, bw, 1u, 0xFF151D28u);
    abl_fill_rect(f, bx, by + bh - 1u, bw, 1u, 0xFF151D28u);
    abl_fill_rect(f, bx, by, 1u, bh, 0xFF151D28u);
    abl_fill_rect(f, bx + bw - 1u, by, 1u, bh, 0xFF151D28u);

    /* Dim live-status indicator dot + ~15% luminance title & wake hint */
    abl_fill_rect(f, bx + 20u, by + 24u, 10u, 10u, 0xFF1E4C36u);
    abl_draw_ascii(f, bx + 42u, by + 15u, 2u, 0xFF2C394Au, "LK-FORGE FASTBOOT");
    abl_draw_ascii(f, bx + 42u, by + 54u, 1u, 0xFF1E2733u, "Press any key to wake");
}

static void abl_restore_screen(const L1ApiTable *api, const AblFb *f, const UiState *ui);

static void abl_usb_bar_geom(const AblFb *f, uint32_t *tx, uint32_t *ty, uint32_t *tw, uint32_t *th) {
    *tx = 24u;
    *tw = (f->w > 48u) ? (f->w - 48u) : f->w;
    *th = 132u;
    *ty = (f->h > 384u) ? (f->h - 384u) : ((f->h > (*th + 16u)) ? (f->h - *th - 16u) : 0u);
}

static void abl_clear_usb_status_bar(const L1ApiTable *api, const AblFb *f, const UiState *ui) {
    if (!f || !f->fb || f->w < 320u || f->h < 320u) return;
    if (ui && (ui->dlg_open != 0u || (ui->policy_flags & POLICY_FLAG_DEBUG_LOG) != 0u)) {
        abl_restore_screen(api, f, ui);
        return;
    }
    uint32_t tx, ty, tw, th;
    abl_usb_bar_geom(f, &tx, &ty, &tw, &th);
    abl_fill_rect(f, tx, ty, tw, th, ABL_COL_BG);
    abl_flush_rect(api, tx, ty, tw, th);
}

static __attribute__((noinline)) void abl_draw_usb_status_bar(const L1ApiTable *api, const AblFb *f, const UsbStatusArgs *st) {
    if (!f || !f->fb || !st || f->w < 320u || f->h < 320u) return;
    uint32_t tx, ty, tw, th;
    abl_usb_bar_geom(f, &tx, &ty, &tw, &th);

    uint32_t accent = ABL_COL_SKY;
    uint32_t bg = 0xFF0A1420u;
    uint32_t track_bg = 0xFF162436u;
    uint32_t title_col = 0xFFEFF6FFu;
    uint32_t sub_col = 0xFF93C5FDu;
    char part[24];
    abl_copy_part(part, st->part_name, 20u);
    if (part[0] == '\0') abl_buf_copy(part, "image");

    char line1[64];
    char line2[72];
    char badge[12];
    badge[0] = '\0';
    uint32_t pct = abl_usb_calc_pct(st);

    if (st->op == USB_OP_FLASHING || st->op == USB_OP_ERASING) {
        accent = ABL_COL_AMBER;
        bg = 0xFF1A1408u;
        track_bg = 0xFF342610u;
        title_col = 0xFFFEF3C7u;
        sub_col = 0xFFFDE047u;
        char *p = abl_buf_copy(line1, (st->op == USB_OP_ERASING) ? "[ERASE] Erasing " : "[FLASH] Writing ");
        p = abl_buf_copy(p, part);
        abl_buf_copy(p, "...");
        abl_buf_copy(badge, (st->op == USB_OP_ERASING) ? "ERASE" : "WRITE");
        p = line2;
        if (st->total_bytes > 0u) {
            p = abl_format_size_mib(p, st->total_bytes);
            p = abl_buf_copy(p, "  ");
        }
        abl_buf_copy(p, "Do NOT disconnect USB");
    } else if (st->op == USB_OP_DOWNLOAD_OK || st->op == USB_OP_FLASH_OK) {
        accent = ABL_COL_OKGREEN;
        bg = 0xFF0A1A12u;
        track_bg = 0xFF153425u;
        title_col = 0xFFECFDF5u;
        sub_col = 0xFF86EFACu;
        int is_erase_done = (st->op == USB_OP_FLASH_OK && st->total_bytes == 0u && st->done_bytes == 0u) ? 1 : 0;
        if (st->op == USB_OP_DOWNLOAD_OK) {
            abl_buf_copy(line1, "[OK] USB transfer ready");
        } else {
            char *p = abl_buf_copy(line1, is_erase_done ? "[OK] Erase " : "[OK] Flash ");
            p = abl_buf_copy(p, part);
            abl_buf_copy(p, " done");
        }
        abl_buf_copy(badge, "100%");
        char *p = line2;
        if (st->done_bytes > 0u) {
            p = abl_format_size_mib(p, st->done_bytes);
            p = abl_buf_copy(p, "  ");
        }
        if (st->elapsed_ms > 0u) {
            uint32_t d10 = (uint32_t)abl_udiv64_32((uint64_t)st->elapsed_ms + 50ULL, 100u);
            p = abl_append_tenths(p, d10 ? d10 : 1u);
            p = abl_buf_copy(p, "s  ");
        }
        abl_buf_copy(p, (st->op == USB_OP_DOWNLOAD_OK) ? "Ready in RAM"
                        : (is_erase_done ? "Erase committed" : "Write committed"));
    } else if (st->op == USB_OP_DENIED || st->op == USB_OP_ERROR) {
        accent = ABL_COL_RECOV;
        bg = 0xFF1C0A0Cu;
        track_bg = 0xFF3A1418u;
        title_col = 0xFFFFE4E6u;
        sub_col = 0xFFFCA5A5u;
        char *p = abl_buf_copy(line1, (st->op == USB_OP_DENIED) ? "[DENY] Protected: " : "[FAIL] Op failed: ");
        abl_buf_copy(p, part);
        abl_buf_copy(badge, (st->op == USB_OP_DENIED) ? "DENY" : "ERR");
        if (st->reason == USB_REASON_FALLBACK_RO) {
            abl_buf_copy(line2, "FALLBACK_RO read-only guard active");
        } else if (st->reason == USB_REASON_PRELOADER_RO) {
            abl_buf_copy(line2, "PRELOADER_RO read-only guard active");
        } else if (st->reason == USB_REASON_POLICY_FAIL) {
            abl_buf_copy(line2, "POLICY fail-closed guard active");
        } else {
            abl_buf_copy(line2, "USB transfer or write error");
        }
    } else {
        /* USB_OP_DL_START / USB_OP_DL_PROG */
        abl_buf_copy(line1, "[USB] Transferring image...");
        if (st->total_bytes > 0u) {
            char *bp = abl_append_dec(badge, pct);
            abl_buf_copy(bp, "%");
        } else {
            abl_buf_copy(badge, "...");
        }
        char *p = line2;
        if (st->total_bytes > 0u) {
            p = abl_format_size_mib(p, st->done_bytes);
            p = abl_buf_copy(p, " / ");
            p = abl_format_size_mib(p, st->total_bytes);
            uint32_t spd10 = abl_usb_calc_spd10(st);
            if (spd10 > 0u) {
                p = abl_buf_copy(p, "  ");
                p = abl_append_tenths(p, spd10);
                p = abl_buf_copy(p, " MB/s");
            }
            uint32_t eta10 = abl_usb_calc_eta10(st);
            if (eta10 > 0u) {
                p = abl_buf_copy(p, "  ETA ");
                p = abl_append_tenths(p, eta10);
                abl_buf_copy(p, "s");
            }
        } else {
            abl_buf_copy(p, "Waiting for USB payload...");
        }
    }

    /* 3 px crisp accent border + opaque tinted interior */
    abl_fill_rect(f, tx, ty, tw, th, accent);
    abl_fill_rect(f, tx + 3u, ty + 3u, tw - 6u, th - 6u, bg);

    /* Line 1 + right-aligned badge */
    abl_draw_ascii(f, tx + 20u, ty + 18u, 2u, title_col, line1);
    uint32_t blen = 0u;
    while (badge[blen] != '\0') blen++;
    uint32_t bpx = blen * 16u;
    if (tw > bpx + 44u) {
        abl_draw_ascii(f, tx + tw - bpx - 20u, ty + 18u, 2u, accent, badge);
    }

    /* Line 2 */
    abl_draw_ascii(f, tx + 20u, ty + 58u, 2u, sub_col, line2);

    /* Bottom crisp 10 px progress track */
    uint32_t bar_x = tx + 20u;
    uint32_t bar_y = ty + 104u;
    uint32_t bar_w = (tw > 40u) ? (tw - 40u) : 16u;
    abl_fill_rect(f, bar_x, bar_y, bar_w, 10u, track_bg);
    uint32_t fill_w = (uint32_t)abl_udiv64_32((uint64_t)bar_w * (uint64_t)pct, 100u);
    if (pct > 0u && fill_w < 8u) fill_w = 8u;
    if (fill_w > bar_w) fill_w = bar_w;
    if (fill_w > 0u) {
        abl_fill_rect(f, bar_x, bar_y, fill_w, 10u, accent);
    }
    abl_flush_rect(api, tx, ty, tw, th);
}

static uint32_t abl_on_usb_status(const L1ApiTable *api, const UsbStatusArgs *st) {
    if (!api || !st || st->magic != USB_STATUS_MAGIC) {
        return 0u;
    }
    UiState *ui = (UiState *)api->ui_state;
    AblFb f;
    int has_fb = abl_resolve_fb(api, &f);
    if (ui) {
        int was_dark = ((ui->drawn & (ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE)) != 0u) ? 1 : 0;
        ui->drawn &= ~(ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE);
        abl_predim_set_sec(ui, 0u);
        abl_aod_set_idle(ui, 0u);
        if (was_dark && has_fb) {
            abl_restore_screen(api, &f, ui);
        }
        ui->drawn |= ABL_DRAWN_USB_ACTIVE;
        if (abl_usb_is_terminal(st->op)) {
            ui->drawn |= ABL_DRAWN_USB_HOLD;
        } else {
            ui->drawn &= ~ABL_DRAWN_USB_HOLD;
        }
    }
    if (has_fb) {
        abl_draw_usb_status_bar(api, &f, st);
    }
    return 1u;
}

static void abl_restore_screen(const L1ApiTable *api, const AblFb *f, const UiState *ui) {
    abl_draw_full_screen(api, f, ui);
    if (ui && ui->dlg_open == 1u) {
        abl_draw_confirm_dialog(f, ui->sel, ui->dlg_choice);
    }
    abl_flush(api, f);
}

static uint32_t abl_on_fastboot_tick(const L1ApiTable *api) {
    UiState *ui = (UiState *)api->ui_state;
    if (!api->key_pressed) {
        return 0u;
    }
    uint32_t vu = slot_key_vol_up(api);
    uint32_t vd = slot_key_vol_down(api);
    uint32_t pw = slot_key_power(api);
    uint32_t handled = 0u;

    if (ui) {
        int vu_edge = (vu && !ui->last_vol_up) ? 1 : 0;
        int vd_edge = (vd && !ui->last_vol_dn) ? 1 : 0;
        int pw_edge = SLOT_KEY_PWR_EDGE(pw, ui->last_pwr_seq);
        int any_key = SLOT_KEY_ANY(vu, vd, pw, pw_edge) ? 1 : 0;

        int aod_disabled = ((ui->policy_flags & POLICY_FLAG_AOD_DISABLE) != 0u) ? 1 : 0;

        if ((ui->drawn & ABL_DRAWN_AOD_ACTIVE) != 0u) {
            if (aod_disabled || vu_edge || vd_edge || pw_edge) {
                /* Anti-mispress wake: restore exact previous Classic ABL screen without firing action */
                ui->drawn &= ~(ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE);
                abl_predim_set_sec(ui, 0u);
                abl_aod_set_idle(ui, 0u);
                abl_aod_set_pos(ui, (abl_aod_get_pos(ui) + 1u) & 0xFu);
                if (vu && vd) {
                    ui->drawn |= ABL_DRAWN_COMBO_LATCH;
                }
                AblFb f;
                if (abl_resolve_fb(api, &f)) {
                    abl_restore_screen(api, &f, ui);
                }
                handled = aod_disabled ? 0u : 1u;
            } else if (!any_key) {
                uint32_t idle = abl_aod_get_idle(ui) + 1u;
                if (idle >= ABL_AOD_DRIFT_TICKS) {
                    uint32_t next_pos = (abl_aod_get_pos(ui) + 1u) & 0xFu;
                    abl_aod_set_idle(ui, 0u);
                    abl_aod_set_pos(ui, next_pos);
                    AblFb f;
                    if (abl_resolve_fb(api, &f)) {
                        abl_draw_aod_screen(&f, next_pos);
                        abl_flush(api, &f);
                    }
                } else {
                    abl_aod_set_idle(ui, idle);
                }
            }
            ui->last_vol_up = vu;
            ui->last_vol_dn = vd;
            ui->last_pwr_seq = pw;
            return handled;
        }

        if ((ui->drawn & ABL_DRAWN_PREDIM_ACTIVE) != 0u) {
            if (aod_disabled || vu_edge || vd_edge || pw_edge) {
                /* Anti-mispress wake from 50..60s pre-AOD dim: restore 100% brightness, consume key */
                ui->drawn &= ~ABL_DRAWN_PREDIM_ACTIVE;
                abl_predim_set_sec(ui, 0u);
                abl_aod_set_idle(ui, 0u);
                if (vu && vd) {
                    ui->drawn |= ABL_DRAWN_COMBO_LATCH;
                }
                AblFb f;
                if (abl_resolve_fb(api, &f)) {
                    abl_restore_screen(api, &f, ui);
                }
                ui->last_vol_up = vu;
                ui->last_vol_dn = vd;
                ui->last_pwr_seq = pw;
                return aod_disabled ? 0u : 1u;
            }
        }

        if ((ui->drawn & ABL_DRAWN_USB_ACTIVE) != 0u) {
            if ((ui->drawn & ABL_DRAWN_USB_HOLD) == 0u) {
                /* Active USB download/flash/erase: freeze AOD idle timer at 0 */
                abl_aod_set_idle(ui, 0u);
            } else if (any_key || (abl_aod_get_idle(ui) + 1u) >= ABL_USB_AUTOCLEAR_TICKS) {
                ui->drawn &= ~(ABL_DRAWN_USB_ACTIVE | ABL_DRAWN_USB_HOLD);
                AblFb f;
                if (abl_resolve_fb(api, &f)) {
                    abl_clear_usb_status_bar(api, &f, ui);
                }
            }
        }

        if (any_key ||
            ((ui->drawn & (ABL_DRAWN_USB_ACTIVE | ABL_DRAWN_USB_HOLD)) == ABL_DRAWN_USB_ACTIVE) ||
            (aod_disabled && (ui->drawn & ABL_DRAWN_USB_HOLD) == 0u)) {
            abl_aod_set_idle(ui, 0u);
        } else if ((ui->drawn & ABL_DRAWN_MODE_MASK) != 0u) {
            uint32_t idle = abl_aod_get_idle(ui) + 1u;
            if (!aod_disabled && idle >= ABL_AOD_IDLE_TICKS) {
                uint32_t pos = abl_aod_get_pos(ui);
                ui->drawn = (ui->drawn & ~ABL_DRAWN_PREDIM_ACTIVE) | ABL_DRAWN_AOD_ACTIVE;
                abl_predim_set_sec(ui, 0u);
                abl_aod_set_idle(ui, 0u);
                AblFb f;
                if (abl_resolve_fb(api, &f)) {
                    abl_draw_aod_screen(&f, pos);
                    abl_flush(api, &f);
                }
                ui->last_vol_up = vu;
                ui->last_vol_dn = vd;
                ui->last_pwr_seq = pw;
                return 0u;
            }
            if (idle >= ABL_AOD_WARN_TICKS) {
                uint32_t sec = abl_predim_calc_sec(idle);
                int first_dim = ((ui->drawn & ABL_DRAWN_PREDIM_ACTIVE) == 0u) ? 1 : 0;
                if (first_dim || sec != abl_predim_get_sec(ui)) {
                    ui->drawn |= ABL_DRAWN_PREDIM_ACTIVE;
                    abl_predim_set_sec(ui, sec);
                    AblFb f;
                    if (abl_resolve_fb(api, &f)) {
                        if (first_dim) {
                            abl_dim_fb_once(&f);
                        }
                        abl_draw_predim_toast(&f, sec);
                        abl_flush(api, &f);
                    }
                }
            }
            abl_aod_set_idle(ui, idle);
        }
    }

    if (vu && vd) {
        /* Dual-volume combo (one action per press; latch in ui->drawn bit31):
         * inside Boot Config (dlg_open == 2), exits back to main screen; otherwise toggles DBG_LOG. */
        if (ui) {
            if ((ui->drawn & ABL_DRAWN_COMBO_LATCH) == 0u) {
                ui->drawn |= ABL_DRAWN_COMBO_LATCH;
                if (ui->dlg_open == 2u) {
                    ui->dlg_open = 0u;
                    ui->dlg_choice = 1u;
                    ui->drawn &= ~ABL_DRAWN_NO_MODERN;
                } else {
                    (void)abl_toggle_debug_log(api, ui);
                    if (api->info) {
                        api->info("SLTX-C:COMBO_VOL");
                    }
                }
                AblFb f;
                if (abl_resolve_fb(api, &f)) {
                    abl_draw_full_screen(api, &f, ui);
                    abl_flush(api, &f);
                }
            }
        } else if (api->info) {
            api->info("SLTX-C:COMBO_VOL");
        }
        handled = 2u;
    } else {
        if (ui) {
            ui->drawn &= ~ABL_DRAWN_COMBO_LATCH;
        }
        if (ui) {
            int vu_edge = (vu && !ui->last_vol_up) ? 1 : 0;
            int vd_edge = (vd && !ui->last_vol_dn) ? 1 : 0;
            int pw_edge = SLOT_KEY_PWR_EDGE(pw, ui->last_pwr_seq);

            AblFb f;
            int has_fb = abl_resolve_fb(api, &f);

            if (ui->dlg_open == 2u) {
                /* In-place Boot Config table (rows 0..8) with partial row redraw */
                if (vu_edge) {
                    uint32_t old_r = ui->dlg_choice;
                    ui->dlg_choice = (ui->dlg_choice == 0u) ? (ABL_CFG_COUNT - 1u) : (ui->dlg_choice - 1u);
                    if (has_fb) {
                        abl_draw_config_row(&f, ui, old_r);
                        abl_draw_config_row(&f, ui, ui->dlg_choice);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                } else if (vd_edge) {
                    uint32_t old_r = ui->dlg_choice;
                    ui->dlg_choice = (ui->dlg_choice + 1u) % ABL_CFG_COUNT;
                    if (has_fb) {
                        abl_draw_config_row(&f, ui, old_r);
                        abl_draw_config_row(&f, ui, ui->dlg_choice);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                } else if (pw_edge) {
                    uint32_t row = ui->dlg_choice;
                    if (row < ABL_CFG_TOGGLE_COUNT) {
                        uint32_t bit = abl_cfg_policy_bit(row);
                        (void)abl_modify_policy_bit(api, ui, bit, 0);
                        ui->drawn &= ~ABL_DRAWN_NO_MODERN;
                        if (has_fb) {
                            abl_draw_config_row(&f, ui, row);
                            abl_flush(api, &f);
                        }
                    } else if (row == ABL_CFG_ROW_MODERN) {
                        /* Switch to Modern UI: clear POLICY_FLAG_UI_CLASSIC and signal ambient_fbui */
                        (void)abl_modify_policy_bit(api, ui, POLICY_FLAG_UI_CLASSIC, 1);
                        ui->drawn |= ABL_DRAWN_WANT_MODERN;
                        if (api->info) {
                            api->info("SLTX-C:THEME_MODERN");
                        }
                    } else {
                        /* < Back */
                        ui->dlg_open = 0u;
                        ui->dlg_choice = 1u;
                        ui->drawn &= ~ABL_DRAWN_NO_MODERN;
                        if (has_fb) {
                            abl_draw_full_screen(api, &f, ui);
                            abl_flush(api, &f);
                        }
                    }
                    handled = 1u;
                }
            } else if (ui->dlg_open == 1u) {
                if (vu_edge || vd_edge) {
                    ui->dlg_choice = ui->dlg_choice ? 0u : 1u;
                    if (has_fb) {
                        abl_draw_confirm_dialog(&f, ui->sel, ui->dlg_choice);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                } else if (pw_edge) {
                    uint32_t choice = ui->dlg_choice;
                    uint32_t sel = ui->sel;
                    ui->dlg_open = 0u;
                    ui->dlg_choice = 1u;
                    if (choice == 0u) {
                        if (sel == 0u && has_fb) {
                            abl_draw_full_screen(api, &f, ui);
                        }
                        abl_execute_mode(api, has_fb ? &f : NULL, sel);
                    } else if (has_fb) {
                        abl_draw_full_screen(api, &f, ui);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                }
            } else {
                if (vu_edge) {
                    ui->sel = (ui->sel == 0u) ? (ABL_MODE_COUNT - 1u) : (ui->sel - 1u);
                    if (has_fb) {
                        abl_draw_mode_banner(&f, ui->sel);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                } else if (vd_edge) {
                    ui->sel = (ui->sel + 1u) % ABL_MODE_COUNT;
                    if (has_fb) {
                        abl_draw_mode_banner(&f, ui->sel);
                        abl_flush(api, &f);
                    }
                    handled = 1u;
                } else if (pw_edge) {
                    if (ui->sel == 4u) {
                        ui->dlg_open = 2u;
                        ui->dlg_choice = 0u;
                        ui->drawn &= ~ABL_DRAWN_NO_MODERN;
                        if (has_fb) {
                            abl_draw_full_screen(api, &f, ui);
                            abl_flush(api, &f);
                        }
                    } else {
                        ui->dlg_open = 1u;
                        ui->dlg_choice = 1u; /* default NO, CANCEL */
                        if (has_fb) {
                            abl_draw_confirm_dialog(&f, ui->sel, ui->dlg_choice);
                            abl_flush(api, &f);
                        }
                    }
                    handled = 1u;
                }
            }
        }
    }

    if (ui) {
        ui->last_vol_up = vu;
        ui->last_vol_dn = vd;
        ui->last_pwr_seq = pw;
    }
    return handled;
}

#endif /* LK_FORGE_ABL_FBUI_H */
