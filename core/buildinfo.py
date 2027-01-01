#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/buildinfo.py -- Deterministic LK-Forge build identity for FBUI display.

Version and build date are STATIC constants, bumped at release time (part of
the release checklist, together with scripts/make_banner.py and CHANGELOG.md).
They must NOT be derived from git at import time: verify/test_failclosed_and_parity.py
pins exact module hashes, which stay stable within a release cycle this way.

Env overrides (mainly for testing / custom builds):
  LK_FORGE_VERSION, LK_FORGE_BUILD_DATE
"""
from __future__ import annotations

import os

LK_FORGE_VERSION = "2.5.2"
LK_FORGE_BUILD_DATE = "2027-01-01"

DEFAULT_MAINTAINER = "MengWanYu"


def forge_version() -> str:
    return os.environ.get("LK_FORGE_VERSION", LK_FORGE_VERSION).strip() or LK_FORGE_VERSION


def forge_build_date() -> str:
    return os.environ.get("LK_FORGE_BUILD_DATE", LK_FORGE_BUILD_DATE).strip() or LK_FORGE_BUILD_DATE


def version_line_ascii() -> str:
    """ASCII-safe 'vX.Y.Z - YYYY-MM-DD' for the Classic ABL 8x16 font."""
    return f"v{forge_version()} - {forge_build_date()}"


def version_line_utf8() -> str:
    """'vX.Y.Z · YYYY-MM-DD' for Ambient UTF-8 fonts (supports middle dot)."""
    return f"v{forge_version()} · {forge_build_date()}"


def maintainer_line(maintainer: str | None) -> str:
    """'By <maintainer>' with fail-closed fallback to the project author."""
    name = (maintainer or "").strip() or DEFAULT_MAINTAINER
    return f"By {name}"
