/*
 * slot_c/include/lk_l1_api.h -- Cross-architecture L1 API table for lk-forge slot modules.
 *
 * Works identically on both:
 *   - ARM64 (aarch64-none-elf): MTK OS4/OS5 LK (64-bit pointers, 208 B frozen table)
 *   - ARMv7 (armv7a-none-eabihf): MTK v5 / 32-bit LK (32-bit pointers, 104 B frozen table)
 *
 * Zero hardcoded platform addresses; every LK primitive is invoked through `api`.
 * The 26-entry `L1ApiTable` binary layout is ABI-frozen to match `core/v24_patches.py`.
 */
#ifndef LK_FORGE_L1_API_H
#define LK_FORGE_L1_API_H

#include <stdint.h>
#include <stddef.h>

#define LK_API_MAGIC_A64       0x0000315650414B4CULL /* "LKAPV1\0\0" */
#define LK_API_MAGIC_A64_MASK  0x0000FFFFFFFFFFFFULL /* low 48-bit magic; high 16 bits = cap_flags */
#define LK_API_MAGIC_A32       0x31414B4CU           /* "LKA1" */

/* Runtime mirror capability bits stored in L1ApiTable.magic bits[63:48] (A64) */
#define LK_CAP_WRITE_GUARD     (1u << 0)

#if defined(__aarch64__)
#define LK_API_MAGIC_NATIVE      ((uintptr_t)LK_API_MAGIC_A64)
#define LK_API_MAGIC_NATIVE_MASK ((uintptr_t)LK_API_MAGIC_A64_MASK)
#elif defined(__arm__)
#define LK_API_MAGIC_NATIVE      ((uintptr_t)LK_API_MAGIC_A32)
#define LK_API_MAGIC_NATIVE_MASK ((uintptr_t)0xFFFFFFFFu)
#else
#define LK_API_MAGIC_NATIVE      ((uintptr_t)LK_API_MAGIC_A64)
#define LK_API_MAGIC_NATIVE_MASK ((uintptr_t)LK_API_MAGIC_A64_MASK)
#endif

/* Standard lk-forge slot event IDs (passed in arg3 / w3 / r3) */
#define EVT_LEGACY_STG1     0u
#define EVT_EARLY_INIT      1u
#define EVT_FASTBOOT_LOGO   2u
#define EVT_FASTBOOT_TICK   3u
#define EVT_BOOT_BANNER     4u
#define EVT_FASTBOOT_BOOT   5u
#define EVT_ISSUE_TICKET    6u
#define EVT_REMOTE_CMD      7u  /* Host USB remote control command */
#define EVT_USB_STATUS      8u  /* Live USB download / flash / erase / write-guard telemetry */

/* USB / flash bottom status bar telemetry ABI (EVT_USB_STATUS = 8; 48 B, identical on A32 & A64) */
#define USB_STATUS_MAGIC        0x53425355u /* "USBS" */

#define USB_OP_NONE             0u
#define USB_OP_DOWNLOADING      1u
#define USB_OP_DOWNLOAD_OK      2u
#define USB_OP_FLASHING         3u
#define USB_OP_ERASING          4u
#define USB_OP_FLASH_OK         5u
#define USB_OP_DENIED           6u
#define USB_OP_ERROR            7u

#define USB_REASON_NONE         0u
#define USB_REASON_FALLBACK_RO  1u
#define USB_REASON_PRELOADER_RO 2u
#define USB_REASON_POLICY_FAIL  3u
#define USB_REASON_IO_ERROR     4u

typedef struct {
    uint32_t magic;         /* +0x00: USB_STATUS_MAGIC ("USBS") */
    uint32_t op;            /* +0x04: USB_OP_* */
    uint32_t done_bytes;    /* +0x08: bytes transferred / written so far */
    uint32_t total_bytes;   /* +0x0C: total expected bytes (0 if unknown / erase) */
    uint32_t elapsed_ms;    /* +0x10: elapsed milliseconds since operation start */
    uint32_t reason;        /* +0x14: USB_REASON_* (for DENIED / ERROR) */
    char     part_name[24]; /* +0x18: NUL-terminated partition name (empty for download) */
} UsbStatusArgs;

/* Standard EVT_REMOTE_CMD sub-commands */
#define REMOTE_CMD_PING            1u
#define REMOTE_CMD_RESET_AB_RETRY  2u
#define REMOTE_CMD_STATUS          3u
#define REMOTE_CMD_UI_STATE        4u
#define REMOTE_CMD_EXPDB_BASE      0x100u

/* POLICY switch page constants (must match core/policy.py; overridable via -D) */
#define POLICY_MAGIC_LE            0x59434C50u /* "PLCY" */
#define POLICY_VERSION_V1          1u
#ifndef POLICY_DEFAULT_OFF
#define POLICY_DEFAULT_OFF         0x7F0000u
#endif
#define LK_STR_IMPL(x)             #x
#define LK_STR(x)                  LK_STR_IMPL(x)
#ifndef SLOT_DEFAULT_WORK_PART_IDENT
#define SLOT_DEFAULT_WORK_PART_IDENT lk_a
#endif
#ifndef SLOT_DEFAULT_WORK_PART
#define SLOT_DEFAULT_WORK_PART     LK_STR(SLOT_DEFAULT_WORK_PART_IDENT)
#endif
#define POLICY_MAX_TICKET          16u

#define POLICY_FLAG_SLOT_EXEC      (1u << 0)
#define POLICY_FLAG_AUTO_BOOT      (1u << 1)
#define POLICY_FLAG_DEBUG_LOG      (1u << 2)
#define POLICY_FLAG_BOOT_BANNER    (1u << 3)
#define POLICY_FLAG_LOCK_BADGE     (1u << 4)
#define POLICY_FLAG_BRAND_LOCKUP   (1u << 5)
#define POLICY_FLAG_MODE_BANNER    (1u << 6)
#define POLICY_FLAG_FBUI_FOOTER    (1u << 7)
#define POLICY_FLAG_FALLBACK_RO    (1u << 8)
#define POLICY_FLAG_PRELOADER_RO   (1u << 9)
#define POLICY_FLAG_UI_CLASSIC     (1u << 10)
#define POLICY_FLAG_AOD_DISABLE    (1u << 11)

/* expdb 2 MiB tail ring constants (must match scripts/diag_expdb.py; overridable via -D) */
#ifndef SLOT_EXPDB_RING_OFF
#define SLOT_EXPDB_RING_OFF        0x7E00000u
#endif
#ifndef SLOT_EXPDB_RING_SIZE
#define SLOT_EXPDB_RING_SIZE       0x200000u
#endif
#define SLOT_EXPDB_PAGE_SIZE       64u
#define SLOT_EXPDB_MAX_PAGES       (SLOT_EXPDB_RING_SIZE / SLOT_EXPDB_PAGE_SIZE)

/*
 * v64 L0 loader arena layout (core/v24_patches.py): the loader memaligns a
 * 2 MiB-aligned arena of 0x210000 bytes; [base, base+0x200000) is flipped RO+X
 * for the module image, and [base+0x200000, base+0x210000) is 64 KiB of
 * EXCLUSIVE RW scratch owned by the slot module -- the ONLY persistent writable
 * storage a module has (its own image pages are read-only, so .data/.bss are
 * unusable). The v64 dispatch stubs set only x0..x3: x4 (arg) is register
 * residue -- or a small INTEGER such as the boot_mode for EVT_BOOT_BANNER /
 * EVT_ISSUE_TICKET -- and is NEVER a pointer. A v64 module must therefore
 * (a) never dereference `arg` and (b) keep its SlotUiExt in this RW window.
 * ARMv7 differs: the Y7s mirror always passes a valid SlotUiExt in r4.
 */
#define LK_SLOT_RW_SCRATCH_OFF     0x200000u
#define LK_SLOT_RW_SCRATCH_LEN    0x10000u


/* Cross-architecture EFI1 Mailbox (one-shot PE/COFF .efi handoff to optional UEFI) */
#define EFI1_MAILBOX_MAGIC         0x31494645u /* "EFI1" */

typedef struct {
    uint32_t magic;
    uint32_t version;
    uint64_t efi_pa;
    uint64_t efi_size;
} Efi1Mailbox;

typedef struct {
    uintptr_t dl_base;
    uintptr_t dl_size;
    uint32_t  magic;      /* +0x10: FBBOOT_ARGS_MAGIC when ext is valid (v2 arg) */
    uint32_t  reserved;
    uintptr_t ext;        /* +0x18: L1ApiExtV2* (platform RAM boot primitives) */
} FastbootBootArgs;

#define FBBOOT_ARGS_MAGIC        0x32414246u /* "FBA2" */
#define RAMBOOT_FLAG_DEFER_MAP   (1u << 0)   /* free staging VA, remap on demand */

/* 64-byte shared UI_STATE (must match core/v24_patches.py::VA_UI_STATE layout) */
typedef struct {
    uint32_t loaded;        /* +0x00: 0=init, 1=ready, 2=disabled */
    uint32_t sel;           /* +0x04: selected menu index */
    uint32_t dlg_open;      /* +0x08 */
    uint32_t dlg_choice;    /* +0x0C */
    uint32_t last_pwr_seq;  /* +0x10 */
    uint32_t last_vol_up;   /* +0x14 */
    uint32_t last_vol_dn;   /* +0x18 */
    uint32_t drawn;         /* +0x1C */
    uint64_t slot_base;     /* +0x20: 2 MiB-aligned RO+X arena */
    uint64_t slot_entry;    /* +0x28 */
    uint32_t slot_len;      /* +0x30 */
    uint32_t policy_flags;  /* +0x34 */
    uint64_t dputc_cb;      /* +0x38: live dprintf hook (0=off/locked) */
} UiState;

/* 32-byte fail-closed POLICY page (must match core/policy.py) */
typedef struct {
    uint32_t magic;
    uint32_t version;
    uint32_t flags;
    uint32_t active_slot;
    uint32_t boot_ticket;
    uint32_t reserved[2];
    uint32_t crc32;
} PolicyPage;

/* Minimal LK bio bdev_t header subset (verified on both ARM64 & ARMv7 LK lib/bio) */
typedef intptr_t (*bdev_read_fn)(void *bdev, void *buf, int64_t off, size_t len);
typedef intptr_t (*bdev_read_blk_fn)(void *bdev, void *buf, uint32_t blk, uint32_t cnt);

/* Frozen 26-entry L1 API table (208 B on ARM64, 104 B on ARMv7) */
typedef struct {
    uintptr_t magic;                    /* +0x00 (A64: low 48b magic, high 16b cap_flags) / +0x00 (A32) */
    void     (*info)(const char *msg);  /* +0x08 / +0x04 */
    void    *(*bio_open)(const char *label);
    intptr_t (*bio_read)(void *h, void *buf, int64_t off, size_t len);
    void     (*bio_close)(void *h);
    uintptr_t gd_ptr;
    uintptr_t fbbase_ptr;
    void     (*disp_update)(uint32_t x, uint32_t y, uint32_t w, uint32_t h);
    uintptr_t varlist_ptr;
    int      (*key_pressed)(uint32_t code);
    uintptr_t pwr_seq_ptr;
    uintptr_t log_hdr_ptr;
    uintptr_t log_buf_ptr;
    uintptr_t boot_reason_ptr;
    uintptr_t rc_base;
    void     (*mtk_halt)(uint32_t action, uint32_t reason);
    void     (*set_nonrst2)(uint32_t mode);
    intptr_t (*bio_write)(void *h, const void *buf, int64_t off, size_t len);
    uint32_t (*current_time)(void);
    uintptr_t ui_state;
    uintptr_t wdt_base;
    void     (*video_putc)(int ch);
    void     (*video_cls)(void);
    uintptr_t video_ctx;
    void    *(*memalign)(size_t align, size_t size);
    void     (*fastboot_fail)(const char *reason);
} L1ApiTable;

/* ---- Key-polling abstraction (legacy Z8/Y7s vs MT6991) ---- */
#ifdef SLOT_KEY_SCHEME_MT6991
/* MT6991 stock mtk_halt(action, reason): action 1 + reason 7 is the normal
 * PSCI SYSTEM_RESET used by stock reboot paths; reason 0 is the *BL33 crash*
 * SYSTEM_RESET2 path (AEE dump), so never use it as a reboot. action 2 is the
 * shutdown path (stock callers pass reason 8). Boot mode is carried in
 * RGU+0x24 via set_nonrst2: 0 normal, 2 recovery, 3 bootloader. */
#define SLOT_BOOTMODE_NORMAL        0u
#define SLOT_BOOTMODE_RECOVERY      2u
#define SLOT_BOOTMODE_BOOTLOADER    3u
#define SLOT_HALT_RESET_ACTION      1u
#define SLOT_HALT_RESET_REASON      7u
#define SLOT_HALT_POWEROFF_ACTION   2u
#define SLOT_HALT_POWEROFF_REASON   8u
typedef struct {
    L1ApiTable base;                    /* frozen 26-entry table */
    int (*vol_down_key_check)(void);    /* +0xD0: MT6991 GPIO EINT */
    uintptr_t reserved_dprintf;         /* +0xD8: dprintf log (unused by slot UI) */
} L1ApiTableMt6991;
#if defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert(sizeof(L1ApiTableMt6991) == 28u * sizeof(uintptr_t),
               "MT6991 L1 API table must have 28 pointer entries");
#endif
static inline uint32_t slot_key_vol_up(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(6u)) ? 1u : 0u;
}
static inline uint32_t slot_key_vol_down(const L1ApiTable *api) {
    const L1ApiTableMt6991 *ext = (const L1ApiTableMt6991 *)api;
    return (api && ext->vol_down_key_check && ext->vol_down_key_check()) ? 1u : 0u;
}
static inline uint32_t slot_key_power(const L1ApiTable *api) {
    if (!api || !api->pwr_seq_ptr) {
        return 0u;
    }
    return *(const volatile uint32_t *)(uintptr_t)api->pwr_seq_ptr;
}
#define SLOT_KEY_PWR_EDGE(cur, prev) ((uint32_t)(cur) != (uint32_t)(prev))
#define SLOT_KEY_ANY(vu, vd, pw, edge) ((vu) || (vd) || (edge))
#elif defined(LK_FORGE_RW_EXT)
#define SLOT_BOOTMODE_NORMAL        0u
#define SLOT_BOOTMODE_RECOVERY      2u
#define SLOT_BOOTMODE_BOOTLOADER    1u
#define SLOT_HALT_RESET_ACTION      1u
#define SLOT_HALT_RESET_REASON      7u /* HALT_REASON_SW_RESET (Z8 MT6896 requires 7, not 0) */
#define SLOT_HALT_POWEROFF_ACTION   0u
#define SLOT_HALT_POWEROFF_REASON   0u
static inline uint32_t slot_key_vol_up(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(1u)) ? 1u : 0u;
}
static inline uint32_t slot_key_vol_down(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(6u)) ? 1u : 0u;
}
static inline uint32_t slot_key_power(const L1ApiTable *api) {
    if (!api || !api->pwr_seq_ptr) {
        return 0u;
    }
    return *(const volatile uint32_t *)(uintptr_t)api->pwr_seq_ptr;
}
#define SLOT_KEY_PWR_EDGE(cur, prev) ((uint32_t)(cur) != (uint32_t)(prev))
#define SLOT_KEY_ANY(vu, vd, pw, edge) ((vu) || (vd) || (edge))
#else
#define SLOT_BOOTMODE_NORMAL        0u
#define SLOT_BOOTMODE_RECOVERY      2u
#define SLOT_BOOTMODE_BOOTLOADER    1u
#define SLOT_HALT_RESET_ACTION      1u
#define SLOT_HALT_RESET_REASON      0u
#define SLOT_HALT_POWEROFF_ACTION   0u
#define SLOT_HALT_POWEROFF_REASON   0u
static inline uint32_t slot_key_vol_up(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(1u)) ? 1u : 0u;
}
static inline uint32_t slot_key_vol_down(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(2u)) ? 1u : 0u;
}
static inline uint32_t slot_key_power(const L1ApiTable *api) {
    return (api && api->key_pressed && api->key_pressed(3u)) ? 1u : 0u;
}
#define SLOT_KEY_PWR_EDGE(cur, prev) ((cur) && !(prev))
#define SLOT_KEY_ANY(vu, vd, pw, edge) ((vu) || (vd) || (pw))
#endif

/*
 * Optional backwards-compatible extension descriptor for platform primitives NOT in
 * the frozen 26-entry L1ApiTable (e.g. mblock_alloc, vmm_alloc_physical, avb_ops).
 * Loaders that expose these pass a pointer via an event-specific arg struct; slots
 * must verify `ext_magic == LK_L1_API_EXT_MAGIC && size >= sizeof(L1ApiExtV2)`.
 */
#define LK_L1_API_EXT_MAGIC        0x3258454Cu /* "LEX2" */
#define LK_SLOT_EXT_UI_MAGIC       0x3345584Cu /* "LXE3" */

/* Default SlotUiExt placement relative to UiState (override with -DSLOT_UI_EXT_OFF=...).
 * Legacy Y7s mirrors place the ext at UiState+0x80; profiles with a tighter spare
 * run (e.g. MT6991 at UiState+0x40) override it at build time. */
#ifndef SLOT_UI_EXT_OFF
#define SLOT_UI_EXT_OFF            0x80u
#endif

/* PL_LOG_STORE header field offsets (override at build time for other SoCs).
 * SLOT_LOG_USE_HDR=1 decodes <api->log_hdr_ptr> instead of scanning the buffer as a
 * NUL-terminated string. */
#ifndef SLOT_LOG_SIZE_OFF
#define SLOT_LOG_SIZE_OFF          0x18u
#endif
#ifndef SLOT_LOG_START_OFF
#define SLOT_LOG_START_OFF         0x48u
#endif
#ifndef SLOT_LOG_LEN_OFF
#define SLOT_LOG_LEN_OFF           0x4Cu
#endif
#ifndef SLOT_LOG_USE_HDR
#define SLOT_LOG_USE_HDR           0
#endif

/* Optional A/B bootloader_control UI integration (misc@0x800 BCAB):
 * dynamic retry count display, tools-page retry reset / active-slot switch.
 * Disabled by default to keep legacy tiny builds under the 64 KiB SLTX cap;
 * profile-driven builders enable it explicitly. */
#ifndef SLOT_AB_UI
#define SLOT_AB_UI                 0
#endif

/* Extra top inset for the EVT_BOOT_BANNER overlay (camera cutout clearance). */
#ifndef SLOT_BANNER_TOP_PAD
#define SLOT_BANNER_TOP_PAD        0u
#endif

/* Full RAM `fastboot boot` chain (mblock staging, AVB footer synthesis, bdev and
 * AvbOps preload redirection). Only built for ARM64 profiles whose mirror passes
 * a valid L1ApiExtV2; disabled by default to keep legacy builds under 64 KiB. */
#ifndef SLOT_RAMBOOT
#define SLOT_RAMBOOT               0
#endif

typedef struct {
    uint32_t  ext_magic;
    uint32_t  size;
    uintptr_t mblock_alloc;
    uintptr_t vmm_alloc_physical;
    uintptr_t avb_ops;
    /* v3 RAM-boot fields (all zero when unsupported by the mirror) */
    uintptr_t kernel_aspace;
    uintptr_t vmm_free_region;
    uintptr_t efi_mailbox_va;
    uintptr_t uefi_launch;
    uint32_t  stage_min;
    uint32_t  stage_max;
    uint32_t  bdev_read_off;
    uint32_t  bdev_read_block_off;
    uint32_t  mblock_align;
    uint32_t  ramboot_flags;
} L1ApiExtV2;

#if defined(__aarch64__) && defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert(sizeof(FastbootBootArgs) == 32u, "FastbootBootArgs must be 32 bytes on A64");
_Static_assert(sizeof(L1ApiExtV2) == 88u, "L1ApiExtV2 must be 88 bytes on A64");
#endif

/* Optional UI/asset extension passed via event arg for EVT_FASTBOOT_LOGO / EVT_FASTBOOT_TICK */
typedef struct {
    uint32_t    ext_magic;       /* LK_SLOT_EXT_UI_MAGIC ("LXE3") */
    uint32_t    size;            /* sizeof(SlotUiExt) */
    const char *asset_part;      /* partition holding AMBA v2 pack (e.g. "lk2") */
    uint32_t    asset_off;       /* byte offset of AMBA v2 pack (e.g. 0) */
    void       *asset_cache;     /* memalign'd AMBA v2 payload cache (slot-owned) */
    uint32_t    asset_cache_len; /* cached payload length in bytes */
    uint32_t    asset_state;     /* 0=unloaded, 1=loaded, 2=failed */
    const char *device_model;    /* display model string (e.g. "vivo Y7s") */
    const char *device_soc;      /* display SoC string (e.g. "MT6768") */
    uint32_t    ui_screen;       /* 0=main, 1=tools, 2=config, 3=crash, 4=modal */
    uint32_t    ui_sub_sel;      /* sub-screen selection index */
    uint32_t    ui_flags;        /* runtime view bits (bit0=debug console overlay) */
} SlotUiExt;

static inline uint32_t lk_api_cap_flags(const L1ApiTable *api) {
    if (!api) {
        return 0u;
    }
#if defined(__aarch64__)
    return (uint32_t)((uint64_t)api->magic >> 48);
#else
    return 0u;
#endif
}

#if defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert(sizeof(UiState) == 64, "UiState ABI must be exactly 64 bytes");
_Static_assert(sizeof(PolicyPage) == 32, "PolicyPage ABI must be exactly 32 bytes");
_Static_assert(sizeof(L1ApiTable) == 26u * sizeof(uintptr_t), "L1ApiTable must have 26 pointer entries");
_Static_assert(sizeof(UsbStatusArgs) == 48, "UsbStatusArgs ABI must be exactly 48 bytes");
#endif

/* Platform-independent slot entry ABI (must be placed at offset 0 via .text.entry) */
uint32_t slot_entry(void *base, uint32_t len, const L1ApiTable *api,
                    uint32_t event, uintptr_t arg);

#endif /* LK_FORGE_L1_API_H */
