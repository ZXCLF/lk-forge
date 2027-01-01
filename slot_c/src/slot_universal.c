/*
 * slot_c/src/slot_universal.c -- Single-source cross-architecture (ARM64 + ARMv7) SLTX module.
 *
 * Compiles cleanly to BOTH `aarch64-none-elf` and `armv7a-none-eabihf` flat PIC binaries
 * with zero writable .data/.bss inside the RO+X arena and zero hardcoded LK addresses.
 *
 * Implemented events:
 *   - EVT_LEGACY_STG1 (0):    emits architecture-aware alive tag via api->info().
 *   - EVT_EARLY_INIT (1):     validates API/UiState, resets drawn state, emits init tag.
 *   - EVT_FASTBOOT_LOGO (2):  takes over logo (returns 1) when UiState POLICY_FLAG_SLOT_EXEC
 *                             is active, or returns 0 to fall back to stock logo.
 *   - EVT_FASTBOOT_TICK (3):  non-blocking volume-key edge poll updating UiState->sel and
 *                             detecting dual-volume combo without busy-looping.
 *   - EVT_BOOT_BANNER (4):    emits boot banner tag when POLICY_FLAG_MODE_BANNER or
 *                             POLICY_FLAG_BOOT_BANNER is enabled.
 *   - EVT_FASTBOOT_BOOT (5):  validates full 8-byte "ANDROID!" boot.img OR PE/COFF "MZ"+"PE\0\0"
 *                             .efi payload. With SLOT_RAMBOOT and a valid L1ApiExtV2 it stages into
 *                             mblock, synthesizes AVB0/AVBf for bare images and redirects boot*
 *                             bdev reads + AvbOps preload (MT6991 route); otherwise it copies to a
 *                             memalign buffer. Fails closed on error; .efi is rejected (no UEFI).
 *   - EVT_ISSUE_TICKET (6):   read-verify-increment-write one-shot boot_ticket in POLICY page
 *                             (work slot @ 0x7F0000) with fail-closed IEEE CRC32 check.
 *   - EVT_REMOTE_CMD (7):     host USB remote toolkit:
 *       1 (PING)            -> "REMOTE:PONG_A64" / "REMOTE:PONG_A32"
 *       2 (RESET_AB_RETRY)  -> verifies misc@0x800 BCAB magic + CRC32, restores tries=7/7, writes back
 *       3 (STATUS)          -> "REMOTE:STATUS_A64" / "REMOTE:STATUS_A32"
 *       >= 0x100 (EXPDB)    -> bounds-checked 64 B page read from expdb 2 MiB tail ring
 */
#include "lk_l1_api.h"
#include "abl_fbui.h"
#include "ambient_fbui.h"
#include "slot_ramboot.h"
#include "fb_boot.h"

#define FBBOOT_MAX_SIZE (128u * 1024u * 1024u)

#if defined(__arm__)
/* Minimal freestanding ARMv7 RTABI soft-math helpers emitted by clang -Oz. */
uint64_t __aeabi_llsl(uint64_t v, int32_t s) {
    uint32_t lo = (uint32_t)v;
    uint32_t hi = (uint32_t)(v >> 32);
    uint32_t sh = (uint32_t)s & 63u;
    if (sh == 0u) return v;
    if (sh >= 32u) {
        hi = lo << (sh - 32u);
        lo = 0u;
    } else {
        hi = (hi << sh) | (lo >> (32u - sh));
        lo <<= sh;
    }
    return ((uint64_t)hi << 32) | (uint64_t)lo;
}

uint64_t __aeabi_llsr(uint64_t v, int32_t s) {
    uint32_t lo = (uint32_t)v;
    uint32_t hi = (uint32_t)(v >> 32);
    uint32_t sh = (uint32_t)s & 63u;
    if (sh == 0u) return v;
    if (sh >= 32u) {
        lo = hi >> (sh - 32u);
        hi = 0u;
    } else {
        lo = (lo >> sh) | (hi << (32u - sh));
        hi >>= sh;
    }
    return ((uint64_t)hi << 32) | (uint64_t)lo;
}

uint64_t __aeabi_uidivmod(uint32_t n, uint32_t d) {
    if (d == 0u) return 0u;
    uint32_t q = 0u;
    uint32_t r = 0u;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> (uint32_t)i) & 1u);
        if (r >= d) {
            r -= d;
            q |= (1u << (uint32_t)i);
        }
    }
    return ((uint64_t)r << 32) | (uint64_t)q;
}

uint32_t __aeabi_uidiv(uint32_t n, uint32_t d) {
    return (uint32_t)__aeabi_uidivmod(n, d);
}

int32_t __aeabi_idiv(int32_t n, int32_t d) {
    if (d == 0) return 0;
    int neg = ((n ^ d) < 0) ? 1 : 0;
    uint32_t un = (n < 0) ? (0u - (uint32_t)n) : (uint32_t)n;
    uint32_t ud = (d < 0) ? (0u - (uint32_t)d) : (uint32_t)d;
    uint32_t q = __aeabi_uidiv(un, ud);
    return neg ? (int32_t)(0u - q) : (int32_t)q;
}
#endif

static __attribute__((unused)) void byte_copy(uint8_t *dst, const uint8_t *src, size_t n) {
    for (size_t i = 0; i < n; i++) {
        dst[i] = src[i];
    }
}

static uint32_t read_le32(const uint8_t *p) {
    return ((uint32_t)p[0]) |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static void write_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static uint32_t ieee_crc32(const uint8_t *data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint32_t)data[i];
        for (int b = 0; b < 8; b++) {
            uint32_t mask = (uint32_t)(-(int32_t)(crc & 1u));
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return ~crc;
}

static int api_magic_valid(const L1ApiTable *api) {
    return api != NULL && (api->magic & LK_API_MAGIC_NATIVE_MASK) == LK_API_MAGIC_NATIVE;
}

static void fail_reason(const L1ApiTable *api, const char *reason) {
    if (api && api->fastboot_fail) {
        api->fastboot_fail(reason);
    }
}

static uint32_t handle_early_init(const L1ApiTable *api) {
    UiState *ui = (UiState *)api->ui_state;
    if (ui) {
        ui->drawn = 0u;
    }
    if (api->info) {
        api->info("SLTX-C:EARLY_INIT");
    }
    return 1u;
}

static uint32_t handle_fastboot_logo(const L1ApiTable *api, uintptr_t arg) {
    return amb_on_fastboot_logo(api, (SlotUiExt *)arg);
}

static uint32_t handle_fastboot_tick(const L1ApiTable *api, uintptr_t arg) {
    return amb_on_fastboot_tick(api, (SlotUiExt *)arg);
}

static uint32_t handle_boot_banner(const L1ApiTable *api, uintptr_t arg) {
    return amb_on_boot_banner(api, (SlotUiExt *)arg);
}

static __attribute__((unused)) uint32_t handle_fastboot_boot(const L1ApiTable *api, const FastbootBootArgs *args) {
    if (!args || !args->dl_base || args->dl_size < 0x100u || args->dl_size > FBBOOT_MAX_SIZE) {
        fail_reason(api, "c-slot:bad-args");
        return 0u;
    }
    const uint8_t *src = (const uint8_t *)args->dl_base;
    int is_android = (args->dl_size >= 0x1000u &&
                      read_le32(src) == 0x52444E41u &&       /* "ANDR" */
                      read_le32(src + 4u) == 0x2144494Fu);   /* "OID!" */
    int is_efi = 0;
    if (!is_android && src[0] == (uint8_t)'M' && src[1] == (uint8_t)'Z') {
        uint32_t pe_off = read_le32(src + 0x3Cu);
        if (pe_off >= 0x40u && pe_off <= (uint32_t)args->dl_size - 4u &&
            read_le32(src + pe_off) == 0x00004550u) {        /* "PE\0\0" */
            is_efi = 1;
        }
    }
    if (!is_android && !is_efi) {
        fail_reason(api, "c-slot:bad-magic");
        return 0u;
    }
#if SLOT_RAMBOOT && defined(__aarch64__)
    if (is_android && args->magic == FBBOOT_ARGS_MAGIC && args->ext != 0u) {
        const L1ApiExtV2 *ext = (const L1ApiExtV2 *)args->ext;
        if (ext->ext_magic == LK_L1_API_EXT_MAGIC &&
            ext->size >= (uint32_t)sizeof(L1ApiExtV2)) {
            return slot_rb_handle(api, args, src, (uint32_t)args->dl_size, is_efi);
        }
        fail_reason(api, "c-slot:bad-ext");
        return 0u;
    }
#endif
#if defined(__arm__)
    /* On ARMv7 LK1 (e.g. MT6768), LK heap is ~3.4 MiB while the fastboot download
     * buffer (0x4E000000, 128 MiB) is static and disjoint from kernel/ramdisk/mblock.
     * Validate the Android boot header in-place; Mirror serves it virtually via RAM hook. */
    if (!is_android) {
        fail_reason(api, "c-slot:efi-unsupported-a32");
        return 0u;
    }
    uint32_t page_sz = read_le32(src + 0x24u);
    if (page_sz < 0x800u || page_sz > 0x4000u || (page_sz & (page_sz - 1u)) != 0u) {
        fail_reason(api, "c-slot:bad-pagesz");
        return 0u;
    }
    slot_draw_handoff_screen(api, LK_HANDOFF_RAM_BOOT, (uint32_t)args->dl_size, 1u);
    slot_draw_handoff_screen(api, LK_HANDOFF_RAM_BOOT, (uint32_t)args->dl_size, 2u);
    if (api->info) {
        api->info("C-SLOT:FBBOOT_OK");
    }
    return 1u;
#else
#if SLOT_RAMBOOT && defined(__aarch64__)
    /* MT6991 UEFI/EFI1 handover stays fail-closed until the board layout is settled. */
    if (is_efi) {
        fail_reason(api, "c-slot:efi-unsupported");
        return 0u;
    }
#endif
    if (!api->memalign) {
        fail_reason(api, "c-slot:no-memalign");
        return 0u;
    }
    uint32_t ho_kind = is_android ? LK_HANDOFF_RAM_BOOT : LK_HANDOFF_UEFI;
    slot_draw_handoff_screen(api, ho_kind, (uint32_t)args->dl_size, 1u);
    uint8_t *buf = (uint8_t *)api->memalign(0x1000u, (size_t)args->dl_size);
    if (!buf) {
        fail_reason(api, "c-slot:oom");
        return 0u;
    }
    byte_copy(buf, src, (size_t)args->dl_size);
    slot_draw_handoff_screen(api, ho_kind, (uint32_t)args->dl_size, 2u);
    if (api->info) {
        api->info(is_android ? "C-SLOT:FBBOOT_OK" : "C-SLOT:FBBOOT_EFI_OK");
    }
    return 1u;
#endif
}

/* Fail-closed read-verify-increment-write of POLICY.boot_ticket at work_slot@0x7F0000 */
static uint32_t handle_issue_ticket(const L1ApiTable *api, uintptr_t arg) {
    if (!api->bio_open || !api->bio_read || !api->bio_write || !api->bio_close) {
        return 0u;
    }
    const char *part = arg ? (const char *)arg : SLOT_DEFAULT_WORK_PART;
    uint8_t buf[32];
    void *h = api->bio_open(part);
    if (!h) {
        return 0u;
    }
    if (api->bio_read(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf)) != (intptr_t)sizeof(buf)) {
        api->bio_close(h);
        return 0u;
    }
    if (read_le32(buf + 0u) != POLICY_MAGIC_LE ||
        read_le32(buf + 4u) != POLICY_VERSION_V1 ||
        read_le32(buf + 28u) != ieee_crc32(buf, 28u)) {
        api->bio_close(h);
        return 0u; /* fail-closed on invalid or corrupted POLICY page */
    }
    uint32_t ticket = read_le32(buf + 16u);
    if (ticket < POLICY_MAX_TICKET) {
        ticket += 1u;
    }
    write_le32(buf + 16u, ticket);
    write_le32(buf + 28u, ieee_crc32(buf, 28u));
    intptr_t wr = api->bio_write(h, buf, (int64_t)POLICY_DEFAULT_OFF, sizeof(buf));
    api->bio_close(h);
    if (wr == (intptr_t)sizeof(buf) && api->info) {
        api->info("C-SLOT:TICKET_OK");
    }
    return (wr == (intptr_t)sizeof(buf)) ? 1u : 0u;
}

/* Restore Android A/B boot_ctrl tries_remaining=7 on both slots in misc@0x800 (BCAB) */
static uint32_t handle_reset_ab_retry(const L1ApiTable *api) {
    if (!api->bio_open || !api->bio_read || !api->bio_write || !api->bio_close) {
        return 0u;
    }
    uint8_t buf[32];
    void *h = api->bio_open("misc");
    if (!h) {
        return 0u;
    }
    if (api->bio_read(h, buf, 0x800, sizeof(buf)) != (intptr_t)sizeof(buf)) {
        api->bio_close(h);
        return 0u;
    }
    /* Verify standard A/B magic "BCAB" AND existing IEEE CRC32 (fail-closed) */
    uint32_t magic = read_le32(buf + 4u);
    if (magic != 0x42414342u ||
        read_le32(buf + 28u) != ieee_crc32(buf, 28u)) {
        api->bio_close(h);
        return 0u;
    }
    /* Slot A metadata @ +0x0C, Slot B @ +0x0E: bits[6:4] = tries_remaining (set to 7) */
    buf[0x0C] = (uint8_t)((buf[0x0C] & 0x8Fu) | (7u << 4));
    buf[0x0E] = (uint8_t)((buf[0x0E] & 0x8Fu) | (7u << 4));
    write_le32(buf + 28u, ieee_crc32(buf, 28u));
    intptr_t wr = api->bio_write(h, buf, 0x800, sizeof(buf));
    api->bio_close(h);
    if (wr == (intptr_t)sizeof(buf) && api->info) {
        api->info("TOOL:RETRY_RESET_OK");
    }
    return (wr == (intptr_t)sizeof(buf)) ? 1u : 0u;
}

/* Read one bounds-checked 64-byte page from expdb 2 MiB tail ring & emit printable ASCII */
static uint32_t handle_expdb_page(const L1ApiTable *api, uint32_t page_idx) {
    if (!api->bio_open || !api->bio_read || !api->bio_close || !api->info) {
        return 0u;
    }
    if (page_idx >= SLOT_EXPDB_MAX_PAGES) {
        return 0u;
    }
    uint8_t page[SLOT_EXPDB_PAGE_SIZE];
    char line[SLOT_EXPDB_PAGE_SIZE + 1u];
    void *h = api->bio_open("expdb");
    if (!h) {
        return 0u;
    }
    int64_t off = (int64_t)SLOT_EXPDB_RING_OFF + (int64_t)page_idx * (int64_t)SLOT_EXPDB_PAGE_SIZE;
    intptr_t rd = api->bio_read(h, page, off, sizeof(page));
    api->bio_close(h);
    if (rd <= 0 || (size_t)rd > sizeof(page)) {
        return 0u;
    }
    for (intptr_t i = 0; i < rd; i++) {
        uint8_t c = page[i];
        line[i] = (c >= 32u && c < 127u) ? (char)c : '.';
    }
    line[rd] = '\0';
    api->info(line);
    return 1u;
}

static uint32_t handle_remote_cmd(const L1ApiTable *api, uintptr_t cmd) {
    if (cmd == REMOTE_CMD_PING) {
        if (api->info) {
#if defined(__aarch64__)
            api->info("REMOTE:PONG_A64");
#elif defined(__arm__)
            api->info("REMOTE:PONG_A32");
#else
            api->info("REMOTE:PONG");
#endif
        }
        return 1u;
    }
    if (cmd == REMOTE_CMD_RESET_AB_RETRY) {
        return handle_reset_ab_retry(api);
    }
    if (cmd == REMOTE_CMD_STATUS) {
        if (api->info) {
#if defined(__aarch64__)
            api->info("REMOTE:STATUS_A64");
#elif defined(__arm__)
            api->info("REMOTE:STATUS_A32");
#else
            api->info("REMOTE:STATUS");
#endif
        }
        return 1u;
    }
    if (cmd == REMOTE_CMD_UI_STATE) {
        const UiState *ui = (const UiState *)api->ui_state;
        if (api->info) {
            uint32_t mode = ui ? (ui->drawn & 0xFu) : 0u;
            if (mode == 2u) {
                api->info("UI:AMBIENT_OK");
            } else if (mode == 1u) {
                api->info("UI:CLASSIC_OK");
            } else {
                api->info("UI:NONE");
            }
        }
        return 1u;
    }
    if (cmd >= REMOTE_CMD_EXPDB_BASE) {
        return handle_expdb_page(api, (uint32_t)(cmd - REMOTE_CMD_EXPDB_BASE));
    }
    return 0u;
}

__attribute__((section(".text.entry")))
uint32_t slot_entry(void *base, uint32_t len, const L1ApiTable *api,
                    uint32_t event, uintptr_t arg) {
    (void)base;
    (void)len;
    if (!api_magic_valid(api)) {
        return 0u;
    }
    switch (event) {
        case EVT_LEGACY_STG1:
            if (api->info) {
#if defined(__aarch64__)
                api->info("SLTX-C:A64_ALIVE");
#elif defined(__arm__)
                api->info("SLTX-C:A32_ALIVE");
#else
                api->info("SLTX-C:ALIVE");
#endif
            }
            return 1u;
        case EVT_EARLY_INIT:
            return handle_early_init(api);
        case EVT_FASTBOOT_LOGO:
            return handle_fastboot_logo(api, arg);
        case EVT_FASTBOOT_TICK:
            return handle_fastboot_tick(api, arg);
        case EVT_BOOT_BANNER:
            return handle_boot_banner(api, arg);
        case EVT_FASTBOOT_BOOT:
#if defined(LK_FORGE_FB_BOOT_SYMS)
            /* Full Z8-class staging: mblock + VMM + AVB preloaded hook + EFI1 mailbox. */
            return fb_boot_handle(api, (uintptr_t)base, (const FastbootBootArgs *)arg);
#else
            return handle_fastboot_boot(api, (const FastbootBootArgs *)arg);
#endif
        case EVT_ISSUE_TICKET:
            return handle_issue_ticket(api, arg);
        case EVT_REMOTE_CMD:
            return handle_remote_cmd(api, arg);
        case EVT_USB_STATUS:
            return amb_on_usb_status(api, (const UsbStatusArgs *)arg);
        default:
            return 0u;
    }
}
