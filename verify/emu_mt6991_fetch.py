#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify/emu_mt6991_fetch.py -- offline Unicorn emulation of the MT6991 fastboot fetch handler.

Builds the forged image in memory from the frozen baseline (never writes files) and runs
the real handler code at FETCH_ENTRY_BIN with stubbed stock functions (bio_open_label,
bio_read, bio_close, memalign, free, snprintf, memset, fastboot send/okay/fail).

Covered:
  T1  single-chunk success: DATA%08x header + exact body + OKAY, open/read/close/free
  T2  multi-chunk (0x20000 -> 4 x 0x8000) body and read offsets
  T3  non-zero offset slice
  T4..T12 strict argument validation (no 0x, 0X, empty 0x, junk, missing colon,
           zero length, u64 overflow, >u32 length, empty partition name, extra colon)
  T13 unknown partition -> FAIL without close
  T14/T22 out-of-bounds offset+len -> FAIL + close, no DATA
  T15 memalign failure -> FAIL + close, no DATA
  T16 short read -> zero-filled full body then FAIL (host never stalls)
  T17 send failure at DATA header -> FAIL + close/free
  T18 exact end boundary succeeds; T19 one-byte fetch
  T20 handler starts with BTI C; callee-saved x19..x27 preserved on every path
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.profile_loader import load_profile
from core.layout import layout_from_profile
from core.mt6991_patches import (
    emit_mt6991_minimal_patches,
    ALIAS,
    FETCH_ENTRY_BIN,
    FASTBOOT_SEND_BIN,
    FASTBOOT_OKAY_BIN,
    FASTBOOT_FAIL_BIN,
    FASTBOOT_DATA_FMT_BIN,
    FASTBOOT_EMPTY_STR_BIN,
    SNPRINTF_BIN,
    MEMSET_BIN,
    BDEV_SIZE_OFF,
    FETCH_CHUNK_MAX,
    FETCH_PUBLISH_ENTRY_BIN,
    FETCH_PUBLISH_HOOK_BIN,
    FASTBOOT_PUBLISH_BIN,
    GETVAR_HANDLER_BIN,
    GETVAR_ENTRY_BIN,
    GETVAR_BODY_BIN,
    GETVAR_BODY_RESUME_BIN,
)

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3,
        UC_ARM64_REG_X8, UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21,
        UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X25,
        UC_ARM64_REG_X26, UC_ARM64_REG_X27, UC_ARM64_REG_X30, UC_ARM64_REG_SP,
        UC_ARM64_REG_PC,
    )
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
except Exception as exc:  # pragma: no cover
    print(f"SKIP: unicorn/capstone unavailable ({exc})")
    sys.exit(0)

PROFILE = ROOT / "profiles/devices/oneplus/ace-5-ultra/fw/plc110-16.0.8.300.toml"
BASE_ENV = ("LK_FORGE_MT6991_BASE",)
DEFAULT_BASE = ROOT / "out/mt6991/base/lk_acc5u_universal.img"

STUB_BIO_OPEN = 0x84318
STUB_BIO_READ = 0x843AC
STUB_BIO_CLOSE = 0x8429C
STUB_MEMALIGN = 0x8584C
STUB_FREE = 0x85954

MAP_SIZE = 0x300000
STACK_VA = 0xFFFF00008E000000
STACK_SIZE = 0x100000
SENTINEL = 0xFFFF00008D000000
ARG_VA = 0xFFFF0000B0000000
HEAP_VA = 0xFFFF0000B1000000
BDEV_VA = 0xFFFF0000B2000000
DATA_VA = 0xFFFF0000B3000000
DATA_SIZE = 0x40000
REG_GUARD = (0xAA19, 0xBB20, 0xCC21, 0xDD22, 0xEE23, 0xFF24, 0x1234, 0x5678, 0x9ABC)
REG_IDS = (
    UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X21, UC_ARM64_REG_X22,
    UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X25, UC_ARM64_REG_X26,
    UC_ARM64_REG_X27,
)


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


def _read_cstr(uc, addr: int, max_len: int = 128) -> str:
    raw = uc.mem_read(addr, max_len)
    end = raw.find(b"\x00")
    if end >= 0:
        raw = raw[:end]
    return bytes(raw).decode("latin1", "replace")


def run_fetch(
    forged: bytes,
    arg: str,
    *,
    part: str = "expdb",
    part_size: int = DATA_SIZE,
    open_ok: bool = True,
    memalign_ok: bool = True,
    read_fail: bool = False,
    send_fail_at: int | None = None,
    buf_ok: bool = True,
):
    data = bytes(((i * 37 + 11) & 0xFF) for i in range(DATA_SIZE))
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(ARG_VA, 0x1000)
    uc.mem_write(ARG_VA, arg.encode("ascii") + b"\x00")
    uc.mem_map(HEAP_VA, 0x100000)
    uc.mem_map(BDEV_VA, 0x1000)
    uc.mem_write(BDEV_VA + BDEV_SIZE_OFF, int(part_size).to_bytes(8, "little"))
    uc.mem_map(DATA_VA, max(DATA_SIZE, 0x1000))
    uc.mem_write(DATA_VA, data)

    st = {
        "opens": [], "reads": [], "closes": 0, "frees": 0, "memalign": [],
        "sends": [], "okay": [], "fail": [], "returned": False,
    }

    def ret(uc, value: int):
        uc.reg_write(UC_ARM64_REG_X0, value & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_BIO_OPEN:
            name = _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0))
            st["opens"].append(name)
            ret(uc, BDEV_VA if (open_ok and name == part) else 0)
            return
        if address == ALIAS + STUB_BIO_READ:
            off = uc.reg_read(UC_ARM64_REG_X2)
            n = uc.reg_read(UC_ARM64_REG_X3)
            buf = uc.reg_read(UC_ARM64_REG_X1)
            st["reads"].append((off, n))
            if read_fail:
                ret(uc, 0)
            else:
                uc.mem_write(buf, data[off:off + n])
                ret(uc, n)
            return
        if address == ALIAS + STUB_BIO_CLOSE:
            st["closes"] += 1
            ret(uc, 0)
            return
        if address == ALIAS + STUB_MEMALIGN:
            st["memalign"].append((uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1)))
            ret(uc, HEAP_VA if memalign_ok else 0)
            return
        if address == ALIAS + STUB_FREE:
            st["frees"] += 1
            ret(uc, 0)
            return
        if address == ALIAS + SNPRINTF_BIN:
            buf = uc.reg_read(UC_ARM64_REG_X0)
            fmt = _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X2))
            val = uc.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF
            out = (fmt % val) if fmt == "DATA%08x" else fmt
            uc.mem_write(buf, out.encode("ascii") + b"\x00")
            ret(uc, len(out))
            return
        if address == ALIAS + MEMSET_BIN:
            dst = uc.reg_read(UC_ARM64_REG_X0)
            val = uc.reg_read(UC_ARM64_REG_X1) & 0xFF
            n = uc.reg_read(UC_ARM64_REG_X2)
            uc.mem_write(dst, bytes([val]) * n)
            ret(uc, dst)
            return
        if address == ALIAS + FASTBOOT_SEND_BIN:
            buf = uc.reg_read(UC_ARM64_REG_X0)
            n = uc.reg_read(UC_ARM64_REG_X1)
            chunk = bytes(uc.mem_read(buf, n))
            st["sends"].append(chunk)
            bad = send_fail_at is not None and len(st["sends"]) - 1 == send_fail_at
            ret(uc, 0xFFFFFFFFFFFFFFFF if bad else 0)
            return
        if address == ALIAS + FASTBOOT_OKAY_BIN:
            st["okay"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, 0)
            return
        if address == ALIAS + FASTBOOT_FAIL_BIN:
            st["fail"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, 0)
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, ARG_VA)
    uc.reg_write(UC_ARM64_REG_X1, HEAP_VA if buf_ok else 0)
    uc.reg_write(UC_ARM64_REG_X2, 0)
    for reg, val in zip(REG_IDS, REG_GUARD):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + FETCH_ENTRY_BIN, 0, timeout=0, count=500000)
    except Exception as exc:
        raise RuntimeError(f"fetch unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    st["regs_ok"] = all(uc.reg_read(r) == v for r, v in zip(REG_IDS, REG_GUARD))
    st["data"] = data
    return st


def run_publish_case(forged: bytes):
    """Emulate the max-fetch-size publisher hook with a stubbed fastboot_publish."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(ARG_VA, 0x2000)
    uc.mem_write(ARG_VA, b"max-download-size\x00")
    uc.mem_write(ARG_VA + 0x100, b"0x8000000\x00")
    st = {"calls": [], "returned": False}

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + FASTBOOT_PUBLISH_BIN:
            st["calls"].append((_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)),
                                _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X1))))
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM64_REG_SP, STACK_VA + STACK_SIZE - 0x1000)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, ARG_VA)
    uc.reg_write(UC_ARM64_REG_X1, ARG_VA + 0x100)
    uc.emu_start(ALIAS + FETCH_PUBLISH_ENTRY_BIN, 0, timeout=0, count=200000)
    st["x0"] = uc.reg_read(UC_ARM64_REG_X0)
    st["x1"] = uc.reg_read(UC_ARM64_REG_X1)
    st["args"] = (ARG_VA, ARG_VA + 0x100)
    return st


def run_getvar_case(
    forged: bytes,
    arg: str,
    *,
    part_size: int = 0x8000000,
    open_ok: bool = True,
    open_name: str = "expdb",
):
    """Emulate the hooked getvar handler with stubbed fastboot/bio functions."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(ALIAS, MAP_SIZE)
    uc.mem_write(ALIAS, forged[0x200:0x200 + MAP_SIZE])
    uc.mem_map(STACK_VA, STACK_SIZE)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(SENTINEL, bytes.fromhex("c0035fd6"))
    uc.mem_map(ARG_VA, 0x1000)
    uc.mem_write(ARG_VA, arg.encode("ascii") + b"\x00")
    uc.mem_map(BDEV_VA, 0x1000)
    uc.mem_write(BDEV_VA + BDEV_SIZE_OFF, int(part_size).to_bytes(8, "little"))
    st = {
        "opens": [], "closes": 0, "okay": [], "returned": False,
        "fallback": False, "fallback_arg": None, "fallback_sp": None,
    }

    def ret(uc, value: int):
        uc.reg_write(UC_ARM64_REG_X0, value & 0xFFFFFFFFFFFFFFFF)
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_X30))

    def hook(uc, address, size, _ud):
        if address == SENTINEL:
            st["returned"] = True
            uc.emu_stop()
            return
        if address == ALIAS + STUB_BIO_OPEN:
            name = _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0))
            st["opens"].append(name)
            ret(uc, BDEV_VA if (open_ok and name == open_name) else 0)
            return
        if address == ALIAS + STUB_BIO_CLOSE:
            st["closes"] += 1
            ret(uc, 0)
            return
        if address == ALIAS + SNPRINTF_BIN:
            buf = uc.reg_read(UC_ARM64_REG_X0)
            fmt = _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X2))
            val = uc.reg_read(UC_ARM64_REG_X3)
            out = f"{val:x}" if fmt == "%llx" else fmt
            uc.mem_write(buf, out.encode("ascii") + b"\x00")
            ret(uc, len(out))
            return
        if address == ALIAS + FASTBOOT_OKAY_BIN:
            st["okay"].append(_read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0)))
            ret(uc, 0)
            return
        if address == ALIAS + GETVAR_BODY_RESUME_BIN:
            st["fallback"] = True
            st["fallback_arg"] = _read_cstr(uc, uc.reg_read(UC_ARM64_REG_X0))
            st["fallback_sp"] = uc.reg_read(UC_ARM64_REG_SP)
            uc.emu_stop()
            return

    uc.hook_add(UC_HOOK_CODE, hook)
    initial_sp = STACK_VA + STACK_SIZE - 0x1000
    uc.reg_write(UC_ARM64_REG_SP, initial_sp)
    uc.reg_write(UC_ARM64_REG_X30, SENTINEL)
    uc.reg_write(UC_ARM64_REG_X0, ARG_VA)
    for reg, val in zip(REG_IDS, REG_GUARD):
        uc.reg_write(reg, val)
    try:
        uc.emu_start(ALIAS + GETVAR_HANDLER_BIN, 0, timeout=0, count=300000)
    except Exception as exc:
        raise RuntimeError(f"getvar unicorn error at PC=0x{uc.reg_read(UC_ARM64_REG_PC):X}: {exc}")
    st["regs_ok"] = all(uc.reg_read(r) == v for r, v in zip(REG_IDS, REG_GUARD))
    st["sp_ok"] = uc.reg_read(UC_ARM64_REG_SP) == (
        initial_sp if st["returned"] else initial_sp - 0x60
    )
    return st


def main() -> int:
    base_path = find_base()
    if base_path is None:
        print("SKIP: MT6991 baseline image not present (local-only test)")
        return 0
    forged = build_forged(base_path.read_bytes())
    ok = True

    def check(name: str, cond: bool, detail: str = ""):
        nonlocal ok
        ok = ok and cond
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}: {detail}")

    # T20 handler landing pad
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    first = next(iter(md.disasm(forged[0x200 + FETCH_ENTRY_BIN:0x200 + FETCH_ENTRY_BIN + 4], FETCH_ENTRY_BIN)))
    check("fetch BTI landing pad", first.mnemonic == "bti" and first.op_str == "c", f"{first.mnemonic} {first.op_str}")

    # T21 max-fetch-size publisher hook + hook site
    pub = run_publish_case(forged)
    site = forged[0x200 + FETCH_PUBLISH_HOOK_BIN:0x200 + FETCH_PUBLISH_HOOK_BIN + 4]
    site_bl = md.disasm(site, FETCH_PUBLISH_HOOK_BIN)
    site_ins = next(iter(site_bl))
    # re-encode expected BL through capstone operand comparison
    passed_pub = (
        pub["returned"]
        and pub["calls"] == [("max-download-size", "0x8000000"), ("max-fetch-size", "8000")]
        and (pub["x0"], pub["x1"]) == pub["args"]
        and site_ins.mnemonic == "bl"
        and int(site_ins.op_str.lstrip("#"), 16) == FETCH_PUBLISH_ENTRY_BIN
    )
    check("max-fetch-size publish hook", passed_pub,
          f"calls={pub['calls']} site={site_ins.mnemonic} {site_ins.op_str}")

    # T1 single chunk success
    r = run_fetch(forged, "expdb:0x0:0x1000")
    body = b"".join(r["sends"][1:])
    check("single chunk success", r["returned"] and r["regs_ok"] and r["fail"] == [] and r["okay"] == [""]
          and r["sends"][0] == b"DATA00001000" and body == r["data"][:0x1000]
          and r["opens"] == ["expdb"] and r["reads"] == [(0, 0x1000)]
          and r["closes"] == 1 and r["frees"] == 0 and r["memalign"] == [],
          f"sends={len(r['sends'])} reads={r['reads']} okay={r['okay']} fail={r['fail']}")

    # T2 multi chunk
    r = run_fetch(forged, "expdb:0x0:0x20000")
    body = b"".join(r["sends"][1:])
    check("multi chunk 0x20000", r["returned"] and r["regs_ok"] and r["fail"] == [] and r["okay"] == [""]
          and r["sends"][0] == b"DATA00020000" and body == r["data"][:0x20000]
          and len(r["sends"]) == 5
          and r["reads"] == [(0, 0x8000), (0x8000, 0x8000), (0x10000, 0x8000), (0x18000, 0x8000)],
          f"chunks={len(r['sends']) - 1} reads={len(r['reads'])}")

    # T3 offset slice
    r = run_fetch(forged, "expdb:0x10:0x20")
    body = b"".join(r["sends"][1:])
    check("offset slice", r["returned"] and r["fail"] == [] and r["okay"] == [""]
          and body == r["data"][0x10:0x30] and r["reads"] == [(0x10, 0x20)],
          f"reads={r['reads']}")

    # T4..T12 strict argument failures
    bad_args = [
        ("no 0x prefix", "expdb:1000:1000"),
        ("uppercase 0X", "expdb:0X0:0x10"),
        ("empty 0x", "expdb:0x:0x10"),
        ("trailing junk", "expdb:0x0:0x10z"),
        ("missing colon", "expdb"),
        ("zero length", "expdb:0x0:0x0"),
        ("u64 overflow", "expdb:0xffffffffffffff00:0x200"),
        ("length > u32", "expdb:0x0:0x100000000"),
        ("empty part name", ":0x0:0x10"),
        ("extra colon", "expdb:0x0:0x10:0x20"),
    ]
    for label, arg in bad_args:
        r = run_fetch(forged, arg)
        clean = (
            r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
            and r["okay"] == [] and r["sends"] == [] and r["opens"] == [] and r["reads"] == []
        )
        check(f"bad args ({label})", clean, f"fail={r['fail']} sends={len(r['sends'])} opens={r['opens']}")

    # T13 unknown partition
    r = run_fetch(forged, "nosuch:0x0:0x10", open_ok=False)
    check("unknown partition", r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
          and r["okay"] == [] and r["sends"] == [] and r["opens"] == ["nosuch"] and r["closes"] == 0,
          f"fail={r['fail']} opens={r['opens']} closes={r['closes']}")

    # T14 out of bounds
    r = run_fetch(forged, "expdb:0x3fff0:0x20")
    check("out of bounds", r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
          and r["okay"] == [] and r["sends"] == [] and r["closes"] == 1 and r["frees"] == 0,
          f"fail={r['fail']} closes={r['closes']}")

    # T22 offset at/after end
    r = run_fetch(forged, "expdb:0x40000:0x1")
    check("offset at end", r["returned"] and r["fail"] == ["fetch:bad"] and r["sends"] == [] and r["closes"] == 1,
          f"fail={r['fail']} closes={r['closes']}")

    # T15 missing download buffer
    r = run_fetch(forged, "expdb:0x0:0x10", buf_ok=False)
    check("missing download buffer", r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
          and r["sends"] == [] and r["closes"] == 1,
          f"closes={r['closes']}")

    # T16 short read -> zero fill + FAIL
    r = run_fetch(forged, "expdb:0x0:0x2000", read_fail=True)
    body = b"".join(r["sends"][1:])
    check("short read zero-fill + FAIL", r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
          and r["okay"] == [] and r["sends"][0] == b"DATA00002000"
          and body == bytes(0x2000) and r["closes"] == 1 and r["frees"] == 0
          and r["reads"] == [(0, 0x2000)],
          f"sent_body=0x{len(body):X} fail={r['fail']}")

    # T17 send failure at header
    r = run_fetch(forged, "expdb:0x0:0x10", send_fail_at=0)
    check("header send failure", r["returned"] and r["regs_ok"] and r["fail"] == ["fetch:bad"]
          and r["okay"] == [] and r["closes"] == 1 and r["frees"] == 0,
          f"fail={r['fail']} closes={r['closes']}")

    # T18 exact end boundary
    r = run_fetch(forged, "expdb:0x3ff00:0x100")
    body = b"".join(r["sends"][1:])
    check("exact end boundary", r["returned"] and r["fail"] == [] and r["okay"] == [""]
          and body == r["data"][0x3FF00:0x40000], f"body_len=0x{len(body):X}")

    # T19 one byte
    r = run_fetch(forged, "expdb:0x0:0x1")
    body = b"".join(r["sends"][1:])
    check("one-byte fetch", r["returned"] and r["fail"] == [] and r["sends"][0] == b"DATA00000001"
          and body == r["data"][:1], f"body={body.hex()}")

    # T23 generic partition-size getvar fallback
    ghook = list(md.disasm(forged[0x200 + GETVAR_HANDLER_BIN:0x200 + GETVAR_HANDLER_BIN + 8], GETVAR_HANDLER_BIN))
    check("getvar hook site", len(ghook) == 2 and ghook[0].mnemonic == "bti" and ghook[0].op_str == "c"
          and ghook[1].mnemonic == "b" and int(ghook[1].op_str.lstrip("#"), 16) == GETVAR_ENTRY_BIN,
          f"{[(i.mnemonic, i.op_str) for i in ghook]}")

    g = run_getvar_case(forged, "partition-size:expdb")
    check("getvar expdb size", g["returned"] and g["regs_ok"] and g["sp_ok"] and not g["fallback"]
          and g["opens"] == ["expdb"] and g["closes"] == 1 and g["okay"] == ["8000000"],
          f"opens={g['opens']} closes={g['closes']} okay={g['okay']} fallback={g['fallback']}")

    g = run_getvar_case(forged, "partition-size:boot_a", part_size=0x4000000, open_name="boot_a")
    check("getvar boot_a size", g["returned"] and g["regs_ok"] and g["okay"] == ["4000000"]
          and g["opens"] == ["boot_a"] and g["closes"] == 1,
          f"okay={g['okay']} opens={g['opens']}")

    g = run_getvar_case(forged, "partition-size:nosuch", open_ok=False)
    check("getvar unknown falls back", g["fallback"] and g["regs_ok"] and g["sp_ok"]
          and g["fallback_arg"] == "partition-size:nosuch" and g["opens"] == ["nosuch"]
          and g["closes"] == 0 and g["okay"] == [],
          f"fallback={g['fallback']} arg={g['fallback_arg']} closes={g['closes']} okay={g['okay']}")

    for label, arg in (("all", "all"), ("partition-type", "partition-type:expdb"),
                       ("empty name", "partition-size:")):
        g = run_getvar_case(forged, arg)
        check(f"getvar {label} falls back", g["fallback"] and g["regs_ok"] and g["sp_ok"]
              and g["fallback_arg"] == arg and g["opens"] == [] and g["okay"] == [],
              f"fallback={g['fallback']} arg={g['fallback_arg']} opens={g['opens']}")

    g = run_getvar_case(forged, "partition-size:" + "x" * 64)
    check("getvar long name falls back", g["fallback"] and g["regs_ok"] and g["opens"] == [],
          f"fallback={g['fallback']} opens={g['opens']}")

    print("MT6991 FETCH EMU:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
