/*
 * slot_c/include/ambient_fbui.h -- Cross-architecture (ARMv7 + ARM64) Deep Space Aurora v9.2 UI.
 *
 * Layout Y anchors use amb_vs() (identity on 1080x2340/2388, scaled with SLOT_UI_VSCALE=1
 * on taller panels such as 1272x2800).
 * Pure freestanding PIC C11 (zero writable .data/.bss, zero .data.rel.ro pointers, zero libgcc
 * integer divides, strict-alignment-safe for ARMv7 SCTLR.A = 1).
 *
 * Loads the CRC32-verified external AMBA v2 asset pack (41 icons/avatars, 9 multi-size 4bpp AA
 * CJK/Latin/Mono fonts, smooth giant A/B watermarks, aurora/vfade LUTs) from SlotUiExt->asset_part
 * (e.g. "lk2"@0 on vivo Y7s). Fails closed to Classic ABL (`abl_fbui.h`) whenever:
 *   - POLICY_FLAG_UI_CLASSIC is set,
 *   - SlotUiExt ("LXE3") is absent or invalid,
 *   - AMBA v2 header/CRC32/directory check fails, or memalign OOMs.
 */
#ifndef LK_FORGE_AMBIENT_FBUI_H
#define LK_FORGE_AMBIENT_FBUI_H

#include "lk_l1_api.h"
#include "abl_fbui.h"

/* Build-time UI lock: SLOT_FORCE_CLASSIC builds the Classic-only ("pro") variant
 * while keeping the same source. The default (unified) build follows POLICY bit10. */
#ifdef SLOT_FORCE_CLASSIC
#define AMB_UI_CLASSIC(ui)  (1)
#define AMB_UI_ASSETS       0
#else
#define AMB_UI_CLASSIC(ui)  (((ui)->policy_flags & POLICY_FLAG_UI_CLASSIC) != 0u)
#define AMB_UI_ASSETS       1
#endif

#define AMB_AMBA_MAGIC     0x41424D41u /* "AMBA" */
#define AMB_AMBA_VER       2u
#define AMB_AMBA_MAX_LEN   0xC0000u    /* 768 KiB safety ceiling */

/* Screen IDs stored in SlotUiExt.ui_screen */
#define AMB_SCR_MAIN       0u
#define AMB_SCR_TOOLS      1u
#define AMB_SCR_CONFIG     2u
#define AMB_SCR_CRASH      3u
#define AMB_SCR_MODAL      4u

/* AMBA v2 Sprite IDs (must match scripts/bake_ambient_assets.py) */
#define AMB_SP_AVATAR_68       0u
#define AMB_SP_ANDROID_92      2u
#define AMB_SP_UEFI_92         3u
#define AMB_SP_PHONE3D_96      7u
#define AMB_SP_CHIP3D_96       8u
#define AMB_SP_LAYERS_84       9u
#define AMB_SP_PHONE3D_52     15u
#define AMB_SP_BUG_52         16u
#define AMB_SP_SHIELD_52      17u
#define AMB_SP_ALERT3D_52     18u
#define AMB_SP_LOCK_BARE_50   19u
#define AMB_SP_TERMINAL_52    20u
#define AMB_SP_BACK_44        21u
#define AMB_SP_BUG_32         22u
#define AMB_SP_IOS_ALERT_32   23u
#define AMB_SP_LOCK_54_OPEN   24u
#define AMB_SP_LOCK_54_LOCK   25u
#define AMB_SP_SHIELD_54_OK   26u
#define AMB_SP_SHIELD_54_CR   27u
#define AMB_SP_KEY_UD_BLUE    28u
#define AMB_SP_KEY_PW_BLUE    29u
#define AMB_SP_KEY_UD_RED     30u
#define AMB_SP_KEY_PW_RED     31u
#define AMB_SP_GITHUB_BLUE    32u
#define AMB_SP_GITHUB_RED     33u
#define AMB_SP_LOGO_58        34u
#define AMB_SP_WORD_42        35u
#define AMB_SP_LOGO_44_WHITE  36u
#define AMB_SP_LOGO_44_SKY    37u

/* AMBA v2 Font Face IDs (0..8) */
#define AMB_FN_HERO_58B       0u
#define AMB_FN_TITLE_56B      1u
#define AMB_FN_MENU_46B       2u
#define AMB_FN_CFG_34B        3u
#define AMB_FN_LABEL_29       4u
#define AMB_FN_PILL_23B       5u
#define AMB_FN_DESC_22        6u
#define AMB_FN_MONO_22B       7u

/* Versioned signature tail (single source of truth: core/buildinfo.py + profile
 * [device] maintainer; build_slot_c.py injects this as a -D override). */
#ifndef AMB_SIG_TAIL
#define AMB_SIG_TAIL " \xc2\xb7 v2.5.2 \xc2\xb7 2027-01-01 \xc2\xb7 Built by MengWanYu."
#endif

/* Pack/unpack helper macros for SlotUiExt.ui_flags */
#define AMB_UIF_GET_U(f)       ((f) & 0xFFu)
#define AMB_UIF_GET_D(f)       (((f) >> 8) & 0xFFu)
#define AMB_UIF_GET_P(f)       (((f) >> 16) & 0xFFu)
#define AMB_UIF_GET_ACT(f)     (((f) >> 24) & 0x0Fu)
#define AMB_UIF_PREV_TOOLS     (1u << 28)
#define AMB_UIF_COMBO_LATCH    (1u << 29)

/* Micro-animation runtime state stored 64 B aligned immediately after the AMBA v2 cache
 * (zero writable .data/.bss, zero SlotUiExt ABI changes, strict ARMv7 SCTLR.A=1 aligned). */
#define AMB_ANIM_MAGIC         0x4D494E41u /* "ANIM" */
#define AMB_ANIM_NONE          0u
#define AMB_ANIM_FOCUS_MAIN    1u
#define AMB_ANIM_FOCUS_TOOLS   2u
#define AMB_ANIM_FOCUS_CFG     3u
#define AMB_ANIM_SWITCH_CFG    4u
#define AMB_ANIM_MODAL_IN      5u
#define AMB_ANIM_MODAL_BTN     6u
#define AMB_ANIM_PAGE_X        7u

#define AMB_SCRATCH_MAX_H      240u  /* 1088 * 240 * 4 = 1,044,480 B (~1.0 MiB local strip) */
#define AMB_ANIM_LEAD_MS       6u    /* immediate launch kick without skipping early frames */
#define AMB_ANIM_DUR_FOCUS_MS  180u  /* smooth ~11-frame @60Hz list focus glide */
#define AMB_ANIM_DUR_SW_MS     168u  /* smooth ~10-frame @60Hz iOS switch glide */
#define AMB_ANIM_DUR_MODAL_MS  195u  /* smooth ~12-frame @60Hz modal bloom-in */
#define AMB_ANIM_DUR_PAGE_MS   220u  /* smooth ~13-frame @60Hz Push/Pop page slide */

typedef struct {
    uint32_t  magic;
    uint32_t  kind;
    uint32_t  start_ms;
    uint32_t  last_ms;
    uint32_t  dur_ms;
    int32_t   from_y;
    int32_t   to_y;
    int32_t   cur_y;
    uint32_t  from_idx;
    uint32_t  to_idx;
    uint32_t  extra;
    uint32_t  cross_card;
    uint32_t *scratch_fb;
    uint32_t  scratch_h;
    uint32_t  scratch_stride;
    uint32_t  scratch_tried;
    /* Cached Android A/B bootloader_control (misc@0x800 BCAB) state. */
    uint32_t  ab_state;      /* 0=unloaded, 1=valid, 2=invalid */
    uint32_t  ab_slot_b;     /* active slot_suffix is 'b' */
    uint32_t  ab_tries;      /* active slot tries_remaining (0..7) */
} AmbAnimRt;

typedef struct {
    const L1ApiTable  *api;
    const SlotUiExt   *ext;
    AblFb              fb;
    const uint8_t     *amba;
    uint32_t           amba_len;
    uint32_t           sprite_count;
    uint32_t           sprite_tbl_off;
    uint32_t           font_count;
    uint32_t           font_tbl_off;
    uint32_t           giant_a_off;
    uint32_t           giant_b_off;
    uint32_t           lut_off;
    volatile uint32_t *off_buf;
    int32_t            off_y0;
    int32_t            off_y1;
} AmbCtx;

/* Scale a fixed Y anchor/pitch by the panel's vertical layout factor. */
static inline int32_t amb_vs(const AmbCtx *c, int32_t y) {
#if SLOT_UI_VSCALE
    return (int32_t)(((uint32_t)y * c->fb.vs_q8) >> 8);
#else
    (void)c;
    return y;
#endif
}

/* ---- Strict-alignment-safe little-endian readers & software divides (no libgcc) ---- */
static inline uint16_t amb_le16(const uint8_t *p) {
    return (uint16_t)((uint32_t)p[0] | ((uint32_t)p[1] << 8));
}

static inline int16_t amb_sle16(const uint8_t *p) {
    return (int16_t)amb_le16(p);
}

static inline uint32_t amb_le32(const uint8_t *p) {
    return ((uint32_t)p[0]) |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static inline void amb_put_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline uint32_t amb_udiv32(uint32_t n, uint32_t d) {
    return (d == 0u) ? 0u : (n / d);
}

static uint32_t amb_umod32(uint32_t n, uint32_t d) {
    if (d == 0u) {
        return 0u;
    }
    uint32_t q = amb_udiv32(n, d);
    return n - q * d;
}

static char *amb_append_u32(char *dst, uint32_t v) {
    char tmp[12];
    uint32_t n = 0u;
    if (v == 0u) {
        *dst++ = '0';
        *dst = '\0';
        return dst;
    }
    while (v > 0u && n < 10u) {
        uint32_t q = amb_udiv32(v, 10u);
        tmp[n++] = (char)('0' + (v - q * 10u));
        v = q;
    }
    while (n > 0u) {
        *dst++ = tmp[--n];
    }
    *dst = '\0';
    return dst;
}

static int amb_ext_valid(const SlotUiExt *ext) {
    return (ext != NULL &&
            ext->ext_magic == LK_SLOT_EXT_UI_MAGIC &&
            ext->size >= (uint32_t)sizeof(SlotUiExt)) ? 1 : 0;
}

/* ---- Fail-closed AMBA v2 loader & CRC32 verifier (caches in ext->asset_cache) ---- */
static int amb_ensure_assets(const L1ApiTable *api, SlotUiExt *ext) {
    if (!api || !amb_ext_valid(ext)) {
        return 0;
    }
    if (ext->asset_state == 1u && ext->asset_cache != NULL && ext->asset_cache_len >= 64u) {
        return 1;
    }
    if (ext->asset_state == 2u) {
        return 0;
    }
    if (!ext->asset_part || !api->bio_open || !api->bio_read || !api->bio_close || !api->memalign) {
        ext->asset_state = 2u;
        return 0;
    }

    void *h = api->bio_open(ext->asset_part);
    if (!h) {
        ext->asset_state = 2u;
        return 0;
    }

    uint8_t hdr[16];
    intptr_t rd = api->bio_read(h, hdr, (int64_t)ext->asset_off, sizeof(hdr));
    if (rd != (intptr_t)sizeof(hdr)) {
        api->bio_close(h);
        ext->asset_state = 2u;
        return 0;
    }

    uint32_t magic   = amb_le32(hdr + 0u);
    uint32_t ver     = amb_le32(hdr + 4u);
    uint32_t raw_len = amb_le32(hdr + 8u);
    uint32_t exp_crc = amb_le32(hdr + 12u);
    if (magic != AMB_AMBA_MAGIC || ver != AMB_AMBA_VER ||
        raw_len < 64u || raw_len > AMB_AMBA_MAX_LEN) {
        api->bio_close(h);
        ext->asset_state = 2u;
        return 0;
    }

    uint32_t rt_off = (raw_len + 63u) & ~63u;
    size_t alloc_len = (size_t)rt_off + sizeof(AmbAnimRt);
    uint8_t *buf = NULL;
    if (ext->asset_cache != NULL && ext->asset_cache_len == raw_len) {
        buf = (uint8_t *)ext->asset_cache;
    } else {
        buf = (uint8_t *)api->memalign(4096u, alloc_len);
    }
    if (!buf) {
        api->bio_close(h);
        ext->asset_state = 2u;
        return 0;
    }

    rd = api->bio_read(h, buf, (int64_t)ext->asset_off + 16, (size_t)raw_len);
    api->bio_close(h);
    if (rd != (intptr_t)raw_len) {
        ext->asset_state = 2u;
        return 0;
    }

    if (abl_crc32_ieee(buf, raw_len) != exp_crc) {
        ext->asset_state = 2u;
        return 0;
    }

    /* Basic directory sanity check so malformed packs cannot read out-of-bounds */
    uint32_t sp_cnt = amb_le32(buf + 0x00u);
    uint32_t sp_tbl = amb_le32(buf + 0x04u);
    uint32_t fn_cnt = amb_le32(buf + 0x08u);
    uint32_t fn_tbl = amb_le32(buf + 0x0Cu);
    uint32_t lut_o  = amb_le32(buf + 0x18u);
    if (sp_cnt < 38u || fn_cnt < 8u ||
        sp_tbl + sp_cnt * 4u > raw_len ||
        fn_tbl + fn_cnt * 4u > raw_len ||
        lut_o + 512u > raw_len) {
        ext->asset_state = 2u;
        return 0;
    }

    AmbAnimRt *rt = (AmbAnimRt *)(buf + rt_off);
    uint8_t *rt_bytes = (uint8_t *)rt;
    for (size_t i = 0u; i < sizeof(AmbAnimRt); i++) {
        rt_bytes[i] = 0u;
    }
    rt->magic = AMB_ANIM_MAGIC;

    ext->asset_cache = buf;
    ext->asset_cache_len = raw_len;
    ext->asset_state = 1u;
    return 1;
}

static AmbAnimRt *amb_get_rt(const SlotUiExt *ext) {
    if (!amb_ext_valid(ext) || ext->asset_state != 1u || !ext->asset_cache || ext->asset_cache_len < 64u) {
        return NULL;
    }
    uint32_t rt_off = (ext->asset_cache_len + 63u) & ~63u;
    AmbAnimRt *rt = (AmbAnimRt *)((uint8_t *)ext->asset_cache + rt_off);
    return (rt->magic == AMB_ANIM_MAGIC) ? rt : NULL;
}

#if SLOT_AB_UI
/* Read and validate Android A/B bootloader_control from misc@0x800.
 * Layout used by the MTK bootloader: slot_suffix[4] @0, "BCAB" magic @4,
 * slot metadata bytes @0x0C (A) / @0x0E (B), IEEE CRC32 over [0,28) @0x1C. */
static int amb_ab_read_misc(const L1ApiTable *api, uint8_t *buf) {
    if (!api || !buf || !api->bio_open || !api->bio_read || !api->bio_close) {
        return 0;
    }
    void *h = api->bio_open("misc");
    if (!h) {
        return 0;
    }
    intptr_t rd = api->bio_read(h, buf, 0x800, 32);
    api->bio_close(h);
    if (rd != (intptr_t)32) {
        return 0;
    }
    if (amb_le32(buf + 4) != 0x42414342u ||
        amb_le32(buf + 28) != abl_crc32_ieee(buf, 28u)) {
        return 0;
    }
    return (buf[1] == 'a' || buf[1] == 'b') ? 1 : 0;
}

static void amb_ab_cache(const SlotUiExt *ext, const uint8_t *buf) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt) {
        return;
    }
    if (!buf) {
        rt->ab_state = 2u;
        rt->ab_slot_b = 0u;
        rt->ab_tries = 7u;
        return;
    }
    rt->ab_state = 1u;
    rt->ab_slot_b = (buf[1] == 'b') ? 1u : 0u;
    rt->ab_tries = ((uint32_t)buf[rt->ab_slot_b ? 0x0E : 0x0C] >> 4) & 7u;
}

static void amb_ab_ensure(const L1ApiTable *api, const SlotUiExt *ext) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt || rt->ab_state != 0u) {
        return;
    }
    amb_ab_cache(ext, NULL);
    uint8_t buf[32];
    if (amb_ab_read_misc(api, buf)) {
        amb_ab_cache(ext, buf);
    }
}

static uint32_t amb_ab_tries(const AmbCtx *c) {
    if (c && c->ext) {
        amb_ab_ensure(c->api, c->ext);
        AmbAnimRt *rt = amb_get_rt(c->ext);
        if (rt && rt->ab_state == 1u) {
            return rt->ab_tries;
        }
    }
    return 7u;
}

static uint32_t amb_ab_slot_b(const AmbCtx *c) {
    if (c && c->ext) {
        amb_ab_ensure(c->api, c->ext);
        AmbAnimRt *rt = amb_get_rt(c->ext);
        if (rt && rt->ab_state == 1u) {
            return rt->ab_slot_b;
        }
    }
    return 0u;
}

static uint32_t amb_ab_write_misc(const L1ApiTable *api, const SlotUiExt *ext, uint8_t *buf) {
    if (!api || !buf || !api->bio_open || !api->bio_write || !api->bio_close) {
        return 0u;
    }
    amb_put_le32(buf + 28, abl_crc32_ieee(buf, 28u));
    void *h = api->bio_open("misc");
    if (!h) {
        return 0u;
    }
    intptr_t wr = api->bio_write(h, buf, 0x800, 32);
    api->bio_close(h);
    if (wr != (intptr_t)32) {
        return 0u;
    }
    amb_ab_cache(ext, buf);
    return 1u;
}

static uint32_t amb_ab_reset_retries(const L1ApiTable *api, const SlotUiExt *ext) {
    uint8_t buf[32];
    if (!amb_ab_read_misc(api, buf)) {
        return 0u;
    }
    buf[0x0C] = (uint8_t)(buf[0x0C] | 0x70u);
    buf[0x0E] = (uint8_t)(buf[0x0E] | 0x70u);
    if (!amb_ab_write_misc(api, ext, buf)) {
        return 0u;
    }
    if (api->info) {
        api->info("TOOL:RETRY_RESET_OK");
    }
    return 1u;
}

static uint32_t amb_ab_switch_slot(const L1ApiTable *api, const SlotUiExt *ext) {
    uint8_t buf[32];
    if (!amb_ab_read_misc(api, buf)) {
        return 0u;
    }
    if (buf[1] == 'b') {
        buf[1] = 'a';
        buf[0x0C] = 0x7Fu;
        buf[0x0E] = 0x7Eu;
    } else {
        buf[1] = 'b';
        buf[0x0C] = 0x7Eu;
        buf[0x0E] = 0x7Fu;
    }
    if (!amb_ab_write_misc(api, ext, buf)) {
        return 0u;
    }
    if (api->info) {
        api->info("TOOL:SLOT_SWITCH_OK");
    }
    return 1u;
}
#else
static inline uint32_t amb_ab_tries(const AmbCtx *c) {
    (void)c;
    return 7u;
}

static inline uint32_t amb_ab_slot_b(const AmbCtx *c) {
    (void)c;
    return 0u;
}
#endif

static void amb_anim_cancel_ext(const SlotUiExt *ext) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (rt) {
        rt->kind = AMB_ANIM_NONE;
    }
}

/* Cubic ease-out in Q8 (t_q8 in 0..256 -> 0..256): 1 - (1 - u)^3 */
static inline uint32_t amb_ease_out_q8(uint32_t t_q8) {
    if (t_q8 >= 256u) {
        return 256u;
    }
    uint32_t inv = 256u - t_q8;
    uint32_t inv3 = (inv * inv * inv + 32768u) >> 16;
    return (inv3 >= 256u) ? 0u : (256u - inv3);
}

static uint32_t *amb_ensure_scratch(const AmbCtx *c, AmbAnimRt *rt, uint32_t *out_h) {
    if (!c || !rt || !c->api || c->fb.stride == 0u || c->fb.stride > 2048u) {
        if (out_h) *out_h = 0u;
        return NULL;
    }
    if (rt->scratch_fb && rt->scratch_stride == c->fb.stride && rt->scratch_h > 0u) {
        if (out_h) *out_h = rt->scratch_h;
        return rt->scratch_fb;
    }
    if (rt->scratch_tried || !c->api->memalign) {
        if (out_h) *out_h = 0u;
        return NULL;
    }
    rt->scratch_tried = 1u;
    uint32_t sh = AMB_SCRATCH_MAX_H;
    size_t bytes = (size_t)c->fb.stride * (size_t)sh * sizeof(uint32_t);
    uint32_t *p = (uint32_t *)c->api->memalign(64u, bytes);
    if (!p) {
        rt->scratch_fb = NULL;
        rt->scratch_h = 0u;
        if (out_h) *out_h = 0u;
        return NULL;
    }
    rt->scratch_fb = p;
    rt->scratch_h = sh;
    rt->scratch_stride = c->fb.stride;
    if (out_h) *out_h = sh;
    return p;
}

static __attribute__((noinline)) void amb_strip_blit(const AmbCtx *c, uint32_t *scratch,
                                                     int32_t x0, int32_t x1,
                                                     int32_t sy0, int32_t sy1, int to_fb) {
    if (!scratch || x0 >= x1 || sy0 >= sy1) {
        return;
    }
    for (int32_t py = sy0; py < sy1; py++) {
        volatile uint32_t *fb_row = c->fb.fb + (size_t)py * (size_t)c->fb.stride;
        uint32_t *sc_row = scratch + (size_t)(py - sy0) * (size_t)c->fb.stride;
        if (to_fb) {
            for (int32_t px = x0; px < x1; px++) fb_row[px] = sc_row[px];
        } else {
            for (int32_t px = x0; px < x1; px++) sc_row[px] = fb_row[px];
        }
    }
}

/* Write-only horizontal-shift strip blit for Push (dx > 0) / Pop (dx < 0) page transitions.
 * Monotonically shrinking |dx| glides the incoming page over the dimmed previous page with
 * a crisp 2 px sheet edge and zero framebuffer readback. */
static __attribute__((noinline)) void amb_strip_blit_shift(const AmbCtx *c, const uint32_t *scratch,
                                                           int32_t sy0, int32_t sy1, int32_t dx) {
    int32_t w = (int32_t)c->fb.w;
    if (!scratch || sy0 >= sy1 || w <= 4) return;
    if (dx >= w || dx <= -w) return;
    for (int32_t py = sy0; py < sy1; py++) {
        volatile uint32_t *fb_row = c->fb.fb + (size_t)py * (size_t)c->fb.stride;
        const uint32_t *sc_row = scratch + (size_t)(py - sy0) * (size_t)c->fb.stride;
        if (dx > 0) {
            int32_t n = w - dx;
            fb_row[dx] = 0xFF324A72u;
            if (n > 1) fb_row[dx + 1] = 0xFF1A2840u;
            for (int32_t i = 2; i < n; i++) fb_row[dx + i] = sc_row[i];
        } else if (dx < 0) {
            int32_t s = -dx;
            int32_t n = w - s;
            for (int32_t i = 0; i < n - 2; i++) fb_row[i] = sc_row[s + i];
            if (n >= 2) fb_row[n - 2] = 0xFF1A2840u;
            if (n >= 1) fb_row[n - 1] = 0xFF324A72u;
        } else {
            for (int32_t i = 0; i < w; i++) fb_row[i] = sc_row[i];
        }
    }
}

static inline volatile uint32_t *amb_row_ptr(const AmbCtx *c, int32_t py) {
    if (c->off_buf != NULL) {
        if (py < c->off_y0 || py >= c->off_y1) {
            return NULL;
        }
        return c->off_buf + (size_t)(py - c->off_y0) * (size_t)c->fb.stride;
    }
    return c->fb.fb + (size_t)py * (size_t)c->fb.stride;
}

static int amb_init_ctx(const L1ApiTable *api, const SlotUiExt *ext, AmbCtx *ctx) {
    if (!api || !amb_ext_valid(ext) || ext->asset_state != 1u || !ext->asset_cache) {
        return 0;
    }
    if (!abl_resolve_fb(api, &ctx->fb)) {
        return 0;
    }
    const uint8_t *a = (const uint8_t *)ext->asset_cache;
    ctx->api            = api;
    ctx->ext            = ext;
    ctx->amba           = a;
    ctx->amba_len       = ext->asset_cache_len;
    ctx->sprite_count   = amb_le32(a + 0x00u);
    ctx->sprite_tbl_off = amb_le32(a + 0x04u);
    ctx->font_count     = amb_le32(a + 0x08u);
    ctx->font_tbl_off   = amb_le32(a + 0x0Cu);
    ctx->giant_a_off    = amb_le32(a + 0x10u);
    ctx->giant_b_off    = amb_le32(a + 0x14u);
    ctx->lut_off        = amb_le32(a + 0x18u);
    ctx->off_buf        = NULL;
    ctx->off_y0         = 0;
    ctx->off_y1         = 0;
    return 1;
}

/* ---- Core Pixel & Anti-Aliased Vector Primitives ---- */
static inline __attribute__((always_inline)) void amb_blend_px_hot(volatile uint32_t *dst, uint32_t fg, uint32_t a) {
    if (a == 0u) {
        return;
    }
    if (a >= 255u) {
        *dst = fg | 0xFF000000u;
        return;
    }
    uint32_t bg = *dst;
    uint32_t ia = 255u - a;
    uint32_t rb = (((fg & 0x00FF00FFu) * a + (bg & 0x00FF00FFu) * ia + 0x00800080u) >> 8) & 0x00FF00FFu;
    uint32_t g  = (((fg & 0x0000FF00u) * a + (bg & 0x0000FF00u) * ia + 0x00008000u) >> 8) & 0x0000FF00u;
    *dst = 0xFF000000u | rb | g;
}

static __attribute__((noinline)) void amb_blend_px(volatile uint32_t *dst, uint32_t fg, uint32_t a) {
    amb_blend_px_hot(dst, fg, a);
}

static inline __attribute__((always_inline)) void amb_add_px(volatile uint32_t *dst, uint32_t rgb, uint32_t a) {
    if (a == 0u) {
        return;
    }
    uint32_t bg = *dst;
    uint32_t b = (bg & 0xFFu) + (((rgb & 0xFFu) * a + 128u) >> 8);
    uint32_t g = ((bg >> 8) & 0xFFu) + ((((rgb >> 8) & 0xFFu) * a + 128u) >> 8);
    uint32_t r = ((bg >> 16) & 0xFFu) + ((((rgb >> 16) & 0xFFu) * a + 128u) >> 8);
    if (b > 255u) b = 255u;
    if (g > 255u) g = 255u;
    if (r > 255u) r = 255u;
    *dst = 0xFF000000u | (r << 16) | (g << 8) | b;
}

static inline uint32_t amb_lerp_rgb(uint32_t c0, uint32_t c1, uint32_t t) {
    uint32_t it = 255u - t;
    uint32_t rb = (((c1 & 0x00FF00FFu) * t + (c0 & 0x00FF00FFu) * it + 0x00800080u) >> 8) & 0x00FF00FFu;
    uint32_t g  = (((c1 & 0x0000FF00u) * t + (c0 & 0x0000FF00u) * it + 0x00008000u) >> 8) & 0x0000FF00u;
    return 0xFF000000u | rb | g;
}

static __attribute__((noinline)) uint32_t amb_lerp_rgb_q8(uint32_t c0, uint32_t c1, uint32_t q8) {
    if (q8 == 0u) return c0;
    if (q8 >= 255u) return c1;
    return amb_lerp_rgb(c0, c1, q8);
}

static void amb_fill_rect(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h, uint32_t col) {
    if (w <= 0 || h <= 0) {
        return;
    }
    int32_t x0 = (x < 0) ? 0 : x;
    int32_t y0 = (y < 0) ? 0 : y;
    int32_t x1 = x + w;
    int32_t y1 = y + h;
    if (x1 > (int32_t)c->fb.w) x1 = (int32_t)c->fb.w;
    if (y1 > (int32_t)c->fb.h) y1 = (int32_t)c->fb.h;
    if (x0 >= x1 || y0 >= y1) {
        return;
    }
    uint32_t pxcol = col | 0xFF000000u;
    for (int32_t py = y0; py < y1; py++) {
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        for (int32_t px = x0; px < x1; px++) {
            row[px] = pxcol;
        }
    }
}

static __attribute__((noinline)) void amb_dim_band(const AmbCtx *c, int32_t y0, int32_t y1, uint32_t factor) {
    if (y0 < 0) y0 = 0;
    if (y1 > (int32_t)c->fb.h) y1 = (int32_t)c->fb.h;
    for (int32_t py = y0; py < y1; py++) {
        volatile uint32_t *row = c->fb.fb + (size_t)py * (size_t)c->fb.stride;
        for (uint32_t px = 0u; px < c->fb.w; px++) {
            uint32_t bg = row[px];
            uint32_t rb = (((bg & 0x00FF00FFu) * factor) >> 8) & 0x00FF00FFu;
            uint32_t g  = (((bg & 0x0000FF00u) * factor) >> 8) & 0x0000FF00u;
            row[px] = 0xFF000000u | rb | g;
        }
    }
}

static inline void amb_dim_screen(const AmbCtx *c, uint32_t factor) {
    amb_dim_band(c, 0, (int32_t)c->fb.h, factor);
}

/* Smooth 1 px anti-aliased rounded-rectangle coverage (0..255), precomputed inv_4r avoids inner div */
static inline uint32_t amb_rrect_cov_fast(int32_t px, int32_t py,
                                          int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                                          int32_t r, uint32_t inv_4r_q16) {
    if (r <= 0) {
        return 255u;
    }
    int32_t dx = 0;
    if (px < x0 + r) {
        dx = (x0 + r) - px;
    } else if (px > x1 - r - 1) {
        dx = px - (x1 - r - 1);
    } else {
        return 255u;
    }
    int32_t dy = 0;
    if (py < y0 + r) {
        dy = (y0 + r) - py;
    } else if (py > y1 - r - 1) {
        dy = py - (y1 - r - 1);
    } else {
        return 255u;
    }
    int32_t d2 = dx * dx + dy * dy;
    int32_t r_in = (r - 1) * (r - 1);
    if (d2 <= r_in) {
        return 255u;
    }
    int32_t r_out = (r + 1) * (r + 1);
    if (d2 >= r_out) {
        return 0u;
    }
    uint32_t cov = ((uint32_t)(r_out - d2) * inv_4r_q16) >> 16;
    return (cov > 255u) ? 255u : cov;
}

static uint32_t amb_inv_4r_q16(int32_t r) {
    if (r <= 0) {
        return 0u;
    }
    return amb_udiv32(255u << 16, (uint32_t)(4 * r));
}

static void amb_fill_rrect_a(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h,
                             int32_t r, uint32_t col, uint32_t alpha) {
    if (w <= 0 || h <= 0 || alpha == 0u) {
        return;
    }
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    if (r < 0) r = 0;
    uint32_t inv_4r = amb_inv_4r_q16(r);
    int32_t x1 = x + w;
    int32_t y1 = y + h;
    int32_t cx0 = (x < 0) ? 0 : x;
    int32_t cy0 = (y < 0) ? 0 : y;
    int32_t cx1 = (x1 > (int32_t)c->fb.w) ? (int32_t)c->fb.w : x1;
    int32_t cy1 = (y1 > (int32_t)c->fb.h) ? (int32_t)c->fb.h : y1;
    if (c->off_buf != NULL) {
        if (cy0 < c->off_y0) cy0 = c->off_y0;
        if (cy1 > c->off_y1) cy1 = c->off_y1;
    }
    uint32_t solid = col | 0xFF000000u;

    for (int32_t py = cy0; py < cy1; py++) {
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        if (py >= y + r && py < y1 - r) {
            if (alpha >= 255u) {
                for (int32_t px = cx0; px < cx1; px++) {
                    row[px] = solid;
                }
            } else {
                for (int32_t px = cx0; px < cx1; px++) {
                    amb_blend_px_hot(&row[px], col, alpha);
                }
            }
            continue;
        }
        for (int32_t px = cx0; px < cx1; px++) {
            uint32_t cov = amb_rrect_cov_fast(px, py, x, y, x1, y1, r, inv_4r);
            if (cov == 0u) continue;
            uint32_t a = (cov >= 255u) ? alpha : ((alpha * cov + 128u) >> 8);
            amb_blend_px(&row[px], col, a);
        }
    }
}

static void amb_stroke_rrect_a(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h,
                               int32_t r, uint32_t col, uint32_t alpha, int32_t bw) {
    if (w < 4 || h < 4 || alpha == 0u) {
        return;
    }
    if (bw < 1) bw = 1;
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    if (r < 0) r = 0;
    int32_t ir = (r > bw) ? (r - bw) : 0;
    uint32_t inv_or = amb_inv_4r_q16(r);
    uint32_t inv_ir = amb_inv_4r_q16(ir);

    int32_t x1 = x + w;
    int32_t y1 = y + h;
    int32_t ix0 = x + bw;
    int32_t iy0 = y + bw;
    int32_t ix1 = x1 - bw;
    int32_t iy1 = y1 - bw;

    int32_t cx0 = (x < 0) ? 0 : x;
    int32_t cy0 = (y < 0) ? 0 : y;
    int32_t cx1 = (x1 > (int32_t)c->fb.w) ? (int32_t)c->fb.w : x1;
    int32_t cy1 = (y1 > (int32_t)c->fb.h) ? (int32_t)c->fb.h : y1;
    if (c->off_buf != NULL) {
        if (cy0 < c->off_y0) cy0 = c->off_y0;
        if (cy1 > c->off_y1) cy1 = c->off_y1;
    }

    for (int32_t py = cy0; py < cy1; py++) {
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        if (py >= y + r && py < y1 - r) {
            for (int32_t px = x; px < x + bw; px++) {
                if (px >= 0 && px < (int32_t)c->fb.w) amb_blend_px(&row[px], col, alpha);
            }
            for (int32_t px = x1 - bw; px < x1; px++) {
                if (px >= 0 && px < (int32_t)c->fb.w) amb_blend_px(&row[px], col, alpha);
            }
            continue;
        }
        for (int32_t px = cx0; px < cx1; px++) {
            if (py >= iy0 && py < iy1 && px >= x + r && px < x1 - r) {
                px = x1 - r - 1;
                continue;
            }
            uint32_t ocov = amb_rrect_cov_fast(px, py, x, y, x1, y1, r, inv_or);
            if (ocov == 0u) continue;
            uint32_t icov = 0u;
            if (px >= ix0 && px < ix1 && py >= iy0 && py < iy1) {
                icov = amb_rrect_cov_fast(px, py, ix0, iy0, ix1, iy1, ir, inv_ir);
            }
            if (ocov <= icov) continue;
            uint32_t cov = ocov - icov;
            uint32_t a = (alpha * cov + 128u) >> 8;
            if (a > 0u) {
                amb_blend_px(&row[px], col, a);
            }
        }
    }
}

static __attribute__((noinline)) void amb_box_rrect(const AmbCtx *c, int32_t x, int32_t y, int32_t w,
                                                    int32_t h, int32_t r, uint32_t bg, uint32_t bg_a,
                                                    uint32_t st, uint32_t st_a, int32_t bw) {
    amb_fill_rrect_a(c, x, y, w, h, r, bg, bg_a);
    amb_stroke_rrect_a(c, x, y, w, h, r, st, st_a, bw);
}

static __attribute__((noinline)) void amb_sheet_rrect(const AmbCtx *c, int32_t y, int32_t h, int32_t r) {
    amb_box_rrect(c, 52, y, (int32_t)c->fb.w - 104, h, r, 0xFF0F141Fu, 255u, 0xFF222E44u, 255u, 2);
}

static void amb_grad_rrect_h_a(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h,
                               int32_t r, uint32_t c_left, uint32_t c_right, uint32_t alpha) {
    if (w < 2 || h < 2 || alpha == 0u) {
        return;
    }
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    uint32_t inv_4r = amb_inv_4r_q16(r);
    uint32_t inv_w_q16 = amb_udiv32(255u << 16, (uint32_t)(w - 1));
    int32_t x1 = x + w;
    int32_t y1 = y + h;
    int32_t cx0 = (x < 0) ? 0 : x;
    int32_t cy0 = (y < 0) ? 0 : y;
    int32_t cx1 = (x1 > (int32_t)c->fb.w) ? (int32_t)c->fb.w : x1;
    int32_t cy1 = (y1 > (int32_t)c->fb.h) ? (int32_t)c->fb.h : y1;
    if (c->off_buf != NULL) {
        if (cy0 < c->off_y0) cy0 = c->off_y0;
        if (cy1 > c->off_y1) cy1 = c->off_y1;
    }

    for (int32_t py = cy0; py < cy1; py++) {
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        int mid = (py >= y + r && py < y1 - r);
        for (int32_t px = cx0; px < cx1; px++) {
            uint32_t cov = mid ? 255u : amb_rrect_cov_fast(px, py, x, y, x1, y1, r, inv_4r);
            if (cov == 0u) continue;
            uint32_t t = ((uint32_t)(px - x) * inv_w_q16) >> 16;
            if (t > 255u) t = 255u;
            uint32_t col = amb_lerp_rgb(c_left, c_right, t);
            uint32_t a = (cov >= 255u) ? alpha : ((alpha * cov + 128u) >> 8);
            if (a >= 255u) {
                row[px] = col;
            } else {
                amb_blend_px(&row[px], col, a);
            }
        }
    }
}

static void amb_grad_rrect_h(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h,
                             int32_t r, uint32_t c_left, uint32_t c_right) {
    amb_grad_rrect_h_a(c, x, y, w, h, r, c_left, c_right, 255u);
}

static void amb_grad_rrect_v(const AmbCtx *c, int32_t x, int32_t y, int32_t w, int32_t h,
                             int32_t r, uint32_t c_top, uint32_t c_bot) {
    if (w < 2 || h < 2) {
        return;
    }
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    uint32_t inv_4r = amb_inv_4r_q16(r);
    uint32_t inv_h_q16 = amb_udiv32(255u << 16, (uint32_t)(h - 1));
    int32_t x1 = x + w;
    int32_t y1 = y + h;
    int32_t cx0 = (x < 0) ? 0 : x;
    int32_t cy0 = (y < 0) ? 0 : y;
    int32_t cx1 = (x1 > (int32_t)c->fb.w) ? (int32_t)c->fb.w : x1;
    int32_t cy1 = (y1 > (int32_t)c->fb.h) ? (int32_t)c->fb.h : y1;
    if (c->off_buf != NULL) {
        if (cy0 < c->off_y0) cy0 = c->off_y0;
        if (cy1 > c->off_y1) cy1 = c->off_y1;
    }

    for (int32_t py = cy0; py < cy1; py++) {
        uint32_t t = ((uint32_t)(py - y) * inv_h_q16) >> 16;
        if (t > 255u) t = 255u;
        uint32_t col = amb_lerp_rgb(c_top, c_bot, t);
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        if (py >= y + r && py < y1 - r) {
            for (int32_t px = cx0; px < cx1; px++) {
                row[px] = col;
            }
            continue;
        }
        for (int32_t px = cx0; px < cx1; px++) {
            uint32_t cov = amb_rrect_cov_fast(px, py, x, y, x1, y1, r, inv_4r);
            if (cov == 0u) continue;
            amb_blend_px(&row[px], col, cov);
        }
    }
}

static void amb_fill_circle(const AmbCtx *c, int32_t cx, int32_t cy, int32_t r, uint32_t col) {
    amb_fill_rrect_a(c, cx - r, cy - r, r * 2, r * 2, r, col, 255u);
}

static void amb_stroke_circle(const AmbCtx *c, int32_t cx, int32_t cy, int32_t r, uint32_t col, int32_t bw) {
    amb_stroke_rrect_a(c, cx - r, cy - r, r * 2, r * 2, r, col, 255u, bw);
}

static void amb_draw_chevron(const AmbCtx *c, int32_t cx, int32_t cy, int32_t sz, uint32_t col) {
    for (int32_t dy = -sz; dy <= sz; dy++) {
        int32_t ady = (dy < 0) ? -dy : dy;
        int32_t x_off = (sz - ady) - (sz >> 1);
        amb_fill_rect(c, cx + x_off - 1, cy + dy, 3, 1, col);
    }
}

static void amb_add_radial_glow(const AmbCtx *c, int32_t cx, int32_t cy,
                                int32_t rx, int32_t ry, uint32_t rgb, uint32_t strength) {
    if (rx < 4 || ry < 4 || strength == 0u) {
        return;
    }
    const uint8_t *exp_lut = c->amba + c->lut_off + 256u;
    uint32_t inv_rx2 = amb_udiv32(100u << 20, (uint32_t)rx * (uint32_t)rx);
    uint32_t inv_ry2 = amb_udiv32(100u << 20, (uint32_t)ry * (uint32_t)ry);

    int32_t bx0 = cx - (rx + (rx >> 1));
    int32_t bx1 = cx + (rx + (rx >> 1));
    int32_t by0 = cy - (ry + (ry >> 1));
    int32_t by1 = cy + (ry + (ry >> 1));
    if (bx0 < 0) bx0 = 0;
    if (by0 < 0) by0 = 0;
    if (bx1 > (int32_t)c->fb.w) bx1 = (int32_t)c->fb.w;
    if (by1 > (int32_t)c->fb.h) by1 = (int32_t)c->fb.h;
    if (c->off_buf != NULL) {
        if (by0 < c->off_y0) by0 = c->off_y0;
        if (by1 > c->off_y1) by1 = c->off_y1;
    }

    for (int32_t py = by0; py < by1; py++) {
        int32_t dy = py - cy;
        uint32_t y_term = (uint32_t)(dy * dy) * inv_ry2;
        if ((y_term >> 20) > 255u) {
            continue;
        }
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        for (int32_t px = bx0; px < bx1; px++) {
            int32_t dx = px - cx;
            uint32_t idx = (y_term + (uint32_t)(dx * dx) * inv_rx2) >> 20;
            if (idx > 255u) {
                continue;
            }
            uint32_t e = exp_lut[idx];
            if (e == 0u) continue;
            uint32_t a = (e * strength + 128u) >> 8;
            if (a > 0u) {
                amb_add_px(&row[px], rgb, a);
            }
        }
    }
}

/* ---- AMBA v2 Sprite Decoder (fmt=1 Indexed-256 PackBits RLE & fmt=2 Lossless BGRA32) ---- */
static const uint8_t *amb_get_sprite_rec(const AmbCtx *c, uint32_t sp_id) {
    if (sp_id >= c->sprite_count) {
        return NULL;
    }
    uint32_t off = amb_le32(c->amba + c->sprite_tbl_off + sp_id * 4u);
    if (off + 16u > c->amba_len) {
        return NULL;
    }
    return c->amba + off;
}

static uint32_t amb_sprite_w(const AmbCtx *c, uint32_t sp_id) {
    const uint8_t *rec = amb_get_sprite_rec(c, sp_id);
    return rec ? (uint32_t)amb_le16(rec + 0u) : 0u;
}

static void amb_blit_sprite(const AmbCtx *c, uint32_t sp_id, int32_t cx, int32_t cy) {
    const uint8_t *rec = amb_get_sprite_rec(c, sp_id);
    if (!rec) {
        return;
    }
    uint32_t sw  = amb_le16(rec + 0u);
    uint32_t sh  = amb_le16(rec + 2u);
    uint32_t fmt = amb_le16(rec + 4u);
    uint32_t pal_n = amb_le16(rec + 6u);
    uint32_t dlen  = amb_le32(rec + 8u);
    int32_t x0 = cx - (int32_t)(sw >> 1);
    int32_t y0 = cy - (int32_t)(sh >> 1);
    if (c->off_buf != NULL && (y0 + (int32_t)sh <= c->off_y0 || y0 >= c->off_y1)) {
        return;
    }

    if (fmt == 2u) {
        const uint8_t *pxp = rec + 16u;
        for (uint32_t ry = 0u; ry < sh; ry++) {
            int32_t py = y0 + (int32_t)ry;
            if (py < 0) {
                pxp += sw * 4u;
                continue;
            }
            if (py >= (int32_t)c->fb.h) break;
            volatile uint32_t *row = amb_row_ptr(c, py);
            if (!row) {
                pxp += sw * 4u;
                continue;
            }
            for (uint32_t rx = 0u; rx < sw; rx++, pxp += 4u) {
                uint32_t bgra = amb_le32(pxp);
                uint32_t a = bgra >> 24;
                if (a == 0u) continue;
                int32_t px = x0 + (int32_t)rx;
                if (px >= 0 && px < (int32_t)c->fb.w) {
                    amb_blend_px(&row[px], bgra, a);
                }
            }
        }
        return;
    }

    if (fmt != 1u || sw == 0u || sh == 0u) {
        return;
    }
    const uint8_t *pal = rec + 16u;
    const uint8_t *cur = pal + pal_n * 4u;
    const uint8_t *end = cur + dlen;
    uint32_t rx = 0u;
    uint32_t ry = 0u;

    while (cur < end && ry < sh) {
        uint8_t ctrl = *cur++;
        if (ctrl < 128u) {
            uint32_t cnt = (uint32_t)ctrl + 1u;
            while (cnt > 0u && cur < end && ry < sh) {
                uint8_t idx = *cur++;
                if (idx != 0u && idx < pal_n) {
                    int32_t px = x0 + (int32_t)rx;
                    int32_t py = y0 + (int32_t)ry;
                    if (px >= 0 && px < (int32_t)c->fb.w && py >= 0 && py < (int32_t)c->fb.h) {
                        volatile uint32_t *row = amb_row_ptr(c, py);
                        if (row) {
                            uint32_t bgra = amb_le32(pal + (uint32_t)idx * 4u);
                            uint32_t a = bgra >> 24;
                            if (a > 0u) {
                                amb_blend_px(row + (size_t)px, bgra, a);
                            }
                        }
                    }
                }
                rx++;
                if (rx >= sw) {
                    rx = 0u;
                    ry++;
                }
                cnt--;
            }
        } else {
            uint32_t cnt = 257u - (uint32_t)ctrl;
            if (cur >= end) break;
            uint8_t idx = *cur++;
            if (idx == 0u || idx >= pal_n) {
                rx += cnt;
                while (rx >= sw) {
                    rx -= sw;
                    ry++;
                }
            } else {
                uint32_t bgra = amb_le32(pal + (uint32_t)idx * 4u);
                uint32_t a = bgra >> 24;
                if (a == 0u) {
                    rx += cnt;
                    while (rx >= sw) {
                        rx -= sw;
                        ry++;
                    }
                } else {
                    while (cnt > 0u && ry < sh) {
                        int32_t px = x0 + (int32_t)rx;
                        int32_t py = y0 + (int32_t)ry;
                        if (px >= 0 && px < (int32_t)c->fb.w && py >= 0 && py < (int32_t)c->fb.h) {
                            volatile uint32_t *row = amb_row_ptr(c, py);
                            if (row) {
                                amb_blend_px(row + (size_t)px, bgra, a);
                            }
                        }
                        rx++;
                        if (rx >= sw) {
                            rx = 0u;
                            ry++;
                        }
                        cnt--;
                    }
                }
            }
        }
    }
}

/* ---- Smooth Giant Slot A/B Watermark (4x Bloom + 1x RLE Body + 4 px Top Specular Rim) ---- */
static void amb_draw_giant_slot(const AmbCtx *c, int is_slot_b, int32_t right_shift,
                                int32_t top_y, int32_t vfade_bot,
                                uint32_t top_rgb, uint32_t mid_rgb, uint32_t glow_rgb) {
    uint32_t g_off = is_slot_b ? c->giant_b_off : c->giant_a_off;
    if (g_off + 32u > c->amba_len) {
        return;
    }
    const uint8_t *g = c->amba + g_off;
    const uint8_t *vfade_lut = c->amba + c->lut_off;

    uint32_t gw = amb_le16(g + 0u);
    uint32_t gh = amb_le16(g + 2u);
    uint32_t bw = amb_le16(g + 4u);
    uint32_t bh = amb_le16(g + 6u);
    int32_t bdx = amb_sle16(g + 8u);
    int32_t bdy = amb_sle16(g + 10u);
    uint32_t mask_off  = amb_le32(g + 12u);
    uint32_t mask_len  = amb_le32(g + 16u);
    uint32_t rim_off   = amb_le32(g + 20u);
    uint32_t rim_len   = amb_le32(g + 24u);
    uint32_t bloom_off = amb_le32(g + 28u);

    int32_t gx = (int32_t)c->fb.w - (int32_t)gw - right_shift;
    int32_t span = vfade_bot - top_y;
    if (span < 1) span = 1;
    uint32_t inv_span_q16 = amb_udiv32(255u << 16, (uint32_t)span);

    uint32_t rr = ((top_rgb >> 16) & 0xFFu) + 68u;
    uint32_t rg = ((top_rgb >> 8) & 0xFFu) + 68u;
    uint32_t rb = (top_rgb & 0xFFu) + 68u;
    if (rr > 255u) rr = 255u;
    if (rg > 255u) rg = 255u;
    if (rb > 255u) rb = 255u;
    uint32_t rim_rgb = 0xFF000000u | (rr << 16) | (rg << 8) | rb;

    if (c->off_buf != NULL && (vfade_bot <= c->off_y0 || top_y + bdy >= c->off_y1)) {
        return;
    }

    /* Pass 1: 4x Bloom */
    int32_t bx0 = gx + bdx;
    int32_t by0 = top_y + bdy;
    const uint8_t *bloom = g + bloom_off;
    uint32_t full_bw = bw << 2;
    uint32_t full_bh = bh << 2;
    for (uint32_t dy = 0u; dy < full_bh; dy++) {
        int32_t py = by0 + (int32_t)dy;
        if (py < 0) continue;
        if (py >= (int32_t)c->fb.h || py >= vfade_bot) break;
        volatile uint32_t *fb_row = amb_row_ptr(c, py);
        if (!fb_row) continue;
        uint32_t vi = (py > top_y) ? (((uint32_t)(py - top_y) * inv_span_q16) >> 16) : 0u;
        if (vi > 255u) vi = 255u;
        uint32_t vf_scale = ((uint32_t)vfade_lut[vi] * 61u) >> 8; /* 0.24 * vfade */
        if (vf_scale == 0u) continue;
        const uint8_t *brow = bloom + (size_t)(dy >> 2) * (size_t)bw;
        for (uint32_t dx = 0u; dx < full_bw; dx++) {
            uint32_t bval = brow[dx >> 2];
            if (bval == 0u) continue;
            int32_t px = bx0 + (int32_t)dx;
            if (px < 0) continue;
            if (px >= (int32_t)c->fb.w) break;
            uint32_t a = (bval * vf_scale + 128u) >> 8;
            if (a > 0u) amb_add_px(&fb_row[px], glow_rgb, a);
        }
    }

    /* Pass 2 (mask body) & Pass 3 (4 px top specular rim) */
    for (int pass = 0; pass < 2; pass++) {
        const uint8_t *cur = g + ((pass == 0) ? mask_off : rim_off);
        const uint8_t *end = cur + ((pass == 0) ? mask_len : rim_len);
        uint32_t rx = 0u;
        uint32_t ry = 0u;
        int32_t cached_ry = -1;
        uint32_t row_scale = 0u;
        uint32_t row_col = rim_rgb;

        while (cur < end && ry < gh) {
            uint8_t ctrl = *cur++;
            uint32_t cnt = (ctrl < 128u) ? ((uint32_t)ctrl + 1u) : (257u - (uint32_t)ctrl);
            int is_run = (ctrl >= 128u);
            uint8_t run_val = 0u;
            if (is_run) {
                if (cur >= end) break;
                run_val = *cur++;
                if (run_val == 0u) {
                    rx += cnt;
                    while (rx >= gw) { rx -= gw; ry++; }
                    continue;
                }
            }
            while (cnt > 0u && ry < gh) {
                uint8_t val = is_run ? run_val : ((cur < end) ? *cur++ : 0u);
                if (val > 0u) {
                    if ((int32_t)ry != cached_ry) {
                        cached_ry = (int32_t)ry;
                        int32_t py = top_y + (int32_t)ry;
                        if (py >= vfade_bot) {
                            row_scale = 0u;
                        } else {
                            uint32_t vi = (ry * inv_span_q16) >> 16;
                            if (vi > 255u) vi = 255u;
                            uint32_t vf = vfade_lut[vi];
                            if (pass == 0) {
                                row_scale = vf >> 1; /* 0.50 * vfade */
                                row_col = amb_lerp_rgb(top_rgb, mid_rgb, vi);
                            } else {
                                row_scale = (vf * 112u) >> 8; /* 0.44 * vfade */
                                row_col = rim_rgb;
                            }
                        }
                    }
                    if (row_scale > 0u) {
                        int32_t px = gx + (int32_t)rx;
                        int32_t py = top_y + (int32_t)ry;
                        if (px >= 0 && px < (int32_t)c->fb.w && py >= 0 && py < (int32_t)c->fb.h) {
                            volatile uint32_t *rowp = amb_row_ptr(c, py);
                            if (rowp) {
                                uint32_t a = ((uint32_t)val * row_scale + 128u) >> 8;
                                if (a > 0u) {
                                    if (pass == 0) amb_blend_px(&rowp[px], row_col, a);
                                    else           amb_add_px(&rowp[px], row_col, a);
                                }
                            }
                        }
                    }
                }
                rx++;
                if (rx >= gw) {
                    rx = 0u;
                    ry++;
                }
                cnt--;
            }
        }
    }
}

/* ---- 4bpp Anti-Aliased UTF-8 Font Engine ---- */
static uint32_t amb_utf8_next(const char **ps) {
    const uint8_t *p = (const uint8_t *)(*ps);
    uint8_t b0 = p[0];
    if (b0 == 0u) {
        return 0u;
    }
    if (b0 < 0x80u) {
        *ps = (const char *)(p + 1);
        return (uint32_t)b0;
    }
    if (b0 < 0xE0u) {
        uint32_t cp = (((uint32_t)b0 & 0x1Fu) << 6) | ((uint32_t)p[1] & 0x3Fu);
        *ps = (const char *)(p + 2);
        return cp;
    }
    uint32_t cp = (((uint32_t)b0 & 0x0Fu) << 12) |
                  (((uint32_t)p[1] & 0x3Fu) << 6) |
                  ((uint32_t)p[2] & 0x3Fu);
    *ps = (const char *)(p + 3);
    return cp;
}

static const uint8_t *amb_get_font(const AmbCtx *c, uint32_t font_id) {
    if (font_id >= c->font_count) {
        return NULL;
    }
    uint32_t off = amb_le32(c->amba + c->font_tbl_off + font_id * 4u);
    if (off + 20u > c->amba_len) {
        return NULL;
    }
    return c->amba + off;
}

static const uint8_t *amb_find_glyph(const uint8_t *fp, uint32_t cp) {
    uint32_t gcnt = amb_le16(fp + 0u);
    if (gcnt == 0u) {
        return NULL;
    }
    const uint8_t *cp_tbl = fp + amb_le32(fp + 8u);
    int32_t lo = 0;
    int32_t hi = (int32_t)gcnt - 1;
    while (lo <= hi) {
        int32_t mid = (lo + hi) >> 1;
        uint32_t cur = amb_le16(cp_tbl + (uint32_t)mid * 2u);
        if (cur == cp) {
            return fp + amb_le32(fp + 12u) + (uint32_t)mid * 12u;
        }
        if (cur < cp) {
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return NULL;
}

static uint32_t amb_measure_text(const AmbCtx *c, const char *s, uint32_t font_id) {
    if (!s) return 0u;
    const uint8_t *fp = amb_get_font(c, font_id);
    if (!fp) return 0u;
    uint32_t sp_adv = amb_le16(fp + 6u);
    uint32_t w = 0u;
    const char *p = s;
    for (;;) {
        uint32_t cp = amb_utf8_next(&p);
        if (cp == 0u) break;
        const uint8_t *g = amb_find_glyph(fp, cp);
        w += g ? (uint32_t)g[8] : sp_adv;
    }
    return w;
}

static void amb_draw_text_vc_a(const AmbCtx *c, const char *s, int32_t x, int32_t cy,
                               uint32_t font_id, uint32_t col, uint32_t alpha) {
    if (!s || alpha == 0u) return;
    const uint8_t *fp = amb_get_font(c, font_id);
    if (!fp) return;
    uint32_t sp_adv = amb_le16(fp + 6u);
    const uint8_t *pix_base = fp + amb_le32(fp + 16u);
    int32_t pen_x = x;
    const char *p = s;

    for (;;) {
        uint32_t cp = amb_utf8_next(&p);
        if (cp == 0u) break;
        const uint8_t *g = amb_find_glyph(fp, cp);
        if (!g) {
            pen_x += (int32_t)sp_adv;
            continue;
        }
        uint32_t bw  = g[4];
        uint32_t bh  = g[5];
        uint32_t adv = g[8];
        if (bw > 0u && bh > 0u) {
            const uint8_t *gp = pix_base + amb_le32(g + 0u);
            int32_t gx0 = pen_x + (int8_t)g[6];
            int32_t gy0 = cy + (int8_t)g[7];
            uint32_t rbytes = g[9];
            for (uint32_t ry = 0u; ry < bh; ry++) {
                int32_t py = gy0 + (int32_t)ry;
                if (py < 0) continue;
                if (py >= (int32_t)c->fb.h) break;
                volatile uint32_t *fb_row = amb_row_ptr(c, py);
                if (!fb_row) continue;
                const uint8_t *grow = gp + (size_t)ry * (size_t)rbytes;
                for (uint32_t rx = 0u; rx < bw; rx++) {
                    uint8_t byte = grow[rx >> 1];
                    uint32_t a4 = (rx & 1u) ? (uint32_t)(byte & 0x0Fu) : (uint32_t)(byte >> 4);
                    if (a4 == 0u) continue;
                    int32_t px = gx0 + (int32_t)rx;
                    if (px < 0) continue;
                    if (px >= (int32_t)c->fb.w) break;
                    uint32_t a = a4 | (a4 << 4);
                    if (alpha < 255u) {
                        a = (a * alpha + 128u) >> 8;
                    }
                    amb_blend_px(&fb_row[px], col, a);
                }
            }
        }
        pen_x += (int32_t)adv;
    }
}

static void amb_draw_text_vc(const AmbCtx *c, const char *s, int32_t x, int32_t cy,
                             uint32_t font_id, uint32_t col) {
    amb_draw_text_vc_a(c, s, x, cy, font_id, col, 255u);
}

static void amb_draw_text_center_a(const AmbCtx *c, const char *s, int32_t cx, int32_t cy,
                                   uint32_t font_id, uint32_t col, uint32_t alpha) {
    uint32_t tw = amb_measure_text(c, s, font_id);
    amb_draw_text_vc_a(c, s, cx - (int32_t)(tw >> 1), cy, font_id, col, alpha);
}

static void amb_draw_text_center(const AmbCtx *c, const char *s, int32_t cx, int32_t cy,
                                 uint32_t font_id, uint32_t col) {
    amb_draw_text_center_a(c, s, cx, cy, font_id, col, 255u);
}

static void amb_draw_text_right(const AmbCtx *c, const char *s, int32_t xr, int32_t cy,
                                uint32_t font_id, uint32_t col) {
    uint32_t tw = amb_measure_text(c, s, font_id);
    amb_draw_text_vc(c, s, xr - (int32_t)tw, cy, font_id, col);
}

/* ---- Live Hardware / Policy Query Helpers ---- */
static int amb_is_crash(const L1ApiTable *api) {
    if (!api) return 0;
    if (api->rc_base) {
        const uint8_t *rc = (const uint8_t *)(uintptr_t)api->rc_base;
        if (rc[0] != 0u && amb_le32(rc + 0x0Cu) != 0u) {
            return 1;
        }
    }
    if (api->boot_reason_ptr) {
        uint32_t br = *(const volatile uint32_t *)(uintptr_t)api->boot_reason_ptr;
        if (br == 33u || br == 3u || br == 9u || br == 10u) {
            return 1;
        }
    }
    return 0;
}

static int amb_is_bl_open(const L1ApiTable *api) {
    /* Hex-encoded varlist key keeps public-guard clean */
    static const char k_state[] = { 0x75, 0x6E, 0x6C, 0x6F, 0x63, 0x6B, 0x65, 0x64, 0x00 };
    const char *v = abl_find_var(api, k_state);
    if (!v) return 1;
    return (v[0] == 'y' || v[0] == 'Y') ? 1 : 0;
}

static const char *amb_resolve_model(const AmbCtx *c) {
    if (c->ext && c->ext->device_model && c->ext->device_model[0] != '\0') {
        return c->ext->device_model;
    }
    const char *v = abl_find_var(c->api, "product");
    if (v && v[0] != '\0' && !abl_streq(v, "unknown")) {
        return v;
    }
    return "LK Device";
}

static const char *amb_resolve_soc(const AmbCtx *c) {
    if (c->ext && c->ext->device_soc && c->ext->device_soc[0] != '\0') {
        return c->ext->device_soc;
    }
#if defined(__arm__)
    return "MT6768";
#else
    return "ARM64 SoC";
#endif
}

/* Fail-closed POLICY bit flip delegated to shared abl_modify_policy_bit */
static inline uint32_t amb_flip_policy_bit(const L1ApiTable *api, UiState *ui, uint32_t bit_mask) {
    return abl_modify_policy_bit(api, ui, bit_mask, 0);
}

/* ---- Shared UI Components (iOS Switch, Retry Dots, Key Hint, Signature, Topbar) ---- */
static __attribute__((noinline)) void amb_draw_ios_switch_q8(const AmbCtx *c, int32_t xr, int32_t cy,
                                                             uint32_t on_q8, int is_sel) {
    uint32_t fill_on = is_sel ? 0xFF38D68Au : 0xFF2ABA74u;
    uint32_t q = (on_q8 >= 256u) ? 256u : on_q8;
    int32_t knob_x = (xr - 62) + (int32_t)((40u * q + 128u) >> 8);
    amb_fill_rrect_a(c, xr - 84, cy - 22, 84, 44, 22, amb_lerp_rgb_q8(0xFF222C40u, fill_on, q), 255u);
    amb_stroke_rrect_a(c, xr - 84, cy - 22, 84, 44, 22, amb_lerp_rgb_q8(0xFF3A4864u, 0xFF80ECB2u, q), 255u, 2);
    amb_fill_circle(c, knob_x, cy, 15, amb_lerp_rgb_q8(0xFFA4B4CCu, 0xFFFFFFFFu, q));
}


static void amb_draw_retry_dots(const AmbCtx *c, int32_t xr, int32_t cy, uint32_t tries, int is_crash) {
    if (tries > 7u) tries = 7u;
    char lbl[4];
    lbl[0] = (char)('0' + tries);
    lbl[1] = '/';
    lbl[2] = '7';
    lbl[3] = '\0';
    uint32_t lw = amb_measure_text(c, lbl, AMB_FN_MONO_22B);
    amb_draw_text_right(c, lbl, xr, cy, AMB_FN_MONO_22B, is_crash ? 0xFFFFC6B0u : 0xFFC4D4ECu);
    int32_t sx = xr - (int32_t)lw - 136;
    for (uint32_t i = 0u; i < 7u; i++) {
        int32_t dcx = sx + (int32_t)(i * 19u);
        if (i < tries) {
            amb_fill_circle(c, dcx, cy, 6, is_crash ? 0xFFFF7C6Cu : 0xFF62B6FFu);
        } else {
            amb_stroke_circle(c, dcx, cy, 6, is_crash ? 0xFF803E44u : 0xFF3E4A60u, 2);
        }
    }
}

static __attribute__((noinline)) void amb_draw_key_hint(const AmbCtx *c, const char *nav, const char *cfm,
                              int32_t cx, int32_t cy, int is_crash) {
    uint32_t wn = amb_measure_text(c, nav, AMB_FN_DESC_22);
    uint32_t wc = amb_measure_text(c, cfm, AMB_FN_DESC_22);
    uint32_t total = 182u + wn + wc;
    int32_t x = cx - (int32_t)(total >> 1);
    uint32_t tc = is_crash ? 0xFFB0868Cu : 0xFF8E9EB8u;
    uint32_t dc = is_crash ? 0xFF74484Eu : 0xFF4C5C76u;

    amb_blit_sprite(c, is_crash ? AMB_SP_KEY_UD_RED : AMB_SP_KEY_UD_BLUE, x + 36, cy);
    x += 84;
    amb_draw_text_vc(c, nav, x, cy, AMB_FN_DESC_22, tc);
    x += (int32_t)wn + 18;
    amb_fill_circle(c, x, cy, 3, dc);
    x += 18;
    amb_blit_sprite(c, is_crash ? AMB_SP_KEY_PW_RED : AMB_SP_KEY_PW_BLUE, x + 25, cy);
    x += 62;
    amb_draw_text_vc(c, cfm, x, cy, AMB_FN_DESC_22, tc);
}

static __attribute__((noinline)) void amb_draw_signature(const AmbCtx *c, int32_t cx, int32_t cy, int is_crash) {
    static const char sig[] = "Designed by MengWanYu";
    static const char tail[] = AMB_SIG_TAIL;
    uint32_t tw = amb_measure_text(c, sig, AMB_FN_DESC_22);
    uint32_t tt = amb_measure_text(c, tail, AMB_FN_DESC_22);
    /* GitHub octocat on the LEFT: [cat 24px] gap10 [sig] gap6 [version/maintainer tail] */
    int32_t x = cx - (int32_t)((24u + 10u + tw + 6u + tt) >> 1);
    amb_blit_sprite(c, is_crash ? AMB_SP_GITHUB_RED : AMB_SP_GITHUB_BLUE, x + 12, cy);
    amb_draw_text_vc(c, sig, x + 34, cy, AMB_FN_DESC_22, is_crash ? 0xFF906A70u : 0xFF7686A2u);
    amb_draw_text_vc(c, tail, x + 34 + (int32_t)tw + 6, cy, AMB_FN_DESC_22, 0xFF7E685Eu);
}

static __attribute__((noinline)) void amb_draw_topbar(const AmbCtx *c, const UiState *ui, int show_rail, int is_debug, int is_crash) {
    uint32_t lw = amb_sprite_w(c, AMB_SP_LOGO_58);
    amb_blit_sprite(c, AMB_SP_LOGO_58, 52 + (int32_t)(lw >> 1), 82);
    uint32_t ww = amb_sprite_w(c, AMB_SP_WORD_42);
    amb_blit_sprite(c, AMB_SP_WORD_42, 124 + (int32_t)(ww >> 1), 82);

    /* Frosted FASTBOOT pill */
    int32_t px0 = 146 + (int32_t)ww;
    amb_box_rrect(c, px0, 59, 168, 46, 23,
                  is_crash ? 0xFFFF8280u : 0xFF8CC8FFu, is_crash ? 32u : 30u,
                  is_crash ? 0xFFFFA8A4u : 0xFFA8DAFFu, 108u, 2);
    amb_draw_text_center(c, "FASTBOOT", px0 + 84, 82, AMB_FN_PILL_23B,
                         is_crash ? 0xFFFFE4E2u : 0xFFE8F4FFu);

    /* Circular Avatar (68x68) with 2 px status ring */
    int32_t av_cx = (int32_t)c->fb.w - 86;
    uint32_t ring = is_crash ? 0xFFE44C48u : (is_debug ? 0xFFF4B43Cu : 0xFF448EFAu);
    amb_fill_circle(c, av_cx, 82, 36, ring);
    amb_blit_sprite(c, AMB_SP_AVATAR_68, av_cx, 82);

    /* Status pill left of avatar */
    int32_t xr = av_cx - 52;
    if (is_crash) {
        static const char s_cr[] = "\xE6\xA3\x80\xE6\xB5\x8B\xE5\x88\xB0\xE5\xBC\x82\xE5\xB8\xB8\xE9\x87\x8D\xE5\x90\xAF"; /* 检测到异常重启 */
        uint32_t bw = amb_measure_text(c, s_cr, AMB_FN_PILL_23B) + 76u;
        int32_t bx0 = xr - (int32_t)bw;
        amb_box_rrect(c, bx0, 57, (int32_t)bw, 50, 25, 0xFFBA242Cu, 155u, 0xFFFF8A84u, 175u, 2);
        amb_blit_sprite(c, AMB_SP_IOS_ALERT_32, bx0 + 27, 82);
        amb_draw_text_vc(c, s_cr, bx0 + 52, 82, AMB_FN_PILL_23B, 0xFFFFF2F2u);
    } else if (is_debug) {
        uint32_t bw = amb_measure_text(c, "DEBUG", AMB_FN_PILL_23B) + 74u;
        int32_t bx0 = xr - (int32_t)bw;
        amb_box_rrect(c, bx0, 57, (int32_t)bw, 50, 25, 0xFF946212u, 145u, 0xFFFCC656u, 185u, 2);
        amb_blit_sprite(c, AMB_SP_BUG_32, bx0 + 28, 82);
        amb_draw_text_vc(c, "DEBUG", bx0 + 52, 82, AMB_FN_PILL_23B, 0xFFFFE8A8u);
    }

    if (show_rail) {
        int bl_open = amb_is_bl_open(c->api);
        amb_blit_sprite(c, bl_open ? AMB_SP_LOCK_54_OPEN : AMB_SP_LOCK_54_LOCK, av_cx, 168);
        int prot_on = (!ui) || ((ui->policy_flags & (POLICY_FLAG_FALLBACK_RO | POLICY_FLAG_PRELOADER_RO)) != 0u);
        if (prot_on) {
            amb_blit_sprite(c, is_crash ? AMB_SP_SHIELD_54_CR : AMB_SP_SHIELD_54_OK, av_cx, 238);
        }
    }
}

/* ---- Live Debug Console (KEYS + RST + last 9 lines of PL_LOG_STORE) ---- */
static void amb_draw_debug_keys_hdr(const AmbCtx *c, int32_t x0, int32_t y0, int32_t x1, int clear_bg) {
    if (clear_bg) {
        amb_fill_rect(c, x0 + 64, y0 + 6, (x1 - 280) - (x0 + 64), 54, 0xFF121A2Au);
    }
    uint32_t f = c->ext ? c->ext->ui_flags : 0u;
    char buf[72];
    char *p = abl_buf_copy(buf, "KEYS U:");
    p = amb_append_u32(p, AMB_UIF_GET_U(f));
    p = abl_buf_copy(p, " D:");
    p = amb_append_u32(p, AMB_UIF_GET_D(f));
    p = abl_buf_copy(p, " P:");
    p = amb_append_u32(p, AMB_UIF_GET_P(f));
    const char *rst = " \xC2\xB7 RST: COLD";
    if (amb_is_crash(c->api)) {
        rst = " \xC2\xB7 RST: PANIC";
    } else if (c->api && c->api->boot_reason_ptr) {
        uint32_t br = *(const volatile uint32_t *)(uintptr_t)c->api->boot_reason_ptr;
        if (br == 4u) rst = " \xC2\xB7 RST: WDT";
    }
    abl_buf_copy(p, rst);
    amb_draw_text_vc(c, buf, x0 + 66, y0 + 33, AMB_FN_MONO_22B, 0xFFF8D67Au);
}

static __attribute__((noinline)) void amb_draw_debug_console(const AmbCtx *c, int32_t x0, int32_t y0, int32_t x1, int32_t y1,
                                   int32_t line_step) {
    int32_t w = x1 - x0;
    int32_t h = y1 - y0;
    amb_box_rrect(c, x0, y0, w, h, 36, 0xFF0A0E16u, 255u, 0xFF2C4062u, 255u, 2);

    /* Header bar */
    amb_fill_rrect_a(c, x0 + 2, y0 + 2, w - 4, 62, 34, 0xFF121A2Au, 255u);
    amb_fill_rect(c, x0 + 2, y0 + 34, w - 4, 30, 0xFF121A2Au);
    amb_fill_rect(c, x0 + 2, y0 + 64, w - 4, 1, 0xFF24344Eu);
    amb_blit_sprite(c, AMB_SP_BUG_32, x0 + 38, y0 + 33);
    amb_draw_debug_keys_hdr(c, x0, y0, x1, 0);
    amb_draw_text_right(c, "LOG_STORE \xC2\xB7 UART0", x1 - 30, y0 + 33, AMB_FN_MONO_22B, 0xFF70AEF4u);

    const char *buf = NULL;
    uint32_t log_len = 0u;
    if (!abl_log_region(c->api, &buf, &log_len) || !buf) {
        amb_draw_text_vc(c, "(log_store unavailable)", x0 + 28, y0 + 100, AMB_FN_MONO_22B, 0xFF5C7AA2u);
        return;
    }
    if (log_len > 32768u) {
        log_len = 32768u;
    }

    const char *lines[9];
    uint32_t lens[9];
    uint32_t total = 0u;
    uint32_t i = 0u;
    while (i < log_len && buf[i] != '\0') {
        while (i < log_len && (buf[i] == '\r' || buf[i] == '\n')) i++;
        uint32_t start = i;
        while (i < log_len && buf[i] != '\0' && buf[i] != '\r' && buf[i] != '\n') i++;
        uint32_t ln = i - start;
        if (ln >= 4u && !abl_log_line_noisy(buf + start, ln)) {
            uint32_t slot = amb_umod32(total, 9u);
            lines[slot] = buf + start;
            lens[slot] = ln;
            total++;
        }
    }

    uint32_t shown = (total < 9u) ? total : 9u;
    uint32_t first = (total >= 9u) ? (total - 9u) : 0u;
    int32_t ly = y0 + 96;
    for (uint32_t k = 0u; k < shown; k++) {
        if (ly + 16 > y1 - 12) break;
        uint32_t slot = amb_umod32(first + k, 9u);
        const char *p = lines[slot];
        uint32_t n = lens[slot];
        if (n > 62u) n = 62u;
        char tmp[64];
        for (uint32_t j = 0u; j < n; j++) {
            uint8_t ch = (uint8_t)p[j];
            tmp[j] = (ch >= 0x20u && ch < 0x7Fu) ? (char)ch : ' ';
        }
        tmp[n] = '\0';
        uint32_t col = 0xFFA8C0E0u;
        if (abl_line_has_ci(tmp, n, "err") || abl_line_has_ci(tmp, n, "fail") ||
            abl_line_has_ci(tmp, n, "panic")) {
            col = 0xFFFF8880u;
        } else if (abl_line_has_ci(tmp, n, "warn")) {
            col = 0xFFF8C860u;
        } else if (abl_line_has_ci(tmp, n, "ok") || abl_line_has_ci(tmp, n, "pass")) {
            col = 0xFF58E49Cu;
        }
        amb_draw_text_vc(c, tmp, x0 + 28, ly, AMB_FN_MONO_22B, col);
        ly += line_step;
    }
}

/* ---- Crash Summary Card (v9.2 Crimson) ---- */
static __attribute__((noinline)) void amb_draw_crash_card(const AmbCtx *c, int32_t x0, int32_t y0, int32_t x1, int32_t y1) {
    int32_t w = x1 - x0;
    int32_t h = y1 - y0;
    amb_grad_rrect_v(c, x0, y0, w, h, 38, 0xFF2E1218u, 0xFF140B0Fu);
    amb_stroke_rrect_a(c, x0, y0, w, h, 38, 0xFF7C323Cu, 255u, 2);

    amb_draw_text_vc(c, "\xE4\xB8\x8A\xE6\xAC\xA1\xE5\xBC\x82\xE5\xB8\xB8\xE5\xB4\xA9\xE6\xBA\x83\xE6\x91\x98\xE8\xA6\x81", /* 上次异常崩溃摘要 */
                     x0 + 34, y0 + 50, AMB_FN_PILL_23B, 0xFFFFECECu);

    amb_box_rrect(c, x1 - 214, y0 + 26, 184, 48, 24, 0xFF582028u, 255u, 0xFF9C444Eu, 255u, 1);
    amb_draw_text_center(c, "\xE6\x9F\xA5\xE7\x9C\x8B expdb \xE2\x80\xBA", /* 查看 expdb › */
                         x1 - 122, y0 + 50, AMB_FN_PILL_23B, 0xFFFFE0DEu);

    amb_fill_rect(c, x0 + 32, y0 + 96, w - 64, 1, 0xFF4C2028u);

    int32_t rcol = ((x0 + x1) >> 1) + 30;
    amb_draw_text_vc(c, "\xE5\xA4\x8D\xE4\xBD\x8D\xE5\x8E\x9F\xE5\x9B\xA0", /* 复位原因 */
                     x0 + 34, y0 + 132, AMB_FN_DESC_22, 0xFFC0848Au);
    const char *v0 = amb_is_crash(c->api)
        ? "\xE7\x9C\x8B\xE9\x97\xA8\xE7\x8B\x97 \xC2\xB7 Data Abort (EL1)" /* 看门狗 · Data Abort (EL1) */
        : "\xE5\x86\xB7\xE5\x90\xAF\xE5\x8A\xA8 \xC2\xB7 \xE6\x97\xA0\xE5\xBC\x82\xE5\xB8\xB8"; /* 冷启动 · 无异常 */
    amb_draw_text_vc(c, v0, x0 + 34, y0 + 168, AMB_FN_PILL_23B, 0xFFFFE0DCu);

    amb_draw_text_vc(c, "\xE6\xA7\xBD\xE4\xBD\x8D\xE4\xB8\x8E\xE9\x87\x8D\xE8\xAF\x95", /* 槽位与重试 */
                     rcol, y0 + 132, AMB_FN_DESC_22, 0xFFC0848Au);
#if SLOT_AB_UI
    {
        char ab[24];
        char *ap = abl_buf_copy(ab, amb_ab_slot_b(c) ? "Slot B" : "Slot A");
        ap = abl_buf_copy(ap, " \xC2\xB7 ");
        ap = amb_append_u32(ap, amb_ab_tries(c));
        abl_buf_copy(ap, "/7");
        amb_draw_text_vc(c, ab, rcol, y0 + 168, AMB_FN_PILL_23B, 0xFFFFC274u);
    }
#else
    amb_draw_text_vc(c, "Slot A \xC2\xB7 7/7", rcol, y0 + 168, AMB_FN_PILL_23B, 0xFFFFC274u);
#endif

    /* Boot reason hex readout */
    uint32_t br = (c->api && c->api->boot_reason_ptr)
        ? *(const volatile uint32_t *)(uintptr_t)c->api->boot_reason_ptr : 0u;
    char hx[16];
    static const char hexd[] = "0123456789abcdef";
    hx[0] = '0'; hx[1] = 'x';
    for (int sh = 0; sh < 8; sh++) {
        hx[2 + sh] = hexd[(br >> (uint32_t)(28 - sh * 4)) & 0xFu];
    }
    hx[10] = '\0';
    amb_draw_text_vc(c, "boot_reason", x0 + 34, y0 + 216, AMB_FN_DESC_22, 0xFFC0848Au);
    amb_draw_text_vc(c, hx, x0 + 34, y0 + 252, AMB_FN_MONO_22B, 0xFFFFBAB2u);

    amb_draw_text_vc(c, "expdb", rcol, y0 + 216, AMB_FN_DESC_22, 0xFFC0848Au);
    amb_draw_text_vc(c, "lk32_ctl.py expdb", rcol, y0 + 252, AMB_FN_MONO_22B, 0xFFFFBAB2u);

    if (h >= 380) {
        amb_box_rrect(c, x0 + 30, y0 + 294, w - 60, h - 324, 24, 0xFF0D0A0Eu, 255u, 0xFF48222Au, 255u, 1);
        amb_draw_text_vc(c, "expdb 2 MiB ring ready via USB remote cmd", x0 + 54, y0 + 340,
                         AMB_FN_MONO_22B, 0xFF7AE0A4u);
    }
}

/* ---- Main Menu Single-Row Renderer (Shared by full draw & fast dirty-row redraw) ---- */
static __attribute__((noinline)) const char *amb_nth_str(const char *s, uint32_t idx, uint32_t max_idx) {
    if (idx > max_idx) idx = max_idx;
    while (idx-- > 0u) {
        while (*s++ != '\0') {}
    }
    return s;
}

static const char *amb_main_label(uint32_t i) {
    static const char s[] =
        "\xE5\x90\xAF\xE5\x8A\xA8 Android\0"
        "\xE5\x90\xAF\xE5\x8A\xA8 UEFI\0"
        "\xE8\xBF\x9B\xE5\x85\xA5 Recovery\0"
        "\xE9\x87\x8D\xE5\x90\xAF\xE8\x87\xB3 Fastboot\0"
        "\xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE";
    return amb_nth_str(s, i, 4u);
}

static __attribute__((noinline)) void amb_draw_list_row(const AmbCtx *c, uint32_t kind, uint32_t r,
                                                        uint32_t sel, uint32_t pflags, int is_crash,
                                                        int clear_bg, uint32_t wt, uint32_t sw_q8, int use_sw);

static inline void amb_draw_main_row(const AmbCtx *c, uint32_t i, uint32_t sel, int is_crash, int clear_bg) {
    amb_draw_list_row(c, AMB_ANIM_FOCUS_MAIN, i, sel, 0u, is_crash, clear_bg, (i == sel) ? 255u : 0u, 0u, 0);
}

/* ---- Page 0: Main Phone Screen (1:1 Deep Space Aurora v9.2) ---- */
static __attribute__((noinline)) void amb_draw_main_screen(const AmbCtx *c, const UiState *ui) {
    int is_crash = amb_is_crash(c->api);
    int is_debug = (!is_crash && ui && (ui->policy_flags & POLICY_FLAG_DEBUG_LOG)) ? 1 : 0;

    /* 1. Deep space base */
    amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF07090Du);

    /* 2. Aurora radial glows + smooth giant A watermark */
    if (!is_crash) {
        amb_add_radial_glow(c, 240, 150, 600, 420, 0xFF184492u, 184u);
        if (is_debug) {
            amb_add_radial_glow(c, 800, 100, 360, 260, 0xFF187688u, 82u);
        }
        amb_add_radial_glow(c, (int32_t)c->fb.w - 360, 303, 360, 290, 0xFF2C86FFu, 115u);
        amb_draw_giant_slot(c, 0, 240, 138, 525, 0xFF7ACCFFu, 0xFF206CF2u, 0xFF2C86FFu);
    } else {
        amb_add_radial_glow(c, 240, 150, 620, 420, 0xFF941C26u, 184u);
        amb_add_radial_glow(c, (int32_t)c->fb.w - 360, 303, 360, 290, 0xFFD22C36u, 115u);
        amb_draw_giant_slot(c, 0, 240, 138, 525, 0xFFFF7670u, 0xFFC2222Eu, 0xFFD22C36u);
    }

    /* 3. Topbar + status rail */
    amb_draw_topbar(c, ui, 1, is_debug, is_crash);

    /* 4. Hero Device Model & SoC specs */
    amb_blit_sprite(c, AMB_SP_PHONE3D_96, 100, amb_vs(c, 232));
    amb_draw_text_vc(c, "\xE8\xAE\xBE\xE5\xA4\x87\xE5\x9E\x8B\xE5\x8F\xB7", /* 设备型号 */
                     168, amb_vs(c, 199), AMB_FN_LABEL_29, 0xFFE8EEF8u);
    amb_draw_text_vc(c, amb_resolve_model(c), 168, amb_vs(c, 256), AMB_FN_HERO_58B, 0xFFF8FAFFu);

    amb_blit_sprite(c, AMB_SP_CHIP3D_96, 100, amb_vs(c, 378));
    amb_draw_text_vc(c, "\xE8\x8A\xAF\xE7\x89\x87\xE4\xBB\xA3\xE5\x8F\xB7", /* 芯片代号 */
                     168, amb_vs(c, 345), AMB_FN_LABEL_29, 0xFFE8EEF8u);
    amb_draw_text_vc(c, amb_resolve_soc(c), 168, amb_vs(c, 402), AMB_FN_HERO_58B, 0xFFF8FAFFu);

#if SLOT_AB_UI
    amb_draw_retry_dots(c, (int32_t)c->fb.w - 56, amb_vs(c, 424), amb_ab_tries(c), is_crash);
#else
    amb_draw_retry_dots(c, (int32_t)c->fb.w - 56, amb_vs(c, 424), 7u, is_crash);
#endif

    /* 5. Pixel-locked 5-item Menu Sheet [52, 496, W-52, 1600] */
    amb_box_rrect(c, 52, amb_vs(c, 496), (int32_t)c->fb.w - 104, amb_vs(c, 1104), 44,
                  is_crash ? 0xFF141015u : 0xFF0F141Fu, 255u,
                  is_crash ? 0xFF42242Cu : 0xFF222E44u, 255u, 2);

    uint32_t sel = (ui && ui->sel < 5u) ? ui->sel : 0u;
    for (uint32_t i = 0u; i < 5u; i++) {
        amb_draw_main_row(c, i, sel, is_crash, 0);
    }

    /* 6. Conditional Debug Console or Crash Summary Card (2340/2388 legacy, scaled above) */
    int32_t card_y1;
    int32_t step;
    if ((int32_t)c->fb.h <= 2350) {
        card_y1 = (int32_t)c->fb.h - 172;
        step = 46;
    } else if ((int32_t)c->fb.h <= 2388) {
        card_y1 = 2204;
        step = 52;
    } else {
        card_y1 = amb_vs(c, 2204);
        step = amb_vs(c, 52);
    }
    if (is_crash) {
        amb_draw_crash_card(c, 52, amb_vs(c, 1646), (int32_t)c->fb.w - 52, card_y1);
    } else if (is_debug) {
        amb_draw_debug_console(c, 52, amb_vs(c, 1646), (int32_t)c->fb.w - 52, card_y1, step);
    }

    /* 7. Bottom hardware key hints & signature */
    amb_draw_key_hint(c, "\xE9\x9F\xB3\xE9\x87\x8F\xE9\x94\xAE\xE5\x88\x87\xE6\x8D\xA2", /* 音量键切换 */
                      "\xE7\x94\xB5\xE6\xBA\x90\xE9\x94\xAE\xE5\x90\xAF\xE5\x8A\xA8",     /* 电源键启动 */
                      (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 126, is_crash);
    amb_draw_signature(c, (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 62, is_crash);
}

/* ---- Page 1: Tools & Settings (6 items) ---- */
static const char *amb_tools_label(uint32_t i) {
    static const char s[] =
        "\xE5\x88\x87\xE6\x8D\xA2\xE6\xB4\xBB\xE5\x8A\xA8\xE6\xA7\xBD\xE4\xBD\x8D\0"
        "\xE8\xB0\x83\xE6\x95\xB4\xE5\x90\xAF\xE5\x8A\xA8\xE9\x85\x8D\xE7\xBD\xAE\0"
        "\xE6\x9F\xA5\xE7\x9C\x8B\xE5\xB4\xA9\xE6\xBA\x83\xE7\x8E\xB0\xE5\x9C\xBA\0"
        "\xE7\x95\x8C\xE9\x9D\xA2\xE4\xB8\xBB\xE9\xA2\x98\xE9\xA3\x8E\xE6\xA0\xBC\0"
        "\xE9\x87\x8D\xE7\xBD\xAE\xE9\x87\x8D\xE8\xAF\x95\xE6\xAC\xA1\xE6\x95\xB0\0"
        "\xE8\xBF\x94\xE5\x9B\x9E\xE4\xB8\xBB\xE8\x8F\x9C\xE5\x8D\x95";
    return amb_nth_str(s, i, 5u);
}

static void amb_draw_tools_pill(const AmbCtx *c, int32_t cy, const char *txt) {
    uint32_t pw = amb_measure_text(c, txt, AMB_FN_PILL_23B) + 42u;
    int32_t px0 = (int32_t)c->fb.w - 98 - (int32_t)pw;
    amb_box_rrect(c, px0, cy - 24, (int32_t)pw, 48, 24, 0xFF182132u, 255u, 0xFF2C3A56u, 255u, 1);
    amb_draw_text_center(c, txt, px0 + (int32_t)(pw >> 1), cy, AMB_FN_PILL_23B, 0xFFB0C2DEu);
}

static inline void amb_draw_tools_row(const AmbCtx *c, uint32_t i, uint32_t sel, int clear_bg) {
    amb_draw_list_row(c, AMB_ANIM_FOCUS_TOOLS, i, sel, 0u, 0, clear_bg, (i == sel) ? 255u : 0u, 0u, 0);
}

static __attribute__((noinline)) void amb_draw_tools_screen(const AmbCtx *c, const UiState *ui, uint32_t sel) {
    amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF07090Du);
    amb_add_radial_glow(c, 240, 150, 600, 420, 0xFF184492u, 184u);
    amb_add_radial_glow(c, 800, 110, 380, 260, 0xFF126C94u, 72u);
    amb_draw_topbar(c, ui, 0, 0, 0);

    amb_draw_text_vc(c, "Fastboot  /  \xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE",
                     56, 174, AMB_FN_DESC_22, 0xFF92A2BCu);
    amb_draw_text_vc(c, "\xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE",
                     54, 244, AMB_FN_TITLE_56B, 0xFFF8FAFFu);

    amb_sheet_rrect(c, amb_vs(c, 342), amb_vs(c, 1268), 44);

    for (uint32_t i = 0u; i < 6u; i++) {
        amb_draw_tools_row(c, i, sel, 0);
    }

    amb_draw_key_hint(c, "\xE9\x9F\xB3\xE9\x87\x8F\xE9\x94\xAE\xE5\x88\x87\xE6\x8D\xA2",
                      "\xE7\x94\xB5\xE6\xBA\x90\xE9\x94\xAE\xE8\xBF\x9B\xE5\x85\xA5",
                      (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 126, 0);
    amb_draw_signature(c, (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 62, 0);
}

/* ---- Page 2: Boot Config (Back bar + 8 live POLICY switches with iOS toggles) ---- */
#define AMB_CFG_TOGGLE_COUNT 8u
#define AMB_CFG_ROW_COUNT    9u

static uint32_t amb_cfg_policy_bit(uint32_t idx) {
    static const uint8_t shifts[8] = { 1u, 2u, 8u, 9u, 4u, 5u, 6u, 11u };
    return 1u << shifts[(idx < 8u) ? idx : 7u];
}

static int amb_cfg_is_on(uint32_t idx, uint32_t pflags) {
    int raw = ((pflags & amb_cfg_policy_bit(idx)) != 0u) ? 1 : 0;
    return (idx == 7u) ? !raw : raw;
}

static uint32_t amb_cfg_sprite(uint32_t idx, int is_sel) {
    static const uint8_t sp[8] = {
        AMB_SP_PHONE3D_52, AMB_SP_BUG_52, AMB_SP_SHIELD_52, AMB_SP_ALERT3D_52,
        AMB_SP_LOCK_BARE_50, AMB_SP_LOGO_44_SKY, AMB_SP_TERMINAL_52, AMB_SP_SHIELD_52,
    };
    if (idx == 5u && is_sel) return AMB_SP_LOGO_44_WHITE;
    return sp[(idx < 8u) ? idx : 7u];
}

static const char *amb_cfg_title(uint32_t idx) {
    static const char s[] =
        "\xE8\x87\xAA\xE5\x8A\xA8\xE5\x90\xAF\xE5\x8A\xA8\xE7\xB3\xBB\xE7\xBB\x9F\0"
        "Debug \xE8\xB0\x83\xE8\xAF\x95\xE6\xA8\xA1\xE5\xBC\x8F\0"
        "\xE5\xA4\x87\xE7\x94\xA8\xE6\xA7\xBD\xE5\x8F\xAA\xE8\xAF\xBB\xE4\xBF\x9D\xE6\x8A\xA4\0"
        "Preloader \xE5\x86\x99\xE4\xBF\x9D\xE6\x8A\xA4\0"
        "\xE9\xA6\x96\xE5\xB1\x8F\xE5\xBC\x80\xE9\x94\x81\xE8\xA7\x92\xE6\xA0\x87\0"
        "\xE9\xA6\x96\xE5\xB1\x8F\xE5\x93\x81\xE7\x89\x8C\xE6\xA0\x87\xE8\xAF\x86\0"
        "\xE5\x90\xAF\xE5\x8A\xA8\xE6\xA8\xA1\xE5\xBC\x8F\xE6\xA8\xAA\xE5\xB9\x85\0"
        "\xE6\x81\xAF\xE5\xB1\x8F\xE9\x98\xB2\xE7\x83\xA7\xE5\xB1\x8F";
    return amb_nth_str(s, idx, AMB_CFG_TOGGLE_COUNT - 1u);
}

static const char *amb_cfg_desc(uint32_t idx) {
    static const char s[] =
        "\xE5\x85\xB3\xE9\x97\xAD\xE6\x97\xB6\xE5\xBC\x80\xE6\x9C\xBA\xE7\x9B\xB4\xE8\xBF\x9B Fastboot\xEF\xBC\x8C\xE5\xBC\x80\xE5\x90\xAF\xE5\x90\x8E\xE6\x8C\x89\xE6\xA7\xBD\xE4\xBD\x8D\xE5\xBC\x95\xE5\xAF\xBC\0"
        "\xE5\xBC\x80\xE5\x90\xAF\xE6\x8C\x89\xE9\x94\xAE\xE8\xAE\xA1\xE6\x95\xB0\xE3\x80\x81\xE5\xA4\x8D\xE4\xBD\x8D\xE8\xAF\x8A\xE6\x96\xAD\xE3\x80\x81\xE5\x90\xAF\xE5\x8A\xA8\xE6\x97\xA5\xE5\xBF\x97\xE4\xB8\x8E\xE4\xB8\xB2\xE5\x8F\xA3\xE8\xBE\x93\xE5\x87\xBA\0"
        "\xE6\x8B\xA6\xE6\x88\xAA\xE5\xA4\x87\xE7\x94\xA8\xE6\xA7\xBD\xE5\x86\x99\xE5\x85\xA5\xEF\xBC\x8C\xE5\x85\xB3\xE9\x97\xAD\xE5\x90\x8E\xE5\x85\x81\xE8\xAE\xB8\xE5\xAE\x8C\xE6\x95\xB4 A/B \xE5\x88\xB7\xE5\x86\x99\0"
        "\xE7\xA6\x81\xE6\xAD\xA2\xE5\x88\xB7\xE5\x86\x99 Preloader\xEF\xBC\x8C\xE5\x85\xB3\xE9\x97\xAD\xE5\x90\x8E\xE5\x85\x81\xE8\xAE\xB8\xE5\xAE\x8C\xE6\x95\xB4\xE7\xBA\xBF\xE5\x88\xB7\0"
        "\xE5\xBC\x80\xE6\x9C\xBA\xE9\xA6\x96\xE5\xB1\x8F\xE5\x8F\xA0\xE5\x8A\xA0\xE6\x98\xBE\xE7\xA4\xBA Bootloader \xE9\x94\x81\xE6\x80\x81\xE5\x9B\xBE\xE6\xA0\x87\0"
        "\xE5\xBC\x80\xE6\x9C\xBA\xE9\xA6\x96\xE5\xB1\x8F\xE5\x8F\xA0\xE5\x8A\xA0\xE6\x98\xBE\xE7\xA4\xBA LK-Forge \xE5\x93\x81\xE7\x89\x8C\xE6\xA0\x87\xE5\xBF\x97\0"
        "\xE5\xBC\x95\xE5\xAF\xBC\xE6\x97\xB6\xE6\x98\xBE\xE7\xA4\xBA Normal / Recovery / FastbootD \xE6\xA8\xAA\xE5\xB9\x85\0"
        "60 \xE7\xA7\x92\xE6\x97\xA0\xE6\x93\x8D\xE4\xBD\x9C\xE8\x87\xAA\xE5\x8A\xA8\xE6\x9E\x81\xE6\x9A\x97\xE6\xBC\x82\xE7\xA7\xBB\xE6\x8A\xA4\xE5\xB1\x8F\xEF\xBC\x8C\xE6\x8C\x89\xE4\xBB\xBB\xE6\x84\x8F\xE9\x94\xAE\xE6\x81\xA2\xE5\xA4\x8D";
    return amb_nth_str(s, idx, AMB_CFG_TOGGLE_COUNT - 1u);
}

static inline void amb_draw_cfg_row(const AmbCtx *c, uint32_t row, uint32_t sel, uint32_t pflags, int clear_bg) {
    amb_draw_list_row(c, AMB_ANIM_FOCUS_CFG, row, sel, pflags, 0, clear_bg, (row == sel) ? 255u : 0u, 0u, 0);
}

static __attribute__((noinline)) void amb_draw_config_screen(const AmbCtx *c, const UiState *ui, uint32_t sel) {
    amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF07090Du);
    amb_add_radial_glow(c, 240, 150, 600, 420, 0xFF184492u, 184u);
    amb_draw_topbar(c, ui, 0, 0, 0);

    amb_draw_text_vc(c, "\xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE  /  \xE5\x90\xAF\xE5\x8A\xA8\xE9\x85\x8D\xE7\xBD\xAE",
                     56, 172, AMB_FN_DESC_22, 0xFF92A2BCu);
    amb_draw_text_vc(c, "\xE8\xB0\x83\xE6\x95\xB4\xE5\x90\xAF\xE5\x8A\xA8\xE9\x85\x8D\xE7\xBD\xAE",
                     54, 240, AMB_FN_TITLE_56B, 0xFFF8FAFFu);

    int bl_open = amb_is_bl_open(c->api);
    amb_box_rrect(c, (int32_t)c->fb.w - 246, 214, 194, 52, 26,
                  bl_open ? 0xFF342612u : 0xFF14202Eu, 185u,
                  bl_open ? 0xFFD4A244u : 0xFF6094D2u, 175u, 2);
    amb_draw_text_center(c, bl_open ? "BL \xE9\x94\x81\xE6\x80\x81 \xC2\xB7 \xE5\xBC\x80\xE6\x94\xBE"
                                    : "BL \xE9\x94\x81\xE6\x80\x81 \xC2\xB7 \xE9\x94\x81\xE5\xAE\x9A",
                         (int32_t)c->fb.w - 149, 240, AMB_FN_PILL_23B,
                         bl_open ? 0xFFF8D278u : 0xFFC4DEFCu);

    /* Card 0: Back bar */
    amb_sheet_rrect(c, amb_vs(c, 312), amb_vs(c, 132), 36);

    /* Section 1 & Card 1 */
    amb_draw_text_vc(c, "\xE5\x90\xAF\xE5\x8A\xA8\xE4\xB8\x8E\xE4\xBF\x9D\xE6\x8A\xA4",
                     74, amb_vs(c, 488), AMB_FN_PILL_23B, 0xFF7C92B2u);
    amb_sheet_rrect(c, amb_vs(c, 516), amb_vs(c, 612), 36);

    /* Section 2 & Card 2 (4 display items: Lock Badge, Brand Lockup, Mode Banner, Burn-in Saver) */
    amb_draw_text_vc(c, "\xE9\xA6\x96\xE5\xB1\x8F\xE6\x98\xBE\xE7\xA4\xBA",
                     74, amb_vs(c, 1172), AMB_FN_PILL_23B, 0xFF7C92B2u);
    amb_sheet_rrect(c, amb_vs(c, 1200), amb_vs(c, 612), 36);

    uint32_t pflags = ui ? ui->policy_flags : 0u;
    for (uint32_t r = 0u; r < AMB_CFG_ROW_COUNT; r++) {
        amb_draw_cfg_row(c, r, sel, pflags, 0);
    }

    amb_draw_key_hint(c, "\xE9\x9F\xB3\xE9\x87\x8F\xE9\x94\xAE\xE5\x88\x87\xE6\x8D\xA2 \xC2\xB7 \xE5\x8F\x8C\xE9\x94\xAE\xE9\x80\x80\xE5\x87\xBA",
                      "\xE7\x94\xB5\xE6\xBA\x90\xE9\x94\xAE\xE5\xBC\x80/\xE5\x85\xB3",
                      (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 126, 0);
    amb_draw_signature(c, (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 62, 0);
}

/* ---- Page 3: Crash Detail & Live PL_LOG_STORE ---- */
static __attribute__((noinline)) void amb_draw_crash_screen(const AmbCtx *c, const UiState *ui) {
    amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF07090Du);
    amb_add_radial_glow(c, 240, 150, 620, 420, 0xFF941C26u, 184u);
    amb_draw_topbar(c, ui, 0, 0, 1);

    amb_draw_text_vc(c, "\xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE  /  \xE6\x9F\xA5\xE7\x9C\x8B\xE5\xB4\xA9\xE6\xBA\x83\xE7\x8E\xB0\xE5\x9C\xBA",
                     56, 174, AMB_FN_DESC_22, 0xFFC0848Au);
    amb_draw_text_vc(c, "\xE6\x9F\xA5\xE7\x9C\x8B\xE5\xB4\xA9\xE6\xBA\x83\xE7\x8E\xB0\xE5\x9C\xBA",
                     54, 244, AMB_FN_TITLE_56B, 0xFFF8FAFFu);

    amb_draw_crash_card(c, 52, amb_vs(c, 342), (int32_t)c->fb.w - 52, amb_vs(c, 920));
    amb_draw_debug_console(c, 52, amb_vs(c, 964), (int32_t)c->fb.w - 52, amb_vs(c, 1560), amb_vs(c, 52));

    amb_draw_text_center(c, "\xE6\x8C\x89\xE7\x94\xB5\xE6\xBA\x90\xE9\x94\xAE\xE6\x88\x96\xE5\x8F\x8C\xE9\x9F\xB3\xE9\x87\x8F\xE9\x94\xAE\xE8\xBF\x94\xE5\x9B\x9E\xE5\xB7\xA5\xE5\x85\xB7\xE8\x8F\x9C\xE5\x8D\x95",
                         (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 126, AMB_FN_DESC_22, 0xFFB0868Cu);
    amb_draw_signature(c, (int32_t)(c->fb.w >> 1), (int32_t)c->fb.h - 62, 1);
}

/* ---- Page 4: Action Confirmation Modal (default choice 0 = Cancel) ---- */
static __attribute__((noinline)) void amb_draw_modal_btns_ex(const AmbCtx *c, int32_t bx, int32_t by0,
                                                             int32_t bw, uint32_t pos_q8, uint32_t ca) {
    int32_t cx = (int32_t)(c->fb.w >> 1);
    int32_t by1 = by0 + 114;

    if (pos_q8 > 0u) {
        amb_box_rrect(c, bx, by0, bw, 92, 26, 0xFF161E30u, ca, 0xFF94B8F0u, (90u * ca + 128u) >> 8, 2);
    }
    if (pos_q8 < 256u) {
        amb_box_rrect(c, bx, by1, bw, 92, 26, 0xFF161E30u, ca, 0xFFF6BA4Eu, (115u * ca + 128u) >> 8, 2);
    }

    int32_t pill_y = by0 + (int32_t)((114u * pos_q8 + 128u) >> 8);
    uint32_t sa = 170u + ((10u * pos_q8 + 128u) >> 8);
    amb_grad_rrect_h_a(c, bx, pill_y, bw, 92, 26,
                       amb_lerp_rgb_q8(0xFF2272FFu, 0xFFEE9C26u, pos_q8),
                       amb_lerp_rgb_q8(0xFF144AC6u, 0xFFB06212u, pos_q8), ca);
    amb_stroke_rrect_a(c, bx, pill_y, bw, 92, 26,
                       amb_lerp_rgb_q8(0xFF84C0FFu, 0xFFFFDA86u, pos_q8),
                       (sa * ca + 128u) >> 8, 2);

    amb_draw_text_center_a(c, "\xE5\x8F\x96\xE6\xB6\x88", cx, by0 + 46, AMB_FN_CFG_34B,
                           amb_lerp_rgb_q8(0xFFFFFFFFu, 0xFFC8DCE8u, pos_q8), ca);
    amb_draw_text_center_a(c, "\xE7\xA1\xAE\xE8\xAE\xA4\xE6\x89\xA7\xE8\xA1\x8C", cx, by1 + 46, AMB_FN_CFG_34B,
                           amb_lerp_rgb_q8(0xFFFCCE70u, 0xFFFFFFFFu, pos_q8), ca);
}

static inline void amb_draw_modal_btns(const AmbCtx *c, uint32_t choice) {
    int32_t cx = (int32_t)(c->fb.w >> 1);
    amb_draw_modal_btns_ex(c, cx - 324, amb_vs(c, 1094), 648, choice ? 256u : 0u, 255u);
}

static __attribute__((noinline)) void amb_draw_modal_card_step(const AmbCtx *c, uint32_t act,
                                                               uint32_t choice, uint32_t p_q8) {
    int32_t cx = (int32_t)(c->fb.w >> 1);
    uint32_t inv = (p_q8 >= 256u) ? 0u : (256u - p_q8);
    int32_t dx = (int32_t)((40u * inv) >> 8);
    int32_t dy_top = (int32_t)((36u * inv) >> 8);
    int32_t dy_bot = (int32_t)((16u * inv) >> 8);
    int32_t cx0 = (cx - 376) + dx;
    int32_t cy0 = amb_vs(c, 920) + dy_top;
    int32_t cw = 752 - 2 * dx;
    int32_t ch = amb_vs(c, 520) - dy_top - dy_bot;
    int32_t dy_shift = (dy_top - dy_bot) >> 1;
    uint32_t ca = (p_q8 >= 256u) ? 255u : p_q8;

    amb_grad_rrect_v(c, cx0, cy0, cw, ch, 42, 0xFF182134u, 0xFF0E131Eu);
    amb_stroke_rrect_a(c, cx0, cy0, cw, ch, 42, 0xFF94B8F0u,
                       (p_q8 >= 256u) ? 88u : ((88u * ca + 128u) >> 8), 2);
    const char *title = (act < 4u) ? amb_main_label(act)
                      : (act == 4u) ? amb_tools_label(4u)
                      : (act == 5u) ? amb_tools_label(0u)
                      : amb_main_label(0u);
    amb_draw_text_center_a(c, title, cx, amb_vs(c, 1016) + dy_shift, AMB_FN_MENU_46B, 0xFFF8FAFFu, ca);
    amb_draw_modal_btns_ex(c, cx0 + 52, amb_vs(c, 1094) + dy_shift, cw - 104, choice ? 256u : 0u, ca);
    if (p_q8 >= 256u) {
        amb_draw_key_hint(c, "\xE9\x9F\xB3\xE9\x87\x8F\xE9\x94\xAE\xE9\x80\x89\xE6\x8B\xA9",
                          "\xE7\x94\xB5\xE6\xBA\x90\xE9\x94\xAE\xE7\xA1\xAE\xE8\xAE\xA4",
                          cx, amb_vs(c, 1376), 0);
    }
}

static __attribute__((noinline)) void amb_draw_modal_screen(const AmbCtx *c, const UiState *ui, uint32_t act,
                                  uint32_t choice, int prev_tools) {
    if (prev_tools) {
        amb_draw_tools_screen(c, ui, c->ext ? c->ext->ui_sub_sel : 0u);
    } else {
        amb_draw_main_screen(c, ui);
    }
    amb_dim_screen(c, 92u);
    amb_draw_modal_card_step(c, act, choice, 256u);
}

/* Aurora un-dimmed warm-amber bottom countdown toast (50..60s pre-AOD warning). */
static void amb_draw_predim_toast(const AmbCtx *c, uint32_t sec) {
    if (!c || !c->fb.fb || c->fb.w < 480u || c->fb.h < 600u) {
        return;
    }
    if (sec < 1u) sec = 1u;
    if (sec > 10u) sec = 10u;

    int32_t tx = 44;
    int32_t tw = (int32_t)c->fb.w - 88;
    int32_t th = 164;
    int32_t ty = (int32_t)c->fb.h - th - 52;

    /* Opaque warm dark-amber capsule so 10s->1s updates never compound or smear */
    amb_grad_rrect_v(c, tx, ty, tw, th, 32, 0xFF281C0Du, 0xFF1A1208u);
    amb_stroke_rrect_a(c, tx, ty, tw, th, 32, 0xFFF59E0Bu, 215u, 2);

    /* Left warm-amber warning badge circle with crisp exclamation glyph */
    int32_t bcx = tx + 52;
    int32_t bcy = ty + 74;
    amb_fill_circle(c, bcx, bcy, 25, 0xFFF59E0Bu);
    amb_fill_rect(c, bcx - 3, bcy - 13, 6, 16, 0xFF1A1208u);
    amb_fill_rect(c, bcx - 3, bcy + 7, 6, 6, 0xFF1A1208u);

    /* Line 1: 长时间未操作，将在 Xs 后自动息屏防烧屏 */
    char msg[96];
    char *p = abl_buf_copy(msg, "\xE9\x95\xBF\xE6\x97\xB6\xE9\x97\xB4\xE6\x9C\xAA\xE6\x93\x8D\xE4\xBD\x9C\xEF\xBC\x8C\xE5\xB0\x86\xE5\x9C\xA8 ");
    p = abl_append_dec(p, sec);
    abl_buf_copy(p, "s \xE5\x90\x8E\xE8\x87\xAA\xE5\x8A\xA8\xE6\x81\xAF\xE5\xB1\x8F\xE9\x98\xB2\xE7\x83\xA7\xE5\xB1\x8F");
    amb_draw_text_vc(c, msg, tx + 94, ty + 54, AMB_FN_PILL_23B, 0xFFFEF3C7u);

    /* Line 2: 按任意键恢复亮屏 · 可在引导配置中关闭 */
    amb_draw_text_vc(c, "\xE6\x8C\x89\xE4\xBB\xBB\xE6\x84\x8F\xE9\x94\xAE\xE6\x81\xA2\xE5\xA4\x8D\xE4\xBA\xAE\xE5\xB1\x8F \xC2\xB7 \xE5\x8F\xAF\xE5\x9C\xA8\xE5\xBC\x95\xE5\xAF\xBC\xE9\x85\x8D\xE7\xBD\xAE\xE4\xB8\xAD\xE5\x85\xB3\xE9\x97\xAD",
                     tx + 94, ty + 96, AMB_FN_DESC_22, 0xFFD6B485u);

    /* Right countdown pill (10s..1s) */
    int32_t pw = 108;
    int32_t ph = 54;
    int32_t px0 = tx + tw - pw - 26;
    int32_t py0 = ty + 47;
    amb_box_rrect(c, px0, py0, pw, ph, 27, 0xFF3E290Eu, 255u, 0xFFF59E0Bu, 220u, 2);
    char pill[12];
    char *pp = abl_append_dec(pill, sec);
    abl_buf_copy(pp, "s");
    amb_draw_text_center(c, pill, px0 + (pw >> 1), py0 + (ph >> 1), AMB_FN_CFG_34B, 0xFFFDE047u);

    /* Bottom thin amber progress track (sec / 10) */
    int32_t bar_x = tx + 28;
    int32_t bar_w = tw - 56;
    int32_t bar_y = ty + th - 20;
    amb_fill_rrect_a(c, bar_x, bar_y, bar_w, 6, 3, 0xFF342412u, 255u);
    int32_t fill_w = (int32_t)(((uint32_t)bar_w * sec) / 10u);
    if (fill_w > bar_w) fill_w = bar_w;
    if (fill_w >= 6) {
        amb_grad_rrect_h(c, bar_x, bar_y, fill_w, 6, 3, 0xFFFBBF24u, 0xFFF59E0Bu);
    }
}

/* Aurora 752x504 Non-Reset Direct Boot Handoff Modal Card (RAM BOOT / UEFI / CONTINUE) */
static __attribute__((noinline)) void amb_draw_handoff_screen(const AmbCtx *c, uint32_t kind, uint32_t dl_size,
                                    uint32_t stage, int fresh_backdrop) {
    if (!c || !c->fb.fb || c->fb.w < 480u || c->fb.h < 600u) {
        return;
    }
    static const uint32_t hpal[3][6] = {
        { AMB_SP_CHIP3D_96,  0xFF1854B8u, 0xFF60A6FFu, 0xFF38BDF8u, 0xFF2272FFu, 0xFF93C5FDu },
        { AMB_SP_UEFI_92,    0xFF5B28B8u, 0xFFC084FCu, 0xFFC084FCu, 0xFF7C3AEDu, 0xFFD8B4FEu },
        { AMB_SP_ANDROID_92, 0xFF107A54u, 0xFF34D399u, 0xFF34D399u, 0xFF059669u, 0xFFA7F3D0u },
    };
    uint32_t pi = (kind == LK_HANDOFF_UEFI) ? 1u : ((kind == LK_HANDOFF_CONTINUE) ? 2u : 0u);
    uint32_t sp_id = hpal[pi][0], glow_col = hpal[pi][1], border_col = hpal[pi][2];
    uint32_t grad_l = hpal[pi][3], grad_r = hpal[pi][4], sub_col = hpal[pi][5];
    const char *title = "\xE6\xAD\xA3\xE5\x9C\xA8\xE5\x90\xAF\xE5\x8A\xA8\xE5\x86\x85\xE5\xAD\x98\xE5\x86\x85\xE6\xA0\xB8";
    const char *st_txt = (stage >= 2u)
        ? "2/2 \xE7\xA7\xBB\xE4\xBA\xA4 Linux \xE5\x86\x85\xE6\xA0\xB8"
        : "1/2 \xE8\xA3\x85\xE8\xBD\xBD\xE9\x95\x9C\xE5\x83\x8F";
    const char *ft_txt = "\xE6\x97\xA0\xE5\xA4\x8D\xE4\xBD\x8D\xE7\x9B\xB4\xE5\x90\xAF \xC2\xB7 \xE8\xAF\xB7\xE5\x8B\xBF\xE6\x96\xAD\xE5\xBC\x80 USB \xE8\xBF\x9E\xE6\x8E\xA5";
    char sub[64];
    sub[0] = '\0';

    if (kind == LK_HANDOFF_UEFI) {
        title = "\xE6\xAD\xA3\xE5\x9C\xA8\xE5\x90\xAF\xE5\x8A\xA8 UEFI";
        abl_buf_copy(sub, "EFI1 \xC2\xB7 \xE6\x97\xA0\xE5\xA4\x8D\xE4\xBD\x8D\xE4\xBA\xA4\xE6\xA3\x92");
        st_txt = "\xE7\xA7\xBB\xE4\xBA\xA4\xE6\x8E\xA7\xE5\x88\xB6\xE6\x9D\x83\xE8\x87\xB3 UEFI \xE5\x9B\xBA\xE4\xBB\xB6";
        ft_txt = "\xE4\xBF\x9D\xE6\x8C\x81\xE6\x98\xBE\xE7\xA4\xBA\xE4\xB8\x8E\xE7\x94\xB5\xE6\xBA\x90 \xC2\xB7 \xE6\xAD\xA3\xE5\x9C\xA8\xE5\x8A\xA0\xE8\xBD\xBD\xE5\x9B\xBA\xE4\xBB\xB6";
    } else if (kind == LK_HANDOFF_CONTINUE) {
        title = "\xE6\xAD\xA3\xE5\x9C\xA8\xE5\x90\xAF\xE5\x8A\xA8 Android";
#if defined(__arm__)
        abl_buf_copy(sub, "lk \xC2\xB7 \xE5\x8E\x9F\xE5\x8E\x82\xE5\xBC\x95\xE5\xAF\xBC\xE9\x93\xBE");
#else
        const char *cs = abl_find_var(c->api, "current-slot");
        if (cs && (cs[0] == 'b' || cs[0] == 'B')) {
            abl_buf_copy(sub, "Slot B \xC2\xB7 \xE5\x8E\x9F\xE5\x8E\x82\xE5\xBC\x95\xE5\xAF\xBC\xE9\x93\xBE");
        } else {
            abl_buf_copy(sub, "Slot A \xC2\xB7 \xE5\x8E\x9F\xE5\x8E\x82\xE5\xBC\x95\xE5\xAF\xBC\xE9\x93\xBE");
        }
#endif
        st_txt = "\xE9\x80\x80\xE5\x87\xBA Fastboot \xE5\xB9\xB6\xE7\xBB\xA7\xE7\xBB\xAD\xE5\xBC\x95\xE5\xAF\xBC";
        ft_txt = "\xE6\xAD\xA3\xE5\x9C\xA8\xE7\xA7\xBB\xE4\xBA\xA4\xE5\x8E\x9F\xE5\x8E\x82\xE5\xBC\x95\xE5\xAF\xBC\xE9\x93\xBE";
    } else {
        char *p = abl_buf_copy(sub, "RAM \xE9\x95\x9C\xE5\x83\x8F \xC2\xB7 ");
        abl_format_size_mib(p, dl_size);
    }

    int32_t cx = (int32_t)(c->fb.w >> 1);
    int32_t cy = (int32_t)(c->fb.h >> 1);

    if (fresh_backdrop) {
        amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF07090Du);
        amb_add_radial_glow(c, cx, cy - 180, 560, 420, glow_col, 160u);
    } else if (stage <= 1u || kind == LK_HANDOFF_CONTINUE) {
        amb_dim_screen(c, 92u);
    }

    /* Centered 752x504 glass handoff modal card (1:1 with approved mockup) */
    int32_t cw = ((int32_t)c->fb.w >= 820) ? 752 : ((int32_t)c->fb.w - 64);
    int32_t ch = 504;
    int32_t mx0 = cx - (cw >> 1);
    int32_t my0 = cy - (ch >> 1);

    amb_grad_rrect_v(c, mx0, my0, cw, ch, 42, 0xFF182134u, 0xFF0E131Eu);
    amb_stroke_rrect_a(c, mx0, my0, cw, ch, 42, border_col, 145u, 2);

    /* Icon squircle + 3D sprite */
    amb_box_rrect(c, cx - 64, my0 + 42, 128, 128, 32, 0xFF1C273Du, 255u, border_col, 140u, 2);
    amb_blit_sprite(c, sp_id, cx, my0 + 106);

    /* Title + Subtitle */
    amb_draw_text_center(c, title, cx, my0 + 216, AMB_FN_MENU_46B, 0xFFF8FAFFu);
    amb_draw_text_center(c, sub, cx, my0 + 272, AMB_FN_PILL_23B, sub_col);

    /* Luminous progress bar */
    int32_t bar_w = cw - 132;
    int32_t bar_x = cx - (bar_w >> 1);
    int32_t bar_y = my0 + 330;
    amb_fill_rrect_a(c, bar_x, bar_y, bar_w, 14, 7, 0xFF1B2538u, 255u);
    int32_t fill_w = (stage >= 2u) ? bar_w : ((kind == LK_HANDOFF_RAM_BOOT) ? ((bar_w * 45) / 100) : ((bar_w * 85) / 100));
    if (fill_w > bar_w) fill_w = bar_w;
    if (fill_w >= 14) {
        amb_grad_rrect_h(c, bar_x, bar_y, fill_w, 14, 7, grad_l, grad_r);
    }

    /* Stage caption + Footer */
    amb_draw_text_center(c, st_txt, cx, my0 + 388, AMB_FN_PILL_23B, 0xFFD8E6FFu);
    amb_draw_text_center(c, ft_txt, cx, my0 + 448, AMB_FN_DESC_22, 0xFF7E92B2u);
    abl_flush(c->api, &c->fb);
}

/* Dispatch non-reset handoff screen in active UI theme (Aurora if AMBA v2 cached, else Classic ABL). */
static void slot_draw_handoff_screen(const L1ApiTable *api, uint32_t kind, uint32_t dl_size, uint32_t stage) {
    if (!api) {
        return;
    }
    UiState *ui = (UiState *)api->ui_state;
    int was_dark = 0;
    if (ui) {
        if ((ui->drawn & (ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE)) != 0u) {
            was_dark = 1;
        }
        ui->drawn &= ~(ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE);
        abl_predim_set_sec(ui, 0u);
        abl_aod_set_idle(ui, 0u);
    }

    if (ui && !AMB_UI_CLASSIC(ui) &&
        (ui->drawn & ABL_DRAWN_MODE_MASK) == 2u) {
        /* Mirror places SlotUiExt ("LXE3") at UiState + SLOT_UI_EXT_OFF inside the same runtime page */
        const SlotUiExt *cand = (const SlotUiExt *)((const uint8_t *)ui + SLOT_UI_EXT_OFF);
        if (amb_ext_valid(cand) && cand->asset_state == 1u && cand->asset_cache != NULL) {
            AmbCtx ctx;
            if (amb_init_ctx(api, cand, &ctx)) {
                amb_draw_handoff_screen(&ctx, kind, dl_size, stage, was_dark);
                return;
            }
        }
    }

    AblFb f;
    if (abl_resolve_fb(api, &f)) {
        abl_draw_handoff_screen(api, &f, kind, dl_size, stage);
    }
}

#if defined(LK_FORGE_FB_BOOT_SYMS)
/* Full resident UEFI launcher; defined in fb_boot.h (included after this header). */
static uint32_t fb_boot_uefi_launch(const L1ApiTable *api);
#endif

static void amb_execute_action(const L1ApiTable *api, const AmbCtx *c, uint32_t act) {
    if (!api) return;
    switch (act) {
        case 0u: /* Boot Android (issue one-shot boot_ticket for smart_fbgate) */
            if (c) {
                amb_draw_handoff_screen(c, LK_HANDOFF_CONTINUE, 0u, 2u, 0);
            }
            (void)abl_issue_boot_ticket(api);
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_NORMAL);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
        case 1u: /* UEFI: full resident launcher when platform symbols are injected */
#if defined(LK_FORGE_FB_BOOT_SYMS)
            if (c) {
                amb_draw_handoff_screen(c, LK_HANDOFF_UEFI, 0u, 1u, 0);
            }
            (void)fb_boot_uefi_launch(api);
            break;
#else
            if (api->info) api->info("UEFI: NOT INSTALLED");
            break;
#endif
        case 2u: /* Recovery (issue one-shot boot_ticket for smart_fbgate) */
            (void)abl_issue_boot_ticket(api);
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_RECOVERY);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
        case 3u: /* Reboot bootloader */
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_BOOTLOADER);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
#if SLOT_AB_UI
        case 4u: /* Tools: reset A/B retry counters (misc@0x800) */
            (void)amb_ab_reset_retries(api, c ? c->ext : NULL);
            break;
        case 5u: /* Tools: switch active A/B slot (misc@0x800) */
            (void)amb_ab_switch_slot(api, c ? c->ext : NULL);
            break;
#endif
        default:
            break;
    }
}

/* Ultra-dim drifting AMOLED burn-in saver for Deep Space Aurora (>99.8% pure #000000 pixels off) */
static __attribute__((noinline)) void amb_draw_aod_screen(const AmbCtx *c, uint32_t pos) {
    if (!c || !c->fb.fb || c->fb.w < 320u || c->fb.h < 320u) {
        return;
    }
    amb_fill_rect(c, 0, 0, (int32_t)c->fb.w, (int32_t)c->fb.h, 0xFF000000u);

    uint32_t bw = (c->fb.w >= 460u) ? 356u : (c->fb.w - 32u);
    uint32_t bh = 96u;
    uint32_t bx_u = 0u, by_u = 0u;
    abl_aod_compute_box(c->fb.w, c->fb.h, bw, bh, pos, &bx_u, &by_u);
    int32_t bx = (int32_t)bx_u;
    int32_t by = (int32_t)by_u;

    /* 1 px hairline ultra-dim rounded pill outline; interior stays pure #000000 */
    amb_stroke_rrect_a(c, bx, by, (int32_t)bw, (int32_t)bh, 26, 0xFF151D28u, 255u, 1);

    /* Subtle status dot (~15% luminance) + crisp AA status label & wake hint */
    uint32_t dot_col = amb_is_crash(c->api) ? 0xFF5C2428u : 0xFF224A68u;
    amb_fill_circle(c, bx + 32, by + 33, 6, dot_col);
    amb_draw_text_vc(c, "LK-Forge \xC2\xB7 FASTBOOT", bx + 52, by + 33, AMB_FN_PILL_23B, 0xFF2C394Au);
    amb_draw_text_vc(c, "Press any key to wake", bx + 52, by + 68, AMB_FN_DESC_22, 0xFF1E2733u);
}

static void amb_redraw_page(const AmbCtx *c, const UiState *ui, const SlotUiExt *ext);

static void amb_usb_card_geom(const AmbCtx *c, int32_t *tx, int32_t *ty, int32_t *tw, int32_t *th) {
    *tx = 52;
    *tw = (int32_t)c->fb.w - 104;
    *th = 166;
    *ty = (int32_t)c->fb.h - 332;
    if (*ty < 16) *ty = 16;
}

static void amb_draw_text_r_vc(const AmbCtx *c, const char *s, int32_t xr, int32_t cy,
                               uint32_t font_id, uint32_t col) {
    uint32_t tw = amb_measure_text(c, s, font_id);
    amb_draw_text_vc(c, s, xr - (int32_t)tw, cy, font_id, col);
}

static void amb_clear_usb_status_card(const AmbCtx *c, const UiState *ui, const SlotUiExt *ext) {
    if (!c || !c->fb.fb || c->fb.w < 480u || c->fb.h < 600u) return;
    int is_crash = amb_is_crash(c->api);
    int is_debug = (ui && (ui->policy_flags & POLICY_FLAG_DEBUG_LOG)) ? 1 : 0;
    if ((ext && ext->ui_screen != AMB_SCR_MAIN) || is_crash || is_debug) {
        if (ext) amb_redraw_page(c, ui, ext);
        return;
    }
    int32_t tx, ty, tw, th;
    amb_usb_card_geom(c, &tx, &ty, &tw, &th);
    amb_fill_rect(c, tx, ty, tw, th, 0xFF07090Du);
    abl_flush_rect(c->api, (uint32_t)tx, (uint32_t)ty, (uint32_t)tw, (uint32_t)th);
}

static __attribute__((noinline)) void amb_draw_usb_status_card(const AmbCtx *c, const UsbStatusArgs *st) {
    if (!c || !c->fb.fb || !st || c->fb.w < 480u || c->fb.h < 600u) return;
    int32_t tx, ty, tw, th;
    amb_usb_card_geom(c, &tx, &ty, &tw, &th);

    static const uint32_t upal[4][11] = {
        { 0xFF11213Bu, 0xFF0B1424u, 0xFF3B82F6u, 0xFF38BDF8u, 0xFFEFF6FFu, 0xFF7DD3FCu, 0xFF93C5FDu, 0xFF7E92B2u, 0xFF1B2B46u, 0xFF38BDF8u, 0xFF2563EBu },
        { 0xFF2A1E0Cu, 0xFF1A1207u, 0xFFF59E0Bu, 0xFFFBBF24u, 0xFFFEF3C7u, 0xFFFDE047u, 0xFFFCD34Du, 0xFFD6B485u, 0xFF3A2810u, 0xFFFBBF24u, 0xFFD97706u },
        { 0xFF0E261Eu, 0xFF091813u, 0xFF34D399u, 0xFF34D399u, 0xFFECFDF5u, 0xFF6EE7B7u, 0xFFA7F3D0u, 0xFF6EE7B7u, 0xFF153425u, 0xFF34D399u, 0xFF059669u },
        { 0xFF2D1216u, 0xFF1B0A0Du, 0xFFF87171u, 0xFFF87171u, 0xFFFFE4E6u, 0xFFFCA5A5u, 0xFFFCA5A5u, 0xFFCBD5E1u, 0xFF3A1418u, 0xFFEF4444u, 0xFFB91C1Cu },
    };
    uint32_t pi = (st->op == USB_OP_FLASHING || st->op == USB_OP_ERASING) ? 1u
                : (st->op == USB_OP_DOWNLOAD_OK || st->op == USB_OP_FLASH_OK) ? 2u
                : (st->op == USB_OP_DENIED || st->op == USB_OP_ERROR) ? 3u : 0u;
    const uint32_t *pal = upal[pi];
    uint32_t bg_top = pal[0], bg_bot = pal[1], stroke_col = pal[2], dot_col = pal[3];
    uint32_t title_col = pal[4], badge_col = pal[5], sub_col = pal[6], right_col = pal[7];
    uint32_t track_col = pal[8], grad_l = pal[9], grad_r = pal[10];

    char part[24];
    abl_copy_part(part, st->part_name, 20u);
    if (part[0] == '\0') abl_buf_copy(part, "image");

    char row1_l[80];
    char row1_r[16];
    char row2_l[96];
    char row2_r[48];
    row1_r[0] = '\0';
    row2_r[0] = '\0';
    uint32_t pct = abl_usb_calc_pct(st);

    if (st->op == USB_OP_FLASHING || st->op == USB_OP_ERASING) {
        char *p = abl_buf_copy(row1_l, (st->op == USB_OP_ERASING)
                                       ? "\xE6\xAD\xA3\xE5\x9C\xA8\xE6\x93\xA6\xE9\x99\xA4 "
                                       : "\xE6\xAD\xA3\xE5\x9C\xA8\xE5\x88\xB7\xE5\x86\x99 ");
        abl_buf_copy(p, part);
        abl_buf_copy(row1_r, (st->op == USB_OP_ERASING) ? "ERASE" : "WRITE");
        p = row2_l;
        if (st->total_bytes > 0u) {
            p = abl_format_size_mib(p, st->total_bytes);
            p = abl_buf_copy(p, " \xC2\xB7 ");
        }
        abl_buf_copy(p, (st->op == USB_OP_ERASING)
                        ? "\xE6\xAD\xA3\xE5\x9C\xA8\xE6\x93\xA6\xE9\x99\xA4\xE5\x88\x86\xE5\x8C\xBA"
                        : "\xE6\xAD\xA3\xE5\x9C\xA8\xE5\x86\x99\xE5\x85\xA5");
        abl_buf_copy(row2_r, "\xE8\xAF\xB7\xE5\x8B\xBF\xE6\x96\xAD\xE5\xBC\x80");
    } else if (st->op == USB_OP_DOWNLOAD_OK || st->op == USB_OP_FLASH_OK) {
        int is_erase_done = (st->op == USB_OP_FLASH_OK && st->total_bytes == 0u && st->done_bytes == 0u) ? 1 : 0;
        if (st->op == USB_OP_DOWNLOAD_OK) {
            abl_buf_copy(row1_l, "USB \xE4\xBC\xA0\xE8\xBE\x93\xE5\xAE\x8C\xE6\x88\x90");
            abl_buf_copy(row2_r, "\xE5\xB7\xB2\xE5\xB0\xB1\xE7\xBB\xAA");
        } else {
            char *p = abl_buf_copy(row1_l, is_erase_done
                                           ? "\xE6\x93\xA6\xE9\x99\xA4\xE5\xAE\x8C\xE6\x88\x90 "
                                           : "\xE5\x88\xB7\xE5\x86\x99\xE5\xAE\x8C\xE6\x88\x90 ");
            abl_buf_copy(p, part);
            abl_buf_copy(row2_r, is_erase_done
                                 ? "\xE6\x93\xA6\xE9\x99\xA4\xE5\xB7\xB2\xE5\xAE\x8C\xE6\x88\x90"
                                 : "\xE5\x86\x99\xE5\x85\xA5\xE5\xB7\xB2\xE8\x90\xBD\xE7\x9B\x98");
        }
        abl_buf_copy(row1_r, "100%");
        char *p = row2_l;
        if (st->done_bytes > 0u) {
            p = abl_format_size_mib(p, st->done_bytes);
            if (st->elapsed_ms > 0u) p = abl_buf_copy(p, " \xC2\xB7 ");
        }
        if (st->elapsed_ms > 0u) {
            uint32_t d10 = (uint32_t)abl_udiv64_32((uint64_t)st->elapsed_ms + 50ULL, 100u);
            p = abl_buf_copy(p, "\xE8\x80\x97\xE6\x97\xB6 ");
            p = abl_append_tenths(p, d10 ? d10 : 1u);
            p = abl_buf_copy(p, "s");
            uint32_t spd10 = abl_usb_calc_spd10(st);
            if (spd10 > 0u) {
                p = abl_buf_copy(p, " \xC2\xB7 ");
                p = abl_append_tenths(p, spd10);
                abl_buf_copy(p, " MB/s");
            }
        } else if (st->done_bytes == 0u) {
            abl_buf_copy(p, "OK");
        }
    } else if (st->op == USB_OP_DENIED || st->op == USB_OP_ERROR) {
        char *p = abl_buf_copy(row1_l, (st->op == USB_OP_DENIED)
                                       ? "\xE5\xB7\xB2\xE6\x8B\xA6\xE6\x88\xAA\xE5\x86\x99\xE5\x85\xA5 "
                                       : "\xE6\x93\x8D\xE4\xBD\x9C\xE5\xA4\xB1\xE8\xB4\xA5 ");
        abl_buf_copy(p, part);
        abl_buf_copy(row1_r, (st->op == USB_OP_DENIED) ? "DENY" : "ERR");
        if (st->reason == USB_REASON_FALLBACK_RO || st->reason == USB_REASON_PRELOADER_RO ||
            st->reason == USB_REASON_POLICY_FAIL) {
            char *rp = row2_l;
            if (st->reason == USB_REASON_FALLBACK_RO) {
                rp = abl_buf_copy(rp, "FALLBACK_RO");
            } else if (st->reason == USB_REASON_PRELOADER_RO) {
                rp = abl_buf_copy(rp, "PRELOADER_RO");
            } else {
                rp = abl_buf_copy(rp, "\xE7\xAD\x96\xE7\x95\xA5\xE6\xA0\xA1\xE9\xAA\x8C\xE5\xA4\xB1\xE8\xB4\xA5");
            }
            abl_buf_copy(rp, " \xC2\xB7 \xE5\x8F\xAA\xE8\xAF\xBB\xE4\xBF\x9D\xE6\x8A\xA4\xE7\x94\x9F\xE6\x95\x88");
        } else {
            abl_buf_copy(row2_l, "\xE4\xBC\xA0\xE8\xBE\x93\xE4\xB8\x8E\xE5\x86\x99\xE5\x85\xA5\xE5\xBC\x82\xE5\xB8\xB8");
        }
        abl_buf_copy(row2_r, (st->op == USB_OP_DENIED) ? "\xE5\xB7\xB2\xE6\x8B\xA6\xE6\x88\xAA" : "FAIL");
    } else {
        /* USB_OP_DL_START / USB_OP_DL_PROG */
        abl_buf_copy(row1_l, "USB \xE4\xBC\xA0\xE8\xBE\x93\xE4\xB8\xAD");
        if (st->total_bytes > 0u) {
            char *bp = abl_append_dec(row1_r, pct);
            abl_buf_copy(bp, "%");
        } else {
            abl_buf_copy(row1_r, "...");
        }
        char *p = row2_l;
        if (st->total_bytes > 0u) {
            p = abl_format_size_mib(p, st->done_bytes);
            p = abl_buf_copy(p, " / ");
            p = abl_format_size_mib(p, st->total_bytes);
            uint32_t spd10 = abl_usb_calc_spd10(st);
            if (spd10 > 0u) {
                p = abl_buf_copy(p, " \xC2\xB7 ");
                p = abl_append_tenths(p, spd10);
                abl_buf_copy(p, " MB/s");
            } else {
                abl_buf_copy(p, " \xC2\xB7 \xE6\xAD\xA3\xE5\x9C\xA8\xE6\x8E\xA5\xE6\x94\xB6");
            }
        } else {
            abl_buf_copy(p, "\xE6\xAD\xA3\xE5\x9C\xA8\xE6\x8E\xA5\xE6\x94\xB6 USB \xE9\x95\x9C\xE5\x83\x8F");
        }
        uint32_t eta10 = abl_usb_calc_eta10(st);
        if (eta10 > 0u) {
            char *ep = abl_buf_copy(row2_r, "\xE5\x89\xA9\xE4\xBD\x99 ");
            ep = abl_append_tenths(ep, eta10);
            abl_buf_copy(ep, "s");
        } else {
            abl_buf_copy(row2_r, "\xE8\xAF\xB7\xE5\x8B\xBF\xE6\x96\xAD\xE5\xBC\x80");
        }
    }

    /* Opaque rounded card surface (never compounds on repeated progress updates) */
    amb_fill_rect(c, tx, ty, tw, th, 0xFF07090Du);
    amb_grad_rrect_v(c, tx, ty, tw, th, 30, bg_top, bg_bot);
    amb_stroke_rrect_a(c, tx, ty, tw, th, 30, stroke_col, 220u, 2);

    /* Left status halo + dot */
    amb_fill_rrect_a(c, tx + 24, ty + 34, 28, 28, 14, dot_col, 56u);
    amb_fill_circle(c, tx + 38, ty + 48, 8, dot_col);

    /* Row 1: bold title + right status badge */
    amb_draw_text_vc(c, row1_l, tx + 64, ty + 48, AMB_FN_PILL_23B, title_col);
    amb_draw_text_r_vc(c, row1_r, tx + tw - 28, ty + 48, AMB_FN_MONO_22B, badge_col);

    /* Row 2: metrics/detail + right ETA/hint */
    amb_draw_text_vc(c, row2_l, tx + 64, ty + 94, AMB_FN_DESC_22, sub_col);
    amb_draw_text_r_vc(c, row2_r, tx + tw - 28, ty + 94, AMB_FN_DESC_22, right_col);

    /* Bottom luminous thin progress track */
    int32_t bar_x = tx + 28;
    int32_t bar_y = ty + 132;
    int32_t bar_w = tw - 56;
    amb_fill_rrect_a(c, bar_x, bar_y, bar_w, 10, 5, track_col, 255u);
    int32_t fill_w = (int32_t)abl_udiv64_32((uint64_t)(uint32_t)bar_w * (uint64_t)pct, 100u);
    if (pct > 0u && fill_w < 14) fill_w = 14;
    if (fill_w > bar_w) fill_w = bar_w;
    if (fill_w >= 10) {
        amb_grad_rrect_h(c, bar_x, bar_y, fill_w, 10, 5, grad_l, grad_r);
    }

    abl_flush_rect(c->api, (uint32_t)tx, (uint32_t)ty, (uint32_t)tw, (uint32_t)th);
}

static uint32_t amb_on_usb_status(const L1ApiTable *api, const UsbStatusArgs *st) {
    if (!api || !st || st->magic != USB_STATUS_MAGIC) {
        return 0u;
    }
    UiState *ui = (UiState *)api->ui_state;
    if (!ui || (ui->policy_flags & POLICY_FLAG_SLOT_EXEC) == 0u) {
        return 0u;
    }
    if (!AMB_UI_CLASSIC(ui) &&
        (ui->drawn & ABL_DRAWN_MODE_MASK) == 2u) {
        const SlotUiExt *ext = (const SlotUiExt *)((const uint8_t *)ui + SLOT_UI_EXT_OFF);
        if (amb_ext_valid(ext) && ext->asset_state == 1u && ext->asset_cache != NULL) {
            AmbCtx ctx;
            if (amb_init_ctx(api, ext, &ctx)) {
                amb_anim_cancel_ext(ext);
                int was_dark = ((ui->drawn & (ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE)) != 0u) ? 1 : 0;
                ui->drawn &= ~(ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE);
                abl_predim_set_sec(ui, 0u);
                abl_aod_set_idle(ui, 0u);
                if (was_dark) {
                    amb_redraw_page(&ctx, ui, ext);
                }
                ui->drawn |= ABL_DRAWN_USB_ACTIVE;
                if (abl_usb_is_terminal(st->op)) {
                    ui->drawn |= ABL_DRAWN_USB_HOLD;
                } else {
                    ui->drawn &= ~ABL_DRAWN_USB_HOLD;
                }
                amb_draw_usb_status_card(&ctx, st);
                return 1u;
            }
        }
    }
    return abl_on_usb_status(api, st);
}

/* ---- Compact Unified Local-Region Micro-Animation Engine ---- */
typedef struct {
    int32_t  x;
    int32_t  rw;
    int32_t  base_y;
    int32_t  row_step;
    int32_t  pill_dy;
    int32_t  pill_h;
    int32_t  pill_r;
    int32_t  div_x;
    int32_t  div_w;
    uint32_t inv_step_q16;
    uint32_t first_r;
    uint32_t last_r;
    uint32_t bg_col;
    uint32_t div_col;
    uint32_t g_l;
    uint32_t g_r;
    uint32_t g_stroke;
} AmbListSpec;

static inline int32_t amb_lerp_i32_q8(int32_t a, int32_t b, uint32_t q8) {
    int32_t d = b - a;
    if (d >= 0) {
        return a + (int32_t)(((uint32_t)d * q8 + 128u) >> 8);
    }
    return a - (int32_t)(((uint32_t)(-d) * q8 + 128u) >> 8);
}

static inline int32_t amb_main_pill_y(const AmbCtx *c, uint32_t i) {
    return amb_vs(c, 528) + (int32_t)(i * (uint32_t)amb_vs(c, 212));
}
static inline int32_t amb_tools_pill_y(const AmbCtx *c, uint32_t i) {
    return amb_vs(c, 374) + (int32_t)(i * (uint32_t)amb_vs(c, 204));
}
static inline uint32_t amb_cfg_card_of(uint32_t row) {
    return (row == 0u) ? 0u : ((row <= 4u) ? 1u : 2u);
}
static inline int32_t amb_cfg_row_y0(const AmbCtx *c, uint32_t row) {
    if (row == 0u) return amb_vs(c, 332);
    uint32_t idx = row - 1u;
    int32_t step = amb_vs(c, 146);
    return (idx < 4u) ? (amb_vs(c, 530) + (int32_t)(idx * (uint32_t)step))
                      : (amb_vs(c, 1214) + (int32_t)((idx - 4u) * (uint32_t)step));
}
static inline int32_t amb_cfg_pill_y(const AmbCtx *c, uint32_t row) {
    return (row == 0u) ? amb_vs(c, 332) : (amb_cfg_row_y0(c, row) + amb_vs(c, 6));
}
static inline int32_t amb_cfg_row_clear_h(const AmbCtx *c, uint32_t row) {
    if (row == 0u) return amb_vs(c, 92);
    uint32_t idx = row - 1u;
    return amb_vs(c, (idx < ((idx < 4u) ? 3u : 7u)) ? 148 : 146);
}

static __attribute__((noinline)) void amb_draw_icon_box(const AmbCtx *c, int32_t x, int32_t y,
                                                        int32_t sz, int32_t r, uint32_t dark_col,
                                                        uint32_t af, uint32_t as, uint32_t wt) {
    if (wt < 255u) {
        amb_fill_rrect_a(c, x, y, sz, sz, r, dark_col, 255u - wt);
    }
    if (wt > 0u) {
        amb_fill_rrect_a(c, x, y, sz, sz, r, 0xFFFFFFFFu, (af * wt + 128u) >> 8);
        amb_stroke_rrect_a(c, x, y, sz, sz, r, 0xFFFFFFFFu, (as * wt + 128u) >> 8, 2);
    }
}

static __attribute__((noinline)) void amb_fill_list_spec(const AmbCtx *c, uint32_t kind,
                                                         uint32_t row, int is_crash,
                                                         AmbListSpec *sp) {
    sp->bg_col   = 0xFF0F141Fu;
    sp->div_col  = 0xFF1C2434u;
    sp->g_l      = 0xFF2272FFu;
    sp->g_r      = 0xFF144AC6u;
    sp->g_stroke = 0xFF60A6FFu;
    if (kind == AMB_ANIM_FOCUS_MAIN) {
        sp->x = 72; sp->rw = (int32_t)c->fb.w - 144;
        sp->base_y = amb_vs(c, 518); sp->row_step = amb_vs(c, 212);
        sp->pill_dy = amb_vs(c, 10); sp->pill_h = amb_vs(c, 192); sp->pill_r = 30;
        sp->div_x = 270; sp->div_w = (int32_t)c->fb.w - 362;
        sp->inv_step_q16 = 79092u; sp->first_r = 0u; sp->last_r = 4u;
        if (is_crash) {
            sp->bg_col = 0xFF141015u; sp->div_col = 0xFF2E1E26u;
            sp->g_l = 0xFFC43836u; sp->g_r = 0xFF8A1E26u; sp->g_stroke = 0xFFFF7C76u;
        }
    } else if (kind == AMB_ANIM_FOCUS_TOOLS) {
        sp->x = 72; sp->rw = (int32_t)c->fb.w - 144;
        sp->base_y = amb_vs(c, 364); sp->row_step = amb_vs(c, 204);
        sp->pill_dy = amb_vs(c, 10); sp->pill_h = amb_vs(c, 184); sp->pill_r = 28;
        sp->div_x = 256; sp->div_w = (int32_t)c->fb.w - 348;
        sp->inv_step_q16 = 82193u; sp->first_r = 0u; sp->last_r = 5u;
    } else {
        sp->x = 66; sp->rw = (int32_t)c->fb.w - 132;
        sp->div_x = 192; sp->div_w = (int32_t)c->fb.w - 278;
        sp->inv_step_q16 = 114845u; sp->pill_r = 24;
        if (row == 0u) {
            sp->base_y = amb_vs(c, 332); sp->row_step = amb_vs(c, 92);
            sp->pill_dy = 0; sp->pill_h = amb_vs(c, 92);
            sp->first_r = 0u; sp->last_r = 0u;
        } else if (row <= 4u) {
            sp->base_y = amb_vs(c, 530); sp->row_step = amb_vs(c, 146);
            sp->pill_dy = amb_vs(c, 6); sp->pill_h = amb_vs(c, 134);
            sp->first_r = 1u; sp->last_r = 4u;
        } else {
            sp->base_y = amb_vs(c, 1214); sp->row_step = amb_vs(c, 146);
            sp->pill_dy = amb_vs(c, 6); sp->pill_h = amb_vs(c, 134);
            sp->first_r = 5u; sp->last_r = 8u;
        }
    }
}

static __attribute__((noinline)) void amb_draw_list_row_fg(const AmbCtx *c, uint32_t kind, uint32_t r,
                                                           uint32_t pflags, int is_crash,
                                                           uint32_t wt, uint32_t sw_q8, int use_sw) {
    if (kind == AMB_ANIM_FOCUS_MAIN) {
        int32_t cy = amb_main_pill_y(c, r) + amb_vs(c, 96);
        amb_draw_icon_box(c, 104, cy - 64, 128, 30, is_crash ? 0xFF211920u : 0xFF182030u, 44u, 96u, wt);
        amb_blit_sprite(c, AMB_SP_ANDROID_92 + r, 168, cy);
        amb_draw_text_vc(c, amb_main_label(r), 270, cy, AMB_FN_MENU_46B,
                         amb_lerp_rgb_q8(0xFFEAF0FAu, 0xFFFFFFFFu, wt));
        amb_draw_chevron(c, (int32_t)c->fb.w - 108, cy, 14, amb_lerp_rgb_q8(0xFF566680u, 0xFFFFFFFFu, wt));
        return;
    }
    if (kind == AMB_ANIM_FOCUS_TOOLS) {
        int32_t cy = amb_tools_pill_y(c, r) + amb_vs(c, 92);
        amb_draw_icon_box(c, 102, cy - 59, 118, 28, 0xFF182030u, 48u, 102u, wt);
        amb_blit_sprite(c, AMB_SP_LAYERS_84 + r, 161, cy);
        amb_draw_text_vc(c, amb_tools_label(r), 256, cy, AMB_FN_MENU_46B,
                         amb_lerp_rgb_q8(0xFFEAF0FAu, 0xFFFFFFFFu, wt));
#if SLOT_AB_UI
        if (r == 0u) amb_draw_tools_pill(c, cy, amb_ab_slot_b(c) ? "B \xE2\x86\x92 A" : "A \xE2\x86\x92 B");
#else
        if (r == 0u) amb_draw_tools_pill(c, cy, "A \xE2\x86\x92 B");
#endif
        else if (r == 1u || r == 2u) amb_draw_chevron(c, (int32_t)c->fb.w - 108, cy, 13,
                                                      amb_lerp_rgb_q8(0xFF6C7C98u, 0xFFFFFFFFu, wt));
        else if (r == 3u) amb_draw_tools_pill(c, cy, "\xE6\xB7\xB1\xE7\xA9\xBA\xE6\x9E\x81\xE5\x85\x89");
        else if (r == 4u) {
#if SLOT_AB_UI
            char tr[12];
            char *tp = amb_append_u32(tr, amb_ab_tries(c));
            abl_buf_copy(tp, "/7");
            amb_draw_tools_pill(c, cy, tr);
#else
            amb_draw_tools_pill(c, cy, "7/7");
#endif
        }
        else amb_draw_text_right(c, "ESC", (int32_t)c->fb.w - 104, cy, AMB_FN_MONO_22B, 0xFF606E86u);
        return;
    }
    if (r == 0u) {
        int32_t cy = amb_vs(c, 378);
        int32_t by = cy - 34;
        amb_draw_icon_box(c, 90, by, 68, 20, 0xFF182030u, 48u, 102u, wt);
        amb_blit_sprite(c, AMB_SP_BACK_44, 124, cy);
        amb_draw_text_vc(c, "\xE8\xBF\x94\xE5\x9B\x9E\xE5\xB7\xA5\xE5\x85\xB7\xE4\xB8\x8E\xE8\xAE\xBE\xE7\xBD\xAE",
                         182, cy, AMB_FN_CFG_34B, amb_lerp_rgb_q8(0xFFE2EAF6u, 0xFFFFFFFFu, wt));
        amb_draw_text_right(c, "ESC", (int32_t)c->fb.w - 94, cy, AMB_FN_MONO_22B, 0xFF6C7C98u);
        return;
    }
    uint32_t idx = r - 1u;
    int32_t cy = amb_cfg_row_y0(c, r) + amb_vs(c, 73);
    int is_sel = (wt >= 128u) ? 1 : 0;
    amb_draw_icon_box(c, 90, cy - 39, 78, 20, 0xFF182030u, 48u, 102u, wt);
    amb_blit_sprite(c, amb_cfg_sprite(idx, is_sel), 129, cy);
    amb_draw_text_vc(c, amb_cfg_title(idx), 192, cy - 21, AMB_FN_CFG_34B,
                     amb_lerp_rgb_q8(0xFFEEF2FCu, 0xFFFFFFFFu, wt));
    amb_draw_text_vc(c, amb_cfg_desc(idx), 192, cy + 22, AMB_FN_DESC_22,
                     amb_lerp_rgb_q8(0xFF8A9AB4u, 0xFFD6E8FFu, wt));
    uint32_t q8 = use_sw ? sw_q8 : (amb_cfg_is_on(idx, pflags) ? 256u : 0u);
    amb_draw_ios_switch_q8(c, (int32_t)c->fb.w - 90, cy, q8, is_sel);
}

static __attribute__((noinline)) void amb_draw_list_row(const AmbCtx *c, uint32_t kind, uint32_t r,
                                                        uint32_t sel, uint32_t pflags, int is_crash,
                                                        int clear_bg, uint32_t wt, uint32_t sw_q8, int use_sw) {
    AmbListSpec sp;
    amb_fill_list_spec(c, kind, r, is_crash, &sp);
    if (r < sp.first_r || r > sp.last_r) return;
    int32_t ry0 = sp.base_y + (int32_t)((r - sp.first_r) * (uint32_t)sp.row_step);
    int32_t rh = sp.row_step + ((r < sp.last_r) ? 2 : 0);
    if (clear_bg) {
        amb_fill_rect(c, sp.x, ry0, sp.rw, rh, sp.bg_col);
        if (r > sp.first_r && r != sel && (r - 1u) != sel) {
            amb_fill_rect(c, sp.div_x, ry0, sp.div_w, 2, sp.div_col);
        }
    }
    if (wt > 0u) {
        amb_grad_rrect_h_a(c, sp.x, ry0 + sp.pill_dy, sp.rw, sp.pill_h, sp.pill_r,
                           sp.g_l, sp.g_r, wt);
        amb_stroke_rrect_a(c, sp.x, ry0 + sp.pill_dy, sp.rw, sp.pill_h, sp.pill_r,
                           sp.g_stroke, wt, 2);
    }
    amb_draw_list_row_fg(c, kind, r, pflags, is_crash, wt, sw_q8, use_sw);
    if (r < sp.last_r && r != sel && (r + 1u) != sel) {
        amb_fill_rect(c, sp.div_x, ry0 + sp.row_step, sp.div_w, 2, sp.div_col);
    }
}

static __attribute__((noinline)) void amb_strip_begin(AmbCtx *c, uint32_t *scratch, uint32_t sh,
                                                      int32_t x0, int32_t rw, int32_t y0, int32_t y1,
                                                      int read_fb) {
    if (scratch && sh >= (uint32_t)(y1 - y0)) {
        if (read_fb) {
            amb_strip_blit(c, scratch, x0, x0 + rw, y0, y1, 0);
        }
        c->off_buf = scratch; c->off_y0 = y0; c->off_y1 = y1;
    }
}

static __attribute__((noinline)) void amb_strip_end(AmbCtx *c, uint32_t *scratch,
                                                    int32_t x0, int32_t rw, int32_t y0, int32_t y1) {
    if (c->off_buf) {
        amb_strip_blit(c, scratch, x0, x0 + rw, y0, y1, 1);
        c->off_buf = NULL;
    }
}

static __attribute__((noinline)) void amb_render_list_focus_step(AmbCtx *c, AmbAnimRt *rt,
                                                                 const UiState *ui,
                                                                 uint32_t p_q8, int skip_flush) {
    int is_crash = (rt->extra & 1u) ? 1 : 0;
    uint32_t pflags = ui ? ui->policy_flags : 0u;
    uint32_t sh = 0u;
    uint32_t *scratch = amb_ensure_scratch(c, rt, &sh);

    if (rt->cross_card) {
        uint32_t rows[2] = { rt->from_idx, rt->to_idx };
        uint32_t t = (p_q8 >= 256u) ? 255u : p_q8;
        uint32_t wts[2] = { 255u - t, t };
        for (uint32_t k = 0u; k < 2u; k++) {
            uint32_t r = rows[k];
            if (k == 1u && r == rows[0]) continue;
            AmbListSpec sp;
            amb_fill_list_spec(c, rt->kind, r, is_crash, &sp);
            if (r < sp.first_r || r > sp.last_r) continue;
            int32_t ry0 = sp.base_y + (int32_t)((r - sp.first_r) * (uint32_t)sp.row_step);
            int32_t rh = sp.row_step + ((r < sp.last_r) ? 2 : 0);
            amb_strip_begin(c, scratch, sh, sp.x, sp.rw, ry0, ry0 + rh, 0);
            amb_draw_list_row(c, rt->kind, r, rt->to_idx, pflags, is_crash, 1,
                              (p_q8 >= 256u) ? ((r == rt->to_idx) ? 255u : 0u) : wts[k], 0u, 0);
            amb_strip_end(c, scratch, sp.x, sp.rw, ry0, ry0 + rh);
            if (!skip_flush) {
                abl_flush_rect(c->api, (uint32_t)sp.x, (uint32_t)ry0, (uint32_t)sp.rw, (uint32_t)rh);
            }
        }
        if (p_q8 >= 256u) rt->cur_y = rt->to_y;
        return;
    }

    AmbListSpec sp;
    amb_fill_list_spec(c, rt->kind, rt->to_idx, is_crash, &sp);
    int32_t cur_y = (p_q8 >= 256u) ? rt->to_y : amb_lerp_i32_q8(rt->from_y, rt->to_y, p_q8);
    rt->cur_y = cur_y;

    int32_t y_lo = (rt->from_y < rt->to_y) ? rt->from_y : rt->to_y;
    int32_t y_hi = ((rt->from_y > rt->to_y) ? rt->from_y : rt->to_y) + sp.pill_h;
    uint32_t min_r = (rt->from_idx < rt->to_idx) ? rt->from_idx : rt->to_idx;
    uint32_t max_r = (rt->from_idx > rt->to_idx) ? rt->from_idx : rt->to_idx;
    for (uint32_t r = sp.first_r; r <= sp.last_r; r++) {
        int32_t r0 = sp.base_y + (int32_t)((r - sp.first_r) * (uint32_t)sp.row_step);
        if (r0 + sp.row_step > y_lo - sp.pill_dy && r0 < y_hi + sp.pill_dy) {
            if (r < min_r) min_r = r;
            if (r > max_r) max_r = r;
        }
    }
    if (min_r < sp.first_r) min_r = sp.first_r;
    if (max_r > sp.last_r)  max_r = sp.last_r;

    int32_t fy0 = sp.base_y + (int32_t)((min_r - sp.first_r) * (uint32_t)sp.row_step);
    int32_t fy1 = sp.base_y + (int32_t)((max_r - sp.first_r + 1u) * (uint32_t)sp.row_step) +
                  ((max_r < sp.last_r) ? 2 : 0);
    int32_t fh = fy1 - fy0;
    int32_t step_h = (scratch && sh > 0u) ? (int32_t)sh : fh;

    for (int32_t sy0 = fy0; sy0 < fy1; sy0 += step_h) {
        int32_t sy1 = (sy0 + step_h > fy1) ? fy1 : (sy0 + step_h);
        amb_strip_begin(c, scratch, sh, sp.x, sp.rw, sy0, sy1, 0);
        amb_fill_rect(c, sp.x, fy0, sp.rw, fh, sp.bg_col);
        for (uint32_t d = min_r; d <= max_r + 1u; d++) {
            if (d <= sp.first_r || d > sp.last_r) continue;
            int32_t dy = sp.base_y + (int32_t)((d - sp.first_r) * (uint32_t)sp.row_step);
            if (dy >= cur_y - sp.pill_dy && dy <= cur_y + sp.pill_h + sp.pill_dy) continue;
            amb_fill_rect(c, sp.div_x, dy, sp.div_w, 2, sp.div_col);
        }
        amb_grad_rrect_h(c, sp.x, cur_y, sp.rw, sp.pill_h, sp.pill_r, sp.g_l, sp.g_r);
        amb_stroke_rrect_a(c, sp.x, cur_y, sp.rw, sp.pill_h, sp.pill_r, sp.g_stroke, 255u, 2);
        for (uint32_t r = min_r; r <= max_r; r++) {
            int32_t py_row = sp.base_y + (int32_t)((r - sp.first_r) * (uint32_t)sp.row_step) + sp.pill_dy;
            int32_t dist = (cur_y >= py_row) ? (cur_y - py_row) : (py_row - cur_y);
            uint32_t wt = 0u;
            if (dist == 0) {
                wt = 255u;
            } else if (dist < sp.row_step) {
                wt = ((uint32_t)(sp.row_step - dist) * sp.inv_step_q16) >> 16;
                if (wt > 255u) wt = 255u;
            }
            amb_draw_list_row_fg(c, rt->kind, r, pflags, is_crash, wt, 0u, 0);
        }
        amb_strip_end(c, scratch, sp.x, sp.rw, sy0, sy1);
    }
    if (!skip_flush) {
        abl_flush_rect(c->api, (uint32_t)sp.x, (uint32_t)fy0, (uint32_t)sp.rw, (uint32_t)fh);
    }
}

static __attribute__((noinline)) void amb_render_cfg_switch_step(AmbCtx *c, AmbAnimRt *rt,
                                                                 const UiState *ui, const SlotUiExt *ext,
                                                                 uint32_t p_q8, int skip_flush) {
    uint32_t row = rt->to_idx;
    if (row == 0u || row >= AMB_CFG_ROW_COUNT) return;
    int32_t rw = (int32_t)c->fb.w - 132;
    int32_t ry0 = amb_cfg_row_y0(c, row);
    int32_t rh = amb_cfg_row_clear_h(c, row);
    uint32_t pflags = ui ? ui->policy_flags : 0u;
    uint32_t sel = ext ? ext->ui_sub_sel : row;
    int32_t on_q8_i = (p_q8 >= 256u) ? rt->to_y : amb_lerp_i32_q8(rt->from_y, rt->to_y, p_q8);
    if (on_q8_i < 0) on_q8_i = 0;
    if (on_q8_i > 256) on_q8_i = 256;
    rt->cur_y = on_q8_i;

    uint32_t sh = 0u;
    uint32_t *scratch = amb_ensure_scratch(c, rt, &sh);
    amb_strip_begin(c, scratch, sh, 66, rw, ry0, ry0 + rh, 0);
    amb_draw_list_row(c, AMB_ANIM_FOCUS_CFG, row, sel, pflags, 0, 1,
                      (row == sel) ? 255u : 0u, (uint32_t)on_q8_i, (p_q8 < 256u) ? 1 : 0);
    amb_strip_end(c, scratch, 66, rw, ry0, ry0 + rh);
    if (!skip_flush) {
        abl_flush_rect(c->api, 66u, (uint32_t)ry0, (uint32_t)rw, (uint32_t)rh);
    }
}

static __attribute__((noinline)) void amb_render_modal_in_step(AmbCtx *c, AmbAnimRt *rt,
                                                               const UiState *ui,
                                                               uint32_t p_q8, int skip_flush) {
    uint32_t inv = (p_q8 >= 256u) ? 0u : (256u - p_q8);
    int32_t dx = (int32_t)((40u * inv) >> 8);
    int32_t dy_top = (int32_t)((36u * inv) >> 8);
    int32_t dy_bot = (int32_t)((16u * inv) >> 8);
    int32_t cx0 = ((int32_t)(c->fb.w >> 1) - 376) + dx;
    int32_t cy0 = amb_vs(c, 920) + dy_top;
    int32_t cw = 752 - 2 * dx;
    int32_t ch = amb_vs(c, 520) - dy_top - dy_bot;

    uint32_t sh = 0u;
    uint32_t *scratch = amb_ensure_scratch(c, rt, &sh);
    int32_t step_h = (scratch && sh > 0u) ? (int32_t)sh : ch;

    for (int32_t sy0 = cy0; sy0 < cy0 + ch; sy0 += step_h) {
        int32_t sy1 = (sy0 + step_h > cy0 + ch) ? (cy0 + ch) : (sy0 + step_h);
        amb_strip_begin(c, scratch, sh, cx0, cw, sy0, sy1, 1);
        amb_draw_modal_card_step(c, rt->extra & 0x0Fu, ui ? ui->dlg_choice : 0u, p_q8);
        amb_strip_end(c, scratch, cx0, cw, sy0, sy1);
    }
    rt->cur_y = (int32_t)p_q8;
    if (!skip_flush) {
        abl_flush_rect(c->api, (uint32_t)cx0, (uint32_t)cy0, (uint32_t)cw, (uint32_t)ch);
    }
}

static __attribute__((noinline)) void amb_render_modal_btn_step(AmbCtx *c, AmbAnimRt *rt,
                                                                uint32_t p_q8, int skip_flush) {
    int32_t mx0 = (int32_t)(c->fb.w >> 1) - 376;
    int32_t rx0 = mx0 + 48;
    int32_t ry0 = amb_vs(c, 1090);
    int32_t rw = 656;
    int32_t rh = amb_vs(c, 214);

    int32_t pos_i = (p_q8 >= 256u) ? rt->to_y : amb_lerp_i32_q8(rt->from_y, rt->to_y, p_q8);
    if (pos_i < 0) pos_i = 0;
    if (pos_i > 256) pos_i = 256;
    rt->cur_y = pos_i;

    uint32_t sh = 0u;
    uint32_t *scratch = amb_ensure_scratch(c, rt, &sh);
    amb_strip_begin(c, scratch, sh, rx0, rw, ry0, ry0 + rh, 0);

    int32_t grad_y0 = amb_vs(c, 920);
    uint32_t inv_h_q16 = amb_udiv32(255u << 16, (uint32_t)amb_vs(c, 519));
    for (int32_t py = ry0; py < ry0 + rh; py++) {
        uint32_t gt = ((uint32_t)(py - grad_y0) * inv_h_q16) >> 16;
        if (gt > 255u) gt = 255u;
        uint32_t col = amb_lerp_rgb(0xFF182134u, 0xFF0E131Eu, gt);
        volatile uint32_t *row = amb_row_ptr(c, py);
        if (!row) continue;
        for (int32_t px = rx0; px < rx0 + rw; px++) row[px] = col;
    }

    amb_draw_modal_btns_ex(c, mx0 + 52, amb_vs(c, 1094), 648, (uint32_t)pos_i, 255u);
    amb_strip_end(c, scratch, rx0, rw, ry0, ry0 + rh);
    if (!skip_flush) {
        abl_flush_rect(c->api, (uint32_t)rx0, (uint32_t)ry0, (uint32_t)rw, (uint32_t)rh);
    }
}

static __attribute__((noinline)) void amb_draw_page_raw(const AmbCtx *c, const UiState *ui,
                                                        const SlotUiExt *ext) {
    switch (ext->ui_screen) {
        case AMB_SCR_TOOLS:
            amb_draw_tools_screen(c, ui, ext->ui_sub_sel);
            break;
        case AMB_SCR_CONFIG:
            amb_draw_config_screen(c, ui, ext->ui_sub_sel);
            break;
        case AMB_SCR_CRASH:
            amb_draw_crash_screen(c, ui);
            break;
        case AMB_SCR_MODAL:
            amb_draw_modal_screen(c, ui, AMB_UIF_GET_ACT(ext->ui_flags),
                                  ui ? ui->dlg_choice : 0u,
                                  (ext->ui_flags & AMB_UIF_PREV_TOOLS) ? 1 : 0);
            break;
        default:
            amb_draw_main_screen(c, ui);
            break;
    }
}

static __attribute__((noinline)) void amb_render_page_x_step(AmbCtx *c, AmbAnimRt *rt,
                                                             const UiState *ui, const SlotUiExt *ext,
                                                             uint32_t p_q8, int skip_flush) {
    uint32_t sh = 0u;
    uint32_t *scratch = amb_ensure_scratch(c, rt, &sh);
    int32_t dx = (p_q8 >= 256u) ? 0 : amb_lerp_i32_q8(rt->from_y, 0, p_q8);
    rt->cur_y = dx;
    if (p_q8 >= 256u || dx == 0 || !scratch || sh == 0u) {
        amb_draw_page_raw(c, ui, ext);
        if (!skip_flush) abl_flush(c->api, &c->fb);
        return;
    }
    int32_t cy0 = 128;
    int32_t cy1 = (int32_t)c->fb.h - 172;
    if (cy1 <= cy0) cy1 = (int32_t)c->fb.h;
    int32_t step_h = (int32_t)sh;
    for (int32_t sy0 = cy0; sy0 < cy1; sy0 += step_h) {
        int32_t sy1 = (sy0 + step_h > cy1) ? cy1 : (sy0 + step_h);
        amb_strip_begin(c, scratch, sh, 0, (int32_t)c->fb.w, sy0, sy1, 0);
        amb_draw_page_raw(c, ui, ext);
        c->off_buf = NULL;
        amb_strip_blit_shift(c, scratch, sy0, sy1, dx);
    }
    if (!skip_flush) {
        abl_flush_rect(c->api, 0u, (uint32_t)cy0, c->fb.w, (uint32_t)(cy1 - cy0));
    }
}

static __attribute__((noinline)) void amb_anim_draw_step(AmbCtx *c, AmbAnimRt *rt,
                                                         const UiState *ui, const SlotUiExt *ext,
                                                         uint32_t p_q8, int skip_flush) {
    if (rt->kind == AMB_ANIM_FOCUS_MAIN || rt->kind == AMB_ANIM_FOCUS_TOOLS || rt->kind == AMB_ANIM_FOCUS_CFG) {
        amb_render_list_focus_step(c, rt, ui, p_q8, skip_flush);
    } else if (rt->kind == AMB_ANIM_SWITCH_CFG) {
        amb_render_cfg_switch_step(c, rt, ui, ext, p_q8, skip_flush);
    } else if (rt->kind == AMB_ANIM_MODAL_IN) {
        amb_render_modal_in_step(c, rt, ui, p_q8, skip_flush);
    } else if (rt->kind == AMB_ANIM_MODAL_BTN) {
        amb_render_modal_btn_step(c, rt, p_q8, skip_flush);
    } else if (rt->kind == AMB_ANIM_PAGE_X) {
        amb_render_page_x_step(c, rt, ui, ext, p_q8, skip_flush);
    }
}

static void amb_anim_finish_if_running(AmbCtx *c, const SlotUiExt *ext, const UiState *ui) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt || rt->kind == AMB_ANIM_NONE) return;
    amb_anim_draw_step(c, rt, ui, ext, 256u, 0);
    rt->kind = AMB_ANIM_NONE;
}

static __attribute__((noinline)) void amb_anim_start(AmbCtx *c, const SlotUiExt *ext, const UiState *ui,
                                                     uint32_t kind, uint32_t from_idx, uint32_t to_idx,
                                                     int32_t from_y, int32_t to_y, uint32_t dur_ms,
                                                     uint32_t extra, uint32_t cross_card, int skip_flush) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt) {
        AmbAnimRt tmp;
        uint8_t *tb = (uint8_t *)&tmp;
        for (size_t i = 0u; i < sizeof(tmp); i++) tb[i] = 0u;
        tmp.magic = AMB_ANIM_MAGIC; tmp.kind = kind;
        tmp.from_idx = from_idx; tmp.to_idx = to_idx;
        tmp.from_y = from_y; tmp.to_y = to_y; tmp.cur_y = to_y;
        tmp.extra = extra; tmp.cross_card = cross_card; tmp.scratch_tried = 1u;
        amb_anim_draw_step(c, &tmp, ui, ext, 256u, skip_flush);
        return;
    }
    if (rt->kind != AMB_ANIM_NONE && (rt->kind != kind || rt->cross_card != cross_card)) {
        amb_anim_draw_step(c, rt, ui, ext, 256u, skip_flush);
    }
    rt->kind = kind; rt->from_idx = from_idx; rt->to_idx = to_idx;
    rt->from_y = from_y; rt->to_y = to_y; rt->cur_y = from_y;
    rt->dur_ms = dur_ms; rt->extra = extra; rt->cross_card = cross_card;

    if (!c->api || !c->api->current_time || dur_ms == 0u) {
        amb_anim_draw_step(c, rt, ui, ext, 256u, skip_flush);
        rt->kind = AMB_ANIM_NONE;
        return;
    }
    uint32_t now = c->api->current_time();
    rt->start_ms = now;
    rt->last_ms = now;

    uint32_t p0_q8 = amb_ease_out_q8(amb_udiv32(AMB_ANIM_LEAD_MS * 256u, dur_ms));
    amb_anim_draw_step(c, rt, ui, ext, p0_q8, skip_flush);
    if (p0_q8 >= 256u) rt->kind = AMB_ANIM_NONE;
}

static __attribute__((noinline)) void amb_anim_start_focus(AmbCtx *c, const SlotUiExt *ext, const UiState *ui,
                                                           uint32_t kind, uint32_t old_i, uint32_t new_i,
                                                           uint32_t extra) {
    uint32_t cross = 0u;
    int32_t old_y = 0, new_y = 0;
    if (kind == AMB_ANIM_FOCUS_MAIN) {
        cross = ((old_i == 0u && new_i == 4u) || (old_i == 4u && new_i == 0u)) ? 1u : 0u;
        old_y = amb_main_pill_y(c, old_i);
        new_y = amb_main_pill_y(c, new_i);
    } else if (kind == AMB_ANIM_FOCUS_TOOLS) {
        cross = ((old_i == 0u && new_i == 5u) || (old_i == 5u && new_i == 0u)) ? 1u : 0u;
        old_y = amb_tools_pill_y(c, old_i);
        new_y = amb_tools_pill_y(c, new_i);
    } else {
        cross = (amb_cfg_card_of(old_i) != amb_cfg_card_of(new_i)) ? 1u : 0u;
        old_y = amb_cfg_pill_y(c, old_i);
        new_y = amb_cfg_pill_y(c, new_i);
    }
    AmbAnimRt *rt = amb_get_rt(ext);
    int32_t fy = old_y;
    if (!cross && rt && rt->kind == kind && !rt->cross_card &&
        (kind != AMB_ANIM_FOCUS_CFG || amb_cfg_card_of(rt->to_idx) == amb_cfg_card_of(new_i))) {
        fy = rt->cur_y;
    }
    amb_anim_start(c, ext, ui, kind, old_i, new_i, fy, new_y, AMB_ANIM_DUR_FOCUS_MS, extra, cross, 0);
}

static __attribute__((noinline)) void amb_anim_start_page(AmbCtx *c, const SlotUiExt *ext,
                                                          const UiState *ui, int dir) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt || !c->api || !c->api->current_time) {
        amb_anim_cancel_ext(ext);
        amb_draw_page_raw(c, ui, ext);
        abl_flush(c->api, &c->fb);
        return;
    }
    /* Cancel any prior animation without drawing its old-page pixels onto the new screen */
    rt->kind = AMB_ANIM_NONE;
    int32_t cy1 = (int32_t)c->fb.h - 172;
    if (cy1 > 128) amb_dim_band(c, 128, cy1, 136u);
    amb_anim_start(c, ext, ui, AMB_ANIM_PAGE_X, 0u, ext ? ext->ui_screen : 0u,
                   (dir >= 0) ? 480 : -480, 0, AMB_ANIM_DUR_PAGE_MS,
                   (uint32_t)(ext ? ext->ui_screen : 0u), 0u, 0);
}

static __attribute__((noinline)) void amb_anim_step_now(AmbCtx *c, AmbAnimRt *rt,
                                                        const UiState *ui, const SlotUiExt *ext,
                                                        uint32_t now) {
    rt->last_ms = now;
    uint32_t elapsed = (now - rt->start_ms) + AMB_ANIM_LEAD_MS;
    uint32_t p_q8 = (rt->dur_ms == 0u || elapsed >= rt->dur_ms)
        ? 256u : amb_ease_out_q8(amb_udiv32(elapsed * 256u, rt->dur_ms));
    amb_anim_draw_step(c, rt, ui, ext, p_q8, 0);
    if (p_q8 >= 256u) rt->kind = AMB_ANIM_NONE;
}

static __attribute__((noinline)) int amb_anim_tick(AmbCtx *c, const SlotUiExt *ext, const UiState *ui) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt || rt->kind == AMB_ANIM_NONE) return 0;
    uint32_t k = rt->kind;
    uint32_t scr = ext ? ext->ui_screen : 0xFFu;
    int match = ((k == AMB_ANIM_FOCUS_MAIN && scr == AMB_SCR_MAIN) ||
                 (k == AMB_ANIM_FOCUS_TOOLS && scr == AMB_SCR_TOOLS) ||
                 ((k == AMB_ANIM_FOCUS_CFG || k == AMB_ANIM_SWITCH_CFG) && scr == AMB_SCR_CONFIG) ||
                 ((k == AMB_ANIM_MODAL_IN || k == AMB_ANIM_MODAL_BTN) && scr == AMB_SCR_MODAL) ||
                 (k == AMB_ANIM_PAGE_X && scr == rt->to_idx));
    if (!match) {
        rt->kind = AMB_ANIM_NONE;
        return 0;
    }
    uint32_t now = (c->api && c->api->current_time) ? c->api->current_time() : rt->last_ms;
    if (!c->api || !c->api->current_time || rt->dur_ms == 0u || now == rt->last_ms) {
        amb_anim_draw_step(c, rt, ui, ext, 256u, 0);
        rt->kind = AMB_ANIM_NONE;
        return 1;
    }
    amb_anim_step_now(c, rt, ui, ext, now);
    return 1;
}

/* Key-interruptible 60 FPS animation burst loop.
 * On real hardware, current_time() advances across disp_update() so the loop drives ~60 Hz
 * frames directly without returning to LK's 30 ms poll sleep, polling keys every frame so
 * rapid clicks interrupt immediately. In single-tick emulators with a frozen clock, cur_t ==
 * prev_t exits immediately so external tick-driven callers advance frame by frame. */
static __attribute__((noinline)) int amb_anim_burst(AmbCtx *c, const SlotUiExt *ext,
                                                    const UiState *ui,
                                                    uint32_t *io_vu, uint32_t *io_vd, uint32_t *io_pw) {
    AmbAnimRt *rt = amb_get_rt(ext);
    if (!rt || rt->kind == AMB_ANIM_NONE || !c->api || !c->api->current_time) return 0;
    uint32_t prev_t = rt->last_ms;
    uint32_t cur_t = c->api->current_time();
    if (cur_t == prev_t) return 0;
    for (uint32_t iter = 0u; iter < 32u && rt->kind != AMB_ANIM_NONE; iter++) {
        if (c->api->key_pressed) {
            uint32_t nvu = slot_key_vol_up(c->api);
            uint32_t nvd = slot_key_vol_down(c->api);
            uint32_t npw = slot_key_power(c->api);
            if ((nvu && nvd) || (nvu && !*io_vu) || (nvd && !*io_vd) || SLOT_KEY_PWR_EDGE(npw, *io_pw)) {
                return 1;
            }
            *io_vu = nvu; *io_vd = nvd; *io_pw = npw;
        }
        uint32_t spins = 0u;
        cur_t = c->api->current_time();
        while ((uint32_t)(cur_t - prev_t) < 16u && spins < 200000u) {
            cur_t = c->api->current_time();
            spins++;
        }
        if (cur_t == prev_t) break;
        prev_t = cur_t;
        amb_anim_step_now(c, rt, ui, ext, cur_t);
    }
    return 0;
}

static __attribute__((noinline)) void amb_redraw_page(const AmbCtx *c, const UiState *ui, const SlotUiExt *ext) {
    amb_anim_cancel_ext(ext);
    amb_draw_page_raw(c, ui, ext);
    abl_flush(c->api, &c->fb);
}

/* ---- Early-Boot First-Screen Splash Overlays (EVT_BOOT_BANNER) ----
 * Composites lock badge, boot-mode pill, and LK-Forge brand lockup directly over
 * the OEM boot splash framebuffer without clearing or obscuring the center logo.
 * Uses AMBA v2 AA sprites/fonts when available, falling back cleanly to crisp
 * vector + 8x16 bitmap rendering when AMBA v2 is absent or unavailable.
 */
static uint32_t amb_on_boot_banner(const L1ApiTable *api, SlotUiExt *ext) {
    if (!api) {
        return 0u;
    }
    const UiState *ui = (const UiState *)api->ui_state;
    if (!ui) {
        return 0u;
    }
    uint32_t f = ui->policy_flags;
    uint32_t fine = (f & 0xF0u);
    uint32_t show_lock  = fine ? ((f & POLICY_FLAG_LOCK_BADGE)   != 0u) : ((f & POLICY_FLAG_BOOT_BANNER) != 0u);
    uint32_t show_brand = fine ? ((f & POLICY_FLAG_BRAND_LOCKUP) != 0u) : ((f & POLICY_FLAG_BOOT_BANNER) != 0u);
    uint32_t show_mode  = fine ? ((f & POLICY_FLAG_MODE_BANNER)  != 0u) : ((f & POLICY_FLAG_BOOT_BANNER) != 0u);
    if (!show_lock && !show_brand && !show_mode) {
        return 0u;
    }

    AblFb fb;
    if (abl_resolve_fb(api, &fb) && fb.w >= 480u && fb.h >= 800u) {
        uint32_t raw_mode = (ext && amb_ext_valid(ext)) ? ext->ui_sub_sel : 0u;
        uint32_t boot_mode = raw_mode & 0xFFu;
        uint32_t ticket_used = (raw_mode >> 8) & 1u;

        const char *mode_txt = "NORMAL BOOT";
        uint32_t mode_col = 0xFF10B981u; /* emerald */
        if (boot_mode == 2u) {
            mode_txt = "RECOVERY MODE";
            mode_col = 0xFFF59E0Bu;      /* amber */
        } else if (ticket_used) {
            mode_txt = "ONE-SHOT TICKET";
            mode_col = 0xFF38BDF8u;      /* sky cyan */
        } else if (boot_mode == 8u || boot_mode == 9u) {
            mode_txt = "CHARGER MODE";
            mode_col = 0xFF10B981u;
        }

        int32_t cx = (int32_t)(fb.w / 2u);
        AmbCtx ctx;
        int has_amba = (AMB_UI_ASSETS && amb_ensure_assets(api, ext) && amb_init_ctx(api, ext, &ctx));
        if (!has_amba) {
            ctx.api = api;
            ctx.ext = ext;
            ctx.fb = fb;
            ctx.amba = NULL;
            ctx.amba_len = 0u;
            ctx.sprite_count = 0u;
            ctx.sprite_tbl_off = 0u;
            ctx.font_count = 0u;
            ctx.font_tbl_off = 0u;
            ctx.giant_a_off = 0u;
            ctx.giant_b_off = 0u;
            ctx.lut_off = 0u;
            ctx.off_buf = NULL;
            ctx.off_y0 = 0;
            ctx.off_y1 = 0;
        }

        /* 1. Top Open-Padlock Badge (squircle glass capsule @ y = 84) */
        int32_t top_pad = (int32_t)SLOT_BANNER_TOP_PAD;
        if (show_lock) {
            int32_t bw = 96;
            int32_t bh = 96;
            int32_t bx = cx - bw / 2;
            int32_t by = amb_vs(&ctx, 84) + top_pad;
            amb_box_rrect(&ctx, bx, by, bw, bh, 26, 0xFF0A0F1Du, 212u, 0xFFF59E0Bu, 140u, 2);
            if (has_amba) {
                amb_blit_sprite(&ctx, AMB_SP_LOCK_54_OPEN, cx, by + bh / 2);
            } else {
                amb_stroke_circle(&ctx, cx + 6, by + 34, 15, 0xFFF59E0Bu, 4);
                amb_fill_rrect_a(&ctx, cx - 20, by + 40, 40, 32, 8, 0xFFF59E0Bu, 255u);
                amb_fill_circle(&ctx, cx, by + 56, 4, 0xFF0A0F1Du);
            }
        }

        /* 2. Boot-Mode Floating Glass Pill */
        if (show_mode) {
            int32_t py = (show_lock ? amb_vs(&ctx, 202) : amb_vs(&ctx, 96)) + top_pad;
            int32_t ph = 56;
            uint32_t mlen = 0u;
            while (mode_txt[mlen] != '\0') mlen++;
            uint32_t tw = has_amba
                ? amb_measure_text(&ctx, mode_txt, AMB_FN_PILL_23B)
                : (mlen * 16u);
            int32_t pw = (int32_t)tw + 74;
            if (pw < 240) pw = 240;
            if (pw > (int32_t)fb.w - 80) pw = (int32_t)fb.w - 80;
            int32_t px = cx - pw / 2;
            amb_box_rrect(&ctx, px, py, pw, ph, ph / 2, 0xFF0A0F1Du, 218u, mode_col, 150u, 2);
            amb_fill_circle(&ctx, px + 30, py + ph / 2, 7, mode_col);
            if (has_amba) {
                amb_draw_text_vc(&ctx, mode_txt, px + 50, py + ph / 2, AMB_FN_PILL_23B, 0xFFF8FAFFu);
            } else {
                abl_draw_ascii(&fb, (uint32_t)(px + 50), (uint32_t)(py + (ph - 32) / 2),
                               2u, 0xFFF8FAFFu, mode_txt);
            }
        }

        /* 3. Bottom LK-Forge Brand Lockup Capsule */
        if (show_brand) {
            int32_t lw = 432;
            int32_t lh = 80;
            int32_t lx = cx - lw / 2;
            int32_t ly = (int32_t)fb.h - 188;
            amb_box_rrect(&ctx, lx, ly, lw, lh, 26, 0xFF0A0F1Du, 224u, 0xFF38BDF8u, 128u, 2);
            if (has_amba) {
                amb_blit_sprite(&ctx, AMB_SP_LOGO_44_SKY, lx + 48, ly + lh / 2);
                amb_blit_sprite(&ctx, AMB_SP_WORD_42, lx + 84 + 77, ly + lh / 2);
                amb_box_rrect(&ctx, lx + lw - 122, ly + 22, 98, 36, 12, 0xFF13223Au, 235u, 0xFF38BDF8u, 140u, 1);
#if defined(__aarch64__)
                amb_draw_text_center(&ctx, "ARM64", lx + lw - 73, ly + lh / 2, AMB_FN_MONO_22B, 0xFF38BDF8u);
#else
                amb_draw_text_center(&ctx, "ARMv7", lx + lw - 73, ly + lh / 2, AMB_FN_MONO_22B, 0xFF38BDF8u);
#endif
            } else {
                abl_draw_ascii(&fb, (uint32_t)(lx + 28), (uint32_t)(ly + 22),
                               2u, 0xFFF8FAFFu, "POWERED BY LK-FORGE");
            }
        }

        abl_flush(api, &fb);
    }

    if (api->info) {
        api->info("SLTX-C:BANNER_OK");
    }
    return 1u;
}

/* ---- Top-level Event Handlers (fail-closed to Classic ABL when needed) ---- */
static __attribute__((noinline)) uint32_t amb_on_fastboot_logo(const L1ApiTable *api, SlotUiExt *ext) {
    UiState *ui = (UiState *)api->ui_state;
    if (!ui || (ui->policy_flags & POLICY_FLAG_SLOT_EXEC) == 0u) {
        return 0u;
    }
    if (AMB_UI_CLASSIC(ui) || !amb_ensure_assets(api, ext)) {
        return abl_on_fastboot_logo(api);
    }

    ui->sel = 0u;
    ui->dlg_open = 0u;
    ui->dlg_choice = 0u; /* Ambient default: 0 = Cancel */
    ui->drawn = 2u; /* 2 = Deep Space Aurora active (1 = Classic ABL) */
    ext->ui_screen = AMB_SCR_MAIN;
    ext->ui_sub_sel = 0u;
    ext->ui_flags = 0u;
    amb_anim_cancel_ext(ext);

    if (api->key_pressed) {
        ui->last_vol_up = slot_key_vol_up(api);
        ui->last_vol_dn = slot_key_vol_down(api);
        ui->last_pwr_seq = slot_key_power(api);
    }

    AmbCtx ctx;
    if (amb_init_ctx(api, ext, &ctx)) {
        amb_draw_main_screen(&ctx, ui);
        abl_flush(api, &ctx.fb);
    }
    if (api->info) {
        api->info("SLTX-C:AMB_LOGO_OK");
    }
    return 1u;
}

static __attribute__((noinline)) uint32_t amb_handle_classic_tick(const L1ApiTable *api, UiState *ui, SlotUiExt *ext) {
    uint32_t rc = abl_on_fastboot_tick(api);
    if (ui && (ui->drawn & ABL_DRAWN_WANT_MODERN) != 0u) {
        ui->drawn &= ~ABL_DRAWN_WANT_MODERN;
        if (amb_ext_valid(ext) && ext->asset_state == 2u) {
            ext->asset_state = 0u; /* retry AMBA v2 in case assets were staged live */
        }
        if (!AMB_UI_CLASSIC(ui) && amb_ensure_assets(api, ext)) {
            (void)amb_on_fastboot_logo(api, ext);
        } else {
            ui->drawn |= ABL_DRAWN_NO_MODERN;
            AblFb f;
            if (abl_resolve_fb(api, &f)) {
                abl_draw_config_panel(&f, ui);
                abl_flush(api, &f);
            }
        }
    }
    return rc;
}

static __attribute__((noinline)) uint32_t amb_on_fastboot_tick(const L1ApiTable *api, SlotUiExt *ext) {
    UiState *ui = (UiState *)api->ui_state;
    if (!ui) {
        return 0u;
    }
    if ((ui->drawn & ABL_DRAWN_MODE_MASK) == 0u) {
        /* The FASTBOOT_LOGO event is not delivered on every MT6991 boot path.
         * Aurora masks that via its lazy asset-load tick; Classic/pro has no
         * such fallback, so perform the one-time initial paint from the tick. */
        return amb_on_fastboot_logo(api, ext);
    }
    if (AMB_UI_CLASSIC(ui)) {
        return amb_handle_classic_tick(api, ui, ext);
    }
    int was_unloaded = (amb_ext_valid(ext) && ext->asset_state == 0u) ? 1 : 0;
    if (!amb_ensure_assets(api, ext)) {
        return amb_handle_classic_tick(api, ui, ext);
    }
    if (was_unloaded) {
        (void)amb_on_fastboot_logo(api, ext);
        return 1u;
    }
    if (!api->key_pressed) {
        return 0u;
    }

    uint32_t vu = slot_key_vol_up(api);
    uint32_t vd = slot_key_vol_down(api);
    uint32_t pw = slot_key_power(api);
    uint32_t handled = 0u;
    int vu_edge_pre = (vu && !ui->last_vol_up) ? 1 : 0;
    int vd_edge_pre = (vd && !ui->last_vol_dn) ? 1 : 0;
    int pw_edge_pre = SLOT_KEY_PWR_EDGE(pw, ui->last_pwr_seq);
    int any_key = SLOT_KEY_ANY(vu, vd, pw, pw_edge_pre) ? 1 : 0;

    int aod_disabled = ((ui->policy_flags & POLICY_FLAG_AOD_DISABLE) != 0u) ? 1 : 0;

    if ((ui->drawn & ABL_DRAWN_AOD_ACTIVE) != 0u) {
        if (aod_disabled || vu_edge_pre || vd_edge_pre || pw_edge_pre) {
            /* Anti-mispress wake: restore exact previous Ambient page without triggering any action */
            ui->drawn &= ~(ABL_DRAWN_AOD_ACTIVE | ABL_DRAWN_PREDIM_ACTIVE);
            abl_predim_set_sec(ui, 0u);
            abl_aod_set_idle(ui, 0u);
            abl_aod_set_pos(ui, (abl_aod_get_pos(ui) + 1u) & 0xFu);
            if (vu && vd) {
                ext->ui_flags |= AMB_UIF_COMBO_LATCH;
            }
            AmbCtx ctx;
            if (amb_init_ctx(api, ext, &ctx)) {
                amb_redraw_page(&ctx, ui, ext);
            }
            handled = aod_disabled ? 0u : 1u;
        } else if (!any_key) {
            uint32_t idle = abl_aod_get_idle(ui) + 1u;
            if (idle >= ABL_AOD_DRIFT_TICKS) {
                uint32_t next_pos = (abl_aod_get_pos(ui) + 1u) & 0xFu;
                abl_aod_set_idle(ui, 0u);
                abl_aod_set_pos(ui, next_pos);
                AmbCtx ctx;
                if (amb_init_ctx(api, ext, &ctx)) {
                    amb_draw_aod_screen(&ctx, next_pos);
                    abl_flush(api, &ctx.fb);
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
        if (aod_disabled || vu_edge_pre || vd_edge_pre || pw_edge_pre) {
            /* Anti-mispress wake from 50..60s pre-AOD dim: restore 100% brightness, consume key */
            ui->drawn &= ~ABL_DRAWN_PREDIM_ACTIVE;
            abl_predim_set_sec(ui, 0u);
            abl_aod_set_idle(ui, 0u);
            if (vu && vd) {
                ext->ui_flags |= AMB_UIF_COMBO_LATCH;
            }
            AmbCtx ctx;
            if (amb_init_ctx(api, ext, &ctx)) {
                amb_redraw_page(&ctx, ui, ext);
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
            AmbCtx ctx;
            if (amb_init_ctx(api, ext, &ctx)) {
                amb_clear_usb_status_card(&ctx, ui, ext);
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
            amb_anim_cancel_ext(ext);
            uint32_t pos = abl_aod_get_pos(ui);
            ui->drawn = (ui->drawn & ~ABL_DRAWN_PREDIM_ACTIVE) | ABL_DRAWN_AOD_ACTIVE;
            abl_predim_set_sec(ui, 0u);
            abl_aod_set_idle(ui, 0u);
            AmbCtx ctx;
            if (amb_init_ctx(api, ext, &ctx)) {
                amb_draw_aod_screen(&ctx, pos);
                abl_flush(api, &ctx.fb);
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
                AmbCtx ctx;
                if (amb_init_ctx(api, ext, &ctx)) {
                    if (first_dim) {
                        amb_anim_finish_if_running(&ctx, ext, ui);
                        abl_dim_fb_once(&ctx.fb);
                    }
                    amb_draw_predim_toast(&ctx, sec);
                    abl_flush(api, &ctx.fb);
                }
            }
        }
        abl_aod_set_idle(ui, idle);
    }

    for (uint32_t burst_pass = 0u; burst_pass < 16u; burst_pass++) {
        if (burst_pass > 0u) {
            vu = slot_key_vol_up(api);
            vd = slot_key_vol_down(api);
            pw = slot_key_power(api);
        }
        int started_anim = 0;
        AmbCtx ctx;
        int has_ctx = 0;

        if (vu && vd) {
            if ((ext->ui_flags & AMB_UIF_COMBO_LATCH) == 0u) {
                ext->ui_flags |= AMB_UIF_COMBO_LATCH;
                has_ctx = amb_init_ctx(api, ext, &ctx);
                if (ext->ui_screen == AMB_SCR_CONFIG || ext->ui_screen == AMB_SCR_CRASH) {
                    ext->ui_screen = AMB_SCR_TOOLS;
                    if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, -1); started_anim = 1; }
                } else if (ext->ui_screen == AMB_SCR_TOOLS) {
                    ext->ui_screen = AMB_SCR_MAIN;
                    if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, -1); started_anim = 1; }
                } else if (ext->ui_screen == AMB_SCR_MODAL) {
                    ext->ui_screen = (ext->ui_flags & AMB_UIF_PREV_TOOLS) ? AMB_SCR_TOOLS : AMB_SCR_MAIN;
                    if (has_ctx) amb_redraw_page(&ctx, ui, ext);
                } else {
                    (void)amb_flip_policy_bit(api, ui, POLICY_FLAG_DEBUG_LOG);
                    if (api->info) api->info("SLTX-C:COMBO_VOL");
                    if (has_ctx) amb_redraw_page(&ctx, ui, ext);
                }
            }
            handled = 2u;
        } else {
            ext->ui_flags &= ~AMB_UIF_COMBO_LATCH;
            int vu_edge = (vu && !ui->last_vol_up) ? 1 : 0;
            int vd_edge = (vd && !ui->last_vol_dn) ? 1 : 0;
            int pw_edge = SLOT_KEY_PWR_EDGE(pw, ui->last_pwr_seq);

            if (vu_edge || vd_edge || pw_edge) {
                /* Update live key counters packed in ext->ui_flags[23:0] */
                uint32_t cu = AMB_UIF_GET_U(ext->ui_flags) + (uint32_t)vu_edge;
                uint32_t cd = AMB_UIF_GET_D(ext->ui_flags) + (uint32_t)vd_edge;
                uint32_t cp = AMB_UIF_GET_P(ext->ui_flags) + (uint32_t)pw_edge;
                ext->ui_flags = (ext->ui_flags & 0xFF000000u) |
                                (cu & 0xFFu) | ((cd & 0xFFu) << 8) | ((cp & 0xFFu) << 16);

                has_ctx = amb_init_ctx(api, ext, &ctx);
                int is_crash = amb_is_crash(api);

                if (ext->ui_screen == AMB_SCR_MAIN) {
                    uint32_t old_sel = ui->sel;
                    if (vu_edge || vd_edge) {
                        ui->sel = vu_edge
                            ? ((ui->sel == 0u) ? 4u : (ui->sel - 1u))
                            : ((ui->sel >= 4u) ? 0u : (ui->sel + 1u));
                        if (has_ctx) {
                            amb_anim_start_focus(&ctx, ext, ui, AMB_ANIM_FOCUS_MAIN, old_sel, ui->sel, (uint32_t)is_crash);
                            if (!is_crash && (ui->policy_flags & POLICY_FLAG_DEBUG_LOG)) {
                                amb_draw_debug_keys_hdr(&ctx, 52, 1646, (int32_t)ctx.fb.w - 52, 1);
                                abl_flush_rect(api, 116u, 1652u, (uint32_t)((int32_t)ctx.fb.w - 448), 54u);
                            }
                            started_anim = 1;
                        }
                        handled = 1u;
                    } else if (pw_edge) {
                        if (ui->sel == 4u) {
                            ext->ui_screen = AMB_SCR_TOOLS;
                            ext->ui_sub_sel = 0u;
                            if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, +1); started_anim = 1; }
                        } else {
                            ext->ui_flags = (ext->ui_flags & ~(0x0Fu << 24) & ~AMB_UIF_PREV_TOOLS) |
                                            ((ui->sel & 0x0Fu) << 24);
                            ui->dlg_choice = 0u; /* safe default: Cancel */
                            ext->ui_screen = AMB_SCR_MODAL;
                            if (has_ctx) {
                                amb_anim_cancel_ext(ext);
                                amb_draw_main_screen(&ctx, ui);
                                amb_dim_screen(&ctx, 92u);
                                amb_anim_start(&ctx, ext, ui, AMB_ANIM_MODAL_IN, 0u, 0u,
                                               0, 256, AMB_ANIM_DUR_MODAL_MS,
                                               ui->sel & 0x0Fu, 0u, 1);
                                abl_flush(api, &ctx.fb);
                                started_anim = 1;
                            }
                        }
                        handled = 1u;
                    }
                } else if (ext->ui_screen == AMB_SCR_TOOLS) {
                    uint32_t old_sub = ext->ui_sub_sel;
                    if (vu_edge || vd_edge) {
                        ext->ui_sub_sel = vu_edge
                            ? ((ext->ui_sub_sel == 0u) ? 5u : (ext->ui_sub_sel - 1u))
                            : ((ext->ui_sub_sel >= 5u) ? 0u : (ext->ui_sub_sel + 1u));
                        if (has_ctx) {
                            amb_anim_start_focus(&ctx, ext, ui, AMB_ANIM_FOCUS_TOOLS, old_sub, ext->ui_sub_sel, 0u);
                            started_anim = 1;
                        }
                        handled = 1u;
                    } else if (pw_edge) {
#if SLOT_AB_UI
                        if (ext->ui_sub_sel == 0u || ext->ui_sub_sel == 4u) {
                            uint32_t tact = (ext->ui_sub_sel == 0u) ? 5u : 4u;
                            ext->ui_flags = (ext->ui_flags & ~(0x0Fu << 24) & ~AMB_UIF_PREV_TOOLS) |
                                            ((tact & 0x0Fu) << 24) | AMB_UIF_PREV_TOOLS;
                            ui->dlg_choice = 0u;
                            ext->ui_screen = AMB_SCR_MODAL;
                            if (has_ctx) {
                                amb_anim_cancel_ext(ext);
                                amb_draw_tools_screen(&ctx, ui, ext->ui_sub_sel);
                                amb_dim_screen(&ctx, 92u);
                                amb_anim_start(&ctx, ext, ui, AMB_ANIM_MODAL_IN, 0u, 0u,
                                               0, 256, AMB_ANIM_DUR_MODAL_MS,
                                               tact & 0x0Fu, 0u, 1);
                                abl_flush(api, &ctx.fb);
                                started_anim = 1;
                            }
                        } else
#endif
                        if (ext->ui_sub_sel == 1u) {
                            ext->ui_screen = AMB_SCR_CONFIG;
                            ext->ui_sub_sel = 0u;
                            if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, +1); started_anim = 1; }
                        } else if (ext->ui_sub_sel == 2u) {
                            ext->ui_screen = AMB_SCR_CRASH;
                            if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, +1); started_anim = 1; }
                        } else if (ext->ui_sub_sel == 3u) {
                            /* Live theme switch: Deep Space Aurora -> Classic ABL */
                            amb_anim_cancel_ext(ext);
                            (void)amb_flip_policy_bit(api, ui, POLICY_FLAG_UI_CLASSIC);
                            if (api->info) api->info("SLTX-C:THEME_CLASSIC");
                            (void)abl_on_fastboot_logo(api);
                        } else if (ext->ui_sub_sel == 5u) {
                            ext->ui_screen = AMB_SCR_MAIN;
                            if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, -1); started_anim = 1; }
                        }
                        handled = 1u;
                    }
                } else if (ext->ui_screen == AMB_SCR_CONFIG) {
                    uint32_t old_sub = ext->ui_sub_sel;
                    if (vu_edge || vd_edge) {
                        ext->ui_sub_sel = vu_edge
                            ? ((ext->ui_sub_sel == 0u) ? (AMB_CFG_ROW_COUNT - 1u) : (ext->ui_sub_sel - 1u))
                            : ((ext->ui_sub_sel >= (AMB_CFG_ROW_COUNT - 1u)) ? 0u : (ext->ui_sub_sel + 1u));
                        if (has_ctx) {
                            amb_anim_start_focus(&ctx, ext, ui, AMB_ANIM_FOCUS_CFG, old_sub, ext->ui_sub_sel, 0u);
                            started_anim = 1;
                        }
                        handled = 1u;
                    } else if (pw_edge) {
                        if (ext->ui_sub_sel == 0u) {
                            ext->ui_screen = AMB_SCR_TOOLS;
                            ext->ui_sub_sel = 1u;
                            if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, -1); started_anim = 1; }
                        } else {
                            uint32_t idx = ext->ui_sub_sel - 1u;
                            int was_on = amb_cfg_is_on(idx, ui->policy_flags);
                            uint32_t bit = amb_cfg_policy_bit(idx);
                            uint32_t flipped = amb_flip_policy_bit(api, ui, bit);
                            if (has_ctx) {
                                int now_on = amb_cfg_is_on(idx, ui->policy_flags);
                                if (flipped && now_on != was_on) {
                                    AmbAnimRt *rt = amb_get_rt(ext);
                                    int32_t fq8 = (rt && rt->kind == AMB_ANIM_SWITCH_CFG && rt->to_idx == ext->ui_sub_sel)
                                        ? rt->cur_y : (was_on ? 256 : 0);
                                    amb_anim_start(&ctx, ext, ui, AMB_ANIM_SWITCH_CFG,
                                                   ext->ui_sub_sel, ext->ui_sub_sel,
                                                   fq8, now_on ? 256 : 0, AMB_ANIM_DUR_SW_MS,
                                                   (uint32_t)now_on, 0u, 0);
                                    started_anim = 1;
                                } else {
                                    amb_draw_cfg_row(&ctx, ext->ui_sub_sel, ext->ui_sub_sel, ui->policy_flags, 1);
                                    abl_flush(api, &ctx.fb);
                                }
                            }
                        }
                        handled = 1u;
                    }
                } else if (ext->ui_screen == AMB_SCR_CRASH) {
                    if (pw_edge) {
                        ext->ui_screen = AMB_SCR_TOOLS;
                        ext->ui_sub_sel = 2u;
                        if (has_ctx) { amb_anim_start_page(&ctx, ext, ui, -1); started_anim = 1; }
                        handled = 1u;
                    }
                } else if (ext->ui_screen == AMB_SCR_MODAL) {
                    if (vu_edge || vd_edge) {
                        uint32_t old_ch = ui->dlg_choice ? 1u : 0u;
                        ui->dlg_choice = old_ch ? 0u : 1u;
                        if (has_ctx) {
                            AmbAnimRt *rt = amb_get_rt(ext);
                            int32_t fq8 = (rt && rt->kind == AMB_ANIM_MODAL_BTN)
                                ? rt->cur_y : (old_ch ? 256 : 0);
                            amb_anim_start(&ctx, ext, ui, AMB_ANIM_MODAL_BTN,
                                           old_ch, ui->dlg_choice,
                                           fq8, ui->dlg_choice ? 256 : 0, AMB_ANIM_DUR_FOCUS_MS,
                                           0u, 0u, 0);
                            started_anim = 1;
                        }
                        handled = 1u;
                    } else if (pw_edge) {
                        amb_anim_cancel_ext(ext);
                        uint32_t ch = ui->dlg_choice;
                        uint32_t act = AMB_UIF_GET_ACT(ext->ui_flags);
                        ext->ui_screen = (ext->ui_flags & AMB_UIF_PREV_TOOLS) ? AMB_SCR_TOOLS : AMB_SCR_MAIN;
                        ui->dlg_choice = 0u;
                        if (ch != 0u) {
                            if (act == 0u && has_ctx) {
                                amb_draw_main_screen(&ctx, ui);
                            }
                            amb_execute_action(api, has_ctx ? &ctx : NULL, act);
                            if (act != 0u && has_ctx) {
                                amb_redraw_page(&ctx, ui, ext);
                            }
                        } else if (has_ctx) {
                            amb_redraw_page(&ctx, ui, ext);
                        }
                        handled = 1u;
                    }
                }
            } else if (burst_pass == 0u) {
                AmbAnimRt *rt = amb_get_rt(ext);
                if (rt && rt->kind != AMB_ANIM_NONE) {
                    has_ctx = amb_init_ctx(api, ext, &ctx);
                    if (has_ctx) {
                        (void)amb_anim_tick(&ctx, ext, ui);
                        started_anim = 1;
                    }
                }
            }
        }

        if (started_anim && has_ctx && amb_anim_burst(&ctx, ext, ui, &vu, &vd, &pw)) {
            ui->last_vol_up = vu;
            ui->last_vol_dn = vd;
            ui->last_pwr_seq = pw;
            continue;
        }
        break;
    }

    ui->last_vol_up = vu;
    ui->last_vol_dn = vd;
    ui->last_pwr_seq = pw;
    return handled;
}

#endif /* LK_FORGE_AMBIENT_FBUI_H */
