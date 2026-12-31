#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/keymap.py -- slot-module volume-key scheme per device.

legacy (Z8/OS5):
  Vol-Up   = key_pressed(1)
  Vol-Down = key_pressed(6)
mt6991:
  Vol-Up   = key_pressed(6)  (PMIC home-key input)
  Vol-Down = L1 API entry at offset 0xD0 (vol_down_key_check, GPIO EINT)
"""
from __future__ import annotations

from typing import Any, Mapping

KEY_SCHEME_LEGACY = "legacy"
KEY_SCHEME_MT6991 = "mt6991"
KEY_SCHEMES = (KEY_SCHEME_LEGACY, KEY_SCHEME_MT6991)


def validate_key_scheme(value: Any) -> str:
    if value is None:
        return KEY_SCHEME_LEGACY
    v = str(value).strip().lower()
    if v not in KEY_SCHEMES:
        raise ValueError(f"unsupported key_scheme: {value!r}")
    return v


def key_scheme_from_profile(prof: Mapping[str, Any]) -> str:
    dev = prof.get("device") if isinstance(prof, Mapping) else None
    if not isinstance(dev, Mapping) or "key_scheme" not in dev:
        return KEY_SCHEME_LEGACY
    return validate_key_scheme(dev["key_scheme"])
