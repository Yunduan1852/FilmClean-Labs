# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
"""Minimal ctypes wrapper for the macOS Core Image RAW bridge.

Build the native library with ``native/build_rawbridge.sh`` first, then either
set ``FILMCLEAN_RAWBRIDGE`` to its path or rely on the default
``native/build/libFCRaw.dylib`` location in an editable checkout.  This module
does not fall back to another RAW decoder on non-macOS systems.
"""

from __future__ import annotations

import ctypes as ct
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
import threading

import numpy as np

EXTENSIONS = tuple(
    "." + extension
    for extension in (
        "arw sr2 srf crw cr2 cr3 nef nrw raf dng rw2 orf pef rwl 3fr fff srw "
        "raw mos iiq erf mrw mef dcr kdc"
    ).split()
)
_lock = threading.Lock()


def is_raw(path):
    return Path(path).suffix.lower() in EXTENSIONS


def _default_library():
    configured = os.environ.get("FILMCLEAN_RAWBRIDGE")
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[2] / "native/build/libFCRaw.dylib"


@lru_cache(1)
def bridge(lib_path=None):
    if sys.platform != "darwin":
        raise OSError("the native RAW bridge is only available on macOS")
    path = Path(lib_path).expanduser() if lib_path else _default_library()
    if not path.is_file():
        raise FileNotFoundError(
            f"native RAW bridge not found: {path}. Run native/build_rawbridge.sh first"
        )
    lib = ct.CDLL(str(path))
    lib.FCRawMetadata.argtypes = [ct.c_char_p, ct.c_char_p, ct.c_size_t]
    lib.FCRawMetadata.restype = ct.c_int
    lib.FCRawRead.argtypes = [
        ct.c_char_p,
        ct.c_int,
        ct.c_int,
        ct.POINTER(ct.c_int),
        ct.POINTER(ct.c_int),
        ct.c_char_p,
        ct.c_size_t,
    ]
    lib.FCRawRead.restype = ct.c_void_p
    lib.FCFree.argtypes = [ct.c_void_p]
    lib.FCFree.restype = None
    lib.FCROMMProfile.argtypes = [ct.c_void_p, ct.c_size_t]
    lib.FCROMMProfile.restype = ct.c_size_t
    return lib


@lru_cache(1024)
def _metadata_cached(path, mtime_ns, size):
    buffer = ct.create_string_buffer(16384)
    with _lock:
        if not bridge().FCRawMetadata(os.fsencode(path), buffer, len(buffer)):
            return {}
    return json.loads(buffer.value)


def metadata(path):
    """Return the Core Image RAW metadata dictionary, or ``{}`` if unavailable."""
    path = Path(path).absolute()
    info = path.stat()
    return _metadata_cached(str(path), info.st_mtime_ns, info.st_size).copy()


def read_rgb16(path, preview=False, correction=-1, wide=False):
    """Decode a RAW file to an RGB uint16 array with Core Image.

    ``correction`` is ``-1`` to keep the system setting, ``0`` to disable
    geometric correction, or ``1`` to enable it.  ``wide=True`` renders in
    ROMM RGB; otherwise the result is sRGB.  Use ``romm_profile()`` to obtain
    an ICC profile for the wide output.
    """
    lib = bridge()
    width, height = ct.c_int(), ct.c_int()
    error = ct.create_string_buffer(1024)
    with _lock:
        pointer = lib.FCRawRead(
            os.fsencode(Path(path).absolute()),
            2 if wide else int(preview),
            correction,
            ct.byref(width),
            ct.byref(height),
            error,
            len(error),
        )
        if not pointer:
            raise ValueError(error.value.decode("utf-8", "replace"))
        try:
            rgba = np.ctypeslib.as_array(
                ct.cast(pointer, ct.POINTER(ct.c_uint16)),
                (height.value, width.value, 4),
            )
            return rgba[:, :, :3].copy()
        finally:
            lib.FCFree(pointer)


def romm_profile():
    """Return the ROMM RGB ICC profile bytes from Core Image."""
    lib = bridge()
    size = lib.FCROMMProfile(None, 0)
    if not size:
        return b""
    buffer = ct.create_string_buffer(size)
    lib.FCROMMProfile(buffer, size)
    return buffer.raw[:size]
