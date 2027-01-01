/*
 * slot_c/include/fb_boot.h -- Full EVT_FASTBOOT_BOOT staging + resident UEFI launch
 * (C port of core/fbui_pro_parts/fb_boot.py + uefi_boot.py, byte-for-byte same protocol).
 *
 * Include AFTER abl_fbui.h / ambient_fbui.h (uses LK_HANDOFF_* + slot_draw_handoff_screen).
 * Enabled only when build_slot_c.py injects the complete 18-symbol platform table
 * via -DLK_SYM_* defines (fail-closed: any missing symbol disables this header and
 * the module keeps the simplified universal demo path).
 *
 * Provides:
 *   fb_boot_handle(api, arena_base, args)  -- full EVT_FASTBOOT_BOOT:
 *     ANDROID!: mblock staging + VMM map + miniheap header mirror + zero tail +
 *               synthetic AVB0/AVBf footer + boot_a/boot_b/boot RAM bdev hooks +
 *               AvbOps->get_preloaded_partition hook, then returns 1 (mirror
 *               tail-jumps to cmd_continue -> notify_boot_linux()).
 *     MZ/PE:    isolated .efi staging + EFI1 mailbox write, then the resident
 *               UEFI bootimg launch below.
 *   fb_boot_uefi_launch(api) -- Mode 3 "Boot UEFI": reads the stored
 *               ANDROID!/RAWBOOT-UEFI bootimg from work_part@0x800000, gunzips the
 *               kernel via stock LK decompress_kernel into uefi_kernel_pa/va,
 *               places the DTB at uefi_dtb_pa/va, then boot_jump()s to it.
 *
 * All heavy lifting (decompress, mblock, VMM, AVB, SMC handoff) stays in the
 * frozen stock LK mirror and is reached through profile-verified symbol VAs.
 */
#ifndef LK_FORGE_FB_BOOT_H
#define LK_FORGE_FB_BOOT_H

#include "lk_l1_api.h"

#if defined(LK_FORGE_FB_BOOT_SYMS)

/* ---- Platform symbol table (injected via -D; all 18 required, fail-closed) ---- */
#ifndef LK_SYM_MBLOCK_ALLOC
#error "LK_FORGE_FB_BOOT_SYMS requires LK_SYM_MBLOCK_ALLOC"
#endif

#define FB_SYM_MBLOCK_ALLOC        ((uintptr_t)LK_SYM_MBLOCK_ALLOC)
#define FB_SYM_VMM_ALLOC_PHYSICAL  ((uintptr_t)LK_SYM_VMM_ALLOC_PHYSICAL)
#define FB_SYM_KERNEL_ASPACE       ((uintptr_t)LK_SYM_KERNEL_ASPACE)
#define FB_SYM_AVB_OPS             ((uintptr_t)LK_SYM_AVB_OPS)
#define FB_SYM_EFI_MAILBOX_VA      ((uintptr_t)LK_SYM_EFI_MAILBOX_VA)
#define FB_SYM_MEMALIGN            ((uintptr_t)LK_SYM_MEMALIGN)
#define FB_SYM_FREE                ((uintptr_t)LK_SYM_FREE)
#define FB_SYM_VA2PA               ((uintptr_t)LK_SYM_VA2PA)
#define FB_SYM_DECOMPRESS_KERNEL   ((uintptr_t)LK_SYM_DECOMPRESS_KERNEL)
#define FB_SYM_SMC_STUB            ((uintptr_t)LK_SYM_SMC_STUB)
#define FB_SYM_BOOT_JUMP           ((uintptr_t)LK_SYM_BOOT_JUMP)
#define FB_UEFI_KERNEL_PA          ((uintptr_t)LK_SYM_UEFI_KERNEL_PA)
#define FB_UEFI_KERNEL_VA          ((uintptr_t)LK_SYM_UEFI_KERNEL_VA)
#define FB_UEFI_DTB_PA             ((uintptr_t)LK_SYM_UEFI_DTB_PA)
#define FB_UEFI_DTB_VA             ((uintptr_t)LK_SYM_UEFI_DTB_VA)
#ifndef LK_SYM_FB_BOOT_STAGE_MIN
#define LK_SYM_FB_BOOT_STAGE_MIN 0x6000000u
#endif
#ifndef LK_SYM_FB_BOOT_STAGE_MAX
#define LK_SYM_FB_BOOT_STAGE_MAX 0x8000000u
#endif
#ifndef LK_SYM_SMC_BOOT_FID
#define LK_SYM_SMC_BOOT_FID 0xC2000115u
#endif

/* Stock LK signatures (verified on MT6896 OS5 lk; parameterized per profile). */
typedef uintptr_t (*fb_mblock_alloc_fn)(size_t size, size_t align, int64_t limit,
                                        uintptr_t addr, uint32_t mapping, const char *name);
typedef int32_t (*fb_vmm_alloc_physical_fn)(uintptr_t aspace, const char *name, size_t size,
                                            uintptr_t *va, uint32_t align_log2, uintptr_t pa,
                                            uint32_t vflags, uint32_t mflags);
typedef void *(*fb_memalign_fn)(size_t align, size_t size);
typedef void (*fb_free_fn)(void *ptr);
typedef uintptr_t (*fb_va2pa_fn)(uintptr_t va);
typedef int32_t (*fb_decompress_kernel_fn)(const void *src, void *dst, uint32_t len,
                                           uintptr_t scratch);
typedef void (*fb_boot_jump_fn)(uintptr_t stub, uint32_t fid, uintptr_t kernel_pa,
                                uintptr_t dtb_pa, uintptr_t x4);

/* Slot-exclusive RW scratch (arena_base + 0x200000, 64 KiB) staging record @ +0x100:
 *   +0x00 u64 stage_va, +0x08 u64 dl_size, +0x10 u64 stage_size  (matches fbui_pro) */
#define FB_RW_STAGE_OFF 0x200100u

static volatile uint64_t *fb_rw_stage(uintptr_t arena_base) {
    return (volatile uint64_t *)(arena_base + FB_RW_STAGE_OFF);
}

/* Derive the 2 MiB-aligned slot arena base from any code address inside this module
 * (100% PIC; used by RAM bdev / AvbOps hooks that LK calls without arena context). */
static uintptr_t fb_self_arena(void) {
    return ((uintptr_t)&fb_self_arena) & ~((uintptr_t)0x1FFFFFu);
}

static uint32_t fb_read_le32(const void *p) {
    const uint8_t *b = (const uint8_t *)p;
    return ((uint32_t)b[0]) | ((uint32_t)b[1] << 8) |
           ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}

static uint32_t fb_rev32(uint32_t x) {
    return ((x & 0xFFu) << 24) | ((x & 0xFF00u) << 8) |
           ((x >> 8) & 0xFF00u) | (x >> 24);
}

static void fb_put32(volatile void *p, uint32_t v) {
    volatile uint8_t *b = (volatile uint8_t *)p;
    b[0] = (uint8_t)v;
    b[1] = (uint8_t)(v >> 8);
    b[2] = (uint8_t)(v >> 16);
    b[3] = (uint8_t)(v >> 24);
}

static void fb_put32_be(volatile void *p, uint32_t v) {
    volatile uint8_t *b = (volatile uint8_t *)p;
    b[0] = (uint8_t)(v >> 24);
    b[1] = (uint8_t)(v >> 16);
    b[2] = (uint8_t)(v >> 8);
    b[3] = (uint8_t)v;
}

static void fb_put64_be(volatile void *p, uint64_t v) {
    fb_put32_be(p, (uint32_t)(v >> 32));
    fb_put32_be((volatile uint8_t *)p + 4, (uint32_t)v);
}

static int fb_streq(const char *a, const char *b) {
    while (*a && *a == *b) {
        a++;
        b++;
    }
    return (*a == *b);
}

/* ============================================================================
 * Resident UEFI launch (Mode 3 menu item + EFI fastboot-boot tail).
 * Reads work_part@0x800000 ANDROID!/RAWBOOT-UEFI bootimg:
 *   +0 "ANDROID!"  +8 u32 kernel_size  +12 u32 kernel_pa  +32 u32 dtb_pa
 *   +36 u32 blob_size (gzipped kernel, 2 KiB..64 KiB)  +48 "RAWBOOT-"
 *   +align_up(kernel_size+blob_size, blob_size) DTB blob (FDT magic + be32 totalsize)
 * Returns 0 only if boot_jump() came back; 1 with api->info() reason on failure.
 * ============================================================================ */
static uint32_t fb_boot_uefi_launch(const L1ApiTable *api) {
    static const char s_jump[] = "UEFI:JUMP";
    static const char s_ret[] = "UEFI: JUMP RETURNED";
    static const char s_oom[] = "UEFI: ERR_OOM";
    static const char s_open[] = "UEFI: ERR_OPEN";
    static const char s_read[] = "UEFI: ERR_READ";
    static const char s_none[] = "UEFI: NOT INSTALLED";
    static const char s_map[] = "UEFI: ERR_MAP";
    static const char s_gz[] = "UEFI: ERR_GUNZIP";
    static const char s_shim[] = "UEFI: ERR_SHIM";
    static const char s_dtb[] = "UEFI: ERR_DTB";
    static const char s_mbk[] = "vm_kernel";
    static const char s_mbd[] = "vm_dtb";
    const char *err = 0;
    void *h = 0;
    uint8_t *hdr = 0;
    uint8_t *buf = 0;
    uint32_t kernel_size = 0u, blob_size = 0u, dtb_off = 0u, dtb_size = 0u, total = 0u;

    fb_memalign_fn memalign_fn = (fb_memalign_fn)FB_SYM_MEMALIGN;
    fb_free_fn free_fn = (fb_free_fn)FB_SYM_FREE;

    hdr = (uint8_t *)memalign_fn(64u, 2048u);
    if (!hdr) {
        err = s_oom;
        goto done;
    }
    h = api->bio_open(SLOT_DEFAULT_WORK_PART);
    if (!h) {
        err = s_open;
        goto done;
    }
    if (api->bio_read(h, hdr, 0x800000, 2048) != 2048) {
        err = s_read;
        goto done;
    }
    /* "ANDROID!" + "RAWBOOT-" + fixed load coordinates (fail-closed header check) */
    if (fb_read_le32(hdr + 0) != 0x52444E41u ||      /* "ANDR" */
        fb_read_le32(hdr + 4) != 0x2144494Fu ||      /* "OID!" */
        fb_read_le32(hdr + 48) != 0x42574152u ||     /* "RAWB" */
        fb_read_le32(hdr + 52) != 0x2D544F4Fu) {    /* "OOT-" */
        err = s_none;
        goto done;
    }
    kernel_size = fb_read_le32(hdr + 8);
    blob_size = fb_read_le32(hdr + 36);
    if (fb_read_le32(hdr + 12) != (uint32_t)FB_UEFI_KERNEL_PA ||
        fb_read_le32(hdr + 32) != (uint32_t)FB_UEFI_DTB_PA ||
        blob_size < 0x800u || blob_size > 0x10000u) {
        err = s_none;
        goto done;
    }
    /* dtb_off = align_up(kernel_size + blob_size, blob_size) (verified RAWBOOT layout) */
    dtb_off = (kernel_size + blob_size + blob_size - 1u) & ~(blob_size - 1u);

    free_fn(hdr);
    hdr = 0;
    {
        uint8_t *p8 = (uint8_t *)memalign_fn(64u, 16u);
        if (!p8) {
            err = s_oom;
            goto done;
        }
        if (api->bio_read(h, p8, (int64_t)(0x800000u + dtb_off), 8) != 8) {
            free_fn(p8);
            err = s_read;
            goto done;
        }
        if (fb_read_le32(p8) != 0xEDFE0DD0u) {   /* FDT magic */
            free_fn(p8);
            err = s_dtb;
            goto done;
        }
        dtb_size = fb_rev32(fb_read_le32(p8 + 4));
        free_fn(p8);
        if (dtb_size == 0u || dtb_size > 0x400000u) {
            err = s_dtb;
            goto done;
        }
    }

    total = dtb_off + dtb_size;
    if (total > 0x800000u) {
        err = s_none;
        goto done;
    }
    buf = (uint8_t *)memalign_fn(64u, total);
    if (!buf) {
        err = s_oom;
        goto done;
    }
    {
        uint32_t got = 0u;
        while (got < total) {
            uint32_t chunk = (total - got > 0x10000u) ? 0x10000u : (total - got);
            if (api->bio_read(h, buf + got, (int64_t)(0x800000u + got), chunk) != (intptr_t)chunk) {
                err = s_read;
                goto done;
            }
            got += chunk;
        }
    }
    api->bio_close(h);
    h = 0;

    /* Kernel: mblock 0x7C80000 @ uefi_kernel_pa, VMM map on demand, gunzip in place. */
    if (((fb_mblock_alloc_fn)FB_SYM_MBLOCK_ALLOC)(0x7C80000u, 0x1000u, -1,
                                                  FB_UEFI_KERNEL_PA, 0u, s_mbk) ==
        FB_UEFI_KERNEL_PA) {
        if (((fb_va2pa_fn)FB_SYM_VA2PA)(FB_UEFI_KERNEL_VA) == 0u) {
            uintptr_t kva = FB_UEFI_KERNEL_VA;
            if (((fb_vmm_alloc_physical_fn)FB_SYM_VMM_ALLOC_PHYSICAL)(
                    FB_SYM_KERNEL_ASPACE, s_mbk, 0x7C80000u, &kva, 12u,
                    FB_UEFI_KERNEL_PA, 1u, 0u) != 0) {
                err = s_map;
                goto done;
            }
        }
    } else if (((fb_va2pa_fn)FB_SYM_VA2PA)(FB_UEFI_KERNEL_VA) == 0u) {
        err = s_map;
        goto done;
    }
    if (((fb_decompress_kernel_fn)FB_SYM_DECOMPRESS_KERNEL)(
            buf + blob_size, (void *)FB_UEFI_KERNEL_VA, kernel_size, 0x7C80000u) != 0) {
        err = s_gz;
        goto done;
    }
    if (fb_read_le32((const void *)FB_UEFI_KERNEL_VA) != 0x01000701u) {
        err = s_shim;
        goto done;
    }

    /* DTB: mblock 0x400000 @ uefi_dtb_pa, VMM map on demand, copy from the blob. */
    if (((fb_mblock_alloc_fn)FB_SYM_MBLOCK_ALLOC)(0x400000u, 0x1000u, -1,
                                                  FB_UEFI_DTB_PA, 0u, s_mbd) ==
        FB_UEFI_DTB_PA) {
        if (((fb_va2pa_fn)FB_SYM_VA2PA)(FB_UEFI_DTB_VA) == 0u) {
            uintptr_t dva = FB_UEFI_DTB_VA;
            if (((fb_vmm_alloc_physical_fn)FB_SYM_VMM_ALLOC_PHYSICAL)(
                    FB_SYM_KERNEL_ASPACE, s_mbd, 0x400000u, &dva, 12u,
                    FB_UEFI_DTB_PA, 1u, 0u) != 0) {
                err = s_map;
                goto done;
            }
        }
    } else if (((fb_va2pa_fn)FB_SYM_VA2PA)(FB_UEFI_DTB_VA) == 0u) {
        err = s_map;
        goto done;
    }
    {
        volatile uint8_t *d = (volatile uint8_t *)FB_UEFI_DTB_VA;
        const uint8_t *s = buf + dtb_off;
        for (uint32_t i = 0u; i < dtb_size; i++) {
            d[i] = s[i];
        }
        if (fb_read_le32((const void *)d) != 0xEDFE0DD0u) {
            err = s_dtb;
            goto done;
        }
    }

    if (api->info) {
        api->info(s_jump);
    }
    ((fb_boot_jump_fn)FB_SYM_BOOT_JUMP)(FB_SYM_SMC_STUB, LK_SYM_SMC_BOOT_FID,
                                        FB_UEFI_KERNEL_PA, FB_UEFI_DTB_PA, 0u);
    if (api->info) {
        api->info(s_ret);
    }
    free_fn(buf);
    return 1u;

done:
    if (h) {
        api->bio_close(h);
    }
    if (hdr) {
        free_fn(hdr);
    }
    if (buf) {
        free_fn(buf);
    }
    if (api->info && err) {
        api->info(err);
    }
    return 1u;
}

/* ============================================================================
 * RAM bdev hooks (boot_a / boot_b / boot): serve the staged image from the
 * slot RW staging record; reads past stage_size return clean zeros.
 * ============================================================================ */
static intptr_t fb_ram_bdev_read(void *bdev, void *out, int64_t off, size_t len) {
    (void)bdev;
    volatile uint64_t *st = fb_rw_stage(fb_self_arena());
    const uint8_t *src = (const uint8_t *)(uintptr_t)st[0];
    size_t cap = (size_t)st[2];
    uint8_t *dst = (uint8_t *)out;
    for (size_t i = 0u; i < len; i++) {
        uint64_t o = (uint64_t)off + (uint64_t)i;
        dst[i] = (o < (uint64_t)cap) ? src[o] : (uint8_t)0u;
    }
    return (intptr_t)len;
}

static intptr_t fb_ram_bdev_read_block(void *bdev, void *out, uint32_t blk, uint32_t cnt) {
    return fb_ram_bdev_read(bdev, out, (int64_t)blk << 12, (size_t)cnt << 12);
}

/* AvbOps->get_preloaded_partition: serve boot/boot_a/boot_b from the staged
 * buffer so avb_slot_verify skips its 96 MiB avb_malloc. Returns AVB_IO_RESULT_OK. */
static uint32_t fb_avb_get_preloaded_boot(void *ops, const char *part, size_t num_bytes,
                                           const void **out_ptr, size_t *out_bytes) {
    (void)ops;
    if (out_ptr) {
        *out_ptr = 0;
    }
    if (out_bytes) {
        *out_bytes = 0u;
    }
    if (part && (fb_streq(part, "boot") || fb_streq(part, "boot_a") ||
                 fb_streq(part, "boot_b"))) {
        volatile uint64_t *st = fb_rw_stage(fb_self_arena());
        uintptr_t stage_va = (uintptr_t)st[0];
        size_t stage_cap = (size_t)st[2];
        if (stage_va != 0u && num_bytes <= stage_cap) {
            if (out_ptr) {
                *out_ptr = (const void *)stage_va;
            }
            if (out_bytes) {
                *out_bytes = num_bytes;
            }
        }
    }
    return 0u;
}

/* ============================================================================
 * EVT_FASTBOOT_BOOT full staging (Android) + EFI1 mailbox (.efi).
 * Returns 1 on success (mirror tail-jumps to cmd_continue), 0 on invalid image.
 * ============================================================================ */
static uint32_t fb_boot_handle(const L1ApiTable *api, uintptr_t arena_base,
                               const FastbootBootArgs *args) {
    static const char s_mbk[] = "fb_boot";
    if (!args || !args->dl_base || args->dl_size < 0x100u) {
        return 0u;
    }
    const uint8_t *src = (const uint8_t *)args->dl_base;
    uint64_t dl_size = (uint64_t)args->dl_size;

    /* ---- PE/COFF .efi: isolated staging + EFI1 mailbox + resident UEFI launch ---- */
    if (src[0] == (uint8_t)'M' && src[1] == (uint8_t)'Z') {
        uint32_t pe_off = fb_read_le32(src + 0x3Cu);
        if (pe_off < 0x40u || (uint64_t)pe_off + 4u > dl_size ||
            fb_read_le32(src + pe_off) != 0x00004550u) {
            return 0u;
        }
        slot_draw_handoff_screen(api, LK_HANDOFF_UEFI, (uint32_t)dl_size, 1u);
        uint8_t *efi = (uint8_t *)((fb_memalign_fn)FB_SYM_MEMALIGN)(0x1000u, (size_t)dl_size);
        if (!efi) {
            return 0u;
        }
        for (uint64_t i = 0u; i < dl_size; i++) {
            efi[i] = src[i];
        }
        {
            volatile uint32_t *mb = (volatile uint32_t *)FB_SYM_EFI_MAILBOX_VA;
            uint64_t efi_pa = (uintptr_t)efi & 0xFFFFFFFFull;
            fb_put32(mb + 0, 0x31494645u);              /* "EFI1" magic */
            fb_put32(mb + 1, 1u);                       /* version */
            fb_put32(mb + 2, (uint32_t)efi_pa);         /* efi_pa lo */
            fb_put32(mb + 3, (uint32_t)(efi_pa >> 32));  /* efi_pa hi */
            fb_put32(mb + 4, (uint32_t)dl_size);        /* efi_size lo */
            fb_put32(mb + 5, (uint32_t)(dl_size >> 32));
        }
        (void)fb_boot_uefi_launch(api);
        return 0u; /* launch either jumped away or reported its own failure */
    }

    /* ---- ANDROID! boot.img: mblock staging + AVB preloaded hook ---- */
    if (dl_size < 0x1000u ||
        fb_read_le32(src) != 0x52444E41u ||             /* "ANDR" */
        fb_read_le32(src + 4) != 0x2144494Fu) {         /* "OID!" */
        return 0u;
    }
    if (dl_size > (uint64_t)LK_SYM_FB_BOOT_STAGE_MAX) {
        return 0u;
    }

    slot_draw_handoff_screen(api, LK_HANDOFF_RAM_BOOT, (uint32_t)dl_size, 1u);

    uint64_t stage_size = (dl_size + 0xFFFu) & ~0xFFFull;
    if (stage_size < (uint64_t)LK_SYM_FB_BOOT_STAGE_MIN) {
        stage_size = (uint64_t)LK_SYM_FB_BOOT_STAGE_MIN;
    }
    uint64_t alloc_size = stage_size + 0x1000u; /* extra 4 KiB header page below stage_va */

    uintptr_t stage_pa = ((fb_mblock_alloc_fn)FB_SYM_MBLOCK_ALLOC)(
        (size_t)alloc_size, 0x1000u, -1, 0u, 0u, s_mbk);
    if (stage_pa == 0u) {
        return 0u;
    }
    uintptr_t raw_va = 0u;
    if (((fb_vmm_alloc_physical_fn)FB_SYM_VMM_ALLOC_PHYSICAL)(
            FB_SYM_KERNEL_ASPACE, s_mbk, (size_t)alloc_size, &raw_va, 12u,
            stage_pa, 0u, 0u) != 0 || raw_va == 0u) {
        return 0u;
    }
    uint8_t *stage_va = (uint8_t *)(raw_va + 0x1000u);

    /* Mirror the 16 B real LK miniheap chunk header at stage_va-0x10 so
     * boot_linux_fdt's free(get_bootimg_load_addr()) is a clean miniheap free. */
    {
        uint8_t *chunk = (uint8_t *)((fb_memalign_fn)FB_SYM_MEMALIGN)(16u, 32u);
        if (!chunk) {
            return 0u;
        }
        /* NB: pointer arithmetic, not array indexing — `chunk[-0x10u + i]`
         * would wrap the index to 0xfffffff0u in 32-bit unsigned and then
         * zero-extend to a wild 64-bit offset. */
        const uint8_t *chunk_hdr = chunk - 0x10;
        uint8_t *stage_hdr = stage_va - 0x10;
        for (uint32_t i = 0u; i < 16u; i++) {
            stage_hdr[i] = chunk_hdr[i];
        }
    }

    /* Copy image + zero-fill the tail so AVB reads past dl_size see clean zeros. */
    for (uint64_t i = 0u; i < dl_size; i++) {
        stage_va[i] = src[i];
    }
    for (uint64_t i = dl_size; i < stage_size; i++) {
        stage_va[i] = 0u;
    }

    /* Auto-synthesize minimal AVB0 + AVBf hash footer for bare boot images. */
    {
        volatile uint8_t *stage_end = stage_va + stage_size;
        volatile uint8_t *footer = stage_end - 0x40u;
        volatile uint8_t *vbmeta = stage_end - 0x2000u;
        if (fb_read_le32((const void *)footer) != 0x66425641u &&  /* "AVBf" absent */
            dl_size <= stage_size - 0x2000u) {
            volatile uint8_t *desc = vbmeta + 0x100u;
            fb_put32(vbmeta + 0x00, 0x30425641u);            /* "AVB0" */
            fb_put32_be(vbmeta + 0x04, 1u);                  /* required_libavb_version_major */
            fb_put64_be(vbmeta + 0x14, 0x100u);              /* auxiliary_data_block_size */
            fb_put64_be(vbmeta + 0x68, 0xA8u);                /* descriptors_size */
            fb_put64_be(desc + 0x00, 2u);                    /* tag = AVB_DESCRIPTOR_TAG_HASH */
            fb_put64_be(desc + 0x08, 0x98u);                 /* num_bytes_following */
            fb_put64_be(desc + 0x10, dl_size);               /* image_size */
            fb_put32(desc + 0x18, 0x32616873u);              /* "sha2" */
            fb_put32(desc + 0x1C, 0x00003635u);              /* "56" NUL-padded */
            fb_put32_be(desc + 0x38, 4u);                    /* partition_name_len */
            fb_put32_be(desc + 0x40, 32u);                   /* digest_len (32 zero bytes) */
            fb_put32(desc + 0x84, 0x746F6F62u);              /* "boot" */
            fb_put32(footer + 0x00, 0x66425641u);            /* "AVBf" */
            fb_put32_be(footer + 0x04, 1u);                  /* version_major */
            fb_put64_be(footer + 0x0C, dl_size);             /* original_image_size */
            fb_put64_be(footer + 0x14, stage_size - 0x2000u); /* vbmeta_offset */
            fb_put64_be(footer + 0x1C, 0x1000u);             /* vbmeta_size */
        }
    }

    /* Persist the staging record for the RAM bdev + AvbOps hooks. */
    {
        volatile uint64_t *st = fb_rw_stage(arena_base ? arena_base : fb_self_arena());
        st[0] = (uint64_t)(uintptr_t)stage_va;
        st[1] = dl_size;
        st[2] = stage_size;
    }

    /* Hook boot_a / boot_b / boot bdev read pointers (+0x68 read, +0x70 read_block). */
    {
        static const char *const parts[3] = {"boot_a", "boot_b", "boot"};
        for (uint32_t i = 0u; i < 3u; i++) {
            void *bdev = api->bio_open(parts[i]);
            if (bdev) {
                volatile uintptr_t *fns = (volatile uintptr_t *)((uint8_t *)bdev + 0x68u);
                fns[0] = (uintptr_t)&fb_ram_bdev_read;
                fns[1] = (uintptr_t)&fb_ram_bdev_read_block;
            }
        }
    }

    /* Hook AvbOps->get_preloaded_partition (+0x20). */
    {
        volatile uintptr_t *ops_slot = (volatile uintptr_t *)(FB_SYM_AVB_OPS + 0x20u);
        *ops_slot = (uintptr_t)&fb_avb_get_preloaded_boot;
    }

    slot_draw_handoff_screen(api, LK_HANDOFF_RAM_BOOT, (uint32_t)dl_size, 2u);
    if (api->info) {
        api->info("C-SLOT:FBBOOT_OK");
    }
    return 1u;
}

#endif /* LK_FORGE_FB_BOOT_SYMS */
#endif /* LK_FORGE_FB_BOOT_H */
