# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
"""Rewrite selected strips of a classic TIFF while preserving its structure.

``write8`` copies the source TIFF directory and metadata verbatim and only
replaces 8-bit strips touched by the supplied row mask.  ``verify`` checks
that tags and EXIF data survived the rewrite.  Only classic, single-plane
strip TIFF files with the layouts used by FilmClean are accepted; anything
else raises ``ValueError`` rather than risking a corrupted output.
"""

from __future__ import annotations

import io
import struct
import zlib

import numpy as np
from PIL import Image


def write8(stream, source_path, image, mask):
    """Write a modified 8-bit TIFF to ``stream``.

    Parameters
    ----------
    stream:
        Writable binary file object for the destination TIFF.
    source_path:
        Original classic TIFF file to copy from.
    image:
        HxW or HxWx3 uint8 NumPy array with the complete edited image.
    mask:
        H-length boolean row mask; only strips touching a true row are
        rewritten.
    """
    with Image.open(source_path) as source:
        tags = source.tag_v2
        compression = tags.get(259, 1)
        predictor = tags.get(317, 1)
        if (
            324 in tags
            or 330 in tags
            or tags.get(284, 1) != 1
            or tags.get(262) not in (1, 2)
            or compression not in (1, 8, 32946, 5, 32773)
            or predictor not in (1, 2)
            or tags.get(266, 1) != 1
        ):
            raise ValueError(
                "unsupported TIFF layout; export a single-plane interleaved RGB "
                "TIFF with uncompressed or ZIP strips"
            )
        offsets, counts = tags[273], tags[279]
        rows = tags.get(278, len(image))
    raw = source_path.read_bytes()
    order = "<" if raw[:2] == b"II" else ">"

    def read(fmt, offset):
        return struct.unpack_from(order + fmt, raw, offset)

    if read("H", 2)[0] != 42:
        raise ValueError("only classic TIFF is supported")
    start = read("I", 4)[0]
    tables = {}
    for index in range(read("H", start)[0]):
        position = start + 2 + index * 12
        key, typ, count, pointer = read("HHII", position)
        if key in (273, 279):
            size = {3: 2, 4: 4}[typ]
            if count != len(offsets):
                raise ValueError("invalid strip table")
            tables[key] = (position + 8 if count * size <= 4 else pointer, size)
    stream.write(raw)

    def put(key, index, value):
        pointer, size = tables[key]
        stream.seek(pointer + size * index)
        stream.write(struct.pack(order + ("H" if size == 2 else "I"), value))

    for index, (offset, count) in enumerate(zip(offsets, counts)):
        start_row = index * rows
        if not mask[start_row : start_row + rows].any():
            continue
        part = image[start_row : start_row + rows].copy()
        if predictor == 2:
            part[:, 1:] = part[:, 1:] - part[:, :-1]
        if compression in (5, 32773):
            temporary = io.BytesIO()
            Image.fromarray(part).save(
                temporary,
                format="TIFF",
                compression="tiff_lzw" if compression == 5 else "packbits",
                tiffinfo={278: len(part)},
            )
            with Image.open(temporary) as packed:
                if len(packed.tag_v2[273]) != 1:
                    raise ValueError("use ZIP or uncompressed TIFF")
                packed_index = packed.tag_v2[273][0]
                buffer = temporary.getvalue()[
                    packed_index : packed_index + packed.tag_v2[279][0]
                ]
        else:
            buffer = (
                part.tobytes() if compression == 1 else zlib.compress(part.tobytes(), 6)
            )
        if len(buffer) > count:
            stream.seek(offset)
            stream.write(bytes(count))
            stream.seek(0, 2)
            if stream.tell() % 2:
                stream.write(b"\0")
            offset = stream.tell()
            put(273, index, offset)
        put(279, index, len(buffer))
        stream.seek(offset)
        stream.write(buffer)
        if count > len(buffer):
            stream.write(bytes(count - len(buffer)))


def verify(source_path, output_path):
    """Raise ``ValueError`` if non-strip tags or EXIF data changed."""
    with Image.open(source_path) as source, Image.open(output_path) as output:
        for tag in source.tag_v2:
            if (
                tag in (700, 33723, 34377, 34675)
                and hasattr(source.tag_v2, "_tagdata")
                and hasattr(output.tag_v2, "_tagdata")
                and tag in source.tag_v2._tagdata
            ):
                if source.tag_v2._tagdata[tag] != output.tag_v2._tagdata.get(tag):
                    raise ValueError("original TIFF metadata changed: " + str(tag))
                continue
            if tag not in (273, 279) and source.tag_v2[tag] != output.tag_v2.get(tag):
                raise ValueError("TIFF tag check failed: " + str(tag))
        for tag in (34665, 34853):
            if (
                tag in source.tag_v2
                and source.getexif().get_ifd(tag) != output.getexif().get_ifd(tag)
            ):
                raise ValueError("EXIF check failed")
