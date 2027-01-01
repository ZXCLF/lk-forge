#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""slot_c/build_slot_c.py -- Compile ONE freestanding C source to BOTH ARM64 and ARMv7 SLTX payloads,
verify SLTX package integrity, and execute comprehensive positive + negative Unicorn simulations
on BOTH architectures (ARM64 + ARM32).

Usage:
  python slot_c/build_slot_c.py
  python slot_c/build_slot_c.py --arch arm64
  python slot_c/build_slot_c.py --no-emu --out-dir out/slot_c
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

from unicorn import (
    UC_ARCH_ARM,
    UC_ARCH_ARM64,
    UC_HOOK_CODE,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE,
    UC_MEM_WRITE,
    UC_MODE_ARM,
    Uc,
    UcError,
)
from unicorn.arm_const import UC_ARM_REG_PC
from unicorn.arm64_const import (
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from core.paths import find_llvm_tool  # noqa: E402
from core.policy import (  # noqa: E402
    FLAG_BOOT_BANNER,
    FLAG_SLOT_EXEC,
    POLICY_DEFAULT_OFF,
    decode_policy,
    encode_policy,
)
from core.slotfmt import pack_slot_module, verify_slot_package  # noqa: E402
from core.buildinfo import (  # noqa: E402
    DEFAULT_MAINTAINER,
    version_line_ascii,
    version_line_utf8,
)
from core.fbui_ambient_parts.assets import load_device_info_from_profile  # noqa: E402
from core.fbui_pro_parts.symbols import (  # noqa: E402
    FbuiProSymbols,
    SymbolConfigError,
    Z8_OS5_SYMBOLS,
)

DEFAULT_OUT_DIR = ROOT / "out"

API_MAGIC_A64 = 0x0000315650414B4C
API_MAGIC_A32 = 0x31414B4C

# Platform symbol names injected as -DLK_SYM_* when a profile provides them all
# (enables the full fb_boot staging + resident UEFI launch in fb_boot.h).
FB_SYM_FIELDS = (
    "mblock_alloc",
    "vmm_alloc_physical",
    "kernel_aspace",
    "avb_ops",
    "efi_mailbox_va",
    "fb_boot_stage_min",
    "fb_boot_stage_max",
    "memalign",
    "free",
    "va2pa",
    "decompress_kernel",
    "smc_stub",
    "smc_boot_fid",
    "boot_jump",
    "uefi_kernel_pa",
    "uefi_kernel_va",
    "uefi_dtb_pa",
    "uefi_dtb_va",
)


def _c_str_literal(s: str) -> str:
    """Escape a Python str into a C string literal body (ASCII-safe, UTF-8 as \\xNN)."""
    out = []
    for b in s.encode("utf-8"):
        ch = chr(b)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif 32 <= b < 127:
            out.append(ch)
        else:
            out.append(f"\\x{b:02x}")
    return "".join(out)


def profile_defines(profile_path: Path, arch: str) -> tuple[list[str], dict[str, int] | None]:
    """Build -D flag list from a device profile: branding (always) + fb_boot symbols (arm64).

    Returns (define_flags, sym_map). sym_map is None when the profile does not
    carry the complete 18-symbol fbui_pro table (module keeps the demo boot path).
    """
    dev = load_device_info_from_profile(profile_path)
    maintainer = str(dev.get("maintainer") or "").strip() or DEFAULT_MAINTAINER
    built_by = f"Built by {maintainer}."
    mid = _c_str_literal("·")
    defines = [
        f'-DABL_VERSION_LINE="{_c_str_literal(version_line_ascii())}"',
        f'-DABL_BUILT_BY="{_c_str_literal(built_by)}"',
        f'-DAMB_SIG_TAIL=" {mid} {_c_str_literal(version_line_utf8())} '
        f'{mid} {_c_str_literal(built_by)}"',
    ]
    if arch != "arm64":
        return defines, None
    try:
        syms = FbuiProSymbols.from_profile(profile_path)
    except (SymbolConfigError, ValueError, FileNotFoundError):
        return defines, None
    sym_map = {name: getattr(syms, name) for name in FB_SYM_FIELDS}
    defines.append("-DLK_FORGE_FB_BOOT_SYMS")
    for name, val in sym_map.items():
        defines.append(f"-DLK_SYM_{name.upper()}=0x{val:X}ull")
    return defines, sym_map

# ---------------------------------------------------------------------------
# Compile cache: key = hash(arch, flags, source, headers, linker script,
# params, toolchain versions). Stored under out/cache/slot_c/ (gitignored).
# Disable with LK_FORGE_SLOT_C_CACHE=0.
# ---------------------------------------------------------------------------
CACHE_DIR = REPO / "out" / "cache" / "slot_c"
_CACHE_FLAGS_VERSION = "v2"  # bump when target_flags / link flags / key contents change


def _cache_enabled() -> bool:
    return os.environ.get("LK_FORGE_SLOT_C_CACHE", "1") != "0"


def _tool_version(tool: str) -> str:
    try:
        r = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=15)
        return (r.stdout or r.stderr or "").splitlines()[0] if (r.stdout or r.stderr) else "?"
    except Exception:
        return "?"


def _cache_key(arch: str, src: Path, work_part: str, policy_off: int,
               expdb_ring_off: int, clang: str, lld: str, objcopy: str,
               extra_defines: list[str] | None = None) -> str:
    h = hashlib.sha256()
    h.update(f"{arch}|{_CACHE_FLAGS_VERSION}|{work_part}|{policy_off:#x}|{expdb_ring_off:#x}".encode())
    # Style/profile defines select different bodies (e.g. SLOT_FORCE_CLASSIC).
    for define in sorted(extra_defines or []):
        h.update(define.encode())
        h.update(b"\x00")
    h.update(src.read_bytes())
    for p in sorted((ROOT / "include").glob("*.h")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    h.update((ROOT / "link.ld").read_bytes())
    for tool in (clang, lld, objcopy):
        h.update(_tool_version(tool).encode())
    for d in (extra_defines or []):
        h.update(d.encode())
    return h.hexdigest()


def _cache_load(key: str) -> tuple[bytes, bytes] | None:
    f = CACHE_DIR / f"{key}.sltxcache"
    if not f.is_file():
        return None
    try:
        raw = f.read_bytes()
        (len_code, len_sltx) = struct.unpack_from("<QQ", raw, 0)
        off = 16
        code = raw[off:off + len_code]
        sltx = raw[off + len_code:off + len_code + len_sltx]
        if len(code) != len_code or len(sltx) != len_sltx:
            return None
        return code, sltx
    except Exception:
        return None


def _cache_store(key: str, code: bytes, sltx: bytes) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_DIR / f"{key}.tmp"
        tmp.write_bytes(struct.pack("<QQ", len(code), len(sltx)) + code + sltx)
        os.replace(tmp, CACHE_DIR / f"{key}.sltxcache")
    except Exception:
        pass  # cache is best-effort; never fail a build over it


def _find_tool(name: str) -> str:
    found, checked = find_llvm_tool(name)
    if found:
        return found
    raise FileNotFoundError(
        f"required toolchain binary {name!r} not found (checked: {', '.join(checked[:6])}...). "
        "Install LLVM/clang + lld (e.g. MSYS2 `pacman -S mingw-w64-clang-x86_64-clang mingw-w64-clang-x86_64-lld` "
        "or apt `clang lld llvm`) and add it to PATH or set LLVM_DIR / MSYS2_ROOT."
    )


@functools.lru_cache(maxsize=None)
def _tool_takes_posix_paths(tool: str) -> bool:
    """True if `tool` is a Cygwin-target MSYS2 build that rejects Windows-style
    absolute paths (C:\\...) as file arguments.

    Discriminator: cygwin-variant LLVM tools live in the MSYS2 `usr/bin` tree,
    next to cygpath.exe; native ucrt64/mingw64/clang64 builds do not and accept
    Windows paths as-is.
    """
    if os.name != "nt":
        return False
    try:
        return (Path(tool).resolve().parent / "cygpath.exe").is_file()
    except OSError:
        return False


def _tool_arg(tool: str, p) -> str:
    """Convert a file argument to the path style `tool` understands.

    Cygwin-target tools need POSIX style (/c/...); native tools keep Windows
    paths. Relative paths pass through unchanged (both styles accept them).
    """
    s = str(p)
    if _tool_takes_posix_paths(tool) and len(s) >= 3 and s[1] == ":" and s[2] in "\\/":
        return "/" + s[0].lower() + s[2:].replace("\\", "/")
    return s


def compile_arch(
    arch: str,
    src: Path,
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    work_part: str = "lk_a",
    policy_off: int = POLICY_DEFAULT_OFF,
    expdb_ring_off: int = 0x7E00000,
    extra_defines: list[str] | None = None,
) -> tuple[bytes, bytes]:
    clang = _find_tool("clang")
    lld = _find_tool("lld")
    objcopy = _find_tool("llvm-objcopy")

    # compile cache (transparent; key covers source, headers, params, tools)
    ckey: str | None = None
    if _cache_enabled():
        ckey = _cache_key(arch, src, work_part, policy_off, expdb_ring_off,
                           clang, lld, objcopy, extra_defines)
        hit = _cache_load(ckey)
        if hit is not None:
            code, sltx = hit
            print(
                f"[BUILD] {arch:5s}: cache hit code={len(code):4d} B, "
                f"sltx={len(sltx):4d} B, sha256={hashlib.sha256(code).hexdigest()[:16]}"
            )
            return code, sltx

    out_dir.mkdir(parents=True, exist_ok=True)
    obj = out_dir / f"{src.stem}_{arch}.o"
    elf = out_dir / f"{src.stem}_{arch}.elf"
    raw = out_dir / f"{src.stem}_{arch}.bin"
    sltx_path = out_dir / f"{src.stem}_{arch}.sltx"

    env = os.environ.copy()
    tool_dir = str(Path(clang).parent)
    env["PATH"] = tool_dir + os.pathsep + env.get("PATH", "")

    if arch == "arm64":
        target_flags = ["--target=aarch64-none-elf", "-mgeneral-regs-only", "-mstrict-align"]
        ld_emul = "aarch64elf"
    elif arch == "armv7":
        # MTK ARMv7 LK runs with SCTLR.A = 1 (strict alignment checking); forbid unaligned ldrh/strh/ldr/str.
        target_flags = ["--target=armv7a-none-eabihf", "-marm", "-mfloat-abi=soft", "-mno-unaligned-access"]
        ld_emul = "armelf"
    else:
        raise ValueError(f"unsupported arch: {arch!r}")

    if not work_part or not all(ch.isalnum() or ch == "_" for ch in work_part):
        raise ValueError(f"invalid work_part identifier: {work_part!r}")

    define_flags = [
        f"-DSLOT_DEFAULT_WORK_PART_IDENT={work_part}",
        f"-DPOLICY_DEFAULT_OFF=0x{policy_off:X}u",
        f"-DSLOT_EXPDB_RING_OFF=0x{expdb_ring_off:X}u",
    ]
    for extra in extra_defines or []:
        if not isinstance(extra, str) or not extra:
            raise ValueError(f"invalid extra define: {extra!r}")
        body = extra[2:] if extra.startswith("-D") else extra
        name = body.split("=", 1)[0]
        if (
            not name
            or not (name[0].isalpha() or name[0] == "_")
            or not all(ch.isalnum() or ch == "_" for ch in name)
        ):
            raise ValueError(f"invalid extra define name: {extra!r}")
        define_flags.append(f"-D{body}")

    cmd_cc = [
        clang,
        *target_flags,
        *define_flags,
        "-std=c11",
        "-ffreestanding",
        "-nostdlib",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fPIC",
        "-Oz",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        _tool_arg(clang, ROOT / "include"),
        "-c",
        _tool_arg(clang, src),
        "-o",
        _tool_arg(clang, obj),
    ]
    r = subprocess.run(cmd_cc, cwd=str(ROOT), capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"clang ({arch}) failed:\n{r.stdout}\n{r.stderr}")

    cmd_ld = [
        lld,
        "-flavor",
        "gnu",
        "-m",
        ld_emul,
        "-T",
        _tool_arg(lld, ROOT / "link.ld"),
        "--no-dynamic-linker",
        "-Bstatic",
        _tool_arg(lld, obj),
        "-o",
        _tool_arg(lld, elf),
    ]
    r_ld = subprocess.run(cmd_ld, cwd=str(ROOT), capture_output=True, text=True, env=env)
    if r_ld.returncode != 0:
        raise RuntimeError(f"ld.lld ({arch}) failed:\n{r_ld.stdout}\n{r_ld.stderr}")

    r2 = subprocess.run(
        [objcopy, "-O", "binary", _tool_arg(objcopy, elf), _tool_arg(objcopy, raw)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
    )
    if r2.returncode != 0:
        raise RuntimeError(f"llvm-objcopy ({arch}) failed:\n{r2.stderr}")

    code = raw.read_bytes()
    sltx = pack_slot_module(code)
    verified = verify_slot_package(sltx)
    assert verified["valid"], f"SLTX package verification failed for {arch}: {verified}"
    sltx_path.write_bytes(sltx)
    print(
        f"[BUILD] {arch:5s}: code={len(code):4d} B, sltx={len(sltx):4d} B, "
        f"sha256={hashlib.sha256(code).hexdigest()[:16]} (SLTX CRC OK)"
    )
    if ckey is not None:
        _cache_store(ckey, code, sltx)
    return code, sltx


def _make_bcab(tries_a: int = 1, tries_b: int = 0, *, corrupt_crc: bool = False) -> bytes:
    bcab = bytearray(32)
    bcab[4:8] = b"BCAB"
    bcab[0x0C] = (tries_a << 4) | 7
    bcab[0x0E] = (tries_b << 4) | 6
    crc = zlib.crc32(bcab[:28]) & 0xFFFFFFFF
    if corrupt_crc:
        crc ^= 0x1
    struct.pack_into("<I", bcab, 28, crc)
    return bytes(bcab)


def _make_pe_efi(size: int = 0x400) -> bytes:
    buf = bytearray(size)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    return bytes(buf)


def _emu_verify_arch(
    arch: str,
    code: bytes,
    *,
    work_part: str = "lk_a",
    policy_off: int = POLICY_DEFAULT_OFF,
    expdb_ring_off: int = 0x7E00000,
    fb_syms: dict[str, int] | None = None,
) -> None:
    is_a64 = arch == "arm64"
    BASE = 0x10000000
    API = 0x10080000
    UI_STATE = 0x10082000
    ARGS_ADDR = 0x10084000
    DL_ADDR = 0x10088000
    ALLOC_BASE = 0x100A0000
    STACK = 0x100F0000
    STUB_BASE = 0x10090000
    SENTINEL = 0x10098000
    RW_ARENA = BASE + 0x200000
    BDEV_BASE = 0x10100000
    STAGE_VA = 0x500000000
    STAGE_MAP = 0x8001000

    INFO_STUB = STUB_BASE + 0x00
    OPEN_STUB = STUB_BASE + 0x10
    READ_STUB = STUB_BASE + 0x20
    CLOSE_STUB = STUB_BASE + 0x30
    KEY_STUB = STUB_BASE + 0x40
    WRITE_STUB = STUB_BASE + 0x50
    MEMALIGN_STUB = STUB_BASE + 0x60
    FAIL_STUB = STUB_BASE + 0x70

    fb_mode = bool(fb_syms) and is_a64

    mu = Uc(UC_ARCH_ARM64 if is_a64 else UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(BASE, 0x100000)
    mu.mem_write(BASE, code)

    ret_insn = struct.pack("<I", 0xD65F03C0 if is_a64 else 0xE12FFF1E)
    for stub in (INFO_STUB, OPEN_STUB, READ_STUB, CLOSE_STUB, KEY_STUB, WRITE_STUB, MEMALIGN_STUB, FAIL_STUB):
        mu.mem_write(stub, ret_insn)

    ptr_fmt = "<Q" if is_a64 else "<I"
    pair_fmt = "<QQ" if is_a64 else "<II"
    ptr_sz = 8 if is_a64 else 4

    def write_api(magic: int) -> None:
        tbl = bytearray(26 * ptr_sz)
        entries = {
            0: magic,
            1: INFO_STUB,
            2: OPEN_STUB,
            3: READ_STUB,
            4: CLOSE_STUB,
            9: KEY_STUB,
            17: WRITE_STUB,
            19: UI_STATE,
            24: MEMALIGN_STUB,
            25: FAIL_STUB,
        }
        for idx, val in entries.items():
            struct.pack_into(ptr_fmt, tbl, idx * ptr_sz, val)
        mu.mem_write(API, bytes(tbl))

    write_api(API_MAGIC_A64 if is_a64 else API_MAGIC_A32)

    # ---- fb_boot full-staging mode: map platform symbol stubs + target regions ----
    sym_stub: dict[str, int] = {}
    if fb_mode:
        assert fb_syms is not None
        mu.mem_map(RW_ARENA, 0x1000)
        mu.mem_map(BDEV_BASE, 0x10000)
        mu.mem_map(STAGE_VA, STAGE_MAP)
        mu.mem_map(fb_syms["uefi_kernel_va"], 0x7C80000)
        mu.mem_map(fb_syms["uefi_dtb_va"], 0x400000)
        for data_sym in ("avb_ops", "efi_mailbox_va"):
            page = fb_syms[data_sym] & ~0xFFF
            try:
                mu.mem_map(page, 0x1000)
            except UcError:
                pass  # already covered by an adjacent mapping
        for fn_sym in ("mblock_alloc", "vmm_alloc_physical", "memalign", "free",
                       "va2pa", "decompress_kernel", "boot_jump"):
            addr = fb_syms[fn_sym]
            page = addr & ~0xFFF
            try:
                mu.mem_map(page, 0x1000)
            except UcError:
                pass
            mu.mem_write(addr, ret_insn)
            sym_stub[fn_sym] = addr
        # Fake RAWBOOT-UEFI resident image served from work_part@0x800000:
        #   [2048 B header][0x800 gz blob][dtb @ align_up(0x800+0x800, 0x800)=0x1000]
        ukp = fb_syms["uefi_kernel_pa"]
        udp = fb_syms["uefi_dtb_pa"]
        hdr = bytearray(2048)
        hdr[0:8] = b"ANDROID!"
        struct.pack_into("<I", hdr, 8, 0x800)          # kernel_size (decompressed)
        struct.pack_into("<I", hdr, 12, ukp)           # kernel_pa
        struct.pack_into("<I", hdr, 32, udp)           # dtb_pa
        struct.pack_into("<I", hdr, 36, 0x800)         # blob_size (gz)
        hdr[48:56] = b"RAWBOOT-"
        # FDT magic 0xd00dfeed is stored BIG-endian in the blob (bytes D0 0D FE ED);
        # the code LE-loads it as 0xEDFE0DD0 (same check as uefi_boot.py).
        dtb = struct.pack(">II", 0xD00DFEED, 0x100) + b"\xD1" * 0xF8
        uefi_img = bytes(hdr) + b"\x99" * 0x800 + dtb
        state_extra: dict[str, object] = {
            "uefi_img": uefi_img,
            "mbump_pa": 0x60000000,
            "boot_jump": None,
            "bdev_ptr": BDEV_BASE,
        }
    else:
        state_extra = {}

    state: dict[str, object] = {
        "infos": [],
        "fails": [],
        "writes": [],
        "handles": {},
        "next_h": 0x100,
        "misc_bcab": _make_bcab(1, 0),
        "policy_raw": encode_policy(flags=FLAG_SLOT_EXEC, active_slot=0, boot_ticket=2),
        "expdb_page0": b"parse g_rgu_status: 0x0\n[AB] ab_suffix: _a\x00\x01tail_bytes_ok!",
        "keys": {1: 0, 2: 0},
        "alloc_ptr": ALLOC_BASE,
        **state_extra,
    }

    def read_cstr(uc: Uc, ptr: int, maxlen: int = 96) -> str:
        return bytes(uc.mem_read(ptr, maxlen)).split(b"\x00", 1)[0].decode("ascii", "replace")

    def hook(uc: Uc, addr: int, _size: int, _ud: object) -> None:
        if addr == INFO_STUB:
            sptr = uc.reg_read(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0)
            state["infos"].append(read_cstr(uc, sptr))
        elif addr == FAIL_STUB:
            sptr = uc.reg_read(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0)
            state["fails"].append(read_cstr(uc, sptr))
        elif addr == KEY_STUB:
            code_k = uc.reg_read(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0)
            v = int(state["keys"].get(code_k, 0))
            uc.reg_write(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0, v)
        elif addr == OPEN_STUB:
            sptr = uc.reg_read(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0)
            label = read_cstr(uc, sptr, 32)
            if fb_mode:
                # Return a mapped fake bdev_t struct so +0x68/+0x70 hook writes land in RAM.
                h = int(state["bdev_ptr"])
                state["bdev_ptr"] = h + 0x100
                uc.mem_write(h, b"\x00" * 0x100)
            else:
                h = int(state["next_h"])
                state["next_h"] = h + 1
            state["handles"][h] = label
            uc.reg_write(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0, h)
        elif addr == READ_STUB:
            if is_a64:
                h = uc.reg_read(UC_ARM64_REG_X0)
                dst = uc.reg_read(UC_ARM64_REG_X1)
                off = uc.reg_read(UC_ARM64_REG_X2)
                n = uc.reg_read(UC_ARM64_REG_X3)
            else:
                h = uc.reg_read(UC_ARM_REG_R0)
                dst = uc.reg_read(UC_ARM_REG_R1)
                off = uc.reg_read(UC_ARM_REG_R2) | (uc.reg_read(UC_ARM_REG_R3) << 32)
                sp = uc.reg_read(UC_ARM_REG_SP)
                n = struct.unpack("<I", bytes(uc.mem_read(sp, 4)))[0]
            label = state["handles"].get(h, "")
            if label == "misc" and off == 0x800:
                blob = bytes(state["misc_bcab"])[:n]
            elif label in (work_part, "lk_a", "lk_b", "lk") and off == policy_off:
                blob = bytes(state["policy_raw"])[:n]
            elif label == "expdb" and off == expdb_ring_off:
                blob = bytes(state["expdb_page0"]).ljust(n, b"\x00")[:n]
            elif fb_mode and label == work_part and 0x800000 <= off < 0x800000 + len(state["uefi_img"]):
                img = bytes(state["uefi_img"])
                blob = img[off - 0x800000: off - 0x800000 + n]
            else:
                blob = b""
            if blob:
                uc.mem_write(dst, blob)
            uc.reg_write(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0, len(blob))
        elif addr == WRITE_STUB:
            if is_a64:
                h = uc.reg_read(UC_ARM64_REG_X0)
                src = uc.reg_read(UC_ARM64_REG_X1)
                off = uc.reg_read(UC_ARM64_REG_X2)
                n = uc.reg_read(UC_ARM64_REG_X3)
            else:
                h = uc.reg_read(UC_ARM_REG_R0)
                src = uc.reg_read(UC_ARM_REG_R1)
                off = uc.reg_read(UC_ARM_REG_R2) | (uc.reg_read(UC_ARM_REG_R3) << 32)
                sp = uc.reg_read(UC_ARM_REG_SP)
                n = struct.unpack("<I", bytes(uc.mem_read(sp, 4)))[0]
            label = state["handles"].get(h, "")
            data = bytes(uc.mem_read(src, n))
            state["writes"].append((label, off, data))
            uc.reg_write(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0, n)
        elif addr == MEMALIGN_STUB:
            if is_a64:
                align = uc.reg_read(UC_ARM64_REG_X0)
                sz = uc.reg_read(UC_ARM64_REG_X1)
            else:
                align = uc.reg_read(UC_ARM_REG_R0)
                sz = uc.reg_read(UC_ARM_REG_R1)
            cur = int(state["alloc_ptr"])
            if align > 0 and (cur % align) != 0:
                cur = (cur + align - 1) & ~(align - 1)
            state["alloc_ptr"] = cur + sz
            uc.reg_write(UC_ARM64_REG_X0 if is_a64 else UC_ARM_REG_R0, cur)

    mu.hook_add(UC_HOOK_CODE, hook, begin=STUB_BASE, end=FAIL_STUB + 4)

    def sym_hook(uc: Uc, addr: int, _size: int, _ud: object) -> None:
        """Platform symbol stubs (fb_boot full-staging mode, ARM64 regs)."""
        if os.environ.get("LK_FORGE_EMU_DEBUG"):
            print(f"[SYM] hit 0x{addr:x}")
        if addr == sym_stub.get("mblock_alloc"):
            size = uc.reg_read(UC_ARM64_REG_X0)
            fixed = uc.reg_read(UC_ARM64_REG_X3)
            if fixed:
                uc.reg_write(UC_ARM64_REG_X0, fixed)  # fixed-PA request honored
                return
            pa = int(state["mbump_pa"])
            state["mbump_pa"] = pa + ((size + 0xFFFF) & ~0xFFFF)
            uc.reg_write(UC_ARM64_REG_X0, pa)
        elif addr == sym_stub.get("vmm_alloc_physical"):
            va_out = uc.reg_read(UC_ARM64_REG_X3)
            uc.mem_write(va_out, struct.pack("<Q", STAGE_VA))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == sym_stub.get("memalign"):
            align = uc.reg_read(UC_ARM64_REG_X0)
            sz = uc.reg_read(UC_ARM64_REG_X1)
            cur = int(state["alloc_ptr"])
            if align > 0 and (cur % align) != 0:
                cur = (cur + align - 1) & ~(align - 1)
            state["alloc_ptr"] = cur + sz
            uc.reg_write(UC_ARM64_REG_X0, cur)
        elif addr == sym_stub.get("free"):
            return
        elif addr == sym_stub.get("va2pa"):
            uc.reg_write(UC_ARM64_REG_X0, 0)  # unmapped -> forces the vmm_alloc path
        elif addr == sym_stub.get("decompress_kernel"):
            dst = uc.reg_read(UC_ARM64_REG_X1)
            ln = uc.reg_read(UC_ARM64_REG_X2)
            uc.mem_write(dst, struct.pack("<I", 0x01000701) + b"\x00" * max(0, ln - 4))
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == sym_stub.get("boot_jump"):
            state["boot_jump"] = (uc.reg_read(UC_ARM64_REG_X2), uc.reg_read(UC_ARM64_REG_X3))

    for _sa in sym_stub.values():
        mu.hook_add(UC_HOOK_CODE, sym_hook, begin=_sa, end=_sa)
    if not is_a64:
        def on_arm32_align(uc: Uc, access: int, address: int, size: int, _value: int, _ud: Any) -> None:
            if size in (2, 4, 8) and (address & (size - 1)) != 0:
                pc = uc.reg_read(UC_ARM_REG_PC)
                rw = "WRITE" if access == UC_MEM_WRITE else "READ"
                raise AssertionError(
                    f"ARMv7 SCTLR.A=1 alignment fault ({rw}): size={size} addr=0x{address:08x} pc=0x{pc:08x}"
                )

        mu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, on_arm32_align)

    def call(event: int, arg: int = 0, limit: int = 100000) -> int:
        state["infos"].clear()
        state["fails"].clear()
        state["writes"].clear()
        state["alloc_ptr"] = ALLOC_BASE
        if fb_mode:
            state["boot_jump"] = None
        if is_a64:
            mu.reg_write(UC_ARM64_REG_SP, STACK)
            mu.reg_write(UC_ARM64_REG_LR, SENTINEL)
            mu.reg_write(UC_ARM64_REG_X0, BASE)
            mu.reg_write(UC_ARM64_REG_X1, len(code))
            mu.reg_write(UC_ARM64_REG_X2, API)
            mu.reg_write(UC_ARM64_REG_X3, event)
            mu.reg_write(UC_ARM64_REG_X4, arg)
            try:
                mu.emu_start(BASE, SENTINEL, count=limit)
            except UcError:
                if os.environ.get("LK_FORGE_EMU_DEBUG"):
                    from unicorn.arm64_const import UC_ARM64_REG_PC
                    print(f"[FAULT] evt={event} pc=0x{mu.reg_read(UC_ARM64_REG_PC) - BASE:x}")
                raise
            return mu.reg_read(UC_ARM64_REG_X0)
        mu.mem_write(STACK, struct.pack("<I", arg & 0xFFFFFFFF))
        mu.reg_write(UC_ARM_REG_SP, STACK)
        mu.reg_write(UC_ARM_REG_LR, SENTINEL)
        mu.reg_write(UC_ARM_REG_R0, BASE)
        mu.reg_write(UC_ARM_REG_R1, len(code))
        mu.reg_write(UC_ARM_REG_R2, API)
        mu.reg_write(UC_ARM_REG_R3, event)
        mu.emu_start(BASE, SENTINEL, count=limit)
        return mu.reg_read(UC_ARM_REG_R0)

    tag = "A64" if is_a64 else "A32"

    # 1. Negative control: invalid API magic fails closed
    write_api(0xDEADBEEF)
    assert call(0, 0) == 0 and not state["infos"]
    # On ARM64, high 16 bits of api->magic carry runtime capability flags (e.g. LK_CAP_WRITE_GUARD = 1<<0)
    write_api((API_MAGIC_A64 | (1 << 48)) if is_a64 else API_MAGIC_A32)

    # 2. EVT_LEGACY_STG1 (0)
    assert call(0, 0) == 1 and state["infos"] == [f"SLTX-C:{tag}_ALIVE"], state["infos"]

    # 3. EVT_EARLY_INIT (1) & EVT_FASTBOOT_LOGO (2)
    ui = bytearray(64)
    struct.pack_into("<I", ui, 0x1C, 99)  # drawn = 99
    struct.pack_into("<I", ui, 0x34, FLAG_SLOT_EXEC | FLAG_BOOT_BANNER)
    mu.mem_write(UI_STATE, bytes(ui))
    assert call(1, 0) == 1 and state["infos"] == ["SLTX-C:EARLY_INIT"]
    assert struct.unpack_from("<I", bytes(mu.mem_read(UI_STATE, 64)), 0x1C)[0] == 0
    assert call(2, 0) == 1 and state["infos"] == ["SLTX-C:LOGO_OK"]
    assert struct.unpack_from("<I", bytes(mu.mem_read(UI_STATE, 64)), 0x1C)[0] == 1
    # Negative logo: POLICY_FLAG_SLOT_EXEC cleared -> returns 0 (fallback to stock)
    struct.pack_into("<I", ui, 0x34, 0)
    mu.mem_write(UI_STATE, bytes(ui))
    assert call(2, 0) == 0

    # 4. EVT_FASTBOOT_TICK (3): Vol-Dn rising edge advances sel; dual-vol combo returns 2
    state["keys"] = {1: 0, 2: 1}
    assert call(3, 0) == 1
    assert struct.unpack_from("<I", bytes(mu.mem_read(UI_STATE, 64)), 0x04)[0] == 1
    # Holding same key does not double-advance
    assert call(3, 0) == 0
    state["keys"] = {1: 1, 2: 1}
    assert call(3, 0) == 2 and state["infos"] == ["SLTX-C:COMBO_VOL"]

    # 5. EVT_BOOT_BANNER (4): off -> 0, on -> 1
    assert call(4, 0) == 0
    struct.pack_into("<I", ui, 0x34, FLAG_SLOT_EXEC | FLAG_BOOT_BANNER)
    mu.mem_write(UI_STATE, bytes(ui))
    assert call(4, 0) == 1 and state["infos"] == ["SLTX-C:BANNER_OK"]

    # 6. EVT_FASTBOOT_BOOT (5): ANDROID!, PE/COFF MZ+PE, and negative controls
    if fb_mode:
        # Full staging path: mblock + VMM + miniheap mirror + zero tail + synthetic
        # AVB0/AVBf footer + boot_a/boot_b/boot RAM bdev hooks + AvbOps hook.
        boot_img = bytearray(b"ANDROID!" + b"\xAB" * (0x1000 - 8))
        mu.mem_write(DL_ADDR, bytes(boot_img))
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(boot_img)))
        if os.environ.get("LK_FORGE_EMU_DEBUG"):
            trace: list[int] = []

            def trace_hook(uc: Uc, addr: int, _size: int, _ud: object) -> None:
                trace.append(addr - BASE)

            for ta in (0x1F8, 0x778, 0x7B8, 0x7C8, 0x808, 0x80C):
                mu.hook_add(UC_HOOK_CODE, trace_hook, begin=BASE + ta, end=BASE + ta)

            def step_hook(uc: Uc, addr: int, _size: int, _ud: object) -> None:
                x0 = uc.reg_read(UC_ARM64_REG_X0)
                print(f"[STEP] pc=0x{addr - BASE:x} x0=0x{x0:x}")

            mu.hook_add(UC_HOOK_CODE, step_hook, begin=BASE + 0x778, end=BASE + 0x7B8)

            from unicorn import UC_HOOK_MEM_INVALID

            def mem_invalid(uc: Uc, access: int, address: int, size: int, value: int, _ud: object) -> bool:
                pc = uc.reg_read(UC_ARM64_REG_PC)
                print(f"[MEM-INVALID] access={access} addr=0x{address:x} size={size} pc=0x{pc - BASE:x}")
                return False

            mu.hook_add(UC_HOOK_MEM_INVALID, mem_invalid)
            print("[DBG] DL bytes:", bytes(mu.mem_read(DL_ADDR, 16)))
            print("[DBG] ARGS:", struct.unpack(pair_fmt, bytes(mu.mem_read(ARGS_ADDR, 16))))
        rc5 = call(5, ARGS_ADDR, limit=0)
        if os.environ.get("LK_FORGE_EMU_DEBUG"):
            print(f"[TRACE] rc={rc5} reached: {[hex(t) for t in trace]}")
        assert rc5 == 1 and state["infos"] == ["C-SLOT:FBBOOT_OK"], (rc5, state["infos"], state["fails"])
        stage_va = STAGE_VA + 0x1000
        stage_min = fb_syms["fb_boot_stage_min"]
        assert bytes(mu.mem_read(stage_va, 16)) == bytes(boot_img[:16])
        assert bytes(mu.mem_read(stage_va + stage_min - 0x40, 4)) == b"AVBf"
        assert bytes(mu.mem_read(stage_va + stage_min - 0x2000, 4)) == b"AVB0"
        rec = struct.unpack("<QQQ", bytes(mu.mem_read(RW_ARENA + 0x100, 24)))
        assert rec == (stage_va, len(boot_img), stage_min), rec
        hooked = 0
        for h, label in state["handles"].items():
            if label in ("boot_a", "boot_b", "boot"):
                fns = struct.unpack("<QQ", bytes(mu.mem_read(h + 0x68, 16)))
                assert fns[0] != 0 and fns[1] != 0, (label, fns)
                hooked += 1
        assert hooked == 3, hooked
        avb_slot = struct.unpack("<Q", bytes(mu.mem_read(fb_syms["avb_ops"] + 0x20, 8)))[0]
        assert avb_slot != 0

        # EFI path: isolated staging + EFI1 mailbox + full resident UEFI launch chain.
        efi_img = _make_pe_efi(0x400)
        mu.mem_write(DL_ADDR, efi_img)
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(efi_img)))
        assert call(5, ARGS_ADDR, limit=0) == 0
        assert state["infos"] == ["UEFI:JUMP", "UEFI: JUMP RETURNED"], state["infos"]
        mb = struct.unpack("<IIQQ", bytes(mu.mem_read(fb_syms["efi_mailbox_va"], 24)))
        assert mb[0] == 0x31494645 and mb[1] == 1, mb   # "EFI1", version 1
        assert 0 < mb[2] < 0x100000000 and mb[3] == len(efi_img), mb
        assert state["boot_jump"] == (fb_syms["uefi_kernel_pa"], fb_syms["uefi_dtb_pa"])
        kword = struct.unpack("<I", bytes(mu.mem_read(fb_syms["uefi_kernel_va"], 4)))[0]
        assert kword == 0x01000701, hex(kword)
        dword = struct.unpack("<I", bytes(mu.mem_read(fb_syms["uefi_dtb_va"], 4)))[0]
        assert dword == 0xEDFE0DD0, hex(dword)

        # Negative: 4-byte "ANDR" without "OID!" fails closed (no staging, no hooks)
        bad_img = b"ANDRXXXX" + b"\x00" * (0x1000 - 8)
        mu.mem_write(DL_ADDR, bad_img)
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(bad_img)))
        assert call(5, ARGS_ADDR) == 0 and not state["fails"] and state["infos"] == []
    else:
        boot_img = bytearray(b"ANDROID!" + b"\xAB" * (0x1000 - 8))
        struct.pack_into("<I", boot_img, 0x24, 0x800)  # valid 2 KiB Android page_size
        mu.mem_write(DL_ADDR, bytes(boot_img))
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(boot_img)))
        assert call(5, ARGS_ADDR) == 1 and state["infos"] == ["C-SLOT:FBBOOT_OK"]
        if is_a64:
            assert bytes(mu.mem_read(ALLOC_BASE, 16)) == bytes(boot_img[:16])

        efi_img = _make_pe_efi(0x400)
        mu.mem_write(DL_ADDR, efi_img)
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(efi_img)))
        if is_a64:
            assert call(5, ARGS_ADDR) == 1 and state["infos"] == ["C-SLOT:FBBOOT_EFI_OK"]
        else:
            assert call(5, ARGS_ADDR) == 0 and state["fails"] == ["c-slot:efi-unsupported-a32"]
            # Negative: invalid Android page_size on ARM32 fails closed
            bad_pg = bytearray(boot_img)
            struct.pack_into("<I", bad_pg, 0x24, 0x1234)
            mu.mem_write(DL_ADDR, bytes(bad_pg))
            mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(bad_pg)))
            assert call(5, ARGS_ADDR) == 0 and state["fails"] == ["c-slot:bad-pagesz"]

        # Negative: 4-byte "ANDR" without "OID!" must fail-closed with fastboot_fail
        bad_img = b"ANDRXXXX" + b"\x00" * (0x1000 - 8)
        mu.mem_write(DL_ADDR, bad_img)
        mu.mem_write(ARGS_ADDR, struct.pack(pair_fmt, DL_ADDR, len(bad_img)))
        assert call(5, ARGS_ADDR) == 0 and state["fails"] == ["c-slot:bad-magic"]

    # 7. EVT_ISSUE_TICKET (6): valid PLCY -> ticket 2->3; corrupt PLCY CRC -> rejected (0 writes)
    assert call(6, 0) == 1 and len(state["writes"]) == 1
    w_part, w_off, w_data = state["writes"][0]
    assert w_part == work_part and w_off == policy_off
    dec = decode_policy(w_data)
    assert dec["valid"] and dec["boot_ticket"] == 3, dec

    bad_pol = bytearray(encode_policy(flags=FLAG_SLOT_EXEC, boot_ticket=2))
    bad_pol[28] ^= 0xFF
    state["policy_raw"] = bytes(bad_pol)
    assert call(6, 0) == 0 and not state["writes"]

    # 8. EVT_REMOTE_CMD (7): PING, STATUS, RESET_AB_RETRY (+ negative corrupt CRC), EXPDB_PAGE (+ OOB)
    assert call(7, 1) == 1 and state["infos"] == [f"REMOTE:PONG_{tag}"]
    assert call(7, 3) == 1 and state["infos"] == [f"REMOTE:STATUS_{tag}"]

    state["misc_bcab"] = _make_bcab(1, 0)
    assert call(7, 2) == 1 and len(state["writes"]) == 1
    out_bcab = state["writes"][0][2]
    assert (out_bcab[0x0C] >> 4) & 7 == 7 and (out_bcab[0x0E] >> 4) & 7 == 7
    assert struct.unpack_from("<I", out_bcab, 28)[0] == (zlib.crc32(out_bcab[:28]) & 0xFFFFFFFF)

    # Negative: corrupt BCAB CRC must refuse write
    state["misc_bcab"] = _make_bcab(1, 0, corrupt_crc=True)
    assert call(7, 2) == 0 and not state["writes"]

    # EXPDB_PAGE page 0 succeeds and sanitizes non-printable bytes to '.'
    assert call(7, 0x100) == 1 and len(state["infos"]) == 1
    assert state["infos"][0].startswith("parse g_rgu_status: 0x0.[AB] ab_suffix: _a..tail_bytes_ok!")
    # Negative: out-of-bounds expdb page (>= 32768) rejected fail-closed
    assert call(7, 0x100 + 32768) == 0 and not state["infos"]

    print(f"[EMU-{tag}] PASS: all 8 events + negative controls verified (ARM64/ARM32 parity)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile & Unicorn-verify cross-arch freestanding C SLTX slot")
    ap.add_argument("--arch", choices=("all", "arm64", "armv7"), default="all")
    ap.add_argument("--src", default=str(ROOT / "src" / "slot_universal.c"))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--work-part", default="lk_a", help="Default work partition name for EVT_ISSUE_TICKET")
    ap.add_argument("--policy-off", default=f"0x{POLICY_DEFAULT_OFF:X}", help="POLICY page byte offset")
    ap.add_argument("--expdb-ring-off", default="0x7E00000", help="2 MiB expdb tail ring byte offset")
    ap.add_argument("--no-emu", action="store_true", help="Compile & pack SLTX only (skip Unicorn checks)")
    ap.add_argument("--profile", default=None,
                    help="Device profile TOML: injects versioned branding + (arm64) the full "
                    "fb_boot staging/UEFI symbol table when the profile carries all 18 fbui_pro symbols")
    a = ap.parse_args(argv)

    src = Path(a.src)
    out_dir = Path(a.out_dir)
    policy_off = int(a.policy_off, 0)
    expdb_ring_off = int(a.expdb_ring_off, 0)
    arches = ("arm64", "armv7") if a.arch == "all" else (a.arch,)
    profile = Path(a.profile) if a.profile else None

    for arch in arches:
        extra_defines: list[str] | None = None
        fb_syms: dict[str, int] | None = None
        if profile is not None:
            extra_defines, fb_syms = profile_defines(profile, arch)
            if arch == "arm64":
                mode = "full fb_boot + UEFI" if fb_syms else "demo boot (profile lacks fbui_pro symbols)"
                print(f"[PROFILE] {profile.name} [{arch}]: {mode}")
        code, _sltx = compile_arch(
            arch,
            src,
            out_dir=out_dir,
            work_part=a.work_part,
            policy_off=policy_off,
            expdb_ring_off=expdb_ring_off,
            extra_defines=extra_defines,
        )
        if not a.no_emu:
            _emu_verify_arch(
                arch,
                code,
                work_part=a.work_part,
                policy_off=policy_off,
                expdb_ring_off=expdb_ring_off,
                fb_syms=fb_syms,
            )

    print(f"CROSS-ARCH FREESTANDING C SLTX: ALL PASS ({' + '.join(arches)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
