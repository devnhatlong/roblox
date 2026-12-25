"""Tiny key=value settings stored next to the script (settings.ini).

Mirrors Settings.cs: load once, write the whole file on each change.
"""
from __future__ import annotations

import os
import sys
import threading

_BASE_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
             else os.path.dirname(os.path.abspath(__file__)))
_PATH = os.path.join(_BASE_DIR, "settings.ini")
_LOCK = threading.Lock()
_VALUES: dict[str, str] = {}


def _load() -> None:
    _VALUES.clear()
    if not os.path.exists(_PATH):
        return
    try:
        with open(_PATH, "r", encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, _, v = line.partition("=")
                    _VALUES[k.strip()] = v.strip()
    except OSError:
        pass


def _save() -> None:
    try:
        with open(_PATH, "w", encoding="utf-8") as f:
            for k, v in _VALUES.items():
                f.write(f"{k}={v}\n")
    except OSError:
        pass


def get(key: str) -> str:
    return _VALUES.get(key, "")


def has(key: str) -> bool:
    """Đã từng lưu `key` chưa (kể cả lưu giá trị rỗng)."""
    return key in _VALUES


def set(key: str, value: str) -> None:  # noqa: A001 - mirror C# Settings.Set
    with _LOCK:
        _VALUES[key] = value or ""
        _save()


def get_api_key() -> str:
    return get("ApiKey")


def set_api_key(value: str) -> None:
    set("ApiKey", value)


_load()
