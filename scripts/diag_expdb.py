#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/diag_expdb.py -- One-click expdb Panic & Reboot-Reason inspector (slot a & b).

Pulls the PL/LK log ring over the fastboot fetch channel and summarizes:
  - Z8: 2 MiB slice from `expdb@0x7E00000` via the private fetch tool (header at slice tail)
  - MT6991: full 128 MiB `fastboot fetch expdb` image, parsing the ring window
    `0x7C00000..0x7FFF000` with `log_emmc_header` at file `0x7FFF000`
  - MTK ring-buffer write head (`log_emmc_header`) & wraparound order
  - Chronological boot segments, slot / retry / rollback events, RGU reset status & HALT records
  - Whether any Panic / Data Abort / ASSERT / AVB ERROR occurred, labeled by boot segment
    (latest boot vs. older/stale pre-wrap boot) with surrounding context lines.

Exit codes:
  0 -- Clean (no panic / data fault / ASSERT / AVB error markers found)
  1 -- Panic / error markers found in expdb
  2 -- Pull, serial-binding, or I/O error

Example:
  python scripts/diag_expdb.py --serial <SN>
  python scripts/diag_expdb.py --file path/to/expdb.bin
  python scripts/diag_expdb.py --serial <SN> --layout mt6991
  python scripts/diag_expdb.py --selftest
"""
from __future__ import annotations

import argparse
import io
import re
import struct
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.paths import env_with_fastboot, resolve_fastboot, work_root

LOG_EMMC_SIG = 0x785690EF
RING_HDR_SIZE = 0x1000
MT6991_EXPDB_SIZE = 0x8000000
MT6991_HEADER_OFF = 0x7FFF000
MT6991_RING_SIZE = 0x3FF000
SN_WANT_RE = re.compile(r'^SN_WANT\s*=\s*"([^"]+)"', re.M)


def default_pull_tool() -> Path:
    return work_root() / "iqooz8-uefi-2026-11-02" / "tools" / "fetchfast_pull_private.py"


def fetch_bound_serial(tool: Path) -> str | None:
    pull = tool.parent / "fetch_pull.py"
    if not pull.is_file():
        return None
    match = SN_WANT_RE.search(pull.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def pull_expdb(
    out_path: Path,
    serial: str | None = None,
    tool: Path | None = None,
    fastboot: str | Path | None = None,
) -> None:
    tool_path = tool if tool is not None else default_pull_tool()
    if not tool_path.is_file():
        raise FileNotFoundError(f"pull tool not found: {tool_path}")

    fb, fb_err = resolve_fastboot(fastboot)
    if fb is None:
        raise FileNotFoundError(fb_err)

    if serial is not None:
        bound = fetch_bound_serial(tool_path)
        if not bound:
            raise RuntimeError(
                f"--serial {serial!r} requested, but {tool_path.name} does not accept --serial "
                f"and no SN_WANT binding was found in {tool_path.parent / 'fetch_pull.py'}; "
                "refusing to pull from an unverified device."
            )
        if serial != bound:
            raise RuntimeError(
                f"--serial {serial!r} does not match pull tool binding {bound!r} "
                f"in {tool_path.parent / 'fetch_pull.py'}; {tool_path.name} has no --serial flag "
                "and would pull from a different device."
            )

    p = subprocess.run(
        [sys.executable, str(tool_path), "expdb", str(out_path), "--offset", "0x7E00000", "--len", "0x200000", "--quiet"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env_with_fastboot(fb),
        timeout=30,
    )
    if p.returncode != 0:
        raise RuntimeError(f"expdb pull failed (rc={p.returncode}):\n{p.stdout}\n{p.stderr}")
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise RuntimeError(
            f"expdb pull exited 0 but wrote no data to {out_path}; "
            f"check fastboot ({fb}) connectivity and fetch tool output:\n{p.stdout}\n{p.stderr}"
        )


def pull_expdb_mt6991(
    out_path: Path,
    serial: str | None = None,
    fastboot: str | Path | None = None,
) -> None:
    """Pull the full MT6991 expdb partition with stock `fastboot fetch expdb`."""
    fb, fb_err = resolve_fastboot(fastboot)
    if fb is None:
        raise FileNotFoundError(fb_err)

    cmd = [str(fb)]
    if serial is not None:
        cmd += ["-s", serial]
    cmd += ["fetch", "expdb", str(out_path)]
    p = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env_with_fastboot(fb),
        timeout=180,
    )
    if p.returncode != 0:
        raise RuntimeError(f"expdb pull failed (rc={p.returncode}):\n{p.stdout}\n{p.stderr}")
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise RuntimeError(
            f"expdb fetch exited 0 but wrote no data to {out_path}; "
            f"check fastboot ({fb}) connectivity and fetch output:\n{p.stdout}\n{p.stderr}"
        )


def resolve_layout(raw: bytes, layout: str = "auto") -> str:
    """Resolve 'auto' to mt6991 for a full 128 MiB image with its header at 0x7FFF000."""
    if layout in ("z8", "mt6991"):
        return layout
    if len(raw) == MT6991_EXPDB_SIZE and len(raw) >= RING_HDR_SIZE:
        sig = struct.unpack_from("<I", raw, MT6991_HEADER_OFF)[0]
        if sig == LOG_EMMC_SIG:
            return "mt6991"
    return "z8"


def parse_ring_header(raw: bytes, layout: str = "auto") -> dict | None:
    """Detect MTK `log_emmc_header` (sig=0x785690EF) in the trailing 4 KiB.

    For MT6991 the pulled image is the full 128 MiB partition; the ring window is the
    0x3FF000 bytes immediately before the header (file 0x7C00000..0x7FFF000). A 4 MiB
    tail slice (header at offset 0x3FF000) also works. For Z8/legacy slices the whole
    raw dump is treated as the ring.
    """
    if len(raw) < RING_HDR_SIZE * 2 or (len(raw) % RING_HDR_SIZE) != 0:
        return None
    mode = resolve_layout(raw, layout)
    hdr_off = len(raw) - RING_HDR_SIZE
    sig, write_off, uart_flag, reserve_flag = struct.unpack_from("<IIII", raw, hdr_off)
    if sig != LOG_EMMC_SIG:
        return None
    if mode == "mt6991":
        ring_size = MT6991_RING_SIZE
        if hdr_off < ring_size:
            return None
        ring_base = hdr_off - ring_size
    else:
        ring_size = hdr_off
        ring_base = 0
    if write_off > ring_size:
        return None
    data = raw[ring_base : ring_base + ring_size]
    has_tail_data = write_off > 0 and any(data[write_off:])
    return {
        "layout": mode,
        "ring_base": ring_base,
        "ring_size": ring_size,
        "header_offset": hdr_off,
        "write_offset": write_off,
        "wrapped": has_tail_data,
        "uart_flag": uart_flag,
        "emmc_index": reserve_flag,
    }


def _find_all(buf: bytes, needle: bytes) -> list[int]:
    hits: list[int] = []
    pos = 0
    step = max(1, len(needle))
    while True:
        idx = buf.find(needle, pos)
        if idx < 0:
            break
        hits.append(idx)
        pos = idx + step
    return hits


def _extract_ring_window(data: bytes, off: int, half: int, wrapped: bool) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    if not wrapped or (off - half >= 0 and off + half <= n):
        return data[max(0, off - half) : min(n, off + half)]
    lo = (off - half) % n
    hi = (off + half) % n
    if lo < hi:
        return data[lo:hi]
    return data[lo:] + data[:hi]


def analyze_expdb(raw: bytes, context_lines: int = 18, layout: str = "auto") -> int:
    print(f"=== expdb analysis ({len(raw)} B) ===")

    ring = parse_ring_header(raw, layout)
    if ring is not None:
        ring_base = ring["ring_base"]
        ring_size = ring["ring_size"]
        write_off = ring["write_offset"]
        wrapped = ring["wrapped"]
        data = raw[ring_base : ring_base + ring_size]
        print(
            f"[Ring] layout={ring['layout']} MTK log_emmc_header @ file 0x{ring['header_offset']:06X}, "
            f"ring_base=0x{ring_base:06X} ring_size=0x{ring_size:06X}: "
            f"sig=0x{LOG_EMMC_SIG:08X} write_head=0x{write_off:06X} wrapped={wrapped}"
        )
        if wrapped:
            print(
                f"  NOTE: Ring wrapped around 0x{ring_size:06X}. Chronological order is "
                f"[0x{write_off:06X}..0x{ring_size:06X}) (older/pre-wrap) -> "
                f"[0x000000..0x{write_off:06X}) (newer/post-wrap); "
                "high file offsets hold OLDER boots than low file offsets."
            )
    else:
        ring_size = len(raw)
        write_off = 0
        wrapped = False
        data = raw
        print("[Ring] No MTK log_emmc_header (0x785690EF) found at tail; using physical file offset order.")
        print(
            "  NOTE: expdb is an MTK circular ring buffer. Without a ring header, "
            "high file offsets may contain STALE crashes from earlier boots."
        )

    def chrono_key(off: int) -> int:
        if wrapped and ring_size > 0:
            return (off - write_off) % ring_size
        return off

    def wrap_label(off: int) -> str:
        if not wrapped:
            return ""
        return "pre-wrap" if off >= write_off else "post-wrap"

    # Identify chronological boot segments via RGU reset / PL_LOG_STORE start markers
    boot_starts = _find_all(data, b"parse g_rgu_status:")
    if not boot_starts:
        boot_starts = _find_all(data, b"PL_LOG_STORE:sram->sig")
    boot_starts.sort(key=chrono_key)
    boot_keys = [chrono_key(b) for b in boot_starts]
    latest_boot_num = len(boot_starts)

    def boot_id_for(off: int) -> int:
        if not boot_keys:
            return 0
        ck = chrono_key(off)
        bid = 0
        for idx, bk in enumerate(boot_keys, 1):
            if bk <= ck:
                bid = idx
            else:
                break
        return bid

    def fmt_loc(off: int) -> str:
        bid = boot_id_for(off)
        parts: list[str] = []
        if bid > 0:
            parts.append(f"boot #{bid}" + ("/LATEST" if bid == latest_boot_num else ""))
        elif latest_boot_num > 0:
            parts.append("boot #0/pre-marker")
        wl = wrap_label(off)
        if wl:
            parts.append(wl)
        return f"0x{off:06X}" + (f" [{', '.join(parts)}]" if parts else "")

    # 1. Timeline summary of recent boots / rollbacks / halts / panics (chronological)
    tags = [
        b"[AB] ab_suffix:",
        b"rollback to",
        b"parse g_rgu_status:",
        b"HALT: action",
        b"panic (",
        b"data fault:",
        b"ASSERT FAILED",
        b"avb_slot_verify.c:457: ERROR:",
    ]
    events: list[tuple[int, int, str]] = []
    for tag in tags:
        for i in _find_all(data, tag):
            ls = data.rfind(b"\n", max(0, i - 64), i) + 1
            le = data.find(b"\n", i, min(len(data), i + 160))
            if le < 0:
                le = min(len(data), i + 160)
            line = data[ls:le].decode("latin1", "replace").strip()
            events.append((chrono_key(i), i, line[:130]))
    events.sort(key=lambda x: (x[0], x[1]))

    # 2. Check for panic / fault / assert / AVB errors
    panic_tags = [b"data fault:", b"panic (", b"ASSERT FAILED", b"avb_slot_verify.c:457: ERROR:"]
    panic_hits: list[tuple[int, int, str]] = []
    for tag in panic_tags:
        for i in _find_all(data, tag):
            panic_hits.append((chrono_key(i), i, tag.decode()))
    panic_hits.sort(key=lambda x: (x[0], x[1]))

    if boot_starts:
        panic_boots = {boot_id_for(off) for _, off, _ in panic_hits}
        print(f"\n[Boots] {len(boot_starts)} boot segment(s) in chronological order (oldest -> latest):")
        for idx, boff in enumerate(boot_starts, 1):
            wl = wrap_label(boff)
            wtag = f" ({wl})" if wl else ""
            ltag = "  <-- LATEST" if idx == latest_boot_num else ""
            ptag = "  [PANIC/ERROR]" if idx in panic_boots else "  [clean]"
            print(f"  boot #{idx:02d} @ 0x{boff:06X}{wtag}{ptag}{ltag}")

    print(f"\n[Timeline] {len(events)} key events (showing last 20 chronologically):")
    for _, off, txt in events[-20:]:
        print(f"  {fmt_loc(off)}: {txt}")

    if not panic_hits:
        print("\n[VERDICT] CLEAN: no panic / data fault / ASSERT / AVB error found in expdb.")
        return 0

    # Cluster hits within 4 KiB chronologically inside the same boot segment
    clusters: list[tuple[int, int, int, list[str]]] = []
    for ck, off, kind in panic_hits:
        bid = boot_id_for(off)
        if clusters and clusters[-1][2] == bid and (ck - clusters[-1][0]) < 4096:
            clusters[-1][3].append(kind)
        else:
            clusters.append((ck, off, bid, [kind]))

    latest_hits = [c for c in clusters if latest_boot_num > 0 and c[2] == latest_boot_num]
    stale_note = ""
    if latest_boot_num > 0 and not latest_hits:
        stale_note = " (NOTE: none in LATEST boot; all markers are from older/stale boot segment(s))"

    print(f"\n[VERDICT] <!> FOUND {len(panic_hits)} PANIC/ERROR MARKER(S) IN {len(clusters)} CLUSTER(S)!{stale_note}")
    if len(clusters) > 2:
        older = clusters[:-2]
        older_desc = ", ".join(fmt_loc(c[1]) for c in older)
        print(f"  (Earlier omitted cluster(s): {older_desc})")

    for idx, (_, off, bid, kinds) in enumerate(clusters[-2:], 1):
        freshness = ""
        if latest_boot_num > 0:
            freshness = " | LATEST BOOT" if bid == latest_boot_num else " | OLDER/STALE BOOT"
        print(
            f"\n--- Panic/Error Cluster #{idx} @ {fmt_loc(off)} "
            f"({', '.join(sorted(set(kinds)))}{freshness}) ---"
        )
        win = _extract_ring_window(data, off, 1200, wrapped)
        lines = [
            l.replace("\x00", "").rstrip("\r")
            for l in win.decode("latin1", "replace").splitlines()
            if l.replace("\x00", "").strip()
        ]
        for l in lines[-context_lines * 2 :]:
            print("  " + l[:140])
    return 1


def _run_selftest() -> int:
    print("diag_expdb.py --selftest")
    with tempfile.TemporaryDirectory(prefix="diag_expdb_test_") as td:
        td_path = Path(td)

        # T1: Clean dump -> main() returns 0
        clean_file = td_path / "clean.bin"
        clean_file.write_bytes(b"parse g_rgu_status: 0x0\n[AB] ab_suffix: _a\nfastboot: processing\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_clean = main(["--file", str(clean_file)])
        assert rc_clean == 0, f"T1 expected rc=0, got {rc_clean}"
        print("  [PASS] T1 clean dump propagates exit code 0")

        # T2: Panic dump -> main() propagates exit code 1 (not 0)
        panic_file = td_path / "panic.bin"
        panic_file.write_bytes(b"parse g_rgu_status: 0x0\npanic (caller 0x1234): test boom\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_panic = main(["--file", str(panic_file)])
        assert rc_panic == 1, f"T2 expected rc=1, got {rc_panic}"
        print("  [PASS] T2 panic dump propagates exit code 1")

        # T3: Wrapped 2 MiB ring buffer (stale panic at high offset, clean latest boot at low offset)
        ring_raw = bytearray(0x200000)
        write_head = 0x20000
        # Newer post-wrap boot @ 0x008000 (clean)
        newer_log = b"parse g_rgu_status: 0x0\n[AB] ab_suffix: _a\nHALT: action=0\n"
        ring_raw[0x008000 : 0x008000 + len(newer_log)] = newer_log
        # Older pre-wrap boot @ 0x180000 (had a stale panic)
        older_log = b"parse g_rgu_status: 0x2\n[AB] ab_suffix: _a\ndata fault: stale pre-wrap crash\n"
        ring_raw[0x180000 : 0x180000 + len(older_log)] = older_log
        # MTK log_emmc_header @ 0x1FF000
        struct.pack_into("<IIII", ring_raw, 0x1FF000, LOG_EMMC_SIG, write_head, 0, 2)
        wrap_file = td_path / "wrapped.bin"
        wrap_file.write_bytes(ring_raw)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_wrap = main(["--file", str(wrap_file)])
        out_wrap = buf.getvalue()
        assert rc_wrap == 1, f"T3 expected rc=1, got {rc_wrap}"
        assert "wrapped=True" in out_wrap, "T3 missing wrapped=True detection"
        assert "OLDER/STALE BOOT" in out_wrap, "T3 failed to mark high-offset pre-wrap crash as OLDER/STALE BOOT"
        assert "boot #01 @ 0x180000 (pre-wrap)  [PANIC/ERROR]" in out_wrap, "T3 wrong boot #1 order"
        assert "boot #02 @ 0x008000 (post-wrap)  [clean]  <-- LATEST" in out_wrap, "T3 wrong boot #2 order"
        print("  [PASS] T3 wrapped 2 MiB ring orders pre-wrap stale panic before post-wrap latest boot")

        # T4: --serial mismatch is rejected cleanly instead of silently ignored
        mock_dir = td_path / "mock_tools"
        mock_dir.mkdir()
        mock_tool = mock_dir / "fetchfast_pull_private.py"
        mock_tool.write_text("# mock\n", encoding="utf-8")
        (mock_dir / "fetch_pull.py").write_text('SN_WANT = "MOCK_BOUND_SERIAL"\n', encoding="utf-8")
        try:
            pull_expdb(td_path / "out.bin", serial="MOCK_OTHER_SERIAL", tool=mock_tool)
            raise AssertionError("T4 expected RuntimeError on --serial mismatch")
        except RuntimeError as exc:
            assert "does not match pull tool binding" in str(exc), f"T4 unexpected error: {exc}"
        print("  [PASS] T4 --serial mismatch raises explicit error instead of silently ignoring")

        # T5: MT6991 full 128 MiB image -> ring window 0x7C00000..0x7FFF000, ignore data outside ring
        mt_raw = bytearray(MT6991_EXPDB_SIZE)
        decoy = b"parse g_rgu_status: 0x9\npanic (caller 0xdead): decoy outside ring\n"
        mt_raw[0x100000 : 0x100000 + len(decoy)] = decoy
        mt_write_head = 0x20000
        mt_newer = b"parse g_rgu_status: 0x0\n[AB] ab_suffix: _a\nHALT: action=0\n"
        mt_ring_base = MT6991_HEADER_OFF - MT6991_RING_SIZE
        mt_raw[mt_ring_base + 0x8000 : mt_ring_base + 0x8000 + len(mt_newer)] = mt_newer
        mt_older = b"parse g_rgu_status: 0x2\n[AB] ab_suffix: _a\ndata fault: stale pre-wrap crash\n"
        mt_raw[mt_ring_base + 0x180000 : mt_ring_base + 0x180000 + len(mt_older)] = mt_older
        struct.pack_into("<IIII", mt_raw, MT6991_HEADER_OFF, LOG_EMMC_SIG, mt_write_head, 0, 2)
        mt_file = td_path / "mt6991_full.bin"
        mt_file.write_bytes(mt_raw)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_mt = main(["--file", str(mt_file)])
        out_mt = buf.getvalue()
        assert rc_mt == 1, f"T5 expected rc=1, got {rc_mt}"
        assert "layout=mt6991" in out_mt, "T5 missing layout=mt6991"
        assert "ring_base=0x7C00000" in out_mt, "T5 wrong ring base"
        assert "decoy outside ring" not in out_mt, "T5 analyzed data outside the MT6991 ring window"
        assert "boot #01 @ 0x180000 (pre-wrap)  [PANIC/ERROR]" in out_mt, "T5 wrong boot #1 order"
        assert "boot #02 @ 0x008000 (post-wrap)  [clean]  <-- LATEST" in out_mt, "T5 wrong boot #2 order"
        print("  [PASS] T5 MT6991 128 MiB image parses only the 0x7C00000 ring window")

        # T6: MT6991 full 128 MiB clean image -> exit code 0
        mt_clean = bytearray(MT6991_EXPDB_SIZE)
        mt_clean_log = b"parse g_rgu_status: 0x0\n[AB] ab_suffix: _a\nfastboot: processing\n"
        mt_clean[mt_ring_base + 0x8000 : mt_ring_base + 0x8000 + len(mt_clean_log)] = mt_clean_log
        struct.pack_into("<IIII", mt_clean, MT6991_HEADER_OFF, LOG_EMMC_SIG, 0x10000, 0, 2)
        mt_clean_file = td_path / "mt6991_clean.bin"
        mt_clean_file.write_bytes(mt_clean)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_mt_clean = main(["--file", str(mt_clean_file)])
        assert rc_mt_clean == 0, f"T6 expected rc=0, got {rc_mt_clean}"
        print("  [PASS] T6 MT6991 clean 128 MiB image propagates exit code 0")

    print("SELFTEST: PASS (6/6)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="One-click expdb Panic & Reboot-Reason inspector")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--file", help="Inspect an already-pulled local expdb 2 MiB dump")
    g.add_argument("--serial", help="Device serial (validated against pull tool SN_WANT binding)")
    g.add_argument("--selftest", action="store_true", help="Run built-in offline unit checks")
    ap.add_argument(
        "--layout",
        choices=("auto", "z8", "mt6991"),
        default="auto",
        help="expdb layout (auto: 128 MiB full image -> mt6991, else z8/legacy slice)",
    )
    ap.add_argument("--save", help="Optional path to keep the pulled expdb dump")
    ap.add_argument(
        "--fastboot",
        default=None,
        help="Path to fastboot binary (prepended to PATH for fetch tool; default: env -> vendored -> PATH)",
    )
    ap.add_argument(
        "--fetch-tool",
        default=None,
        help="Override private fetch pull script path (default: fetchfast_pull_private.py)",
    )
    a = ap.parse_args(argv)

    if a.selftest:
        return _run_selftest()

    try:
        if a.file:
            raw = Path(a.file).read_bytes()
        else:
            tmp = Path(a.save) if a.save else Path(tempfile.gettempdir()) / "diag_expdb_live.bin"
            tool_path = Path(a.fetch_tool) if a.fetch_tool else None
            layout = a.layout
            if layout == "auto":
                legacy_tool = tool_path if tool_path is not None else default_pull_tool()
                layout = "z8" if legacy_tool.is_file() else "mt6991"
            if layout == "mt6991":
                pull_expdb_mt6991(tmp, serial=a.serial, fastboot=a.fastboot)
            else:
                pull_expdb(tmp, serial=a.serial, tool=tool_path, fastboot=a.fastboot)
            raw = tmp.read_bytes()
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    return analyze_expdb(raw, layout=a.layout)


if __name__ == "__main__":
    sys.exit(main())
