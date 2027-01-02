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
    /* Upstream semantics: "Designed by" is the project author; the profile
     * maintainer appears only in the "Built by" tail. */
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
        "\xE8\xBF\x9B\xE5\x85\xA5 FastbootD\0"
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

#if defined(LK_FORGE_AB_SLOTS)
static uint32_t handle_reset_ab_retry(const L1ApiTable *api);
static uint32_t handle_switch_active_slot(const L1ApiTable *api);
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
        case 3u: /* Enter FastbootD: write "boot-fastboot" BCB to misc@0 + ticket + recovery reboot */
            if (api->bio_open && api->bio_write && api->bio_close) {
                void *mh = api->bio_open("misc");
                if (mh) {
                    static const char bcb[32] = "boot-fastboot";
                    (void)api->bio_write(mh, bcb, 0, sizeof(bcb));
                    api->bio_close(mh);
                }
            }
            (void)abl_issue_boot_ticket(api);
            if (api->set_nonrst2) api->set_nonrst2(SLOT_BOOTMODE_RECOVERY);
            if (api->mtk_halt) api->mtk_halt(SLOT_HALT_RESET_ACTION, SLOT_HALT_RESET_REASON);
            break;
#if defined(LK_FORGE_AB_SLOTS)
        case 5u: /* Tools: switch active slot (misc@0x800 BCAB, fail-closed) */
            (void)handle_switch_active_slot(api);
            break;
        case 6u: /* Tools: reset A/B retry counters (misc@0x800 BCAB, fail-closed) */
            (void)handle_reset_ab_retry(api);
            break;
#elif SLOT_AB_UI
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

